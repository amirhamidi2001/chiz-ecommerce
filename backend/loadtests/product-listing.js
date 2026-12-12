// k6 load test: product listing / filtering / full-text search (Epic 12, Epic 3 filters,
// Epic 21 list caching).   Run:  k6 run product-listing.js -e BASE_URL=http://host:8000/api
// Read README.md first: this must only ever be pointed at a dedicated load-test environment.
import http from 'k6/http';
import { check, sleep } from 'k6';

import { ALWAYS_TRUE_METRICS, breakdownThresholds, currentStage, k6Stages } from './lib/stages.js';
import { buildReport, renderText } from './lib/report.js';

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000/api';

// QUERY_MIX selects what traffic looks like (see README "Why the query mix matters"):
//   realistic  (default) diverse browse/filter/search/page/sort traffic from pools discovered in
//                        setup(); a realistic share of requests miss the 60 s list cache.
//   brief                the original four URLs, verbatim. Within seconds EVERY request is a
//                        Redis cache hit, so this mostly measures the cache, not search/filters.
//   cold                 'realistic' plus a unique throwaway parameter on every request. The cache
//                        key hashes ALL query parameters, so this forces a miss every time: the
//                        worst case where every request reaches PostgreSQL.
const QUERY_MIX = __ENV.QUERY_MIX || 'realistic';

// The traffic profile: the brief's stages, as the single source of truth.
const STAGES = [
  { name: 'ramp_up', seconds: 30, target: 20 }, // ramp up to 20 virtual users
  { name: 'steady_20', seconds: 60, target: 20 }, // hold steady
  { name: 'spike_up', seconds: 30, target: 100 }, // spike to 100
  { name: 'steady_100', seconds: 60, target: 100 }, // hold at spike
  { name: 'ramp_down', seconds: 30, target: 0 }, // ramp down
];
const KINDS = ['plain', 'category', 'search', 'filtered'];

export const options = {
  stages: k6Stages(STAGES),
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)'],
  thresholds: {
    // The brief's targets. Adjust to real, agreed performance targets; these are starting points.
    http_req_duration: ['p(95)<500'], // 95% of requests under 500 ms
    http_req_failed: ['rate<0.01'], // under 1% errors
    ...breakdownThresholds('stage', STAGES.map((s) => s.name), ALWAYS_TRUE_METRICS),
    ...breakdownThresholds('kind', KINDS, ALWAYS_TRUE_METRICS),
  },
};

// ── query pools ─────────────────────────────────────────────────────────────
const DEFAULT_SEARCH_TERMS = ['سرم', 'کرم', 'ضد آفتاب', 'لوسیون', 'شامپو', 'رژ لب', 'ماسک', 'عطر', 'مرطوب کننده', 'ضد لک'];
const SKIN_TYPES = ['oily', 'dry', 'combination', 'sensitive', 'normal'];
const ORDERINGS = ['price', '-price', 'rating', '-rating', '-created_at', '-reviews_count'];

function collectCategoryIds(nodes, out) {
  for (const n of nodes || []) {
    out.push(n.id);
    collectCategoryIds(n.children, out);
  }
  return out;
}

export function setup() {
  const fail = (what, res) => {
    throw new Error(
      `setup: ${what} failed (HTTP ${res.status}) at ${BASE_URL}. Is the server up and seeded ` +
        `(manage.py seed_loadtest)? An HTTP 429 means the throttle ceilings were not lifted: use ` +
        `core.settings.loadtest (see README).`,
    );
  };
  const cats = http.get(`${BASE_URL}/categories/?page_size=100`);
  if (cats.status !== 200) fail('GET /categories/', cats);
  const cj = cats.json();
  const categoryIds = collectCategoryIds(cj.results || cj, []);

  const brands = http.get(`${BASE_URL}/brands/`);
  if (brands.status !== 200) fail('GET /brands/', brands);
  const bj = brands.json();
  const brandIds = (bj.results || bj).map((b) => b.id);

  const first = http.get(`${BASE_URL}/products/?page_size=1`);
  if (first.status !== 200) fail('GET /products/', first);
  const totalProducts = first.json().count;
  const pageSize = 12;
  const lastPage = Math.max(1, Math.ceil(totalProducts / pageSize));
  const terms = (__ENV.SEARCH_TERMS ? __ENV.SEARCH_TERMS.split(',') : DEFAULT_SEARCH_TERMS).map((t) => t.trim());

  // A shopper only clicks pages that exist (DRF answers 404 "invalid page" otherwise, which a
  // load test must not generate), so learn each category's and search term's real page count.
  const pagesFor = (query) => {
    const r = http.get(`${BASE_URL}/products/?${query}&page_size=${pageSize}`);
    return r.status === 200 ? Math.max(1, Math.ceil(r.json().count / pageSize)) : 1;
  };
  const categoryPages = {};
  for (const id of categoryIds) categoryPages[id] = pagesFor(`category=${id}`);
  const termPages = {};
  for (const t of terms) termPages[t] = pagesFor(`search=${encodeURIComponent(t)}`);
  return { categoryIds, brandIds, terms, lastPage, totalProducts, categoryPages, termPages };
}

