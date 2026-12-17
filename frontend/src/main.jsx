import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import * as Sentry from '@sentry/react'
import './index.css'
import App from './App.jsx'
import ErrorFallbackPage from './components/ErrorFallbackPage.jsx'
import { scrubBreadcrumb, scrubEvent } from './utils/sentryScrub.js'
import { initAnalytics } from './utils/analytics.js'

// Active only when a DSN was baked into the build (VITE_SENTRY_DSN, see frontend/Dockerfile).
// SDK 11 collects cookies, user info, request/response bodies and URL query strings
// unless told otherwise, so every one of those is switched off explicitly. A customer's
// checkout address and phone number must not reach a third party.
// tracesSampleRate has no effect until browserTracingIntegration is added.
if (import.meta.env.VITE_SENTRY_DSN) {
  Sentry.init({
    dsn: import.meta.env.VITE_SENTRY_DSN,
    environment: import.meta.env.VITE_ENVIRONMENT || 'production',
    tracesSampleRate: 0.1,
    dataCollection: {
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      urlQueryParams: false,
      stackFrameVariables: false,
    },
    beforeSend: scrubEvent,
    beforeBreadcrumb: scrubBreadcrumb,
  })
}

// Before the first render, so the landing pageview is not lost. No-op without VITE_PLAUSIBLE_DOMAIN.
initAnalytics()

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <Sentry.ErrorBoundary fallback={<ErrorFallbackPage />}>
      <App />
    </Sentry.ErrorBoundary>
  </StrictMode>,
)
