import { useState } from 'react';

// Intrinsic widths of the server-side variants (backend: shop/models.py,
// ImageSpecField — Task 20.1.1.1). A `w` descriptor must be the file's REAL
// width or the browser mis-ranks the candidates, so these mirror the backend:
//   small  = 200px square crop   medium = 400px square crop
//   large  = fit within 1200px   (NOT 800 — the PDP hero is ~750px wide, so the
//                                 large candidate has to cover ~1.6x DPR there)
// Models with different sizes (blog covers: 600w card / 1200w hero) pass
// `widths` to override the entries they use.
export const DEFAULT_WIDTHS = Object.freeze({ small: 200, medium: 400, large: 1200 });

/**
 * <img> with a `srcset` built from the server's size variants, so the browser
 * downloads the smallest file that still looks sharp at the size the image is
 * actually rendered at (see constants/imageSizes.js for the `sizes` strings).
 *
 * @param srcSmall/srcMedium/srcLarge  variant URLs; any may be null/undefined
 *        (single-variant models, products without an image) and is then simply
 *        left out of the srcset — never an empty/malformed entry.
 * @param src         optional plain URL used as the `src` when no variant exists
 * @param sizes       the rendered width of THIS layout. Defaults to the HTML
 *        default (100vw): every call site should pass the real layout's value,
 *        a wrong guess here is worse than the default.
 * @param widths      override of DEFAULT_WIDTHS, per variant
 * @param fallbackSrc placeholder shown (without srcset) if the image fails to
 *        load. Needed because once a `srcset` is present, assigning `img.src`
 *        in an onError handler no longer changes what the browser displays.
 * @param loading     defaults to "lazy"; pass "eager" for above-the-fold images
 *        (e.g. the PDP hero) — lazy-loading the LCP image delays it.
 */
export default function ResponsiveImage({
  srcSmall,
  srcMedium,
  srcLarge,
  src,
  alt = '',
  className,
  sizes,
  widths,
  fallbackSrc,
  loading = 'lazy',
  onError,
  ...rest
}) {
  const w = { ...DEFAULT_WIDTHS, ...widths };
  const srcSet = [
    srcSmall && `${srcSmall} ${w.small}w`,
    srcMedium && `${srcMedium} ${w.medium}w`,
    srcLarge && `${srcLarge} ${w.large}w`,
  ]
    .filter(Boolean)
    .join(', ');

  const primarySrc = srcMedium || srcLarge || srcSmall || src || fallbackSrc || undefined;

  // Remember WHICH sources failed, so a later change of product/props gets a
  // fresh attempt instead of staying stuck on the placeholder.
  const sourceKey = `${srcSet}|${primarySrc}`;
  const [failedKey, setFailedKey] = useState(null);
  const failed = failedKey === sourceKey && Boolean(fallbackSrc);

  const handleError = (event) => {
    if (fallbackSrc && !failed && primarySrc !== fallbackSrc) setFailedKey(sourceKey);
    if (onError) onError(event);
  };

  if (failed) {
    return (
      <img
        {...rest}
        src={fallbackSrc}
        alt={alt}
        className={className}
        loading={loading}
        onError={onError}
      />
    );
  }

  return (
    <img
      {...rest}
      src={primarySrc}
      srcSet={srcSet || undefined}
      sizes={srcSet ? sizes || '100vw' : undefined}
      alt={alt}
      className={className}
      loading={loading}
      onError={handleError}
    />
  );
}
