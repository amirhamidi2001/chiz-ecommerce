#!/usr/bin/env node
// Checks the REAL build output (run `npm run build` first). Usage: node scripts/check-bundle.mjs [distDir]
//
// Why this exists: a chunking config can look right in vite.config.js and still ship the whole
// admin panel to every storefront visitor. That happened while writing it: a static import of
// AdminLayout in App.jsx made the entry chunk import the 'admin' chunk, and the build was
// bigger than before. Nothing failed; only the output showed it. So this inspects the output.
//
// Hard invariants (deterministic, any failure is a real regression):
//   1. an admin-*.js chunk exists (the admin grouping in vite.config.js took effect)
//   2. the INITIAL load (entry script + every modulepreload link in index.html + everything
//      those import statically, recursively) contains no admin chunk and no Admin* page chunk
//   3. the initial JS does not contain admin-only code (marker string check, independent of how
//      chunks are named)
// Size budget (provisional, see below): initial JS and the entry chunk, gzipped.
//
// Exit code 1 on any failure. In CI the step is continue-on-error at first (two-phase rollout).

import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';

// ─── Size budget ──────────────────────────────────────────────────────────────────────────
// PROVISIONAL: set from ONE measurement (Dec 2026), not a considered budget. Revisit after a few
// weeks of real builds, then tighten and drop continue-on-error from the CI step.
//   Measured, gzip (this script's level 9; Vite's own report reads a little higher):
//     entry chunk index-*.js .......... ~22 kB  (Vite reports ~23)
//     initial load (entry+vendor+rt) .. ~132 kB  (Vite reports ~136)
//   Before any lazy loading (every page in the entry chunk): 240.04 kB gzip, 946.52 kB raw.
// Budgets are ~20-25% above the measurement so ordinary dependency bumps do not trip them,
// while re-adding a page (or the admin panel) to the initial load does.
const BUDGET_INITIAL_GZIP_KB = 165;
const BUDGET_ENTRY_GZIP_KB = 30;
const PRE_LAZY_BASELINE_GZIP_KB = 240.04; // entry chunk with every page statically imported

// Text that only exists in admin-only source (components/admin/AdminLayout.jsx).
const ADMIN_MARKERS = ['Admin Panel'];

const dist = path.resolve(process.argv[2] || 'dist');
const assets = path.join(dist, 'assets');
const failures = [];
const fail = (msg) => failures.push(msg);
const kb = (bytes) => (bytes / 1024).toFixed(2);
const read = (file) => fs.readFileSync(path.join(assets, file), 'utf8');
const gz = (file) => zlib.gzipSync(fs.readFileSync(path.join(assets, file)), { level: 9 }).length;

if (!fs.existsSync(path.join(dist, 'index.html')) || !fs.existsSync(assets)) {
  console.error(`No build output in ${dist}. Run "npm run build" first.`);
  process.exit(1);
}

const chunks = fs.readdirSync(assets).filter((f) => f.endsWith('.js'));
const html = fs.readFileSync(path.join(dist, 'index.html'), 'utf8');

// Static imports of a chunk: `from"./x.js"` and `import"./x.js"`. Dynamic `import("./x.js")` has
// a parenthesis and is deliberately not matched: those are the on-demand chunks.
const staticImports = (file) =>
  [...read(file).matchAll(/(?:\bfrom|\bimport)\s*["']\.\/([^"']+\.js)["']/g)].map((m) => m[1]);

// ─── The initial load ─────────────────────────────────────────────────────────────────────
const entryMatch = html.match(/<script[^>]+src="\/assets\/([^"]+\.js)"/);
if (!entryMatch) {
  console.error('index.html has no entry <script>; cannot find the initial bundle.');
  process.exit(1);
}
const entry = entryMatch[1];
const roots = [entry, ...[...html.matchAll(/<link[^>]+rel="modulepreload"[^>]+href="\/assets\/([^"]+\.js)"/g)].map((m) => m[1])];
const initial = new Set();
const walk = (file) => {
  if (initial.has(file) || !chunks.includes(file)) return;
  initial.add(file);
  staticImports(file).forEach(walk);
};
roots.forEach(walk);

// ─── 1. an admin chunk exists ─────────────────────────────────────────────────────────────
const adminChunks = chunks.filter((f) => /^admin-.+\.js$/.test(f));
if (adminChunks.length === 0) fail('No admin-*.js chunk in the build: the admin grouping in vite.config.js did not take effect.');

// ─── 2. nothing admin in the initial load ─────────────────────────────────────────────────
for (const f of initial) {
  if (/^admin-/i.test(f) || /^Admin[A-Z]/.test(f)) {
    fail(`Admin chunk "${f}" is part of the INITIAL load (the entry imports it statically or index.html preloads it). Every storefront visitor would download it. Look for a static import of something under pages/admin/ or components/admin/ (App.jsx must lazy() AdminLayout).`);
  }
}

// ─── 3. no admin-only code in the initial JS, whatever the chunks are called ──────────────
for (const marker of ADMIN_MARKERS) {
  const inAdmin = adminChunks.some((f) => read(f).includes(marker));
  if (adminChunks.length && !inAdmin) fail(`Marker "${marker}" is not in any admin chunk, so this check is stale. Update ADMIN_MARKERS.`);
  for (const f of initial) {
    if (read(f).includes(marker)) fail(`Admin-only text "${marker}" found in initial chunk "${f}".`);
  }
}

// ─── Size ─────────────────────────────────────────────────────────────────────────────────
const initialGzip = [...initial].reduce((sum, f) => sum + gz(f), 0);
const entryGzip = gz(entry);
if (initialGzip > BUDGET_INITIAL_GZIP_KB * 1024) fail(`Initial JS is ${kb(initialGzip)} kB gzip, over the ${BUDGET_INITIAL_GZIP_KB} kB budget.`);
if (entryGzip > BUDGET_ENTRY_GZIP_KB * 1024) fail(`Entry chunk ${entry} is ${kb(entryGzip)} kB gzip, over the ${BUDGET_ENTRY_GZIP_KB} kB budget.`);

// ─── Report ───────────────────────────────────────────────────────────────────────────────
console.log(`Build: ${dist}`);
console.log('Initial load (downloaded on every first visit):');
for (const f of [...initial].sort()) console.log(`  ${f.padEnd(40)} ${kb(gz(f)).padStart(8)} kB gzip`);
console.log(`  ${'TOTAL'.padEnd(40)} ${kb(initialGzip).padStart(8)} kB gzip  (budget ${BUDGET_INITIAL_GZIP_KB})`);
console.log(`Entry chunk ${entry}: ${kb(entryGzip)} kB gzip (budget ${BUDGET_ENTRY_GZIP_KB})`);
console.log(`Admin chunk(s), on demand only: ${adminChunks.map((f) => `${f} ${kb(gz(f))} kB gzip`).join(', ') || 'none'}`);
console.log(`Page chunks loaded on demand: ${chunks.length - initial.size}`);
console.log(`Before lazy loading the entry chunk alone was ${PRE_LAZY_BASELINE_GZIP_KB} kB gzip; the whole initial load is now ${(100 * initialGzip / 1024 / PRE_LAZY_BASELINE_GZIP_KB).toFixed(0)}% of that.`);

if (failures.length) {
  console.error('\nFAILED:');
  failures.forEach((m) => console.error(`  - ${m}`));
  process.exit(1);
}
console.log('\nOK: admin code is separate from the initial load, and the size budget holds.');
