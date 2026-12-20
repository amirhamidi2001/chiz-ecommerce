import axios from 'axios';
import { API_BASE_URL } from '../constants/api';

// ─── Base instance ─────────────────────────────────────────────────────────
// withCredentials is required for the anonymous/session-based cart
// (Task 5.1.1.2): the frontend (Vite dev server, a different origin/port
// than Django) needs the browser to actually send and store the Django
// session cookie on cross-origin requests. Without this, the cookie is
// silently dropped and every anonymous visitor gets a fresh session (and
// therefore a fresh empty cart) on every request. Backend-side CORS is
// already correctly configured for this (CORS_ALLOW_CREDENTIALS = True
// plus specific, non-wildcard CORS_ALLOWED_ORIGINS in both
// core/settings/development.py and production.py — verified, not
// assumed) — this was the one missing half.
const api = axios.create({
  baseURL: API_BASE_URL,
  headers: { 'Content-Type': 'application/json' },
  withCredentials: true,
});

// ─── Token helpers ─────────────────────────────────────────────────────────
export const getAccessToken = () => localStorage.getItem('access_token');
export const getRefreshToken = () => localStorage.getItem('refresh_token');

export const setTokens = ({ access, refresh }) => {
  localStorage.setItem('access_token', access);
  localStorage.setItem('refresh_token', refresh);
};

export const clearTokens = () => {
  localStorage.removeItem('access_token');
  localStorage.removeItem('refresh_token');
};

export const isAuthenticated = () => Boolean(getAccessToken());

// ─── Request interceptor — attach Bearer token ─────────────────────────────
api.interceptors.request.use(
  (config) => {
    const token = getAccessToken();
    // `skipAuth` is for public endpoints that should work the same for everyone:
    // a stale token would otherwise 401 them and trigger the refresh-or-redirect-
    // to-login handler below, which is wrong for e.g. a footer signup box.
    if (token && !config.skipAuth) config.headers.Authorization = `Bearer ${token}`;
    return config;
  },
  (error) => Promise.reject(error),
);

// ─── Response interceptor — silent token refresh on 401 ───────────────────
const AUTH_PATHS = ['/auth/login/', '/auth/register/', '/auth/token/refresh/'];

const isAuthEndpoint = (config) =>
  AUTH_PATHS.some((path) => config?.url?.includes(path));

let _isRefreshing = false;
let _queue = [];

const processQueue = (error, token = null) => {
  _queue.forEach(({ resolve, reject }) =>
    error ? reject(error) : resolve(token),
  );
  _queue = [];
};

api.interceptors.response.use(
  (res) => res,
  async (error) => {
    const original = error.config;

    if (
      error.response?.status !== 401 ||
      original._retried ||
      isAuthEndpoint(original)
    ) {
      return Promise.reject(error);
    }

    if (_isRefreshing) {
      return new Promise((resolve, reject) => _queue.push({ resolve, reject }))
        .then((token) => {
          original.headers.Authorization = `Bearer ${token}`;
          return api(original);
        });
    }

    original._retried = true;
    _isRefreshing = true;

    try {
      const refresh = getRefreshToken();
      if (!refresh) throw new Error('No refresh token');

      const { data } = await axios.post(
        `${api.defaults.baseURL}/auth/token/refresh/`,
        { refresh },
      );

      setTokens({ access: data.access, refresh: data.refresh ?? refresh });
      processQueue(null, data.access);
      original.headers.Authorization = `Bearer ${data.access}`;
      return api(original);
    } catch (err) {
      processQueue(err, null);
      clearTokens();
      window.location.href = '/login';
      return Promise.reject(err);
    } finally {
      _isRefreshing = false;
    }
  },
);

// ─── Error parser ──────────────────────────────────────────────────────────
export const parseErrors = (error) => {
  const data = error.response?.data;
  if (!data || typeof data !== 'object') {
    return { non_field_errors: 'Network error. Please try again.' };
  }
  const flat = {};
  Object.entries(data).forEach(([key, value]) => {
    flat[key] = Array.isArray(value) ? value[0] : String(value);
  });
  return flat;
};

// ═══════════════════════════════════════════════════════════════════════════
// AUTH  →  /api/auth/
// Used by AuthContext — must be exported before any other API group.
// ═══════════════════════════════════════════════════════════════════════════
export const newsletterAPI = {
  /**
   * POST /auth/newsletter/subscribe/
   * Body: { email }. Public (no account needed); the response is the same
   * generic 200 whether or not the email already has an account.
   */
  subscribe: (email) =>
    api.post('/auth/newsletter/subscribe/', { email }, { skipAuth: true }),
};

