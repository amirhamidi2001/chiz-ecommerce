// src/components/skeletons/ProductDetailsSkeleton.jsx
//
// Placeholder shaped like pages/ProductDetails.jsx, used in two places:
//   1. App.jsx: the nested <Suspense> around /product/:slug and /product-details, while the
//      page's JS chunk downloads.
//   2. ProductDetails.jsx: in place of the old centred spinner while the product is fetched,
//      so the chunk skeleton and the data skeleton are the same shape and nothing jumps.
//
// Follows the real layout: title bar, 7/12 gallery (hero image + thumbnails) beside a 5/12
// info column (category chip and rating, brand, title, price, description, options, buttons).
// If the PDP's layout changes, update this. Imported by App.jsx, so keep it tiny and
// dependency-free: no data, no hooks, no imports.

const Bar = ({ className = '' }) => <div className={`bg-gray-200 rounded ${className}`} />;

const ProductDetailsSkeleton = () => (
  <div
    role="status"
    aria-busy="true"
    aria-label="Loading product"
    data-testid="product-details-skeleton"
    className="animate-pulse"
  >
    {/* Title bar */}
    <div className="bg-gray-50 py-12 border-b">
      <div className="container mx-auto px-4 flex flex-col md:flex-row justify-between items-center">
        <Bar className="h-9 w-56 mb-2 md:mb-0" />
        <Bar className="h-5 w-64 max-w-full" />
      </div>
    </div>

    <section className="py-12 bg-white">
      <div className="container mx-auto px-4">
        <div className="flex flex-col lg:flex-row gap-8">
          {/* Gallery */}
          <div className="lg:w-7/12">
            <div className="w-full aspect-square max-h-[520px] bg-gray-200 rounded-2xl mb-4" />
            <div className="grid grid-cols-6 gap-2">
              {Array.from({ length: 4 }, (_, i) => (
                <div key={i} className="aspect-square bg-gray-200 rounded-lg" />
              ))}
            </div>
          </div>

          {/* Info */}
          <div className="lg:w-5/12">
            <div className="flex justify-between items-start mb-3">
              <Bar className="h-6 w-24 rounded-full" />
              <Bar className="h-5 w-32" />
            </div>
            <Bar className="h-5 w-28 mb-1" />
            <Bar className="h-9 w-4/5 mb-4" />
            <Bar className="h-9 w-40 mb-4" />
            <div className="space-y-2 mb-6">
              <Bar className="h-4 w-full" />
              <Bar className="h-4 w-11/12" />
              <Bar className="h-4 w-2/3" />
            </div>
            <Bar className="h-10 w-full rounded-lg mb-6" />
            <div className="flex gap-3">
              <Bar className="h-12 flex-1 rounded-lg" />
              <Bar className="h-12 flex-1 rounded-lg" />
            </div>
            <div className="mt-4 grid grid-cols-3 gap-3">
              {Array.from({ length: 3 }, (_, i) => <Bar key={i} className="h-10" />)}
            </div>
          </div>
        </div>
      </div>
    </section>
  </div>
);

export default ProductDetailsSkeleton;
