// Props for <ResponsiveImage> built from a product-list/detail API object.
//
// The serializers expose every size (`thumbnail_{small,medium,large}_url`, Task
// 20.1.1.3) next to the legacy single `thumbnail_url`; the latter doubles as the
// plain `src` so older payloads/mocks that only carry it keep rendering.
export const productThumbSources = (product, fallback) => ({
  srcSmall: product?.thumbnail_small_url,
  srcMedium: product?.thumbnail_medium_url,
  srcLarge: product?.thumbnail_large_url,
  src: product?.thumbnail_url || fallback,
  fallbackSrc: fallback,
});