export const authAPI = {
  /**
   * POST /auth/login/
   * Body: { email, password }
   * Returns: { access, refresh }
   */
  login: (credentials) =>
    api.post('/auth/login/', credentials),

  /**
   * POST /auth/register/
   * Body: { email, password, first_name, last_name, ... }
   */
  register: (data) =>
    api.post('/auth/register/', data),

  /**
   * GET /auth/referral/
   * Returns: { referral_code, referral_link, referrals_count }
   */
  getReferral: () =>
    api.get('/auth/referral/'),

  /**
   * POST /auth/logout/
   * Body: { refresh }  — blacklists the refresh token server-side
   */
  logout: (refresh) =>
    api.post('/auth/logout/', { refresh }),

  /**
   * POST /auth/token/refresh/
   * Body: { refresh }
   * Returns: { access, refresh? }
   */
  refreshToken: (refresh) =>
    api.post('/auth/token/refresh/', { refresh }),

  /**
   * GET /auth/user/
   * Returns the authenticated user's profile (email, type, is_verified …)
   * This is what AuthContext calls on mount and after login.
   */
  getUser: () =>
    api.get('/auth/user/'),

  /**
   * POST /auth/forgot-password/
   * Body: { email }
   */
  forgotPassword: (email) =>
    api.post('/auth/forgot-password/', { email }),

  /**
   * POST /auth/reset-password/
   * Body: { uid, token, new_password, confirm_password }
   */
  resetPassword: (data) =>
    api.post('/auth/reset-password/', data),

  /**
   * POST /auth/otp/request/
   * Body: { phone_number }
   */
  requestOtp: (phone_number) =>
    api.post('/auth/otp/request/', { phone_number }),

  /**
   * POST /auth/otp/verify/
   * Body: { phone_number, code }
   * Returns: { access, refresh, is_new_user }
   */
  verifyOtp: (phone_number, code) =>
    api.post('/auth/otp/verify/', { phone_number, code }),

  /**
   * POST /auth/confirm-email/
   * Body: { token }
   */
  confirmEmail: (token) =>
    api.post('/auth/confirm-email/', { token }),
};

// ═══════════════════════════════════════════════════════════════════════════
// SHOP  →  /api/products/, /api/categories/, etc.
// ═══════════════════════════════════════════════════════════════════════════

export const getProducts = (params = {}) =>
  api.get('/products/', { params });

/**
 * GET /products/suggest/?q=<term> → [{ id, name, slug, price, thumbnail_url }]
 * (a bare array, at most 8, relevance-ranked, public). Deliberately minimal
 * compared with getProducts(): for a search-box dropdown, not a results page.
 * The backend returns [] for terms under 2 characters.
 *
 * `config` is forwarded to axios so callers can pass `{ signal }` and abort a
 * superseded request (getProducts() takes no such argument).
 */
export const getProductSuggestions = (q, config = {}) =>
  api.get('/products/suggest/', { params: { q }, ...config });

/**
 * GET /products/facet-counts/ — how many products match each filter option,
 * given the other active filters.
 *
 * Takes the same FILTER params as getProducts() (category, brand, search,
 * skin_type, ... — paging/ordering are ignored server-side). Returns
 *   { skin_type: {oily: 12, ...}, hair_type: {...}, gender: {...},
 *     is_cruelty_free: 8, is_vegan: 5, is_organic: 2 }
 * with every option present (zeros included). `config` is forwarded to axios
 * (e.g. { signal }).
 */
export const getProductFacetCounts = (params = {}, config = {}) =>
  api.get('/products/facet-counts/', { params, ...config });

/**
 * GET /promotions/active-flash-sales/ → [{ id, name, discount_percent,
 * starts_at, ends_at, product_count, products: [...preview] }], soonest-ending
 * first. Public. An empty array means no sale is running.
 */
export const getActiveFlashSales = () =>
  api.get('/promotions/active-flash-sales/');

export const getProductDetails = (slug) =>
  api.get(`/products/${slug}/`);

export const getRelatedProducts = (slug) =>
  api.get(`/products/${slug}/related/`);

/** GET /products/<slug>/frequently-bought-together/ — purchase co-occurrence ("Customers Also Bought"). */
export const getFrequentlyBoughtTogether = (slug) =>
  api.get(`/products/${slug}/frequently-bought-together/`);

