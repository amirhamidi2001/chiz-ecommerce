// Task 29.1.2.2: what the listing page gains from React Query. Unlike the other Category suites,
// these run with the PRODUCTION cache settings (staleTime 1 minute), because caching is the thing
// under test; they only ask what the (mocked) API was asked, and what is on screen.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

import Category from '../pages/Category';
import { renderWithQuery, createTestQueryClient } from './queryTestUtils';

vi.mock('../services/api', () => ({
  getProducts: vi.fn(),
  getCategories: vi.fn(),
  getBrands: vi.fn(),
  getColors: vi.fn(),
  getProductFacetCounts: vi.fn(),
}));
vi.mock('../context/CartContext', () => ({
  useCart: () => ({ addToCart: vi.fn().mockResolvedValue({ success: true, message: 'ok' }) }),
}));

import { getProducts, getCategories, getBrands, getColors, getProductFacetCounts } from '../services/api';

const product = (name, id = 1) => ({
  id, slug: name.toLowerCase().replace(/\s+/g, '-'), name, price: 499_900, original_price: null,
  rating: 4.5, reviews_count: 10, stock: 5, is_new: false, is_sale: false, discount_percent: 0,
  thumbnail_url: '/img/t.webp', images: [], category: { name: 'Skincare' },
});
const listing = (items, extra = {}) => ({
  data: { results: items, count: items.length, total_pages: 1, ...extra },
});
const NIKE = { id: 5, slug: 'nike', name: 'Nike' };

const renderCategory = ({ client = createTestQueryClient(), url = '/category' } = {}) => {
  const user = userEvent.setup();
  const utils = renderWithQuery(
    <MemoryRouter initialEntries={[url]}>
      <Category />
    </MemoryRouter>,
    { client },
  );
  return { user, client, ...utils };
};

beforeEach(() => {
  vi.clearAllMocks();
  getCategories.mockResolvedValue({ data: [] });
  getBrands.mockResolvedValue({ data: [NIKE] });
  getColors.mockResolvedValue({ data: [] });
  getProductFacetCounts.mockResolvedValue({ data: null });
});
afterEach(() => vi.restoreAllMocks());

describe('Category: the product list is cached per filter combination', () => {
  it('filter on, off, on again: the second "on" (and the "off") come from the cache with no request', async () => {
    getProducts.mockImplementation((params) =>
      Promise.resolve(listing([product(params.brand === 'nike' ? 'Nike Shoe' : 'Plain Tee')])),
    );
    const { user } = renderCategory();

    expect(await screen.findByText('Plain Tee')).toBeInTheDocument(); // request 1: unfiltered
    const nike = await screen.findByRole('checkbox', { name: /nike/i });

    await user.click(nike); // on
    expect(await screen.findByText('Nike Shoe')).toBeInTheDocument(); // request 2: brand=nike
    expect(getProducts).toHaveBeenCalledTimes(2);

    await user.click(nike); // off: the unfiltered list is cached
    expect(screen.getByText('Plain Tee')).toBeInTheDocument(); // there at once, no waiting
    expect(screen.queryByText('Loading...')).not.toBeInTheDocument();

    await user.click(nike); // on again: brand=nike is cached
    expect(screen.getByText('Nike Shoe')).toBeInTheDocument();
    expect(screen.queryByText('Loading...')).not.toBeInTheDocument();

    expect(getProducts).toHaveBeenCalledTimes(2); // two combinations, two requests, three clicks
    const sent = getProducts.mock.calls.map(([p]) => p.brand ?? null);
    expect(sent).toEqual([null, 'nike']);
  });

  it('a combination it has not seen is still requested, with every param in the request', async () => {
    getProducts.mockResolvedValue(listing([product('Plain Tee')]));
    const { user } = renderCategory({ url: '/category?ordering=price' });
    await screen.findByText('Plain Tee');
    await user.click(await screen.findByRole('checkbox', { name: /nike/i }));
    await waitFor(() => expect(getProducts).toHaveBeenCalledTimes(2));
    expect(getProducts.mock.calls[1][0]).toMatchObject({ brand: 'nike', ordering: 'price', page: 1 });
  });

  it('turning to page 2 and back to page 1 serves page 1 from the cache', async () => {
    getProducts.mockImplementation(({ page }) =>
      Promise.resolve(listing([product(`Product on page ${page}`, page)], { count: 30, total_pages: 3 })),
    );
    const { user } = renderCategory();

    await screen.findByText('Product on page 1');
    await user.click(screen.getByRole('button', { name: /next/i }));
    await screen.findByText('Product on page 2');
    await user.click(screen.getByRole('button', { name: /prev/i }));

    expect(screen.getByText('Product on page 1')).toBeInTheDocument(); // immediately
    expect(getProducts.mock.calls.map(([p]) => p.page)).toEqual([1, 2]);
  });

  it('shows the loading state only for a combination with nothing cached yet', async () => {
    let release;
    getProducts.mockImplementation((params) =>
      params.brand === 'nike'
        ? new Promise((resolve) => { release = () => resolve(listing([product('Nike Shoe')])); })
        : Promise.resolve(listing([product('Plain Tee')])),
    );
    const { user } = renderCategory();
    await screen.findByText('Plain Tee');

    await user.click(await screen.findByRole('checkbox', { name: /nike/i }));
    expect(screen.getByText('Loading...')).toBeInTheDocument();
    expect(screen.getByTestId('product-grid-skeleton')).toBeInTheDocument();
    release();
    expect(await screen.findByText('Nike Shoe')).toBeInTheDocument();
  });
});

