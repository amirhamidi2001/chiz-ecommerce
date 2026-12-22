// Shared helpers for tests of components that call useQuery() (Task 29.1.2.1).
//
// THE PITFALL THIS EXISTS TO AVOID: a QueryClient is a cache. One created at module scope (or the
// app singleton in queries/queryClient.js) is shared by every test in the file, so data fetched in
// one test is served from the cache in the next and the second test passes or fails for the wrong
// reason. Every test gets its own client, created in the test or in beforeEach, never shared.
// renderWithQuery() does that for you unless you pass `client` explicitly.
import { render } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { createQueryClient } from '../queries/queryClient';

/**
 * A new client with the app defaults except `retry: false`. With the production default (one
 * retry, after a delay), a test of a failing request would wait for the retry before the error
 * shows. staleTime and refetchOnWindowFocus stay as in production, so a test sees the same caching
 * the app has. `queryOverrides` are merged on top: a test that asserts on WHICH request each
 * state sends (rather than on caching) passes `{ staleTime: 0 }` so that returning to a state it
 * already visited sends the request again instead of reading the cache.
 */
export const createTestQueryClient = (queryOverrides = {}) =>
  createQueryClient({ retry: false, ...queryOverrides });

/** `render()` inside a QueryClientProvider. Returns the render result plus the `client` used. */
export const renderWithQuery = (ui, { client = createTestQueryClient(), ...options } = {}) => {
  const Wrapper = ({ children }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, ...render(ui, { wrapper: Wrapper, ...options }) };
};