/**
 * POST /products/home-recommendations/ — category-affinity picks for the homepage.
 * POST (not GET) only because the viewed-ids list lives in localStorage and is
 * sent in the body; nothing is created server-side.
 */
export const getHomeRecommendations = (viewedProductIds) =>
  api.post('/products/home-recommendations/', { viewed_product_ids: viewedProductIds });

/**
 * POST /products/<slug>/reviews/
 * Requires authentication — reviews are tied to the logged-in user's
 * account. Body: { rating, headline?, comment } (no `name`: the display
 * name is derived server-side from the authenticated user's profile).
 * Returns the newly created review: { id, user_id, name, rating, headline, comment, is_verified_purchase, created_at }
 *
 * The backend also recalculates and persists product.rating / product.reviews_count
 * after every successful submission.
 */
export const createReview = (slug, data) =>
  api.post(`/products/${slug}/reviews/`, data);

export const getCategories = () =>
  api.get('/categories/');

export const getBrands = (search = '') =>
  api.get('/brands/', { params: search ? { search } : {} });

export const getColors = () =>
  api.get('/colors/');

/**
 * POST /products/variants/<variantId>/notify-me/
 * Requires authentication. Subscribes the current user to a "back in
 * stock" alert for this variant. Returns 400 with { detail } if the
 * variant is actually back in stock by the time the request lands
 * (idempotent otherwise: re-subscribing an existing subscription
 * returns 200 rather than erroring).
 */
export const subscribeStockAlert = (variantId) =>
  api.post(`/products/variants/${variantId}/notify-me/`);

/**
 * DELETE /products/variants/<variantId>/notify-me/
 * Requires authentication. Unsubscribes the current user from a
 * variant's "back in stock" alert.
 */
export const unsubscribeStockAlert = (variantId) =>
  api.delete(`/products/variants/${variantId}/notify-me/`);

// ═══════════════════════════════════════════════════════════════════════════
// CART
// ═══════════════════════════════════════════════════════════════════════════

export const getCart = () =>
  api.get('/cart/');

/**
 * POST /cart/
 * Body: { variant_id, quantity }
 *
 * NOTE: previously sent { product_id, quantity } here, which the real
 * backend endpoint (Task 5.1.1.1) has never accepted — it requires
 * variant_id and 400s otherwise. This was a pre-existing bug
 * independent of anonymous-cart auth gating (every existing call site
 * across the frontend — ProductDetails, Category, SearchResults,
 * WishlistTab — still passes a product id, not a variant id, since
 * none of them are variant-aware yet; that's Epic 3's larger,
 * still-in-progress frontend migration). Fixed the contract here so
 * this function is at least correct going forward, but callers must
 * pass a real ProductVariant id for this to actually succeed against
 * the live backend.
 */
export const addToCart = (variantId, quantity = 1) =>
  api.post('/cart/', { variant_id: variantId, quantity });

export const updateCartItem = (itemId, quantity) =>
  api.patch(`/cart/item/${itemId}/`, { quantity });

export const removeCartItem = (itemId) =>
  api.delete(`/cart/item/${itemId}/`);

export const clearCart = () =>
  api.delete('/cart/clear/');

/**
 * POST /cart/apply-coupon/  Body: { code }
 * 200 → { code, discount_amount }; 400 → { coupon: ["<specific reason>"] }
 * (e.g. "This coupon has expired."). Does not return the cart — callers
 * re-fetch it to get the recomputed coupon_* fields.
 */
export const applyCoupon = (code) =>
  api.post('/cart/apply-coupon/', { code });

/** DELETE /cart/apply-coupon/ → 204; detaches any coupon from the cart. */
export const removeCoupon = () =>
  api.delete('/cart/apply-coupon/');

export const cartAPI = {
  getCart,
  addToCart,
  updateCartItem,
  removeCartItem,
  clearCart,
  applyCoupon,
  removeCoupon,
};

// ═══════════════════════════════════════════════════════════════════════════
// ORDERS
// ═══════════════════════════════════════════════════════════════════════════

export const createOrder = (payload) =>
  api.post('/orders/', payload);

export const getOrders = () =>
  api.get('/orders/');

export const getOrderDetail = (orderId) =>
  api.get(`/orders/${orderId}/`);

export const cancelOrder = (orderId) =>
  api.patch(`/orders/${orderId}/`, { status: 'cancelled' });

