// How many product cards at the top of a listing page are treated as
// above-the-fold and loaded EAGERLY (the rest are lazy).
//
// Native `loading="lazy"` already fetches images that are inside the viewport at
// load, but only after layout (the preload scanner skips them), which delays
// exactly the images the user is looking at. A first row is 1 card on a phone and
// 3 on desktop; 4 covers the visible area at every breakpoint with at most one
// extra eager image. Below-the-fold cards, the PDP "related" rows, the home
// sections under the hero, etc. keep ResponsiveImage's lazy default.
export const EAGER_PRODUCT_CARDS = 4;

export const loadingForIndex = (index) => (index < EAGER_PRODUCT_CARDS ? 'eager' : 'lazy');