const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];

// Shoppers mostly look at the first pages: a geometric-ish distribution, not uniform.
function pageNumber(lastPage) {
  let p = 1;
  while (p < lastPage && Math.random() < 0.55) p += 1;
  return p;
}

function realisticRequest(pools) {
  const r = Math.random();
  const q = [];
  let kind;
  if (r < 0.3) {
    kind = 'plain'; // browse the whole catalogue, paged and sorted
    q.push(`page=${pageNumber(pools.lastPage)}`);
    if (Math.random() < 0.5) q.push(`ordering=${pick(ORDERINGS)}`);
  } else if (r < 0.55) {
    kind = 'category';
    const id = pick(pools.categoryIds);
    q.push(`category=${id}`);
    const withBrand = Math.random() < 0.3; // narrowing by brand: page count unknown, stay on page 1
    if (withBrand) q.push(`brand=${pick(pools.brandIds)}`);
    else q.push(`page=${pageNumber(pools.categoryPages[id])}`);
    if (Math.random() < 0.4) q.push(`ordering=${pick(ORDERINGS)}`);
  } else if (r < 0.8) {
    kind = 'search'; // full-text search (GIN index + ranking), first page mostly
    const term = pick(pools.terms);
    q.push(`search=${encodeURIComponent(term)}`);
    if (Math.random() < 0.2) q.push(`category=${pick(pools.categoryIds)}`); // page 1 only (count unknown)
    else if (Math.random() < 0.25) q.push(`page=${pageNumber(pools.termPages[term])}`);
  } else {
    kind = 'filtered'; // combined filters: always page 1 (page count unknown)
    q.push(`skin_type=${pick(SKIN_TYPES)}`);
    if (Math.random() < 0.5) q.push('is_vegan=true');
    if (Math.random() < 0.3) q.push('is_sale=true');
    if (Math.random() < 0.4) {
      const min = pick([100000, 500000, 1000000, 2500000]);
      q.push(`min_price=${min}`, `max_price=${min * 4}`);
    }
  }
  return { kind, query: q.join('&') };
}

// The brief's four URLs, verbatim.
function briefRequest() {
  const scenarios = [
    ['plain', ''],
    ['category', 'category=1'],
    ['search', 'search=' + encodeURIComponent('سرم')],
    ['filtered', 'skin_type=oily&is_vegan=true'],
  ];
  const [kind, query] = pick(scenarios);
  return { kind, query };
}

export default function (pools) {
  const { kind, query } = QUERY_MIX === 'brief' ? briefRequest() : realisticRequest(pools);
  const parts = query ? [query] : [];
  if (QUERY_MIX === 'cold') parts.push(`_cb=${__VU}-${__ITER}-${Math.random().toString(36).slice(2, 8)}`);
  const url = `${BASE_URL}/products/${parts.length ? '?' + parts.join('&') : ''}`;

  const res = http.get(url, { tags: { stage: currentStage(STAGES), kind } });
  check(res, {
    'status is 200': (r) => r.status === 200,
    'response has results': (r) => r.status === 200 && JSON.parse(r.body).results !== undefined,
  });
  sleep(1);
}

export function handleSummary(data) {
  const report = buildReport({
    name: 'product-listing',
    data,
    stages: STAGES,
    extra: { baseUrl: BASE_URL, queryMix: QUERY_MIX },
    breakdowns: [['kind', KINDS]],
  });
  const file = __ENV.SUMMARY_FILE || `results/product-listing-${QUERY_MIX}.json`;
  return { stdout: renderText(report), [file]: JSON.stringify(report, null, 2) };
}