// ═══════════════════════════════════════════════════════════════════════════
// SHIPPING  →  /api/shipping/
// ═══════════════════════════════════════════════════════════════════════════

// Task 7.2.1.6: discover which carrier+rate options are available for a
// destination (and the current cart's weight, resolved server-side) BEFORE
// the customer submits checkout — Task 7.1.1.4 made shipping_carrier_id/
// shipping_rate_id required on POST /orders/, so this is how the checkout
// page gets those ids to send. Works for guest carts too (AllowAny on the
// backend), so it's called the same way regardless of auth state.
export const getShippingQuote = (province, city) =>
  api.post('/shipping/quote/', { province, city });

// ═══════════════════════════════════════════════════════════════════════════
// PAYMENTS  →  /api/payments/
// ═══════════════════════════════════════════════════════════════════════════

export const initiatePayment = (orderId) =>
  api.post('/payments/initiate/', { order_id: orderId });

// ═══════════════════════════════════════════════════════════════════════════
// USER DASHBOARD  →  /api/dashboard/
// ═══════════════════════════════════════════════════════════════════════════
export const dashboardAPI = {
  // Profile
  getProfile: () => api.get('/dashboard/profile/'),
  updateProfile: (data) => api.patch('/dashboard/profile/', data),
  uploadAvatar: (formData) => api.post('/dashboard/profile/upload-avatar/', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }),
  // Security
  changePassword: (data) => api.post('/dashboard/change-password/', data),

  // Notifications
  getNotifications: () => api.get('/dashboard/notifications/'),
  updateNotifications: (data) => api.patch('/dashboard/notifications/', data),

  // Summary
  getSummary: () => api.get('/dashboard/summary/'),

  // Orders
  getOrders: (params = {}) => api.get('/dashboard/orders/', { params }),
  getOrder: (id) => api.get(`/dashboard/orders/${id}/`),

  // Task 8.1.2.1: PDF invoice. The endpoint is authenticated with a Bearer header
  // (request interceptor above), which a plain <a href="/api/orders/1/invoice/">
  // would NOT send (401). So the PDF is fetched through this axios instance as a
  // Blob and saved client-side (see utils/download.js).
  downloadInvoice: (orderId) => api.get(`/orders/${orderId}/invoice/`, { responseType: 'blob' }),

  // Reorder: put a past order's items back in the cart. Always 200 when the order
  // is yours; { added_count, added: [name], unavailable: [{ product_name, reason,
  // reason_code }] }, so some items can come back unavailable without an error.
  reorderOrder: (orderId) => api.post(`/orders/${orderId}/reorder/`),

  // Payment history (real PaymentTransaction rows for the signed-in user; paginated)
  getPaymentHistory: (params = {}) => api.get('/dashboard/customer/payment-history/', { params }),

  // Wishlist
  getWishlist: () => api.get('/dashboard/wishlist/'),
  addToWishlist: (productId) => api.post('/dashboard/wishlist/', { product_id: productId }),
  removeFromWishlist: (id) => api.delete(`/dashboard/wishlist/${id}/`),
  /**
   * POST /dashboard/wishlist/{id}/move-to-cart/   Body: { variant_id? }
   *   200 → moved (the wishlist row is gone, the cart has the variant)
   *   300 → this product has several purchasable variants and none was
   *         chosen. axios REJECTS non-2xx, so callers see this in their
   *         catch: err.response.status === 300 and
   *         err.response.data = { detail, needs_selection: true, variants: [...] }.
   *         Re-send with { variant_id } to finish.
   *   400 → product unavailable ({ detail }) or a bad/stale variant_id ({ variant_id })
   *   404 → not on this visitor's wishlist (e.g. already moved)
   */
  moveWishlistItemToCart: (id, variantId) =>
    api.post(`/dashboard/wishlist/${id}/move-to-cart/`, variantId ? { variant_id: variantId } : {}),
  /**
   * POST /dashboard/wishlist/move-all-to-cart/ → always 200:
   *   { moved: [name], needs_selection: [{ wishlist_item_id, product, variants }],
   *     unavailable: [{ wishlist_item_id, product }] }
   * Unambiguous items are moved; the rest are reported, not skipped silently.
   */
  moveAllWishlistToCart: () => api.post('/dashboard/wishlist/move-all-to-cart/'),

  // Addresses
  getAddresses: () => api.get('/dashboard/addresses/'),
  createAddress: (data) => api.post('/dashboard/addresses/', data),
  updateAddress: (id, data) => api.patch(`/dashboard/addresses/${id}/`, data),
  deleteAddress: (id) => api.delete(`/dashboard/addresses/${id}/`),

  // Reviews
  getReviews: (params = {}) => api.get('/dashboard/reviews/', { params }),
  updateReview: (id, data) => api.patch(`/dashboard/reviews/${id}/`, data),
  deleteReview: (id) => api.delete(`/dashboard/reviews/${id}/`),
};

