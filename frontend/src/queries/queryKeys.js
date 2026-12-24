// src/queries/queryKeys.js
//
// ═══════════════════════════════════════════════════════════════════════════════════════════
// QUERY KEY CONVENTION. Every useQuery / invalidateQueries / setQueryData call in the app takes
// its key from here. Read this before writing or migrating a query.
// ═══════════════════════════════════════════════════════════════════════════════════════════
//
// 1. NO INLINE KEYS. Never write `queryKey: ['products', slug]` at a call site. Use
//      useQuery({ queryKey: queryKeys.products.detail(slug), queryFn: ... })
//    A key spelled slightly differently in two files is two separate caches (each fetches on
//    its own) and an invalidation that silently misses one of them.
//
// 2. SHAPE: [resource, scope, ...params], general to specific. React Query matches keys by
//    PREFIX, so the shape is what makes invalidation work:
//      queryClient.invalidateQueries({ queryKey: queryKeys.products.all })
//    refetches every products query (every list, every detail), and
//      queryClient.invalidateQueries({ queryKey: queryKeys.products.detail(slug) })
//    only that one product. Each resource has `all` (the bare prefix, for invalidating
//    everything of that resource) and one factory per kind of query.
//
// 3. PARAMS GO LAST, AS ONE PLAIN OBJECT holding everything the queryFn reads: the filters, page,
//    sort. The key must cover every input of the request, or two different requests share one
//    cache entry. Object property order does not matter ({a:1,b:2} is the same key as {b:2,a:1})
//    and `undefined` properties are ignored, so a filter object can be passed as it is. Values
//    must be JSON-serialisable (no functions or class instances). Normalise the same value to one
//    type at the call site (page 2, not '2' in one place), or it becomes two keys. Factories default
//    their params to `{}`, so list() and list({}) are the same key.
//
// 4. queryFn RETURNS THE RESPONSE BODY, not the axios response:
//      queryFn: () => getProductDetails(slug).then((res) => res.data)
//    The cache stores whatever the queryFn returns and a raw axios response (with its request and
//    config) is a poor thing to keep, share between components and serialise. A queryFn must never
//    resolve to `undefined`. It may throw (an axios error is fine): that is how the error state is set.
//
// 5. USER-SCOPED DATA (cart, orders, and later wishlist and profile) is cached per browser tab, not
//    per user. Every auth transition calls resetUserQueries() (./cartCache.js); add each new
//    user-scoped resource there, or the next person at the browser briefly sees the old data.
//    (Not queryClient.clear(): a mounted query such as the cart would not refetch after it.)
//
// 6. ADDING A RESOURCE: add its block below in the same change that migrates its first fetch site,
//    following the same `all` + factories shape. Mutations (add to cart, cancel order, ...) call
//    invalidateQueries with the affected resource's `all` (or a narrower key) in onSuccess.
//
// 7. A KEY NAMES THE DATA, SO EVERY queryFn FOR A KEY MUST RETURN THE SAME SHAPE. Two components
//    that share a key share one request and one cache entry; if their queryFns normalise the
//    response differently, whichever ran first decides what the other receives. Normalise
//    inside the queryFn (e.g. "paginated {results} or a plain array" -> an array), identically
//    everywhere the key is used.
//
// USING A QUERY IN A COMPONENT (the pattern pages/ProductDetails.jsx and pages/Category.jsx set):
//
// 8. "NO DATA YET" IS `isPending`, NOT `isLoading`. isLoading is "pending AND a request is in
//    flight": a query that is paused (the browser is offline) or disabled is pending but not
//    loading, so a page gated on isLoading would render its EMPTY state ("no products") instead
//    of the skeleton. Show the skeleton while `isPending`.
//
// 9. SHOW THE ERROR SCREEN ONLY FOR `isError && !data`. A background refetch that fails (the
//    data went stale, the network blipped) leaves isError true while the last good data is still
//    in `data`; keep showing it rather than replacing a working page with an error.
//
// 10. AN OPTIONAL SECTION (related products, "bought together") IS ITS OWN useQuery AND HIDES
//    ITSELF ON ITS OWN isError: its failure must never touch the rest of the page. Parallel
//    queries in one component run in parallel on their own; no Promise.all.
//
// 11. NO setState IN AN EFFECT TO COPY QUERY DATA INTO STATE. Read `data` directly. Local UI state
//    that is derived from one specific record (the selected image of THIS product) lives in a child
//    component rendered with `key={recordId}`, so it starts fresh whenever the record changes.
//
// __tests__/queryKeys.test.js pins the prefix behaviour rule 2 depends on.

export const queryKeys = {
  products: {
    all: ['products'],
    // filters: the params object GET /products/ takes (category, brand, price range, sort, page, ...)
    list: (filters = {}) => ['products', 'list', filters],
    // slug: what the product page route uses (/product/:slug)
    detail: (slug) => ['products', 'detail', slug],
    // The product page's two optional sections, each its own query so each can fail alone.
    related: (slug) => ['products', 'related', slug],
    frequentlyBoughtTogether: (slug) => ['products', 'frequentlyBoughtTogether', slug],
  },

  // Storefront filter-sidebar data: the same for every visitor, so it is cached for everyone
  // and every page that asks for it (listing, search, ...) shares one request.
  categories: {
    all: ['categories'],
  },
  brands: {
    all: ['brands'],
    list: (search = '') => ['brands', 'list', { search }],
  },
  colors: {
    all: ['colors'],
  },

  // One cart per user (or per guest session): a single static key, no factory needed.
  cart: {
    current: ['cart'],
  },

  orders: {
    all: ['orders'],
    list: (params = {}) => ['orders', 'list', params],
    detail: (id) => ['orders', 'detail', id],
  },

  // Extended incrementally as Tasks 29.1.2.2 / 29.1.2.3 migrate real fetch sites.
};
