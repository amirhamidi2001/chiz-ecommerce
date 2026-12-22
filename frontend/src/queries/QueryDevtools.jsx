// src/queries/QueryDevtools.jsx
//
// The TanStack Query devtools panel (cache contents, staleness, refetches): a floating button
// at the bottom-right, closed until clicked. Rendered by App.jsx inside the QueryClientProvider.
//
// DEV SERVER ONLY. `import.meta.env.DEV` is replaced by the literal `false` in a production
// build, which removes the dynamic import below, so the devtools and the Solid UI runtime they
// bring are never in the bundle (scripts/check-bundle.mjs and the build output confirm it).
// @tanstack/react-query-devtools is a devDependency for the same reason.
// The panel sits bottom-right on purpose: this document is RTL, so the chat widget (end-4) is at
// the bottom-left.
import { lazy, Suspense } from 'react';

const ReactQueryDevtools = import.meta.env.DEV
  ? lazy(() =>
      import('@tanstack/react-query-devtools').then((m) => ({ default: m.ReactQueryDevtools })),
    )
  : null;

export default function QueryDevtools() {
  // Not under vitest (MODE 'test'): every test that renders <App /> would otherwise grow a
  // devtools button and an async import. __tests__/appQueryProvider.test.jsx switches it on.
  if (!ReactQueryDevtools || import.meta.env.MODE === 'test') return null;
  return (
    <Suspense fallback={null}>
      <ReactQueryDevtools initialIsOpen={false} buttonPosition="bottom-right" />
    </Suspense>
  );
}
