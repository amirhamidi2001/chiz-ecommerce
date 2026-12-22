import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

import Category from '../pages/Category';
import { renderWithQuery, createTestQueryClient } from './queryTestUtils';

// ─── Mock: API layer ──────────────────────────────────────────────────────────
vi.mock('../services/api', () => ({
  getProducts: vi.fn(),
  getCategories: vi.fn(),
  getBrands: vi.fn(),
  getColors: vi.fn(),
}));

// ─── Mock: CartContext ────────────────────────────────────────────────────────
vi.mock('../context/CartContext', () => ({
  useCart: () => ({
    addToCart: vi.fn().mockResolvedValue({ success: true, message: 'Added to cart' }),
  }),
}));

import { getProducts, getCategories, getBrands, getColors } from '../services/api';
import { formatToman } from '../utils/money';
import { WithSeo } from './seoTestUtils';
import {
  headTitles,
  headDescriptions,
  headMeta,
  headOgProperties,
  headCanonicals,
  headHreflangs,
  headRobots,
  stubLocationOrigin,
} from './seoTestHelpers';
import { DEFAULT_TITLE } from '../constants/seo';
import { STORE_NAME } from '../constants/store';

// ─── Shared fixtures ──────────────────────────────────────────────────────────
const makeProduct = (overrides = {}) => ({
  id: 1,
  slug: 'test-product',
  name: 'Test Product',
  price: 499_900,
  original_price: null,
  rating: 4.5,
  reviews_count: 10,
  stock: 5,
  is_new: false,
  is_sale: false,
  discount_percent: 0,
  thumbnail_url: '/img/test.webp',
  images: [],
  category: { name: 'Electronics' },
  ...overrides,
});

const makeProductsResponse = (products, extra = {}) => ({
  data: {
    results: products,
    count: products.length,
    total_pages: 1,
    ...extra,
  },
});

const makeMetaResponse = (items = []) => ({ data: items });

const defaultMeta = () => {
  getCategories.mockResolvedValue(makeMetaResponse([]));
  getBrands.mockResolvedValue(makeMetaResponse([]));
  getColors.mockResolvedValue(makeMetaResponse([]));
};

// ─── Render helper ────────────────────────────────────────────────────────────
// Most tests here assert on the request each state sends, so the default client has staleTime 0
// (returning to a visited state re-requests it). Caching is tested in CategoryQueryCache.test.jsx.
const renderCategory = (initialSearch = '', { client = createTestQueryClient({ staleTime: 0 }) } = {}) => {
  const user = userEvent.setup();
  renderWithQuery(
    <MemoryRouter initialEntries={[`/category${initialSearch}`]}>
      <Category />
    </MemoryRouter>,
    { client },
  );
  return { user, client };
};

