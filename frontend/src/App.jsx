// src/App.jsx
import { lazy, Suspense } from 'react';
import { BrowserRouter, Navigate, Outlet, Route, Routes } from 'react-router-dom';
import { HelmetProvider } from 'react-helmet-async';
import { QueryClientProvider } from '@tanstack/react-query';
import { queryClient as defaultQueryClient } from './queries/queryClient';
import QueryDevtools from './queries/QueryDevtools';

// ─── Context providers ────────────────────────────────────────────────────
import { AuthProvider } from './context/AuthContext';
import { CartProvider } from './context/CartContext';
import { NotificationProvider } from './context/NotificationContext';
import { WishlistProvider } from './context/WishlistContext';

// ─── Shared layout pieces ─────────────────────────────────────────────────
import Header from './components/Header';
import Footer from './components/Footer';
import ChatWidget from './components/ChatWidget';
import DefaultSeo from './components/DefaultSeo';
import SeoProvider from './context/SeoProvider';
import PageLoadingFallback from './components/PageLoadingFallback';
import ProductListSkeleton from './components/skeletons/ProductListSkeleton';
import ProductDetailsSkeleton from './components/skeletons/ProductDetailsSkeleton';

// ─── Admin layout ─────────────────────────────────────────────────────────
// Lazy on purpose: it only renders under /admin, and vite.config.js groups everything under
// components/admin/ into the 'admin' chunk. A static import here would make the entry bundle
// import that whole chunk, shipping the admin panel to every storefront visitor.
const AdminLayout = lazy(() => import('./components/admin/AdminLayout'));

// ─── Admin pages (lazy: each becomes its own chunk, fetched on first visit) ─
const AdminDashboard = lazy(() => import('./pages/admin/AdminDashboard'));
const AdminAnalytics = lazy(() => import('./pages/admin/AdminAnalytics'));
const AdminOrders = lazy(() => import('./pages/admin/AdminOrders'));
const AdminProducts = lazy(() => import('./pages/admin/AdminProducts'));
const AdminCategories = lazy(() => import('./pages/admin/AdminCategories'));
const AdminBrands = lazy(() => import('./pages/admin/AdminBrands'));
const AdminCoupons = lazy(() => import('./pages/admin/AdminCoupons'));
const AdminUsers = lazy(() => import('./pages/admin/AdminUsers'));
const AdminReviews = lazy(() => import('./pages/admin/AdminReviews'));
const AdminMessages = lazy(() => import('./pages/admin/AdminMessages'));
const AdminChat = lazy(() => import('./pages/admin/AdminChat'));
const AdminBlog = lazy(() => import('./pages/admin/AdminBlog'));

// ─── Storefront pages (lazy: one chunk per route) ─────────────────────────
const Home = lazy(() => import('./pages/Home'));
const About = lazy(() => import('./pages/About'));
const Account = lazy(() => import('./pages/Account'));
const Cart = lazy(() => import('./pages/Cart'));
const Category = lazy(() => import('./pages/Category'));
const ChangePassword = lazy(() => import('./pages/ChangePassword'));
const Checkout = lazy(() => import('./pages/Checkout'));
const CheckoutFailed = lazy(() => import('./pages/CheckoutFailed'));
const ConfirmEmail = lazy(() => import('./pages/ConfirmEmail'));
const Contact = lazy(() => import('./pages/Contact'));
const Faq = lazy(() => import('./pages/Faq'));
const ForgotPassword = lazy(() => import('./pages/ForgotPassword'));
const RegisterRedirect = lazy(() => import('./components/RegisterRedirect'));
const Login = lazy(() => import('./pages/Login'));
const NotFound = lazy(() => import('./pages/NotFound'));
const OrderConfirmation = lazy(() => import('./pages/OrderConfirmation'));
const PaymentMethods = lazy(() => import('./pages/PaymentMethods'));
const Privacy = lazy(() => import('./pages/Privacy'));
const ProductDetails = lazy(() => import('./pages/ProductDetails'));
const ProductLists = lazy(() => import('./pages/ProductLists'));
const ResetPassword = lazy(() => import('./pages/ResetPassword'));
const ReturnPolicy = lazy(() => import('./pages/ReturnPolicy'));
const SearchResults = lazy(() => import('./pages/SearchResults'));
const ShippingInfo = lazy(() => import('./pages/ShippingInfo'));
const Support = lazy(() => import('./pages/Support'));
const Tos = lazy(() => import('./pages/Tos'));
const Blog = lazy(() => import('./pages/Blog'));
const BlogDetails = lazy(() => import('./pages/BlogDetails'));

