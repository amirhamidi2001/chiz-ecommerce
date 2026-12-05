# Responsive images — srcset/sizes sweep (Task 20.1.1.3)

`<ResponsiveImage>` (`src/components/ResponsiveImage.jsx`) builds a `srcset` from the server's size
variants (Task 20.1.1.1) so the browser downloads the smallest file that is still sharp at the size the
image is actually rendered. Per-layout `sizes` strings live in `src/constants/imageSizes.js`, each with
its derivation (grid columns, gaps, sidebars, Tailwind default breakpoints). **If a layout's grid changes,
update its entry there** — tests pin the attribute plumbing, not that a layout still matches its string.

## Variant widths (must match the backend, or the browser mis-ranks candidates)

| Model | Variants (`w` descriptor) |
|---|---|
| `Product.thumbnail`, `ProductImage.image` | small 200 · medium 400 · large ≤1200 (fit) |
| `Post.cover_image` | thumbnail 600 · hero ≤1200 (fit) — pass `widths={BLOG_COVER_WIDTHS}` |
| `Category.image` | one 400 variant (`image_thumbnail`) — nothing to choose between |
| `Brand.logo`, `ReviewImage.image`, `Profile.image` | one variant each |

## Done in this pass (highest traffic first)

| Location | `sizes` constant |
|---|---|
| Home best sellers / Recommended (`BestSellers.jsx` `ProductCard`) | `SIZES_PRODUCT_GRID_4` |
| Category grid card + list view (`pages/Category.jsx`) | `SIZES_CATEGORY_GRID`, `SIZES_THUMB_128` |
| Search results card (`pages/SearchResults.jsx`) | `SIZES_SEARCH_GRID` |
| PDP hero (eager), thumbnail strip, related / also-bought cards | `SIZES_PDP_HERO`, `SIZES_PDP_THUMB`, `SIZES_RELATED_GRID` |
| Home mini rows (`Cards.jsx` `ProductRow`) | `SIZES_THUMB_80` |
| Blog: featured post, cards, all-posts grid; post detail cover (eager) + related | `SIZES_BLOG_*` |
| Home category tiles (`PromoCards.jsx`, small cards) | `SIZES_PROMO_CATEGORY_TILE` |

Also fixed on the way: the Search card read `product.thumbnail`, which the list API never returns, so it
always showed the placeholder.

## Remaining work (after Task 20.1.1.4)

- **srcset still missing** (single-size URLs today, so there is nothing to choose between): ShopThisLook
  (`product_thumbnail`, medium only), cart / checkout (`item.product.image`, small), SearchBox rows (small),
  ReviewsTab (small), avatars (one 150px variant), the admin SPA. All of them now have an explicit
  `loading` decision (see below).
- **Order snapshots serve the ORIGINAL file.** `OrderItem.image_url` is stored at checkout (deliberately —
  a cache-variant URL would go stale), so `OrdersTab`, `OrderConfirmation` and `AdminOrders` download
  full-size originals for ~48–56px tiles. Lazy-loading helps `OrdersTab`/`AdminOrders`, but the real fix
  is deriving a display variant at read time from the order item's product.
- **PromoCards hero tile**: still the original `Category.image` (the only category variant is 400px —
  too small for that tall tile).
- **Review photos (Epic 10)** are returned by the API (`ReviewImage`, `image_thumbnail`) but **no storefront
  component renders them yet**, so there was nothing to sweep. Whoever builds the gallery should use
  `ResponsiveImage` with `image_thumbnail` (single 300px variant) and the default lazy loading.
- `pages/ProductLists.jsx` renders static legacy data (`imageMain`), not API images (made lazy anyway).

## Manual verification (real Chromium via Playwright, real backend, 8 products × a 4000×4000 JPEG)

Setup: Django dev server + Vite dev server, `/category` and `/`, scrolled to trigger lazy loads. Request
counts below are image requests under `/media/`. **No original-resolution file was requested at any
viewport.** (Before this work every card downloaded the stored original: 9.1 MB each here.)

| Viewport | `/category` (grid cards) | `/` (best-seller cards + mini rows) |
|---|---|---|
| 375px @1x | 8 × medium (400w) — 200 KB | 4 × medium + 5 × **small** — 104 KB |
| 390px @3x | 8 × large (1200w) — 4.8 MB | 5 × medium + 4 × large — 2.5 MB |
| 1440px @1x | 8 × medium — 200 KB | 4 × medium + 2 × small — 101 KB |
| 1440px @2x | 8 × large — 4.8 MB | 1 × medium + 5 × small + 4 × large — 2.4 MB |

Reading it:

- **Small is chosen where the image really is small** (the 80px mini rows), not "on mobile": on a 375px
  phone a category card is a full-width ~343px tile, and the browser correctly picks medium for it.
- **Retina gap — a design finding, not a bug in the component.** A ~306–358 CSS-px card at 2x/3x needs
  ~610–1070 device px; the candidates are 400w and 1200w, so the browser jumps to 1200w. The test images
  are pure noise (incompressible — the large variant is ~600 KB, real photos are much smaller), so the
  absolute figures overstate real traffic, but the ratio is real: an **800w candidate** would let 2x
  cards fetch roughly a third of the pixels. Adding one is a backend spec + serializer field + one more
  `srcset` entry; it is a storage/generation trade-off and was not done unprompted.

