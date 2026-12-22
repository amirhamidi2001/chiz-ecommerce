// src/components/skeletons/ProductListSkeleton.jsx
//
// Placeholder shaped like pages/Category.jsx (the product listing), used in two places so the
// page never visibly "jumps" while it loads:
//   1. App.jsx: the nested <Suspense> around /category, while the page's JS chunk downloads.
//   2. Category.jsx: <ProductGridSkeleton /> in place of the old centred spinner while the
//      products are fetched, so the chunk skeleton and the data skeleton are the same shape.
//
// Heights below follow the real markup (title bar, sidebar widgets, controls card, product
// card: h-64 image, text-xs label, text-lg title, price row, py-2 button) so the real content
// replaces the skeleton without shifting the layout. If Category's layout changes, update this.
// It is imported by App.jsx (the fallback must be on screen immediately), so keep it tiny and
// dependency-free: no data, no hooks, no imports.

const Bar = ({ className = '' }) => <div className={`bg-gray-200 rounded ${className}`} />;

// One product card: same box model as ProductCard in Category.jsx.
export const ProductCardSkeleton = () => (
  <div data-testid="product-card-skeleton" className="bg-white rounded-xl overflow-hidden shadow-sm">
    <div className="w-full h-64 bg-gray-200" />
    <div className="p-4">
      <Bar className="h-4 w-1/3" />
      <Bar className="h-7 w-3/4 mt-1" />
      <div className="flex justify-between items-center mt-2">
        <Bar className="h-7 w-24" />
        <Bar className="h-5 w-16" />
      </div>
      <Bar className="h-9 w-full mt-3 rounded-lg" />
    </div>
  </div>
);

const Grid = ({ count }) => (
  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
    {Array.from({ length: count }, (_, i) => <ProductCardSkeleton key={i} />)}
  </div>
);

/**
 * Just the product grid, for Category.jsx's own data-loading state. Purely visual
 * (aria-hidden, no role): the page already says "Loading..." in its product-count label, and its
 * flash-sale banner owns role="status" on that page.
 */
export const ProductGridSkeleton = ({ count = 6 }) => (
  <div aria-hidden="true" data-testid="product-grid-skeleton" className="animate-pulse">
    <Grid count={count} />
  </div>
);

// A sidebar widget: heading, then rows or swatches.
const Widget = ({ children }) => (
  <div className="mb-6">
    <Bar className="h-7 w-32 mb-4" />
    {children}
  </div>
);

/** The whole page: title bar, filter sidebar, controls card and a grid of card placeholders. */
const ProductListSkeleton = ({ count = 6 }) => (
  <div
    role="status"
    aria-busy="true"
    aria-label="Loading products"
    data-testid="product-list-skeleton"
    className="animate-pulse"
  >
    {/* Title bar */}
    <div className="bg-gray-50 py-12 border-b">
      <div className="container mx-auto px-4 flex flex-col md:flex-row justify-between items-center">
        <Bar className="h-9 w-56 mb-2 md:mb-0" />
        <Bar className="h-5 w-40" />
      </div>
    </div>

    <section className="py-12 bg-white">
      <div className="container mx-auto px-4">
        <div className="flex flex-col lg:flex-row gap-8">
          {/* Sidebar */}
          <aside className="lg:w-1/4 xl:w-1/5">
            <Widget><Bar className="h-[38px] w-full rounded-lg" /></Widget>
            <Widget>
              <div className="space-y-2">
                {Array.from({ length: 5 }, (_, i) => <Bar key={i} className="h-5 w-full" />)}
              </div>
            </Widget>
            <Widget><Bar className="h-1 w-full" /></Widget>
            <Widget>
              <div className="flex flex-wrap gap-2">
                {Array.from({ length: 8 }, (_, i) => <div key={i} className="w-8 h-8 rounded-full bg-gray-200" />)}
              </div>
            </Widget>
            <Widget>
              <div className="space-y-2">
                {Array.from({ length: 6 }, (_, i) => <Bar key={i} className="h-5 w-full" />)}
              </div>
            </Widget>
          </aside>

          {/* Main */}
          <div className="flex-1 min-w-0">
            <div className="bg-gray-50 rounded-xl p-4 mb-6">
              <div className="flex flex-col sm:flex-row gap-3">
                <div className="flex-1">
                  <Bar className="h-5 w-16 mb-1" />
                  <Bar className="h-[38px] w-full rounded-lg" />
                </div>
                <div>
                  <Bar className="h-5 w-24 mb-1" />
                  <Bar className="h-[38px] w-full sm:w-36 rounded-lg" />
                </div>
              </div>
              <div className="flex justify-between items-center mt-4">
                <div className="flex items-center gap-2">
                  <Bar className="h-9 w-9" />
                  <Bar className="h-9 w-9" />
                </div>
                <Bar className="h-5 w-28" />
              </div>
            </div>
            <Grid count={count} />
          </div>
        </div>
      </div>
    </section>
  </div>
);

export default ProductListSkeleton;
