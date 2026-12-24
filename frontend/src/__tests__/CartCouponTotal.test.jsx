// The real Cart page on the real CartProvider: applying a coupon changes the DISPLAYED total
// through query invalidation alone (the page calls no refetch of its own).
import { describe, it, expect, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../services/api', () => ({
  isAuthenticated: () => true,
  getCart: vi.fn(),
  addToCart: vi.fn(),
  updateCartItem: vi.fn(),
  removeCartItem: vi.fn(),
  clearCart: vi.fn(),
  applyCoupon: vi.fn(),
  removeCoupon: vi.fn(),
}));

import Cart from '../pages/Cart';
import { CartProvider } from '../context/CartContext';
import { getCart, applyCoupon } from '../services/api';
import { WithSeo } from './seoTestUtils';

const cart = (extra = {}) => ({
  data: {
    subtotal: 1_000_000,
    total_items: 1,
    items: [{
      id: 1, quantity: 1, unit_price: 1_000_000, subtotal: 1_000_000,
      product: { name: 'Rose Serum', slug: 'rose', price: 1_000_000, stock: 5 },
    }],
    ...extra,
  },
});

describe('Cart page: coupon total', () => {
  it('updates the displayed total after a coupon is applied', async () => {
    getCart.mockResolvedValue(cart());
    applyCoupon.mockResolvedValue({ data: {} });
    const user = userEvent.setup();
    render(
      <WithSeo><MemoryRouter><CartProvider><Cart /></CartProvider></MemoryRouter></WithSeo>,
    );
    await screen.findByText('Rose Serum');
    // Read the rial amount back out of the "Total" row (shown as Toman).
    const shownToman = () => Number(
      screen.getByText('Total', { selector: 'span.text-lg' })
        .parentElement.textContent.replace(/\D/g, ''),
    );
    const before = shownToman();
    const calls = getCart.mock.calls.length;

    getCart.mockResolvedValue(cart({ coupon_code: 'SAVE', coupon_discount: 123_450, coupon_error: null }));
    await user.type(screen.getByPlaceholderText(/coupon/i), 'SAVE');
    await user.click(screen.getByRole('button', { name: /apply/i }));

    await screen.findByText('Coupon (SAVE)', { exact: false });
    // 123,450 rial off = 12,345 toman.
    await waitFor(() => expect(shownToman()).toBe(before - 12_345));
    expect(getCart).toHaveBeenCalledTimes(calls + 1);
  });
});