// ─── Test suite ───────────────────────────────────────────────────────────────
describe('Category', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.clearAllTimers();
  });

  // ── Loading ─────────────────────────────────────────────────────────────────
  describe('loading', () => {
    it('shows a loading spinner while products are being fetched', async () => {
      // Never resolve so we stay in loading state
      getProducts.mockReturnValue(new Promise(() => { }));
      defaultMeta();

      renderCategory();

      // The spinner is rendered as a spinning div; the product count label shows "Loading..."
      expect(screen.getByText('Loading...')).toBeInTheDocument();

      // No product cards or empty/error states visible yet
      expect(screen.queryByText('No products found')).not.toBeInTheDocument();
      expect(screen.queryByText('Something went wrong')).not.toBeInTheDocument();
    });

    it('hides the loading state after the fetch resolves', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
      defaultMeta();

      renderCategory();

      await waitFor(() =>
        expect(screen.queryByText('Loading...')).not.toBeInTheDocument()
      );
    });
  });

  // ── Success render ──────────────────────────────────────────────────────────
  describe('success', () => {
    it('renders a list of products after a successful fetch', async () => {
      const products = [
        makeProduct({ id: 1, name: 'Alpha Widget', price: 199_900 }),
        makeProduct({ id: 2, slug: 'beta-gadget', name: 'Beta Gadget', price: 345_000 }),
      ];
      getProducts.mockResolvedValue(makeProductsResponse(products));
      defaultMeta();

      renderCategory();

      expect(await screen.findByText('Alpha Widget')).toBeInTheDocument();
      expect(screen.getByText('Beta Gadget')).toBeInTheDocument();
    });

    it('displays each product name as a link to its detail page', async () => {
      const product = makeProduct({ slug: 'cool-shoe', name: 'Cool Shoe' });
      getProducts.mockResolvedValue(makeProductsResponse([product]));
      defaultMeta();

      renderCategory();

      const link = await screen.findByRole('link', { name: 'Cool Shoe' });
      expect(link).toHaveAttribute('href', '/product/cool-shoe');
    });

    it('shows the formatted price for each product', async () => {
      getProducts.mockResolvedValue(
        makeProductsResponse([makeProduct({ price: 990_000 })])
      );
      defaultMeta();

      renderCategory();

      expect(await screen.findByText(formatToman(990_000))).toBeInTheDocument();
    });

    it('shows original (strike-through) price when a product is on sale', async () => {
      getProducts.mockResolvedValue(
        makeProductsResponse([
          makeProduct({ price: 599_900, original_price: 899_900 }),
        ])
      );
      defaultMeta();

      renderCategory();

      expect(await screen.findByText(formatToman(599_900))).toBeInTheDocument();
      expect(screen.getByText(formatToman(899_900))).toBeInTheDocument();
    });

    it('displays the total product count returned by the API', async () => {
      getProducts.mockResolvedValue(
        makeProductsResponse([makeProduct(), makeProduct({ id: 2 })], { count: 42 })
      );
      defaultMeta();

      renderCategory();

      expect(await screen.findByText('42 products found')).toBeInTheDocument();
    });

    it('shows singular "product" label when count is 1', async () => {
      getProducts.mockResolvedValue(
        makeProductsResponse([makeProduct()], { count: 1 })
      );
      defaultMeta();

      renderCategory();

      expect(await screen.findByText('1 product found')).toBeInTheDocument();
    });
  });

  // ── Empty state ─────────────────────────────────────────────────────────────
  describe('empty state', () => {
    it('shows an empty-state message when the API returns no products', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([]));
      defaultMeta();

      renderCategory();

      expect(await screen.findByText('No products found')).toBeInTheDocument();
      expect(
        screen.getByText(/try adjusting your filters/i)
      ).toBeInTheDocument();
    });

    it('shows a "Clear Filters" button in the empty state', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([]));
      defaultMeta();

      renderCategory();

      await screen.findByText('No products found');
      expect(
        screen.getByRole('button', { name: /clear filters/i })
      ).toBeInTheDocument();
    });

    it('re-fetches products (with cleared state) after clicking "Clear Filters" in the empty state', async () => {
      // First call: empty; second call: returns a product
      getProducts
        .mockResolvedValueOnce(makeProductsResponse([]))
        .mockResolvedValueOnce(makeProductsResponse([makeProduct()]));
      defaultMeta();

      const { user } = renderCategory();

      const clearBtn = await screen.findByRole('button', { name: /clear filters/i });
      await user.click(clearBtn);

      expect(await screen.findByText('Test Product')).toBeInTheDocument();
    });
  });

  // ── Error state ─────────────────────────────────────────────────────────────
  describe('error', () => {
    it('shows an error message when the API call rejects', async () => {
      getProducts.mockRejectedValue(new Error('Network Error'));
      defaultMeta();

      renderCategory();

      expect(await screen.findByText('Something went wrong')).toBeInTheDocument();
      expect(screen.getByText('Network Error')).toBeInTheDocument();
    });

    it('shows a "Try Again" button when an error occurs', async () => {
      getProducts.mockRejectedValue(new Error('Timeout'));
      defaultMeta();

      renderCategory();

      await screen.findByText('Something went wrong');
      expect(
        screen.getByRole('button', { name: /try again/i })
      ).toBeInTheDocument();
    });

    it('retries the fetch when "Try Again" is clicked and recovers on success', async () => {
      getProducts
        .mockRejectedValueOnce(new Error('Timeout'))
        .mockResolvedValueOnce(makeProductsResponse([makeProduct()]));
      defaultMeta();

      const { user } = renderCategory();

      const retryBtn = await screen.findByRole('button', { name: /try again/i });
      await user.click(retryBtn);

      expect(await screen.findByText('Test Product')).toBeInTheDocument();
      expect(screen.queryByText('Something went wrong')).not.toBeInTheDocument();
    });

    it('does not show product list or empty state when an error occurs', async () => {
      getProducts.mockRejectedValue(new Error('Server Error'));
      defaultMeta();

      renderCategory();

      await screen.findByText('Something went wrong');
      expect(screen.queryByText('No products found')).not.toBeInTheDocument();
    });
  });

  // ── Filtering ───────────────────────────────────────────────────────────────
  describe('filtering', () => {
    it('calls the API with the search query after user types in the search box', async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });

      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
      defaultMeta();

      const { user } = renderCategory();

      // Wait for the initial fetch to settle
      await screen.findByText('Test Product');
      getProducts.mockClear();
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct({ name: 'Searched Item' })]));

      const searchInput = screen.getByPlaceholderText(/search products/i);
      await user.type(searchInput, 'shoe');

      // Advance past the debounce timer
      vi.advanceTimersByTime(500);

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ search: 'shoe' })
        );
      });

      vi.useRealTimers();
    });

    it('calls the API with the selected category when user picks one from the sidebar', async () => {
      const categoryData = [{ id: 10, slug: 'shoes', name: 'Shoes', children: [] }];
      getCategories.mockResolvedValue({ data: categoryData });
      getBrands.mockResolvedValue(makeMetaResponse([]));
      getColors.mockResolvedValue(makeMetaResponse([]));
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));

      const { user } = renderCategory();

      await screen.findByText('Test Product');
      getProducts.mockClear();
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct({ name: 'Nike Runner' })]));

      const shoesBtn = await screen.findByRole('button', { name: 'Shoes' });
      await user.click(shoesBtn);

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ category: 'shoes' })
        );
      });
    });

    it('resets to page 1 when a category filter is applied', async () => {
      const categoryData = [{ id: 10, slug: 'shoes', name: 'Shoes', children: [] }];
      getCategories.mockResolvedValue({ data: categoryData });
      getBrands.mockResolvedValue(makeMetaResponse([]));
      getColors.mockResolvedValue(makeMetaResponse([]));
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));

      const { user } = renderCategory();

      await screen.findByText('Test Product');
      getProducts.mockClear();
      getProducts.mockResolvedValue(makeProductsResponse([]));

      const shoesBtn = await screen.findByRole('button', { name: 'Shoes' });
      await user.click(shoesBtn);

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ page: 1 })
        );
      });
    });

    it('calls the API with brand filter when user toggles a brand checkbox', async () => {
      const brandData = [{ id: 5, slug: 'nike', name: 'Nike' }];
      getCategories.mockResolvedValue(makeMetaResponse([]));
      getBrands.mockResolvedValue({ data: brandData });
      getColors.mockResolvedValue(makeMetaResponse([]));
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));

      const { user } = renderCategory();

      await screen.findByText('Test Product');
      getProducts.mockClear();
      getProducts.mockResolvedValue(makeProductsResponse([]));

      const nikeCheckbox = await screen.findByRole('checkbox', { name: /nike/i });
      await user.click(nikeCheckbox);

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ brand: 'nike' })
        );
      });
    });

    it('shows active filter chip when a brand is selected', async () => {
      const brandData = [{ id: 5, slug: 'nike', name: 'Nike' }];
      getCategories.mockResolvedValue(makeMetaResponse([]));
      getBrands.mockResolvedValue({ data: brandData });
      getColors.mockResolvedValue(makeMetaResponse([]));
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));

      const { user } = renderCategory();

      await screen.findByText('Test Product');

      const nikeCheckbox = await screen.findByRole('checkbox', { name: /nike/i });
      await user.click(nikeCheckbox);

      await screen.findByText(/brand: nike/i);
    });

    it('removes the filter chip and re-fetches when a chip close button is clicked', async () => {
      const brandData = [{ id: 5, slug: 'nike', name: 'Nike' }];
      getCategories.mockResolvedValue(makeMetaResponse([]));
      getBrands.mockResolvedValue({ data: brandData });
      getColors.mockResolvedValue(makeMetaResponse([]));
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));

      const { user } = renderCategory();

      await screen.findByText('Test Product');

      const nikeCheckbox = await screen.findByRole('checkbox', { name: /nike/i });
      await user.click(nikeCheckbox);

      const chip = await screen.findByText(/brand: nike/i);
      const chipContainer = chip.closest('span');
      const closeBtn = within(chipContainer).getByRole('button');

      getProducts.mockClear();
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
      await user.click(closeBtn);

      await waitFor(() => {
        expect(screen.queryByText(/brand: nike/i)).not.toBeInTheDocument();
      });
    });

    it('clears all active filters and re-fetches when "Clear All Filters" button is clicked', async () => {
      const brandData = [{ id: 5, slug: 'nike', name: 'Nike' }];
      getCategories.mockResolvedValue(makeMetaResponse([]));
      getBrands.mockResolvedValue({ data: brandData });
      getColors.mockResolvedValue(makeMetaResponse([]));
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));

      const { user } = renderCategory();

      await screen.findByText('Test Product');

      const nikeCheckbox = await screen.findByRole('checkbox', { name: /nike/i });
      await user.click(nikeCheckbox);
      await screen.findByText(/brand: nike/i);

      getProducts.mockClear();
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));

      // The sidebar "Clear All Filters" button
      const clearAllBtn = screen.getByRole('button', { name: /clear all filters/i });
      await user.click(clearAllBtn);

      await waitFor(() => {
        expect(screen.queryByText(/brand: nike/i)).not.toBeInTheDocument();
        // Called without a brand param
        expect(getProducts).toHaveBeenCalledWith(
          expect.not.objectContaining({ brand: expect.anything() })
        );
      });
    });

    it('reads the initial category filter from the URL search params', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
      defaultMeta();

      renderCategory('?category=shoes');

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ category: 'shoes' })
        );
      });
    });
  });

  // ── Sorting ─────────────────────────────────────────────────────────────────
  describe('sorting', () => {
    it('calls the API with the new ordering when the user changes the sort dropdown', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
      defaultMeta();

      const { user } = renderCategory();

      await screen.findByText('Test Product');

      getProducts.mockClear();
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct({ name: 'Cheap Item', price: 50_000 })]));

      const sortSelect = screen.getByText('Sort By').nextElementSibling;
      await user.selectOptions(sortSelect, 'price');

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ ordering: 'price' })
        );
      });
    });

    it('resets to page 1 when sort order changes', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()], { total_pages: 3 }));
      defaultMeta();

      const { user } = renderCategory();

      await screen.findByText('Test Product');

      getProducts.mockClear();
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));

      const sortSelect = screen.getAllByRole('combobox')[0];
      await user.selectOptions(sortSelect, '-price');

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ ordering: '-price', page: 1 })
        );
      });
    });

    it('renders all expected sort options in the dropdown', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([]));
      defaultMeta();

      renderCategory();

      const sortSelect = screen.getByText('Sort By').nextElementSibling;
      const options = within(sortSelect).getAllByRole('option');
      const optionValues = options.map((o) => o.value);

      expect(optionValues).toContain('-created_at');
      expect(optionValues).toContain('created_at');
      expect(optionValues).toContain('price');
      expect(optionValues).toContain('-price');
      expect(optionValues).toContain('-rating');
      expect(optionValues).toContain('name');
      expect(optionValues).toContain('-name');
    });

    it('uses the default "Newest First" ordering on initial render', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
      defaultMeta();

      renderCategory();

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ ordering: '-created_at' })
        );
      });
    });
  });

  // ── Pagination ───────────────────────────────────────────────────────────────
  describe('pagination', () => {
    const multiPageResponse = (page = 1) =>
      makeProductsResponse(
        [makeProduct({ id: page, name: `Product on page ${page}`, price: 100_000 })],
        { count: 30, total_pages: 3 }
      );

    it('does not render pagination controls when there is only one page', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()], { total_pages: 1 }));
      defaultMeta();

      renderCategory();

      await screen.findByText('Test Product');
      expect(screen.queryByRole('button', { name: /prev/i })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /next/i })).not.toBeInTheDocument();
    });

    it('renders Prev and Next buttons when there are multiple pages', async () => {
      getProducts.mockResolvedValue(multiPageResponse(1));
      defaultMeta();

      renderCategory();

      await screen.findByText('Product on page 1');
      expect(screen.getByRole('button', { name: /prev/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /next/i })).toBeInTheDocument();
    });

    it('disables the Prev button on the first page', async () => {
      getProducts.mockResolvedValue(multiPageResponse(1));
      defaultMeta();

      renderCategory();

      await screen.findByText('Product on page 1');
      expect(screen.getByRole('button', { name: /prev/i })).toBeDisabled();
    });

    it('fetches page 2 when the Next button is clicked', async () => {
      getProducts
        .mockResolvedValueOnce(multiPageResponse(1))
        .mockResolvedValueOnce(multiPageResponse(2));
      defaultMeta();

      const { user } = renderCategory();

      await screen.findByText('Product on page 1');
      const nextBtn = screen.getByRole('button', { name: /next/i });
      await user.click(nextBtn);

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ page: 2 })
        );
      });
    });

    it('fetches page 1 again when the Prev button is clicked from page 2', async () => {
      getProducts.mockImplementation((params) => {
        const requestedPage = params?.page || 1;
        return Promise.resolve(multiPageResponse(requestedPage));
      });
      defaultMeta();

      const { user } = renderCategory();

      await screen.findByText('Product on page 1');

      const nextBtn = screen.getByRole('button', { name: /next/i });
      await user.click(nextBtn);

      await screen.findByText('Product on page 2');

      getProducts.mockClear();

      const prevBtn = screen.getByRole('button', { name: /prev/i });
      await user.click(prevBtn);

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ page: 1 })
        );
      });
    });

    it('disables the Next button on the last page', async () => {
      getProducts
        .mockResolvedValueOnce(multiPageResponse(1))
        .mockResolvedValueOnce(multiPageResponse(2))
        .mockResolvedValueOnce(
          makeProductsResponse(
            [makeProduct({ id: 3, name: 'Product on page 3', price: 100_000 })],
            { count: 30, total_pages: 3 }
          )
        );
      defaultMeta();

      const { user } = renderCategory();

      await screen.findByText('Product on page 1');
      await user.click(screen.getByRole('button', { name: /next/i }));
      await screen.findByText('Product on page 2');
      await user.click(screen.getByRole('button', { name: /next/i }));
      await screen.findByText('Product on page 3');

      expect(screen.getByRole('button', { name: /next/i })).toBeDisabled();
    });

    it('fetches the correct page when a numbered page button is clicked', async () => {
      getProducts
        .mockResolvedValueOnce(multiPageResponse(1))
        .mockResolvedValueOnce(multiPageResponse(3));
      defaultMeta();

      const { user } = renderCategory();

      await screen.findByText('Product on page 1');

      getProducts.mockClear();
      getProducts.mockResolvedValueOnce(multiPageResponse(3));

      const page3Btn = screen.getByRole('button', { name: '3' });
      await user.click(page3Btn);

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ page: 3 })
        );
      });
    });

    it('passes the items-per-page value to the API', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
      defaultMeta();

      renderCategory();

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ page_size: 12 })
        );
      });
    });

    // it('re-fetches with updated page_size when the items-per-page selector changes', async () => {
    //   getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
    //   defaultMeta();

    //   const { user } = renderCategory();

    //   await screen.findByText('Test Product');
    //   getProducts.mockClear();
    //   getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));

    //   const perPageSelect = screen.getByRole('combobox', { name: /items per page/i });
    //   await user.selectOptions(perPageSelect, '24');

    //   await waitFor(() => {
    //     expect(getProducts).toHaveBeenCalledWith(
    //       expect.objectContaining({ page_size: 24 })
    //     );
    //   });
    // });
  });

  // ── Routing ──────────────────────────────────────────────────────────────────
  describe('routing', () => {
    it('renders correctly when mounted via MemoryRouter without any search params', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
      defaultMeta();

      renderCategory();

      expect(await screen.findByText('Product Category')).toBeInTheDocument();
    });

    it('reads the "search" query param from the URL on mount and passes it to the API', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
      defaultMeta();

      renderCategory('?search=sneaker');

      await waitFor(() => {
        expect(getProducts).toHaveBeenCalledWith(
          expect.objectContaining({ search: 'sneaker' })
        );
      });
    });

    it('renders product detail links with correct slugs', async () => {
      const products = [
        makeProduct({ id: 1, slug: 'alpha-shoe', name: 'Alpha Shoe' }),
        makeProduct({ id: 2, slug: 'beta-bag', name: 'Beta Bag' }),
      ];
      getProducts.mockResolvedValue(makeProductsResponse(products));
      defaultMeta();

      renderCategory();

      const alphaLink = await screen.findByRole('link', { name: 'Alpha Shoe' });
      const betaLink = screen.getByRole('link', { name: 'Beta Bag' });

      expect(alphaLink).toHaveAttribute('href', '/product/alpha-shoe');
      expect(betaLink).toHaveAttribute('href', '/product/beta-bag');
    });

    it('renders a breadcrumb Home link pointing to "/"', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([]));
      defaultMeta();

      renderCategory();

      const homeLink = await screen.findByRole('link', { name: /home/i });
      expect(homeLink).toHaveAttribute('href', '/');
    });
  });

  // ── Flash sale (Task 9.2.1.3) ───────────────────────────────────────────────
  describe('flash sale', () => {
    const saleProduct = (overrides = {}) =>
      makeProduct({
        id: 11,
        name: 'Vitamin C Serum',
        slug: 'vitamin-c-serum',
        price: 800_000,
        is_on_flash_sale: true,
        flash_sale_price: 600_000,
        flash_sale_original_price: 800_000,
        flash_sale_price_varies: false,
        flash_sale_discount_percent: '25.00',
        ...overrides,
      });

    const lastParams = () => getProducts.mock.calls.at(-1)[0];

    it('shows the badge, the discounted price and the struck-through original in grid view', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([saleProduct()]));
      renderCategory();

      expect(await screen.findByText('Vitamin C Serum')).toBeInTheDocument();
      expect(screen.getByText(/flash sale -25%/i)).toBeInTheDocument();
      expect(screen.getByText(formatToman(600_000))).toBeInTheDocument();
      expect(screen.getByText(formatToman(800_000)).tagName).toBe('DEL');
    });

    it('shows the same in list view', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([saleProduct()]));
      const { user } = renderCategory();
      await screen.findByText('Vitamin C Serum');

      await user.click(document.querySelector('.bi-list-ul').closest('button'));

      expect(screen.getByText(/flash sale -25%/i)).toBeInTheDocument();
      expect(screen.getByText(formatToman(600_000))).toBeInTheDocument();
      expect(screen.getByText(formatToman(800_000)).tagName).toBe('DEL');
    });

    it('labels a price range with "From"', async () => {
      getProducts.mockResolvedValue(
        makeProductsResponse([saleProduct({ flash_sale_price_varies: true })]),
      );
      renderCategory();
      await screen.findByText('Vitamin C Serum');
      expect(screen.getByText('From')).toBeInTheDocument();
    });

    it('leaves a product that is not on sale exactly as before', async () => {
      getProducts.mockResolvedValue(
        makeProductsResponse([makeProduct({ is_on_flash_sale: false, flash_sale_price: null })]),
      );
      renderCategory();
      await screen.findByText('Test Product');

      expect(screen.queryByText(/flash sale/i)).not.toBeInTheDocument();
      expect(screen.getByText(formatToman(499_900))).toBeInTheDocument();
      expect(document.querySelector('del')).toBeNull();
    });

    it('does not fall back to the plain price when the sale price is missing', async () => {
      getProducts.mockResolvedValue(
        makeProductsResponse([saleProduct({ flash_sale_price: null })]),
      );
      renderCategory();
      await screen.findByText('Vitamin C Serum');
      expect(screen.queryByText(/flash sale/i)).not.toBeInTheDocument();
    });

    it('sends ?flash_sale=<id> to the API and says so', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([saleProduct()]));
      renderCategory('?flash_sale=7');
      await screen.findByText('Vitamin C Serum');

      expect(lastParams()).toMatchObject({ flash_sale: '7' });
      expect(screen.getByRole('status')).toHaveTextContent(/showing flash sale products/i);
    });

    it('sends no flash_sale param and shows no notice otherwise', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
      renderCategory();
      await screen.findByText('Test Product');

      expect(lastParams()).not.toHaveProperty('flash_sale');
      expect(screen.queryByRole('status')).not.toBeInTheDocument();
    });

    it('"Show all products" drops the filter and re-fetches', async () => {
      getProducts.mockResolvedValue(makeProductsResponse([saleProduct()]));
      const { user } = renderCategory('?flash_sale=7');
      await screen.findByText('Vitamin C Serum');

      await user.click(screen.getByRole('button', { name: /show all products/i }));

      await waitFor(() => expect(lastParams()).not.toHaveProperty('flash_sale'));
      expect(screen.queryByRole('status')).not.toBeInTheDocument();
    });
  });

});

