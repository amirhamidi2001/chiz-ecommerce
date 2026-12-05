// `sizes` attribute values for <ResponsiveImage>: the width, in CSS px, that the
// image is really rendered at in each layout and viewport range. The browser
// multiplies it by the device pixel ratio and picks the smallest srcset
// candidate that covers the result — so these have to match the real CSS, or
// it picks wrongly (too big wastes bandwidth, too small looks blurry).
//
// Derived from the actual component classes and Tailwind's DEFAULT breakpoints
// (this project does not override `screens`): sm 640, md 768, lg 1024, xl 1280,
// 2xl 1536. `container mx-auto px-4` is capped at the breakpoint width at each
// of those widths, so the content box is (breakpoint - 32px); below 640px it is
// (100vw - 32px). Conditions run widest-first because the browser takes the
// first one that matches. Pixel values are rounded UP.
//
// If a layout's grid columns / gaps / sidebar change, update the matching entry
// here (and its derivation comment); tests only pin the attribute plumbing, not
// that a layout still matches its string.

const FULL = 'calc(100vw - 32px)'; // one column, below `sm`

// components/BestSellers.jsx ProductCard — home "Best Sellers" and
// RecommendedForYou: grid-cols-1 sm:2 lg:4, gap-6 (24px).
//   640: (608-24)/2=292  768: (736-24)/2=356
//   1024: (992-72)/4=230  1280: (1248-72)/4=294  1536: (1504-72)/4=358
export const SIZES_PRODUCT_GRID_4 = `(min-width: 1536px) 358px, (min-width: 1280px) 294px, (min-width: 1024px) 230px, (min-width: 768px) 356px, (min-width: 640px) 292px, ${FULL}`;

// pages/Category.jsx grid view: filter sidebar (lg:w-1/4, xl:w-1/5) + gap-8,
// then grid-cols-1 sm:2 lg:3, gap-6.
//   640: 292  768: 356
//   1024: main=992*3/4-32=712 -> (712-48)/3=222
//   1280: main=1248*4/5-32=967 -> (967-48)/3=307
//   1536: main=1504*4/5-32=1172 -> (1172-48)/3=375
export const SIZES_CATEGORY_GRID = `(min-width: 1536px) 375px, (min-width: 1280px) 307px, (min-width: 1024px) 222px, (min-width: 768px) 356px, (min-width: 640px) 292px, ${FULL}`;

// pages/SearchResults.jsx: fixed lg:w-56 sidebar + gap-8, grid-cols-1 sm:2 xl:3, gap-5.
//   640: (608-20)/2=294  768: (736-20)/2=358
//   1024: main=992-224-32=736 -> (736-20)/2=358
//   1280: main=1248-256=992 -> (992-40)/3=318  1536: main=1504-256=1248 -> 403
export const SIZES_SEARCH_GRID = `(min-width: 1536px) 403px, (min-width: 1280px) 318px, (min-width: 1024px) 358px, (min-width: 768px) 358px, (min-width: 640px) 294px, ${FULL}`;

// pages/ProductDetails.jsx RelatedCard ("Related" / "Customers Also Bought"):
// grid-cols-2 sm:3 lg:4, gap-5 (20px).
//   <640: (100vw-32-20)/2   640: (608-40)/3=190  768: (736-40)/3=232
//   1024: (992-60)/4=233  1280: (1248-60)/4=297  1536: (1504-60)/4=361
export const SIZES_RELATED_GRID = `(min-width: 1536px) 361px, (min-width: 1280px) 297px, (min-width: 1024px) 233px, (min-width: 768px) 232px, (min-width: 640px) 190px, calc((100vw - 52px) / 2)`;

// pages/ProductDetails.jsx gallery hero: lg:w-7/12 next to lg:w-5/12 with gap-8 —
// both have fixed bases, so the flex row shrinks them proportionally and the
// gallery ends up 7/12 of (content - 32px). Full width below lg.
//   640: 608  768: 736  1024: 960*7/12=560  1280: 1216*7/12=710  1536: 1472*7/12=859
export const SIZES_PDP_HERO = `(min-width: 1536px) 859px, (min-width: 1280px) 710px, (min-width: 1024px) 560px, (min-width: 768px) 736px, (min-width: 640px) 608px, ${FULL}`;

// PDP gallery thumbnail strip: grid-cols-6 gap-2 inside the gallery column, so
// each tile = (gallery width - 40) / 6.
//   <640: (100vw-72)/6  640: 95  768: 116  1024: (560-40)/6=87  1280: 112  1536: 137
export const SIZES_PDP_THUMB = `(min-width: 1536px) 137px, (min-width: 1280px) 112px, (min-width: 1024px) 87px, (min-width: 768px) 116px, (min-width: 640px) 95px, calc((100vw - 72px) / 6)`;