// ═══════════════════════════════════════════════════════════════════════════
// CHAT  →  /api/chat/
// ═══════════════════════════════════════════════════════════════════════════
export const chatAPI = {
  /**
   * GET /api/chat/room/
   * Returns the customer's current active room, or 404.
   */
  getMyRoom: () => api.get('/chat/room/'),

  /**
   * POST /api/chat/room/
   * Body: { subject?: string }
   * Creates a new support room for the current customer.
   */
  createRoom: (subject = '') =>
    api.post('/chat/room/', { subject }),

  /**
   * GET /api/chat/room/<roomId>/messages/
   * Fetches message history and marks messages as read.
   */
  getRoomMessages: (roomId) =>
    api.get(`/chat/room/${roomId}/messages/`),
};

// ═══════════════════════════════════════════════════════════════════════════
// IN-APP NOTIFICATIONS  →  /api/notifications/
// ═══════════════════════════════════════════════════════════════════════════
export const notificationsAPI = {
  /**
   * GET /api/notifications/?page_size=
   * The authenticated user's notifications, newest first, paginated:
   * { count, total_pages, next, previous, current_page, page_size, results }
   */
  list: (params) => api.get('/notifications/', { params }),

  /** PATCH /api/notifications/<id>/ — mark one notification read. */
  markRead: (id) => api.patch(`/notifications/${id}/`, { is_read: true }),

  /** POST /api/notifications/mark-all-read/ → { updated: n } */
  markAllRead: () => api.post('/notifications/mark-all-read/'),
};