// ─── Numeral styles (Task 14.1.2.4) ───────────────────────────────────────────
// Ratings and review counts use Persian digits; the price beside them stays
// Western. Config: constants/numerals.js.
describe('Category — numeral styles', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('grid view: rating and review count are Persian, the price is Western', async () => {
    getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
    defaultMeta();
    renderCategory();

    expect(await screen.findByText('Test Product')).toBeInTheDocument();
    expect(screen.getByText('۴.۵')).toBeInTheDocument();
    expect(screen.getByText('(۱۰)')).toBeInTheDocument();
    expect(screen.queryByText('4.5')).not.toBeInTheDocument();
    expect(screen.queryByText('(10)')).not.toBeInTheDocument();
    expect(screen.getByText(formatToman(499_900))).toBeInTheDocument();
    expect(formatToman(499_900)).not.toMatch(/[۰-۹]/);
  });

  it('list view: the same conversion, including the "(N reviews)" label', async () => {
    getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
    defaultMeta();
    const { user } = renderCategory();
    await screen.findByText('Test Product');

    await user.click(document.querySelector('.bi-list-ul').closest('button'));

    expect(screen.getByText('۴.۵')).toBeInTheDocument();
    expect(screen.getByText('(۱۰ reviews)')).toBeInTheDocument();
    expect(screen.getByText(formatToman(499_900))).toBeInTheDocument();
  });
});

