// src/components/ErrorFallbackPage.jsx
// Shown by Sentry.ErrorBoundary when a render error escapes every other boundary.
// Deliberately self-contained: no router, context, Helmet or API call, because any of
// those may be what broke. Nothing technical is shown; the detail goes to Sentry.
const ErrorFallbackPage = () => (
  <div
    dir="rtl"
    lang="fa"
    className="flex min-h-screen flex-col items-center justify-center gap-4 p-6 text-center"
  >
    <h1 className="text-xl font-bold">مشکلی پیش آمد</h1>
    <p>متأسفیم، خطایی رخ داد. لطفاً صفحه را دوباره بارگذاری کنید.</p>
    <button
      type="button"
      className="rounded bg-teal-600 px-4 py-2 text-white"
      onClick={() => window.location.reload()}
    >
      بارگذاری دوباره
    </button>
  </div>
);

export default ErrorFallbackPage;