## Loading policy and lazy-loading evaluation (Task 20.1.1.4)

Rule: **lazy below the fold, eager above it, and every `<img>` says which.** `<ResponsiveImage>` defaults
to `loading="lazy"` and takes a `loading` prop to override it. `src/__tests__/imageLoadingPolicy.test.jsx`
fails if a plain `<img>` appears without an explicit `loading="lazy"`/`"eager"`, so new images can't fall
back to the browser default unnoticed.

| Image | Loading | Why |
|---|---|---|
| Home `Hero.jsx` (both `<img>`s) | eager | first thing on the page |
| PDP hero image (`ResponsiveImage`) | eager | above the fold; LCP candidate |
| Blog featured post (`Blog.jsx`), post-detail cover and article author avatar | eager | top of the page |
| Category / Search grids: first 4 cards (`EAGER_PRODUCT_CARDS`) | eager | first row on desktop; the rest lazy |
| Account sidebar avatar, SearchBox rows | eager | visible as soon as they exist (dropdown / sidebar) |
| Admin form previews (blob URLs), Cart, Checkout, OrderConfirmation | eager | visible immediately, short lists |
| Home best sellers / recommended, PromoCards, Countdown, PDP related + thumbnail strip, wishlist, blog cards + sidebar + comment/author avatars, About, testimonials, OrdersTab, ReviewsTab, admin table rows | lazy | below the fold or in long lists |

Changed in this task: the wishlist grid and flash-sale card now use `ResponsiveImage` with all three
variants (`WishlistProductSerializer` exposes `thumbnail_{small,medium,large}_url`); every remaining
below-the-fold `<img>` got `loading="lazy"`.

### Is native `loading="lazy"` enough? — yes, keep it (decision, not default)

- **Support.** The build uses Vite 8.2's default target (`baseline-widely-available`, read from the
  installed package: Chrome/Edge 111, Firefox 114, Safari/iOS 16.4) and there is no `browserslist`
  override in `package.json` or `.browserslistrc`. Native lazy-loading is in
  Chrome 77, Edge 79, Firefox 75 and Safari 15.4, so every targeted browser has it. Anything older ignores
  the attribute and loads the image normally — a graceful degradation, whereas an IntersectionObserver
  approach would need JS and `data-src` plumbing that fails closed.
- **Look-ahead margin** (the reason to consider IO + a custom `rootMargin`). Measured in headless
  Chromium against the real stack: a lazy image was requested when its top was **~2,650–2,750 px below the
  viewport** (about three viewport heights); Chrome documents 1,250 px on fast connections and 2,500 px on
  slow ones. So pop-in during normal scrolling is unlikely, and the margin cannot be tuned natively — the
  one real thing an IO hook would buy.
- **Cost of the alternative.** A hook/library means per-image JS, placeholder handling, SSR/no-JS fallbacks
  and losing browser-managed fetch priority, for control we have no measured need for.
- **Revisit if** QA or analytics show visible pop-in on slow devices, if blur-up placeholders are wanted,
  or if the browser support floor drops below the versions above.
- Caveat to remember: lazy images need reserved space. All current lazy images sit in fixed-height boxes
  (`h-48`, `h-64`, `aspect-square`…); `ResponsiveImage` does not set `width`/`height`, so an auto-height
  lazy image would shift the layout when it arrives.

### Measured (real Chromium, real backend, 48-product grid + blog; "control" = same page with the `loading`
attribute stripped)

| Page / viewport | Control (all eager) | As shipped |
|---|---|---|
| `/category?page_size=48`, 1440×900 | 48 images, 942 KB at load | **24 images, 471 KB** at load; the other 24 requested while scrolling |
| `/category?page_size=48`, 375×812 | 48 images, 942 KB at load | **4 images, 78 KB** at load; the rest while scrolling |
| `/blog`, 375×812 | 14 elements (7 distinct files), 117 KB | 13 at load, 1 deferred — the page is short |
| `/blog`, 1440×900 | everything at load | everything at load — the whole page is inside the look-ahead window |

- Every image whose top was inside the initial viewport was already requested at load in every run
  (0 missing), and all 48 grid images had loaded by the end of a full scroll.
- Lazy loading earns its keep on the product grids. On the blog listing (6 posts per page) there is almost
  nothing below the look-ahead window, so it is correct but nearly invisible there.
- The eager first row: on desktop the three visible cards started requesting ~0.1 s earlier than with all
  cards lazy (median of 5 runs, dev build). On a 375px phone **the first product card starts 2,225 px down
  the page** (the filter block stacks above the grid), so those four eager images are not actually visible
  there; the cost is about one extra small image versus plain lazy. If the mobile filter block is collapsed
  by design this is moot; if not, it is a layout issue worth a look on its own.

### Possible follow-up (not done)
`fetchPriority="high"` on the true LCP images (home hero, PDP hero, blog featured) — `ResponsiveImage`
already forwards extra props, so it is a one-attribute change per site.