// ─── Auth hook ────────────────────────────────────────────────────────────
import { useAuth } from './context/AuthContext';
import { useAnalyticsPageviews } from './hooks/useAnalyticsPageviews';

// ═════════════════════════════════════════════════════════════════════════
// Layout wrappers
// ═════════════════════════════════════════════════════════════════════════

/**
 * MainLayout — renders the shared Header + Footer around every non-admin page.
 * ChatWidget is mounted here, appearing on all storefront pages.
 * Admin pages use AdminLayout and must NOT render the storefront Header/Footer.
 */
const MainLayout = () => (
  <>
    <Header />
    <main className="min-h-screen">
      <Outlet />
    </main>
    <Footer />
    <ChatWidget />
  </>
);

// ═════════════════════════════════════════════════════════════════════════
// Route guards
// ═════════════════════════════════════════════════════════════════════════

/**
 * ProtectedRoute — authentication required.
 * Redirects unauthenticated users to /login.
 */
const ProtectedRoute = ({ children }) => {
  const { isAuthenticated, loading } = useAuth();

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="w-10 h-10 border-4 border-teal-600 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  return isAuthenticated ? children : <Navigate to="/login" replace />;
};

/**
 * AdminRoute — authentication + admin/superuser type required (type 2 or 3).
 * Regular customers are redirected to /account.
 */
const AdminRoute = ({ children }) => {
  const { isAuthenticated, isAdmin, loading } = useAuth();

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="w-10 h-10 border-4 border-teal-600 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (!isAuthenticated) return <Navigate to="/login" replace />;
  if (!isAdmin) return <Navigate to="/account" replace />;
  return children;
};

/**
 * GuestRoute — prevents already-authenticated users from seeing auth pages.
 * Redirects them to /account instead.
 */
const GuestRoute = ({ children }) => {
  const { isAuthenticated, loading } = useAuth();
  if (loading) return null;
  return isAuthenticated ? <Navigate to="/account" replace /> : children;
};

// A component because the hook needs the router context.
const AnalyticsPageviews = () => {
  useAnalyticsPageviews();
  return null;
};