// ─── Page <title> / <meta description> (Task 15.1.1.2) ─────────────────────────

const FA_CATEGORIES = [
  {
    id: 1,
    name: 'مراقبت پوست',
    slug: 'skincare',
    children: [{ id: 2, name: 'سرم', slug: 'serum' }],
  },
  { id: 3, name: 'آرایش', slug: 'makeup', children: [] },
];

const renderCategoryWithSeo = (initialSearch = '') =>
  render(
    <WithSeo>
      <MemoryRouter initialEntries={[`/category${initialSearch}`]}>
        <Category />
      </MemoryRouter>
    </WithSeo>,
  );

describe('Category page title and description', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
    getCategories.mockResolvedValue(makeMetaResponse(FA_CATEGORIES));
    getBrands.mockResolvedValue(makeMetaResponse([]));
    getColors.mockResolvedValue(makeMetaResponse([]));
  });

  it('reflects the viewed category name (Persian) in the <title>', async () => {
    renderCategoryWithSeo('?category=skincare');

    await waitFor(() => expect(document.title).toBe(`مراقبت پوست | ${STORE_NAME}`));
    await waitFor(() => expect(headDescriptions()).toHaveLength(1));
    expect(headDescriptions()[0].getAttribute('content')).toContain('مراقبت پوست');
    expect(headTitles()).toHaveLength(1);
  });

  it('resolves a SUBcategory slug to its name too', async () => {
    renderCategoryWithSeo('?category=serum');
    await waitFor(() => expect(document.title).toBe(`سرم | ${STORE_NAME}`));
  });

  it('shows the all-products title when no category is selected', async () => {
    renderCategoryWithSeo();
    await waitFor(() => expect(document.title).toBe(`همه محصولات | ${STORE_NAME}`));
  });

  it('reflects a search term typed into the listing', async () => {
    renderCategoryWithSeo('?search=' + encodeURIComponent('سرم'));
    await waitFor(() => expect(document.title).toBe(`نتایج جستجو برای «سرم» | ${STORE_NAME}`));
  });

  it('keeps the sitewide default (never the raw slug) while the category list is still loading', async () => {
    getCategories.mockReturnValue(new Promise(() => { }));
    renderCategoryWithSeo('?category=skincare');

    await waitFor(() => expect(document.title).toBe(DEFAULT_TITLE));
    expect(document.head.textContent).not.toMatch(/skincare|undefined|null/);
    expect(headTitles()).toHaveLength(1);
  });

  it('keeps the sitewide default for an unknown category slug', async () => {
    renderCategoryWithSeo('?category=does-not-exist');

    await waitFor(() => expect(screen.queryByText('Loading...')).not.toBeInTheDocument());
    expect(document.title).toBe(DEFAULT_TITLE);
    expect(document.title).not.toContain('does-not-exist');
  });
});

