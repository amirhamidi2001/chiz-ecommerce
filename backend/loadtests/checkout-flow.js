// k6 load test: the checkout journey (Epics 1/5/6/7/9), end to end up to payment initiation.
//   k6 run checkout-flow.js -e BASE_URL=http://host:8000/api
// Read README.md first: this CREATES a user, a cart and an order on every iteration, so it must only
// ever be pointed at a dedicated load-test environment, never production.
//
// One iteration = one independent shopper:
//   register -> add to cart -> shipping quote -> create order -> initiate payment
// It stops at POST /payments/initiate/. The environment's payment gateway is an instant local stub
// (core.settings.loadtest + loadtests/stub_gateway.py), so initiate runs all of ITS code except the
// outbound HTTP call; a real gateway round-trip at load-test volume would measure the gateway, not this
// application. (If you do have a safe sandbox gateway, run with the real gateway class at low VU counts
// only; see README.)
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';

import { ALWAYS_TRUE_METRICS, breakdownThresholds, currentStage, k6Stages } from './lib/stages.js';
import { buildReport, renderText } from './lib/report.js';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000/api';
const PROVINCE = __ENV.PROVINCE || 'tehran'; // must have an active shipping rate (seed_loadtest does tehran)
const THINK_TIME_S = Number(__ENV.THINK_TIME_S || 1);

// Which variants shoppers buy:
//   TEST_VARIANT_ID=7        everyone buys variant 7: the "flash sale" worst case, all checkouts fight over
//                            ONE stock row (select_for_update). Also set automatically by VARIANT_MODE=hot.
//   TEST_VARIANT_IDS=1,2,3   a fixed list, chosen at random per iteration.
//   (neither)                variants are DISCOVERED from the catalogue in setup() and chosen at random:
//                            many independent shoppers buying different things (the default).
const VARIANT_MODE = __ENV.VARIANT_MODE || 'spread'; // spread | hot

const STAGES = [
  { name: 'ramp_up', seconds: 30, target: 10 },
  { name: 'steady_10', seconds: 120, target: 10 },
  { name: 'ramp_down', seconds: 30, target: 0 },
];
const STEPS = ['register', 'cart_add', 'shipping_quote', 'order_create', 'payment_initiate'];

const checkoutsCompleted = new Counter('checkouts_completed'); // reached a successful payment initiation
const checkoutsAborted = new Counter('checkouts_aborted'); // an earlier step failed; iteration stopped

export const options = {
  stages: k6Stages(STAGES),
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)'],
  thresholds: {
    // Looser than the listing test: checkout does stock locking, pricing and password hashing.
    http_req_duration: ['p(95)<1000'],
    http_req_failed: ['rate<0.01'],
    ...breakdownThresholds('stage', STAGES.map((s) => s.name), ALWAYS_TRUE_METRICS),
    ...breakdownThresholds('step', STEPS, ALWAYS_TRUE_METRICS),
  },
};

export function setup() {
  const runId = Date.now().toString(36); // emails must not collide with earlier runs in the same database
  let variants = [];
  if (__ENV.TEST_VARIANT_ID) {
    variants = [Number(__ENV.TEST_VARIANT_ID)];
  } else if (__ENV.TEST_VARIANT_IDS) {
    variants = __ENV.TEST_VARIANT_IDS.split(',').map((v) => Number(v.trim()));
  } else {
    // Discover real, in-stock variants instead of hard-coding IDs that only exist in one database snapshot.
    const list = http.get(`${BASE_URL}/products/?page_size=30`);
    if (list.status !== 200) {
      throw new Error(`setup: GET /products/ failed (HTTP ${list.status}) at ${BASE_URL}. Server up and seeded? Throttles lifted (HTTP 429)? See README.`);
    }
    for (const p of list.json().results) {
      const d = http.get(`${BASE_URL}/products/${p.slug}/`);
      if (d.status !== 200) continue;
      for (const v of d.json().variants || []) if (v.stock > 0) variants.push(v.id);
    }
    if (VARIANT_MODE === 'hot') variants = variants.slice(0, 1);
  }
  if (!variants.length) throw new Error('setup: no purchasable variants found; run manage.py seed_loadtest or set TEST_VARIANT_ID.');
  return { runId, variants };
}

