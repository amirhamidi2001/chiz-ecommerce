// Task 29.1.2.1: TanStack Query is installed and wired. A component using useQuery() fetches and
// renders data from a mocked API call, inside a QueryClientProvider with a fresh client per test.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import { useQuery } from '@tanstack/react-query';
import {
  QUERY_DEFAULTS,
  createQueryClient,
  queryClient,
  retryTransientErrors,
} from '../queries/queryClient';
import { queryKeys } from '../queries/queryKeys';
import { renderWithQuery } from './queryTestUtils';
import * as api from '../services/api';

vi.mock('../services/api', () => ({ getProductDetails: vi.fn() }));

// A throwaway component. It follows the convention in queries/queryKeys.js: key from the factory,
// queryFn returns the response body (res.data), not the axios response.
const ProductName = ({ slug }) => {
  const { data, isPending, isError } = useQuery({
    queryKey: queryKeys.products.detail(slug),
    queryFn: () => api.getProductDetails(slug).then((res) => res.data),
  });
  if (isPending) return <p>loading</p>;
  if (isError) return <p>failed</p>;
  return <h1>{data.name}</h1>;
};

const widget = { slug: 'widget', name: 'Test Widget Pro' };

describe('useQuery inside a QueryClientProvider', () => {
  beforeEach(() => {
    api.getProductDetails.mockResolvedValue({ data: widget });
  });

  it('fetches from the (mocked) API and renders the data', async () => {
    renderWithQuery(<ProductName slug="widget" />);

    expect(screen.getByText('loading')).toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: 'Test Widget Pro' })).toBeInTheDocument();
    expect(api.getProductDetails).toHaveBeenCalledTimes(1);
    expect(api.getProductDetails).toHaveBeenCalledWith('widget');
  });

  it('renders the error state when the request fails (the test client does not retry)', async () => {
    api.getProductDetails.mockRejectedValue(new Error('boom'));
    renderWithQuery(<ProductName slug="widget" />);
    expect(await screen.findByText('failed')).toBeInTheDocument();
    expect(api.getProductDetails).toHaveBeenCalledTimes(1);
  });

  it('deduplicates: two components asking for the same key make ONE request', async () => {
    renderWithQuery(
      <>
        <ProductName slug="widget" />
        <ProductName slug="widget" />
      </>,
    );
    expect(await screen.findAllByRole('heading', { name: 'Test Widget Pro' })).toHaveLength(2);
    expect(api.getProductDetails).toHaveBeenCalledTimes(1);
  });

  it('a different key is a different request', async () => {
    api.getProductDetails.mockImplementation((slug) =>
      Promise.resolve({ data: { slug, name: `Product ${slug}` } }),
    );
    renderWithQuery(
      <>
        <ProductName slug="a" />
        <ProductName slug="b" />
      </>,
    );
    expect(await screen.findByRole('heading', { name: 'Product a' })).toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: 'Product b' })).toBeInTheDocument();
    expect(api.getProductDetails).toHaveBeenCalledTimes(2);
  });
});

// Each test gets its own cache. The first test fills a client; the second must not see it.
describe('a fresh QueryClient per test', () => {
  let filledClient;

  it('test 1: leaves data in its own client', async () => {
    api.getProductDetails.mockResolvedValue({ data: widget });
    const { client } = renderWithQuery(<ProductName slug="widget" />);
    await screen.findByRole('heading', { name: 'Test Widget Pro' });
    expect(client.getQueryData(queryKeys.products.detail('widget'))).toEqual(widget);
    filledClient = client;
  });

  it('test 2: starts with an empty cache, so it fetches again', async () => {
    api.getProductDetails.mockResolvedValue({ data: widget });
    const { client } = renderWithQuery(<ProductName slug="widget" />);
    expect(client).not.toBe(filledClient);
    expect(client.getQueryCache().getAll()).toHaveLength(1); // just this test's own query
    expect(screen.getByText('loading')).toBeInTheDocument(); // not served from test 1's cache
    await screen.findByRole('heading', { name: 'Test Widget Pro' });
    expect(api.getProductDetails).toHaveBeenCalledTimes(1);
  });
});

// The defaults are deliberate choices (see queries/queryClient.js); changing one should be a
// decision someone makes on purpose, not a side effect.
describe('app QueryClient defaults', () => {
  it.each([
    ['staleTime', 60 * 1000],
    ['refetchOnWindowFocus', false],
  ])('%s is %s', (option, value) => {
    expect(queryClient.getDefaultOptions().queries[option]).toBe(value);
    expect(QUERY_DEFAULTS[option]).toBe(value);
  });

  it('retry is the app rule: once, and never for a client error (see retryTransientErrors)', () => {
    expect(queryClient.getDefaultOptions().queries.retry).toBe(retryTransientErrors);
  });

  it('createQueryClient() gives independent clients with the same defaults, and accepts overrides', () => {
    const a = createQueryClient();
    const b = createQueryClient({ retry: false });
    expect(a).not.toBe(b);
    expect(a).not.toBe(queryClient);
    expect(a.getDefaultOptions().queries).toMatchObject(QUERY_DEFAULTS);
    expect(b.getDefaultOptions().queries).toMatchObject({ ...QUERY_DEFAULTS, retry: false });
  });
});

// One retry for failures that could be temporary; none for answers that will not change.
describe('retryTransientErrors', () => {
  const httpError = (status) => Object.assign(new Error(`HTTP ${status}`), { response: { status } });

  it.each([404, 400, 401, 403, 422])('never retries a %s', (status) => {
    expect(retryTransientErrors(0, httpError(status))).toBe(false);
  });

  it.each([500, 502, 503])('retries a %s once', (status) => {
    expect(retryTransientErrors(0, httpError(status))).toBe(true);
    expect(retryTransientErrors(1, httpError(status))).toBe(false);
  });

  it('retries a network failure (no HTTP response) once', () => {
    expect(retryTransientErrors(0, new Error('Network Error'))).toBe(true);
    expect(retryTransientErrors(1, new Error('Network Error'))).toBe(false);
  });

  it('copes with a missing error', () => {
    expect(retryTransientErrors(0, undefined)).toBe(true);
  });
});
