// src/components/ShopThisLook.jsx
// ─────────────────────────────────────────────────────────────────────────────
// "Shop this look": the curated, ordered list of products a blog post features
// (Task 19.1.1.1 — PostDetailSerializer.product_tags). Rendered by BlogDetails
// right after the article body.
//
// Each entry from the API:
//   { product_id, product_name, product_slug, product_thumbnail,
//     product_price, note, order }
//
//   • The ORDER is the API's (PostProductTag.Meta.ordering = order, id): render
//     the array as given, do not re-sort here.
//   • product_price is an integer number of RIAL (the API's money unit, ADR
//     0001) — the cheapest ACTIVE variant — or null when the product currently
//     has no active variant. It is only ever displayed through formatToman().
//   • product_thumbnail is null when the product has no image.

import { Link } from "react-router-dom";
import { formatToman } from "../utils/money";

// The widget's own copy lives here, in one place, until the SPA gets a
// translation layer (UI strings are inline literals elsewhere today).
const SHOP_THIS_LOOK_COPY = {
  heading: "در این پست ببینید",
  // Shown instead of a price when product_price is null (no active variant).
  unavailable: "ناموجود",
};

const FALLBACK_IMAGE = "/assets/img/product/product-1.webp";

const handleImageError = (e) => {
  // Guard: if the fallback itself fails, stop instead of looping on onError.
  if (e.target.src.endsWith(FALLBACK_IMAGE)) return;
  e.target.src = FALLBACK_IMAGE;
};

const ShopThisLook = ({ tags }) => {
  // No tagged products -> render nothing at all (no empty section/box).
  if (!Array.isArray(tags) || tags.length === 0) return null;

  return (
    <section className="pb-12" data-testid="shop-this-look">
      <div className="container mx-auto px-4 max-w-4xl">
        <div className="p-6 bg-gray-50 rounded-2xl border border-gray-100">
          <h2 className="text-lg font-bold text-gray-800 mb-4">
            {SHOP_THIS_LOOK_COPY.heading}
          </h2>
          <ul className="grid grid-cols-2 sm:grid-cols-3 gap-4">
            {tags.map((tag) => (
              <li key={tag.product_id}>
                <Link
                  to={`/product/${tag.product_slug}`}
                  className="block group"
                >
                  <div className="rounded-lg overflow-hidden bg-white">
                    <img
                      src={tag.product_thumbnail || FALLBACK_IMAGE}
                      alt={tag.product_name}
                      loading="lazy"
                      onError={handleImageError}
                      className="w-full aspect-square object-cover transition-transform duration-300 group-hover:scale-105"
                    />
                  </div>
                  {/* Editor-written text, often Latin ("Step 1: Cleanser"):
                      dir="auto" isolates it so punctuation doesn't jump sides
                      in the RTL page (docs/rtl-qa-checklist.md, RTL-05). */}
                  {tag.note && (
                    <p dir="auto" className="text-xs text-teal-600 mt-2">
                      {tag.note}
                    </p>
                  )}
                  <p
                    dir="auto"
                    className="text-sm font-medium text-gray-800 mt-1 line-clamp-2 group-hover:text-teal-700 transition-colors"
                  >
                    {tag.product_name}
                  </p>
                  {tag.product_price == null ? (
                    <p className="text-sm text-gray-400">
                      {SHOP_THIS_LOOK_COPY.unavailable}
                    </p>
                  ) : (
                    <p className="text-sm text-gray-500">
                      {formatToman(tag.product_price)}
                    </p>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
};

export default ShopThisLook;