// ═══════════════════════════════════════════════════════════════════════════
// ADMIN DASHBOARD  →  /api/dashboard/admin/
// ═══════════════════════════════════════════════════════════════════════════
export const adminAPI = {
  // Analytics
  getOverview: (period = '30d') => api.get('/dashboard/admin/overview/', { params: { period } }),
  getRevenueStats: (months = 12) => api.get('/dashboard/admin/revenue-stats/', { params: { months } }),
  getConversionFunnel: (period = '30d') => api.get('/dashboard/admin/conversion-funnel/', { params: { period } }),
  getUserStats: () => api.get('/dashboard/admin/user-stats/'),
  getProductStats: () => api.get('/dashboard/admin/product-stats/'),

  // Users
  getUsers: (params = {}) => api.get('/dashboard/admin/users/', { params }),
  getUser: (id) => api.get(`/dashboard/admin/users/${id}/`),
  updateUser: (id, data) => api.patch(`/dashboard/admin/users/${id}/`, data),

  // Products
  getProducts: (params = {}) => api.get('/dashboard/admin/products/', { params }),
  getProduct: (id) => api.get(`/dashboard/admin/products/${id}/`),
  createProduct: (formData) => api.post('/dashboard/admin/products/', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }),
  updateProduct: (id, formData) => api.patch(`/dashboard/admin/products/${id}/`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }),
  deleteProduct: (id) => api.delete(`/dashboard/admin/products/${id}/`),

  // Categories (shop)
  getCategories: (params = {}) => api.get('/dashboard/admin/categories/', { params }),
  createCategory: (formData) => api.post('/dashboard/admin/categories/', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }),
  updateCategory: (id, formData) => api.patch(`/dashboard/admin/categories/${id}/`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }),
  deleteCategory: (id) => api.delete(`/dashboard/admin/categories/${id}/`),

  // Brands
  getBrands: (params = {}) => api.get('/dashboard/admin/brands/', { params }),
  createBrand: (formData) => api.post('/dashboard/admin/brands/', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }),
  updateBrand: (id, formData) => api.patch(`/dashboard/admin/brands/${id}/`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }),
  deleteBrand: (id) => api.delete(`/dashboard/admin/brands/${id}/`),

  // Coupons (JSON, not multipart — no file fields)
  getCoupons: (params = {}) => api.get('/dashboard/admin/coupons/', { params }),
  createCoupon: (data) => api.post('/dashboard/admin/coupons/', data),
  updateCoupon: (id, data) => api.patch(`/dashboard/admin/coupons/${id}/`, data),
  deleteCoupon: (id) => api.delete(`/dashboard/admin/coupons/${id}/`),

  // Orders
  getOrders: (params = {}) => api.get('/dashboard/admin/orders/', { params }),
  getOrder: (id) => api.get(`/dashboard/admin/orders/${id}/`),
  updateOrderStatus: (id, status) => api.patch(`/dashboard/admin/orders/${id}/`, { status }),

  // Reviews
  getReviews: (params = {}) => api.get('/dashboard/admin/reviews/', { params }),
  // PATCH accepts `is_approved` and `store_response` only; every other review
  // field is read-only on this endpoint.
  updateReview: (id, data) => api.patch(`/dashboard/admin/reviews/${id}/`, data),
  deleteReview: (id) => api.delete(`/dashboard/admin/reviews/${id}/`),

  // Contact messages
  getMessages: (params = {}) => api.get('/dashboard/admin/messages/', { params }),
  deleteMessage: (id) => api.delete(`/dashboard/admin/messages/${id}/`),

  // ─── Chat (admin) ────────────────────────────────────────────────────────
  getChatRooms: (params = {}) => api.get('/chat/admin/rooms/', { params }),
  getChatRoomMessages: (roomId) => api.get(`/chat/room/${roomId}/messages/`),
  updateChatRoom: (roomId, data) => api.patch(`/chat/admin/rooms/${roomId}/`, data),

  // ────────────────────────────────────────────────────────────────────────
  // BLOG ADMIN (new)
  // ────────────────────────────────────────────────────────────────────────
  // Blog Categories
  getBlogCategories: (params = {}) =>
    api.get('/dashboard/admin/blog/categories/', { params }),
  createBlogCategory: (formData) =>
    api.post('/dashboard/admin/blog/categories/', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }),
  updateBlogCategory: (id, formData) =>
    api.patch(`/dashboard/admin/blog/categories/${id}/`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }),
  deleteBlogCategory: (id) =>
    api.delete(`/dashboard/admin/blog/categories/${id}/`),

  // Blog Posts
  getBlogPosts: (params = {}) =>
    api.get('/dashboard/admin/blog/posts/', { params }),
  getBlogPost: (id) => api.get(`/dashboard/admin/blog/posts/${id}/`),
  createBlogPost: (formData) =>
    api.post('/dashboard/admin/blog/posts/', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }),
  updateBlogPost: (id, formData) =>
    api.patch(`/dashboard/admin/blog/posts/${id}/`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }),
  deleteBlogPost: (id) =>
    api.delete(`/dashboard/admin/blog/posts/${id}/`),

  // Blog Comments
  getBlogComments: (params = {}) =>
    api.get('/dashboard/admin/blog/comments/', { params }),
  updateBlogComment: (id, data) =>
    api.patch(`/dashboard/admin/blog/comments/${id}/`, data), // usually { is_approved: true/false }
  deleteBlogComment: (id) =>
    api.delete(`/dashboard/admin/blog/comments/${id}/`),
};

// ═══════════════════════════════════════════════════════════════════════════
// BLOG  →  /api/blog/ (public)
// ═══════════════════════════════════════════════════════════════════════════
export const blogAPI = {
  /**
   * GET /blog/posts/
   * Supported params:
   *   page, page_size, category (slug), is_featured, search, ordering
   *   ordering values: created_at | -created_at | views_count | -views_count
   */
  getPosts: (params = {}) =>
    api.get('/blog/posts/', { params }),

  /**
   * GET /blog/posts/<slug>/
   * Returns full post data with content and approved comments.
   * Also atomically increments the post's view counter server-side.
   */
  getPost: (slug) =>
    api.get(`/blog/posts/${slug}/`),

  /**
   * GET /blog/posts/<slug>/related/
   * Returns up to 3 published posts in the same category.
   */
  getRelatedPosts: (slug) =>
    api.get(`/blog/posts/${slug}/related/`),

  /**
   * GET /blog/categories/
   * Returns all categories that have at least one published post,
   * annotated with post_count.
   */
  getCategories: () =>
    api.get('/blog/categories/'),

  /**
   * POST /blog/posts/<slug>/comments/
   * Body: { name, email, website?, body, parent? }
   * No authentication required.
   */
  createComment: (slug, data) =>
    api.post(`/blog/posts/${slug}/comments/`, data),
};

export default api;