const JSON_HEADERS = { 'Content-Type': 'application/json' };

function call(method, path, body, token, step) {
  const headers = token ? { ...JSON_HEADERS, Authorization: `Bearer ${token}` } : JSON_HEADERS;
  const tags = { stage: currentStage(STAGES), step };
  const payload = body === null ? null : JSON.stringify(body);
  return method === 'GET'
    ? http.get(`${BASE_URL}${path}`, { headers, tags })
    : http.post(`${BASE_URL}${path}`, payload, { headers, tags });
}

export default function (data) {
  const abort = () => {
    checkoutsAborted.add(1);
    sleep(THINK_TIME_S);
  };

  // A fresh account per iteration: independent shoppers, each with their own cart, so contention comes
  // from genuine shared resources (stock rows, DB, CPU), not from everyone sharing one cart.
  const email = `loadtest_${data.runId}_${__VU}_${__ITER}@example.com`;
  const reg = call('POST', '/auth/register/', { email, password: 'LoadTest123!', first_name: 'Load', last_name: 'Test' }, null, 'register');
  if (!check(reg, { registered: (r) => r.status === 201 })) return abort();
  const token = reg.json().access;

  const variantId = data.variants[Math.floor(Math.random() * data.variants.length)];
  const cart = call('POST', '/cart/', { variant_id: variantId, quantity: 1 }, token, 'cart_add');
  if (!check(cart, { 'added to cart': (r) => r.status === 201 || r.status === 200 })) return abort();

  // Where the carrier/rate IDs the order needs come from (Epic 7), exactly as the checkout page does.
  const quote = call('POST', '/shipping/quote/', { province: PROVINCE, city: 'Tehran' }, token, 'shipping_quote');
  const options = quote.status === 200 ? quote.json().options : [];
  if (!check(quote, { 'got shipping options': () => options.length > 0 })) return abort();
  const choice = options[0];

  const order = call(
    'POST',
    '/orders/',
    {
      email,
      billing_same: true,
      notes: '',
      shipping_carrier_id: choice.carrier_id,
      shipping_rate_id: choice.rate_id,
      first_name: 'Load',
      last_name: 'Test',
      phone: '09123456789',
      address: 'Valiasr St, No. 42',
      apartment: 'Unit 3',
      city: 'Tehran',
      state: PROVINCE,
      zip: '1234567890',
      country: 'IR',
      save_address: false,
    },
    token,
    'order_create',
  );
  if (!check(order, { 'order created': (r) => r.status === 201 })) return abort();

  const pay = call('POST', '/payments/initiate/', { order_id: order.json().id }, token, 'payment_initiate');
  if (!check(pay, { 'payment initiated': (r) => r.status === 200 && !!r.json().redirect_url })) return abort();

  checkoutsCompleted.add(1);
  sleep(THINK_TIME_S);
}

export function handleSummary(data) {
  const m = data.metrics;
  const report = buildReport({
    name: 'checkout-flow',
    data,
    stages: STAGES,
    extra: {
      baseUrl: BASE_URL,
      variantMode: __ENV.TEST_VARIANT_ID ? 'hot (TEST_VARIANT_ID)' : VARIANT_MODE,
      checkoutsCompleted: m.checkouts_completed ? m.checkouts_completed.values.count : 0,
      checkoutsAborted: m.checkouts_aborted ? m.checkouts_aborted.values.count : 0,
    },
    breakdowns: [['step', STEPS]],
  });
  const file = __ENV.SUMMARY_FILE || `results/checkout-flow-${VARIANT_MODE}.json`;
  return { stdout: renderText(report), [file]: JSON.stringify(report, null, 2) };
}
