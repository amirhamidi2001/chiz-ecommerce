// src/queries/queryClient.js
//
// The one QueryClient for the app, plus the factory tests use to get a fresh one.
// App.jsx puts `queryClient` in a <QueryClientProvider> that wraps every other provider.
// Cache keys live in ./queryKeys.js, which also documents how to write a query.
import { QueryClient } from '@tanstack/react-query';

// Retry once, and only for errors that could be temporary. `error` is the axios error the
// queryFn threw: `response.status` is set for an HTTP answer, absent for a network failure.
export const retryTransientErrors = (failureCount, error) => {
  const status = error?.response?.status;
  if (status >= 400 && status < 500) return false;
  return failureCount < 1;
};

// Defaults for every useQuery(). Tune per query with the same option names where an endpoint
// needs something different (a cart that must always be current: staleTime 0; a rarely changing
// category tree: a longer staleTime). Unlisted options keep TanStack's defaults (gcTime 5 min,
// refetchOnReconnect and refetchOnMount on).
export const QUERY_DEFAULTS = Object.freeze({
  // How long data counts as fresh. Inside this window a second component asking for the same key
  // (or a remount, or a back navigation) is served from the cache with NO request; after it, the
  // cached data is shown at once and refetched in the background. One minute suits most of this
  // storefront's data (catalogue, categories, product pages).
  staleTime: 60 * 1000,

  // One retry on a failure that could be temporary (a dropped connection, a 5xx), so a flaky
  // network does not show an error page but a genuinely broken request is not retried over and
  // over. NEVER on a 4xx: a 404 "product not found" or a 400 will not change on a second try,
  // and retrying would hold the loading state for the retry delay (1 s) and double the requests.
  // (TanStack's own default is 3 retries with backoff, for every error.)
  retry: retryTransientErrors,

  // DELIBERATELY off. TanStack's own default is true, which refetches every stale query each time
  // the tab regains focus: tabbing back to the shop mid-checkout would silently refetch the cart,
  // product and order data under the user. Revisit per query if live data ever needs it.
  refetchOnWindowFocus: false,
});

/**
 * A new, empty QueryClient with the app defaults; `queryOverrides` are merged over them.
 * Tests call this once per test (see __tests__/queryTestUtils.jsx), never sharing the app
 * singleton below, so cached data cannot leak from one test into the next.
 */
export const createQueryClient = (queryOverrides = {}) =>
  new QueryClient({
    defaultOptions: {
      queries: { ...QUERY_DEFAULTS, ...queryOverrides },
      // TanStack's default PAUSES a mutation while offline and replays it on reconnect. A cart
      // write must instead fail at once and show its error, not fire later unannounced.
      mutations: { networkMode: 'always' },
    },
  });

// Created once at module scope, never inside a component: a client created during render would
// be a new, empty cache on every re-render.
export const queryClient = createQueryClient();