describe('Category: a failed refresh does not wipe what is already on screen', () => {
  it('keeps the products when a background refresh of a stale page fails', async () => {
    // staleTime 0 makes page 1 stale the moment we leave it, so coming back refreshes it.
    let page1Requests = 0;
    getProducts.mockImplementation(({ page }) => {
      if (page === 1 && ++page1Requests === 2) return Promise.reject(new Error('Network Error'));
      return Promise.resolve(listing([product(`Product on page ${page}`, page)], { count: 30, total_pages: 3 }));
    });
    const { user, client } = renderCategory({ client: createTestQueryClient({ staleTime: 0 }) });

    await screen.findByText('Product on page 1');
    await user.click(screen.getByRole('button', { name: /next/i }));
    await screen.findByText('Product on page 2');
    await user.click(screen.getByRole('button', { name: /prev/i })); // refresh of page 1 fails

    await waitFor(() => expect(page1Requests).toBe(2));
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(screen.getByText('Product on page 1')).toBeInTheDocument();
    expect(screen.queryByText('Something went wrong')).not.toBeInTheDocument();
  });
});

describe('Category: the sidebar data (categories, brands, colors)', () => {
  it('is requested once and shared: a second visit within the cache window does not re-request it', async () => {
    getProducts.mockResolvedValue(listing([product('Plain Tee')]));
    const client = createTestQueryClient();

    const first = renderCategory({ client });
    await screen.findByRole('checkbox', { name: /nike/i });
    first.unmount();

    renderCategory({ client });
    // The brand list is there on the very first render of the second visit.
    expect(screen.getByRole('checkbox', { name: /nike/i })).toBeInTheDocument();
    await screen.findByText('Plain Tee');

    expect(getCategories).toHaveBeenCalledTimes(1);
    expect(getBrands).toHaveBeenCalledTimes(1);
    expect(getColors).toHaveBeenCalledTimes(1);
  });

  it('one failing endpoint only empties its own section, and is logged', async () => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => {});
    getCategories.mockRejectedValue(new Error('categories down'));
    getProducts.mockResolvedValue(listing([product('Plain Tee')]));
    renderCategory();

    expect(await screen.findByText('Plain Tee')).toBeInTheDocument();
    // Brands still load although categories failed (before, one failure emptied all three).
    expect(await screen.findByRole('checkbox', { name: /nike/i })).toBeInTheDocument();
    await waitFor(() =>
      expect(log).toHaveBeenCalledWith('Failed to load sidebar data:', expect.any(Error)),
    );
  });

  it('accepts a paginated {results} answer as well as a plain array', async () => {
    getBrands.mockResolvedValue({ data: { results: [NIKE], count: 1 } });
    getProducts.mockResolvedValue(listing([product('Plain Tee')]));
    renderCategory();
    expect(await screen.findByRole('checkbox', { name: /nike/i })).toBeInTheDocument();
  });
});