// ─── Open Graph tags (Task 15.1.3) ──────────────────────────────────────────────

describe('Category page Open Graph tags', () => {
  const ORIGIN = 'https://shop.example';
  let restoreLocation;
  beforeEach(() => {
    vi.clearAllMocks();
    restoreLocation = stubLocationOrigin(ORIGIN);
    getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
    getCategories.mockResolvedValue(makeMetaResponse(FA_CATEGORIES));
    getBrands.mockResolvedValue(makeMetaResponse([]));
    getColors.mockResolvedValue(makeMetaResponse([]));
  });
  afterEach(() => restoreLocation());

  const first = (property) => headMeta(property)[0];

  it('describes a category listing as a website page named after the viewed category', async () => {
    renderCategoryWithSeo('?category=skincare');

    await waitFor(() => expect(first('og:title')).toBe('مراقبت پوست'));
    expect(first('og:type')).toBe('website');
    expect(first('og:site_name')).toBe('Chiz');
    expect(first('og:locale')).toBe('fa_IR');
    await waitFor(() => expect(headDescriptions()).toHaveLength(1));
    expect(first('og:description')).toBe(headDescriptions()[0].getAttribute('content'));
    expect(first('og:description')).toContain('مراقبت پوست');
  });

  it('carries no product-specific tags, and uses the branded default image', async () => {
    renderCategoryWithSeo('?category=skincare');

    await waitFor(() => expect(first('og:title')).toBe('مراقبت پوست'));
    expect(headOgProperties().filter((p) => p.startsWith('product:'))).toEqual([]);
    expect(headMeta('og:image')).toEqual([`${ORIGIN}/og-default.jpg`]);
  });

  it('has each og:* property exactly once', async () => {
    renderCategoryWithSeo('?category=skincare');

    await waitFor(() => expect(first('og:title')).toBe('مراقبت پوست'));
    const props = headOgProperties();
    expect(props.filter((p, i) => props.indexOf(p) !== i)).toEqual([]);
  });

  it('names the all-products listing, and a search, sensibly', async () => {
    const { unmount } = renderCategoryWithSeo();
    await waitFor(() => expect(first('og:title')).toBe('همه محصولات'));
    unmount();

    renderCategoryWithSeo('?search=' + encodeURIComponent('سرم'));
    await waitFor(() => expect(first('og:title')).toBe('نتایج جستجو برای «سرم»'));
  });

  it('keeps the sitewide Open Graph defaults (never the raw slug) while the category list loads', async () => {
    getCategories.mockReturnValue(new Promise(() => { }));
    renderCategoryWithSeo('?category=skincare');

    await waitFor(() => expect(first('og:title')).toBe(DEFAULT_TITLE));
    expect(first('og:type')).toBe('website');
    // The raw slug must not leak into any human-facing text. (It IS in the canonical URL, which
    // is built from the address alone and so is right even before category names have loaded.)
    expect(document.title).not.toMatch(/skincare/);
    for (const property of ['og:title', 'og:description']) {
      expect(first(property)).not.toMatch(/skincare/);
    }
  });
});

