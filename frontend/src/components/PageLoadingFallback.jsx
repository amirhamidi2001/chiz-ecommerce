// src/components/PageLoadingFallback.jsx
// The generic fallback for the top-level <Suspense> in App.jsx: shown while the JS chunk of any
// route WITHOUT its own skeleton downloads. /category and the product pages have nested
// boundaries with page-shaped skeletons (components/skeletons/) and never show this.
// Deliberately the project's existing spinner (teal, border-4: the same one the route guards and
// the pages' own loading states use), not a new loading style. It fills the screen because this
// boundary sits above MainLayout, so the header and footer are replaced too while it shows.
const PageLoadingFallback = () => (
  <div
    className="flex items-center justify-center min-h-screen"
    role="status"
    aria-live="polite"
    aria-busy="true"
    aria-label="Loading"
    data-testid="page-loading-fallback"
  >
    <div className="w-10 h-10 border-4 border-teal-600 border-t-transparent rounded-full animate-spin" />
  </div>
);

export default PageLoadingFallback;