// Fixed-size tiles
export const SIZES_THUMB_128 = '128px'; // Category list view (w-32)
export const SIZES_THUMB_80 = '80px'; // Home "ProductRow" mini rows (w-20)

// Blog cover widths (backend: Post.cover_image_thumbnail 600w, _hero 1200w).
export const BLOG_COVER_WIDTHS = Object.freeze({ medium: 600, large: 1200 });

// pages/Blog.jsx — featured/hero post: spans 2 of 3 grid columns (gap-8) from lg.
//   640: 608  768: 736  1024: 2*309+32=651  1280: 2*395+32=822  1536: 2*480+32=992
export const SIZES_BLOG_FEATURED = `(min-width: 1536px) 992px, (min-width: 1280px) 822px, (min-width: 1024px) 651px, (min-width: 768px) 736px, (min-width: 640px) 608px, ${FULL}`;

// pages/Blog.jsx — cards inside that 2-column area: grid-cols-1 md:2, gap-6.
//   640: 608  768: (736-24)/2=356  1024: (651-24)/2=314  1280: 399  1536: 484
export const SIZES_BLOG_CARD_IN_MAIN = `(min-width: 1536px) 484px, (min-width: 1280px) 399px, (min-width: 1024px) 314px, (min-width: 768px) 356px, (min-width: 640px) 608px, ${FULL}`;

// pages/Blog.jsx — "all posts" grid: grid-cols-1 md:2 lg:3, gap-8.
//   640: 608  768: (736-32)/2=352  1024: (992-64)/3=309  1280: 395  1536: 480
export const SIZES_BLOG_GRID_3 = `(min-width: 1536px) 480px, (min-width: 1280px) 395px, (min-width: 1024px) 309px, (min-width: 768px) 352px, (min-width: 640px) 608px, ${FULL}`;

// pages/BlogDetails.jsx cover: `container max-w-4xl` -> min(100vw, 896px) - 32px.
export const SIZES_BLOG_DETAIL_COVER = `(min-width: 896px) 864px, ${FULL}`;

// pages/BlogDetails.jsx related posts: `container max-w-5xl` (1024px), grid-cols-1 md:3, gap-6.
//   768: (736-48)/3=230  >=1024: (992-48)/3=315
export const SIZES_BLOG_RELATED = `(min-width: 1024px) 315px, (min-width: 768px) calc((100vw - 80px) / 3), ${FULL}`;

// components/PromoCards.jsx small category tiles: the image fills the end half
// (w-1/2) of a h-56 card; cards sit in a sm:grid-cols-2 gap-6 grid that is itself
// the right half of a lg:grid-cols-2 gap-6 layout.
//   <640: (100vw-32)/2  640: (608-24)/2/2=146  768: (736-24)/2/2=178
//   1024: ((992-24)/2-24)/2/2=115  1280: 147  1536: 179
// Category images have ONE server variant (400px), so this only documents the
// real width; the browser has a single candidate to choose from.
export const SIZES_PROMO_CATEGORY_TILE = `(min-width: 1536px) 179px, (min-width: 1280px) 147px, (min-width: 1024px) 115px, (min-width: 768px) 178px, (min-width: 640px) 146px, calc((100vw - 32px) / 2)`;

// components/WishlistTab.jsx (inside Account): `container max-w-6xl px-4` + a
// lg:grid-cols-[280px,1fr] gap-8 layout, the tab panel has p-8 (64px total), and
// the cards are md:grid-cols-2 lg:grid-cols-3 gap-6. DERIVED, not measured (the
// account area needs a login); assumes max-w-6xl (1152px) overrides the
// `container` breakpoint caps, as Tailwind's utility ordering does.
//   <768: vw-96  768: (vw-96-24)/2  1024: (vw-32-280-32-64-48)/3 = (vw-456)/3
//   >=1152: (1120-312-64-48)/3 = 232
export const SIZES_WISHLIST_GRID = `(min-width: 1152px) 232px, (min-width: 1024px) calc((100vw - 456px) / 3), (min-width: 768px) calc((100vw - 120px) / 2), calc(100vw - 96px)`;

// components/Countdown.jsx SaleCard: the image sits in a `h-32` box with
// object-contain and the variants are square, so it renders 128px wide whatever
// the card width is.
export const SIZES_SALE_CARD = '128px';