// ─── Canonical link and robots (Task 15.1.4) ────────────────────────────────────
// The category is a QUERY param (/category?category=<slug>) here, so the canonical has to be built
// deliberately: a path-only canonical would merge every category into plain /category.

describe('Category page canonical link and robots', () => {
  const ORIGIN = 'https://shop.example';
  const BASE = `${ORIGIN}/category?category=skincare`;
  let restoreLocation;
  beforeEach(() => {
    vi.clearAllMocks();
    restoreLocation = stubLocationOrigin(ORIGIN);
    getProducts.mockResolvedValue(makeProductsResponse([makeProduct()]));
    getCategories.mockResolvedValue(makeMetaResponse(FA_CATEGORIES));
    getBrands.mockResolvedValue(makeMetaResponse([]));
    getColors.mockResolvedValue(makeMetaResponse([]));
  });
  afterEach(() => restoreLocation());

  const canonicalFor = async (query) => {
    const { unmount } = renderCategoryWithSeo(query);
    await waitFor(() => expect(headCanonicals()).toHaveLength(1));
    const href = headCanonicals()[0];
    unmount();
    await waitFor(() => expect(headCanonicals()).toHaveLength(0));
    return href;
  };

  it('points a category at its own base URL, keeping the category slug', async () => {
    expect(await canonicalFor('?category=skincare')).toBe(BASE);
  });

  it('gives different categories different canonicals (never all merged into /category)', async () => {
    const skincare = await canonicalFor('?category=skincare');
    const makeup = await canonicalFor('?category=makeup');
    expect(skincare).not.toBe(makeup);
    expect(skincare).not.toBe(`${ORIGIN}/category`);
  });

  it('is the bare /category URL when no category is selected', async () => {
    expect(await canonicalFor('')).toBe(`${ORIGIN}/category`);
  });

  it('EXCLUDES filter, sort, page-size and flash-sale parameters', async () => {
    const filtered =
      '?category=skincare&brand=acme,zen&color=red&min_price=100000&max_price=900000' +
      '&skin_type=oily&ordering=price&page_size=24&flash_sale=3&utm_source=ad';
    expect(await canonicalFor(filtered)).toBe(BASE);
  });

  it('does not depend on the ORDER of the query parameters', async () => {
    const a = await canonicalFor('?category=skincare&ordering=price&brand=acme&page=2');
    const b = await canonicalFor('?page=2&brand=acme&ordering=price&category=skincare');
    expect(a).toBe(b);
    expect(a).toBe(`${BASE}&page=2`);
  });

  it('SELF-canonicalizes a paginated page (page 2+) instead of pointing at page 1', async () => {
    expect(await canonicalFor('?category=skincare&page=2')).toBe(`${BASE}&page=2`);
    expect(await canonicalFor('?category=skincare&page=5')).toBe(`${BASE}&page=5`);
    expect(await canonicalFor('?page=2')).toBe(`${ORIGIN}/category?page=2`);
  });

  it('treats page 1 (or a junk page) as the base page, with no page parameter', async () => {
    expect(await canonicalFor('?category=skincare&page=1')).toBe(BASE);
    expect(await canonicalFor('?category=skincare&page=abc')).toBe(BASE);
  });

  it('keeps the page number on a filtered, paginated view but still drops the filters', async () => {
    expect(await canonicalFor('?category=skincare&brand=acme&ordering=price&page=2')).toBe(
      `${BASE}&page=2`,
    );
  });

  it('percent-encodes a Persian category slug', async () => {
    const slug = 'مراقبت-پوست';
    expect(await canonicalFor(`?category=${encodeURIComponent(slug)}`)).toBe(
      `${ORIGIN}/category?category=${encodeURIComponent(slug)}`,
    );
  });

  it('is right from the first render, before the category list has loaded', async () => {
    getCategories.mockReturnValue(new Promise(() => { }));
    renderCategoryWithSeo('?category=skincare&brand=acme');

    await waitFor(() => expect(headCanonicals()).toEqual([BASE]));
    expect(document.title).toBe(DEFAULT_TITLE); // the title still waits for the category name
  });

  it('is indexable: no robots meta on a normal listing', async () => {
    renderCategoryWithSeo('?category=skincare');
    await waitFor(() => expect(headCanonicals()).toHaveLength(1));
    expect(headRobots()).toEqual([]);
  });

  it('names the category’s canonical URL in hreflang, not just the path (/category)', async () => {
    renderCategoryWithSeo('?category=skincare&brand=acme&ordering=price&page=2');

    await waitFor(() => expect(headHreflangs()).toHaveLength(2));
    expect(headHreflangs()).toEqual([
      { hreflang: 'fa-ir', href: `${BASE}&page=2` },
      { hreflang: 'x-default', href: `${BASE}&page=2` },
    ]);
    expect(headCanonicals()).toEqual([`${BASE}&page=2`]); // the same URL as the canonical
  });

  it('treats a free-text search as an internal search view: noindex, follow, and NO canonical', async () => {
    renderCategoryWithSeo('?category=skincare&search=' + encodeURIComponent('سرم'));

    await waitFor(() => expect(headRobots()).toEqual(['noindex, follow']));
    expect(headCanonicals()).toEqual([]); // noindex + a canonical to ANOTHER url is a conflicting signal
    expect(headHreflangs()).toEqual([]); // no canonical, so nothing to self-reference
  });
});