// ═════════════════════════════════════════════════════════════════════════
// App
// ═════════════════════════════════════════════════════════════════════════
// `queryClient` is injectable only so tests can render <App /> with a fresh cache; main.jsx renders
// <App /> with the shared client from queries/queryClient.js.
function App({ queryClient = defaultQueryClient }) {
  return (
    // Outermost, so every other provider (and anything they render) can use queries.
    <QueryClientProvider client={queryClient}>
    <HelmetProvider>
      <SeoProvider>
        <BrowserRouter>
          <AnalyticsPageviews />
          <AuthProvider>
            {/* Sitewide default <title>/<meta description>; pages override it by rendering <Seo> (see context/seoContext.js). */}
            <DefaultSeo />
            {/*
              WishlistProvider is nested inside AuthProvider so it can react to
              auth-change events dispatched by AuthContext on login/logout.
              CartContext instead has its query reset by AuthContext (queries/cartCache.js).
            */}
            {/* NotificationProvider reads auth state, so it sits inside AuthProvider. */}
            <NotificationProvider>
            <CartProvider>
              <WishlistProvider>
                {/* One boundary for every route transition: a lazy page chunk suspends here. */}
                <Suspense fallback={<PageLoadingFallback />}>
                <Routes>

                  {/* ── Storefront routes (Header + Footer via MainLayout) ──────── */}
                  {/* /category and the product pages have their own nested <Suspense> with a page-shaped
                      skeleton (kept inside MainLayout, so the header and footer stay put). Every other
                      route falls through to the top-level boundary and PageLoadingFallback. */}
                  <Route element={<MainLayout />}>

                    {/* Public */}
                    <Route path="/" element={<Home />} />
                    <Route path="/about" element={<About />} />
                    <Route path="/cart" element={<Cart />} />
                    <Route
                      path="/category"
                      element={
                        <Suspense fallback={<ProductListSkeleton />}>
                          <Category />
                        </Suspense>
                      }
                    />
                    <Route path="/contact" element={<Contact />} />
                    <Route path="/faq" element={<Faq />} />
                    <Route path="/payment-methods" element={<PaymentMethods />} />
                    <Route path="/privacy" element={<Privacy />} />
                    <Route
                      path="/product-details"
                      element={
                        <Suspense fallback={<ProductDetailsSkeleton />}>
                          <ProductDetails />
                        </Suspense>
                      }
                    />
                    <Route
                      path="/product/:slug"
                      element={
                        <Suspense fallback={<ProductDetailsSkeleton />}>
                          <ProductDetails />
                        </Suspense>
                      }
                    />
                    <Route path="/product-lists" element={<ProductLists />} />
                    <Route path="/return-policy" element={<ReturnPolicy />} />
                    <Route path="/search" element={<SearchResults />} />
                    <Route path="/shipping-info" element={<ShippingInfo />} />
                    <Route path="/support" element={<Support />} />
                    <Route path="/tos" element={<Tos />} />
                    <Route path="/blog" element={<Blog />} />
                    <Route path="/blog/:slug" element={<BlogDetails />} />

                    {/* Guest-only (redirect to /account when logged in) */}
                    <Route path="/login" element={<GuestRoute><Login /></GuestRoute>} />
                    <Route path="/register" element={<GuestRoute><RegisterRedirect /></GuestRoute>} />
                    <Route path="/forgot-password" element={<GuestRoute><ForgotPassword /></GuestRoute>} />
                    <Route path="/reset-password/:uid/:token" element={<GuestRoute><ResetPassword /></GuestRoute>} />
                    <Route path="/confirm-email" element={<GuestRoute><ConfirmEmail /></GuestRoute>} />

                    {/* Auth-required */}
                    <Route path="/account" element={<ProtectedRoute><Account /></ProtectedRoute>} />
                    <Route path="/change-password" element={<ProtectedRoute><ChangePassword /></ProtectedRoute>} />
                    <Route path="/checkout" element={<ProtectedRoute><Checkout /></ProtectedRoute>} />
                    <Route path="/checkout/failed" element={<ProtectedRoute><CheckoutFailed /></ProtectedRoute>} />
                    <Route path="/order-confirmation/:id" element={<ProtectedRoute><OrderConfirmation /></ProtectedRoute>} />

                    {/* 404 */}
                    <Route path="*" element={<NotFound />} />
                  </Route>

                  {/* ── Admin routes (AdminLayout — no storefront Header/Footer) ─ */}
                  <Route
                    path="/admin"
                    element={<AdminRoute><AdminLayout /></AdminRoute>}
                  >
                    <Route index element={<AdminDashboard />} />
                    <Route path="analytics" element={<AdminAnalytics />} />
                    <Route path="orders" element={<AdminOrders />} />
                    <Route path="products" element={<AdminProducts />} />
                    <Route path="categories" element={<AdminCategories />} />
                    <Route path="brands" element={<AdminBrands />} />
                    <Route path="coupons" element={<AdminCoupons />} />
                    <Route path="users" element={<AdminUsers />} />
                    <Route path="reviews" element={<AdminReviews />} />
                    <Route path="messages" element={<AdminMessages />} />
                    <Route path="chat" element={<AdminChat />} />
                    <Route path="blog" element={<AdminBlog />} />
                    {/* Unknown /admin/* → back to overview */}
                    <Route path="*" element={<Navigate to="/admin" replace />} />
                  </Route>

                </Routes>
                </Suspense>
              </WishlistProvider>
            </CartProvider>
            </NotificationProvider>
          </AuthProvider>
        </BrowserRouter>
      </SeoProvider>
    </HelmetProvider>
    <QueryDevtools />
    </QueryClientProvider>
  );
}

export default App;
