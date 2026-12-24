import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, act, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { CartProvider, useCart } from '../context/CartContext';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { queryKeys } from '../queries/queryKeys';
import { renderWithQuery } from './queryTestUtils';

// ─── Mock the entire api service module ───────────────────────────────────────
// isAuthenticated is kept in the mock (even though CartContext no longer
// imports it — Task 5.1.1.4 removed all auth gating) specifically so the
// "ignored regardless of auth state" tests below can prove the OLD signal
// has no effect anymore, per this task's acceptance criteria.
vi.mock('../services/api', () => ({
  isAuthenticated: vi.fn(),
  getCart: vi.fn(),
  addToCart: vi.fn(),
  updateCartItem: vi.fn(),
  removeCartItem: vi.fn(),
  clearCart: vi.fn(),
  applyCoupon: vi.fn(),
  removeCoupon: vi.fn(),
  authAPI: { login: vi.fn(), logout: vi.fn(), getUser: vi.fn() },
  setTokens: vi.fn(),
  clearTokens: vi.fn(),
}));

import {
  isAuthenticated,
  getCart,
  addToCart,
  updateCartItem,
  removeCartItem,
  clearCart,
  applyCoupon,
  removeCoupon,
  authAPI,
} from '../services/api';

// ─── Helpers ──────────────────────────────────────────────────────────────────

/** Minimal cart object returned by the API */
const makeCart = (overrides = {}) => ({
  id: 1,
  total_items: 2,
  total_price: 499_800,
  items: [
    { id: 10, variant_id: 501, quantity: 1, price: 249_900 },
    { id: 11, variant_id: 502, quantity: 1, price: 249_900 },
  ],
  ...overrides,
});

/** An empty (but valid) cart, matching what an anonymous session gets. */
const makeEmptyCart = () => makeCart({ total_items: 0, items: [] });

const renderWithCart = (ui) => renderWithQuery(<CartProvider>{ui}</CartProvider>);

const TestConsumer = ({ variantId = 501, itemId = 10, quantity = 3 }) => {
  const {
    cart,
    cartCount,
    loading,
    error,
    revalidateCart,
    addToCart,
    updateItem,
    removeItem,
    clearCart,
  } = useCart();

  return (
    <div>
      <span data-testid="cart-count">{cartCount}</span>
      <span data-testid="loading">{String(loading)}</span>
      <span data-testid="error">{error ?? 'null'}</span>
      <span data-testid="cart">{cart ? JSON.stringify(cart) : 'null'}</span>

      <button onClick={() => revalidateCart()}>retry</button>
      <button onClick={() => addToCart(variantId, quantity)}>addToCart</button>
      <button onClick={() => updateItem(itemId, quantity)}>updateItem</button>
      <button onClick={() => removeItem(itemId)}>removeItem</button>
      <button onClick={() => clearCart()}>clearCart</button>
    </div>
  );
};

beforeEach(() => {
  vi.clearAllMocks();
  // Default: resolve to an empty cart, matching a fresh anonymous session's
  // response — most tests don't care about this and just need SOMETHING
  // valid so the unconditional mount fetch doesn't crash on undefined.
  getCart.mockResolvedValue({ data: makeEmptyCart() });
});

// ═════════════════════════════════════════════════════════════════════════════
// 1. PROVIDER — initial state / unconditional fetch on mount
// ═════════════════════════════════════════════════════════════════════════════
describe('CartProvider — fetches unconditionally on mount', () => {
  it('calls getCart on mount regardless of auth state (anonymous)', async () => {
    isAuthenticated.mockReturnValue(false);
    renderWithCart(<TestConsumer />);

    await waitFor(() => expect(getCart).toHaveBeenCalledTimes(1));
  });

  it('calls getCart on mount regardless of auth state (authenticated)', async () => {
    isAuthenticated.mockReturnValue(true);
    renderWithCart(<TestConsumer />);

    await waitFor(() => expect(getCart).toHaveBeenCalledTimes(1));
  });

  it('populates cart state from an anonymous session cart', async () => {
    isAuthenticated.mockReturnValue(false);
    const cart = makeCart({ total_items: 2 });
    getCart.mockResolvedValueOnce({ data: cart });

    renderWithCart(<TestConsumer />);

    await waitFor(() => {
      expect(screen.getByTestId('cart-count').textContent).toBe('2');
    });
    expect(screen.getByTestId('cart').textContent).toContain('"id":1');
  });

  it('sets loading=true while fetching and loading=false after', async () => {
    let resolveCart;
    getCart.mockReturnValueOnce(
      new Promise((res) => { resolveCart = () => res({ data: makeEmptyCart() }); })
    );

    renderWithCart(<TestConsumer />);

    expect(screen.getByTestId('loading').textContent).toBe('true');

    await act(async () => { resolveCart(); });

    await waitFor(() => expect(screen.getByTestId('loading').textContent).toBe('false'));
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// 2. fetchCart
// ═════════════════════════════════════════════════════════════════════════════
describe('cart query', () => {
  it('sets cart from API response on success', async () => {
    const cart = makeCart({ total_items: 5 });
    getCart.mockResolvedValue({ data: cart });

    renderWithCart(<TestConsumer />);

    await waitFor(() => {
      expect(screen.getByTestId('cart-count').textContent).toBe('5');
    });
  });

  it('suppresses error and does not set error state on 401', async () => {
    const err = { response: { status: 401 } };
    getCart.mockRejectedValueOnce(err);

    renderWithCart(<TestConsumer />);

    await waitFor(() => {
      expect(screen.getByTestId('loading').textContent).toBe('false');
    });
    expect(screen.getByTestId('error').textContent).toBe('null');
  });

  it('sets error state on non-401 API failure', async () => {
    const err = { response: { status: 500 } };
    getCart.mockRejectedValueOnce(err);

    renderWithCart(<TestConsumer />);

    await waitFor(() => {
      expect(screen.getByTestId('error').textContent).toBe('Failed to load cart.');
    });
  });

  it('clears previous error on a successful re-fetch', async () => {
    getCart
      .mockRejectedValueOnce({ response: { status: 500 } })
      .mockResolvedValueOnce({ data: makeCart() });

    renderWithCart(<TestConsumer />);

    await waitFor(() => {
      expect(screen.getByTestId('error').textContent).toBe('Failed to load cart.');
    });

    await act(async () => {
      userEvent.click(screen.getByText('retry'));
    });

    await waitFor(() => {
      expect(screen.getByTestId('error').textContent).toBe('null');
    });
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// 3. Auth transitions (AuthContext resets the query) and other tabs
// ═════════════════════════════════════════════════════════════════════════════
const cartOf = (n) => ({ data: makeCart({ total_items: n }) });

const renderWithAuth = async () => {
  const probe = {};
  const Probe = () => {
    probe.auth = useAuth();
    return <span data-testid="count">{useCart().cartCount}</span>;
  };
  const view = renderWithQuery(<AuthProvider><CartProvider><Probe /></CartProvider></AuthProvider>);
  await waitFor(() => expect(getCart).toHaveBeenCalledTimes(1));
  return { probe, ...view };
};

const expectCount = (n) =>
  waitFor(() => expect(screen.getByTestId('count').textContent).toBe(String(n)));

describe('auth transitions', () => {
  beforeEach(() => {
    authAPI.login.mockResolvedValue({ data: { access: 'a', refresh: 'r' } });
    authAPI.getUser.mockResolvedValue({ data: { id: 1 } });
  });

  it('login refetches and shows the merged cart', async () => {
    getCart.mockResolvedValueOnce(cartOf(1)).mockResolvedValue(cartOf(4));
    const { probe } = await renderWithAuth();
    await expectCount(1);
    await act(async () => { await probe.auth.login({}); });
    await expectCount(4);
    expect(getCart).toHaveBeenCalledTimes(2);
  });

  it('logout drops the old cart at once, even if the refetch fails, and drops cached orders', async () => {
    getCart.mockResolvedValueOnce(cartOf(4)).mockRejectedValue(new Error('offline'));
    const { probe, client } = await renderWithAuth();
    await expectCount(4);
    client.setQueryData(queryKeys.orders.detail(7), { id: 7 });
    await act(async () => { await probe.auth.logout(); });
    await expectCount(0);
    expect(client.getQueryData(queryKeys.orders.detail(7))).toBeUndefined();
  });

  it('a pre-login request still in flight cannot overwrite the merged cart', async () => {
    let finishGuest;
    getCart
      .mockReturnValueOnce(new Promise((res) => { finishGuest = () => res(cartOf(1)); }))
      .mockResolvedValue(cartOf(4));
    const { probe } = await renderWithAuth();
    await act(async () => { await probe.auth.login({}); });
    await expectCount(4);
    await act(async () => { finishGuest(); });
    expect(screen.getByTestId('count').textContent).toBe('4');
  });

  it('no longer refetches on the auth-change event itself (no double request)', async () => {
    await renderWithAuth();
    await act(async () => { window.dispatchEvent(new Event('auth-change')); });
    expect(getCart).toHaveBeenCalledTimes(1);
  });
});

describe('storage events from another tab', () => {
  const fire = (init) => act(async () => { window.dispatchEvent(new StorageEvent('storage', init)); });

  it.each([
    ['login', { key: 'access_token', oldValue: null, newValue: 'a' }],
    ['logout', { key: 'access_token', oldValue: 'a', newValue: null }],
    ['token refresh', { key: 'access_token', oldValue: 'a', newValue: 'b' }],
  ])('refetches on %s', async (_label, init) => {
    renderWithCart(<TestConsumer />);
    await waitFor(() => expect(screen.getByTestId('loading').textContent).toBe('false'));
    await fire(init);
    await waitFor(() => expect(getCart).toHaveBeenCalledTimes(2));
  });

  it('ignores unrelated keys and removes its listener on unmount', async () => {
    const { unmount } = renderWithCart(<TestConsumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalledTimes(1));
    await fire({ key: 'theme', newValue: 'dark' });
    unmount();
    await fire({ key: 'access_token', oldValue: null, newValue: 'a' });
    expect(getCart).toHaveBeenCalledTimes(1);
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// 4. addToCart — no auth gate (Task 5.1.1.4)
// ═════════════════════════════════════════════════════════════════════════════
describe('addToCart', () => {
  it('calls the API and succeeds even when isAuthenticated() reports false', async () => {
    // The old code short-circuited here and redirected to /login without
    // ever calling the API. Proving isAuthenticated() is now IGNORED is
    // the core regression test for this task.
    isAuthenticated.mockReturnValue(false);
    const updatedCart = makeCart({ total_items: 1 });
    addToCart.mockResolvedValueOnce({ data: updatedCart });

    let result;
    let capturedHref = 'unchanged';
    Object.defineProperty(window, 'location', {
      value: {
        ...window.location,
        set href(val) { capturedHref = val; },
        get href() { return capturedHref; },
      },
      writable: true,
    });

    const Consumer = () => {
      const { addToCart } = useCart();
      return (
        <button onClick={async () => { result = await addToCart(501, 1); }}>
          add
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await act(async () => { userEvent.click(screen.getByText('add')); });

    await waitFor(() => {
      expect(result).toEqual({ success: true, message: 'Item added to cart!' });
    });
    expect(addToCart).toHaveBeenCalledWith(501, 1);
    // No redirect happened.
    expect(capturedHref).toBe('unchanged');
  });

  it('updates cart and returns success on a successful API call', async () => {
    const updatedCart = makeCart({ total_items: 3 });
    addToCart.mockResolvedValueOnce({ data: updatedCart });

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.addToCart(501, 1); }}>
          add
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('add')); });

    await waitFor(() => {
      expect(result).toEqual({ success: true, message: 'Item added to cart!' });
    });
    expect(addToCart).toHaveBeenCalledWith(501, 1);
    await waitFor(() => expect(getCart).toHaveBeenCalledTimes(2));
  });

  it('returns failure with variant_id error message from API', async () => {
    addToCart.mockRejectedValueOnce({
      response: { data: { variant_id: 'Invalid variant.' } },
    });

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.addToCart(9999); }}>
          add
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('add')); });

    await waitFor(() => {
      expect(result).toEqual({ success: false, message: 'Invalid variant.' });
    });
  });

  it('returns failure with quantity error message from API', async () => {
    addToCart.mockRejectedValueOnce({
      response: { data: { quantity: 'Quantity must be at least 1.' } },
    });

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.addToCart(501, 0); }}>
          add
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('add')); });

    await waitFor(() => {
      expect(result).toEqual({
        success: false,
        message: 'Quantity must be at least 1.',
      });
    });
  });

  it('returns failure with detail message from API', async () => {
    addToCart.mockRejectedValueOnce({
      response: { data: { detail: 'Out of stock.' } },
    });

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.addToCart(501); }}>
          add
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('add')); });

    await waitFor(() => {
      expect(result).toEqual({ success: false, message: 'Out of stock.' });
    });
  });

  it('falls back to generic message when API error has no known field', async () => {
    addToCart.mockRejectedValueOnce({ response: { data: {} } });

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.addToCart(501); }}>
          add
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('add')); });

    await waitFor(() => {
      expect(result).toEqual({
        success: false,
        message: 'Failed to add item to cart.',
      });
    });
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// 5. updateItem
// ═════════════════════════════════════════════════════════════════════════════
describe('updateItem', () => {
  it('updates cart state and returns success', async () => {
    const updatedCart = makeCart({ total_items: 4 });
    updateCartItem.mockResolvedValueOnce({ data: updatedCart });

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.updateItem(10, 4); }}>
          update
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('update')); });

    await waitFor(() => {
      expect(result).toEqual({ success: true });
    });
    expect(updateCartItem).toHaveBeenCalledWith(10, 4);
    await waitFor(() => expect(getCart).toHaveBeenCalledTimes(2));
  });

  it('returns failure with quantity error from API', async () => {
    updateCartItem.mockRejectedValueOnce({
      response: { data: { quantity: 'Invalid quantity.' } },
    });

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.updateItem(10, -1); }}>
          update
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('update')); });

    await waitFor(() => {
      expect(result).toEqual({ success: false, message: 'Invalid quantity.' });
    });
  });

  it('returns generic failure message when API error has no quantity field', async () => {
    updateCartItem.mockRejectedValueOnce({ response: { data: {} } });

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.updateItem(10, 0); }}>
          update
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('update')); });

    await waitFor(() => {
      expect(result).toEqual({ success: false, message: 'Failed to update quantity.' });
    });
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// 6. removeItem
// ═════════════════════════════════════════════════════════════════════════════
describe('removeItem', () => {
  it('updates cart state and returns success', async () => {
    const updatedCart = makeCart({ total_items: 1, items: [makeCart().items[1]] });
    removeCartItem.mockResolvedValueOnce({ data: updatedCart });

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.removeItem(10); }}>
          remove
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('remove')); });

    await waitFor(() => {
      expect(result).toEqual({ success: true });
    });
    expect(removeCartItem).toHaveBeenCalledWith(10);
    await waitFor(() => expect(getCart).toHaveBeenCalledTimes(2));
  });

  it('returns failure message on API error', async () => {
    removeCartItem.mockRejectedValueOnce(new Error('Network Error'));

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.removeItem(10); }}>
          remove
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('remove')); });

    await waitFor(() => {
      expect(result).toEqual({ success: false, message: 'Failed to remove item.' });
    });
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// 7. clearCart
// ═════════════════════════════════════════════════════════════════════════════
describe('clearCart', () => {
  it('clears cart state and returns success', async () => {
    const emptyCart = makeCart({ total_items: 0, items: [] });
    clearCart.mockResolvedValueOnce({ data: emptyCart });

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.clearCart(); }}>
          clear
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('clear')); });

    await waitFor(() => {
      expect(result).toEqual({ success: true });
    });
    expect(clearCart).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(getCart).toHaveBeenCalledTimes(2));
  });

  it('returns failure message on API error', async () => {
    clearCart.mockRejectedValueOnce(new Error('Network Error'));

    let result;
    const Consumer = () => {
      const ctx = useCart();
      return (
        <button onClick={async () => { result = await ctx.clearCart(); }}>
          clear
        </button>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(getCart).toHaveBeenCalled());

    await act(async () => { userEvent.click(screen.getByText('clear')); });

    await waitFor(() => {
      expect(result).toEqual({ success: false, message: 'Failed to clear cart.' });
    });
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// 8. cartCount derived value
// ═════════════════════════════════════════════════════════════════════════════
describe('cartCount', () => {
  it('returns 0 when the cart fetch fails (cart stays null)', async () => {
    getCart.mockRejectedValueOnce({ response: { status: 500 } });
    renderWithCart(<TestConsumer />);

    await waitFor(() => {
      expect(screen.getByTestId('loading').textContent).toBe('false');
    });
    expect(screen.getByTestId('cart-count').textContent).toBe('0');
  });

  it('reflects total_items from the cart object', async () => {
    getCart.mockResolvedValueOnce({ data: makeCart({ total_items: 7 }) });

    renderWithCart(<TestConsumer />);

    await waitFor(() => {
      expect(screen.getByTestId('cart-count').textContent).toBe('7');
    });
  });

  it('updates after addToCart changes the cart', async () => {
    getCart
      .mockResolvedValueOnce({ data: makeCart({ total_items: 2 }) })
      .mockResolvedValue({ data: makeCart({ total_items: 3 }) });
    addToCart.mockResolvedValueOnce({ data: makeCart({ total_items: 3 }) });

    const Consumer = () => {
      const ctx = useCart();
      return (
        <div>
          <span data-testid="count">{ctx.cartCount}</span>
          <button onClick={() => ctx.addToCart(501, 1)}>add</button>
        </div>
      );
    };

    renderWithCart(<Consumer />);
    await waitFor(() => expect(screen.getByTestId('count').textContent).toBe('2'));

    await act(async () => { userEvent.click(screen.getByText('add')); });

    await waitFor(() => expect(screen.getByTestId('count').textContent).toBe('3'));
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// 9. useCart hook — usage outside provider
// ═════════════════════════════════════════════════════════════════════════════
describe('useCart hook', () => {
  it('throws a descriptive error when used outside of CartProvider', () => {
    const BrokenConsumer = () => {
      useCart();
      return null;
    };

    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => { });

    expect(() => render(<BrokenConsumer />)).toThrowError(
      'useCart must be used inside <CartProvider>'
    );

    consoleError.mockRestore();
  });
});

// ═════════════════════════════════════════════════════════════════════════════
// COUPONS — applyCoupon / removeCoupon / refreshCart (Task 9.1.1.9)
// ═════════════════════════════════════════════════════════════════════════════

/**
 * Renders the provider with a probe that exposes the live context value plus
 * the bits of state these tests assert on.
 */
const setupProbe = async () => {
  const probe = { ctx: null };
  const Probe = () => {
    const ctx = useCart();
    probe.ctx = ctx;
    return (
      <div>
        <span data-testid="loading">{String(ctx.loading)}</span>
        <span data-testid="error">{ctx.error ?? 'null'}</span>
        <span data-testid="coupon">{ctx.cart?.coupon_code ?? 'none'}</span>
        <span data-testid="discount">{ctx.cart?.coupon_discount ?? 'none'}</span>
      </div>
    );
  };
  renderWithCart(<Probe />);
  await waitFor(() => expect(getCart).toHaveBeenCalledTimes(1));
  await waitFor(() => expect(screen.getByTestId('loading').textContent).toBe('false'));
  return probe;
};

const cartWithCoupon = (code, discount) =>
  makeCart({ coupon_code: code, coupon_discount: discount, coupon_error: null });

describe('applyCoupon', () => {
  it('posts the code, re-fetches the cart, and exposes the recomputed coupon fields', async () => {
    const probe = await setupProbe();
    applyCoupon.mockResolvedValueOnce({ data: { code: 'SUMMER20', discount_amount: 100_000 } });
    getCart.mockResolvedValueOnce({ data: cartWithCoupon('SUMMER20', 100_000) });

    let result;
    await act(async () => { result = await probe.ctx.applyCoupon('SUMMER20'); });

    expect(applyCoupon).toHaveBeenCalledWith('SUMMER20');
    expect(result).toEqual({ success: true });
    expect(getCart).toHaveBeenCalledTimes(2); // mount + refresh
    await waitFor(() => expect(screen.getByTestId('coupon').textContent).toBe('SUMMER20'));
    expect(screen.getByTestId('discount').textContent).toBe('100000');
  });

  it('refreshes silently — never flips loading, so pages keep their content', async () => {
    const probe = await setupProbe();
    applyCoupon.mockResolvedValueOnce({ data: {} });
    let resolveRefresh;
    getCart.mockReturnValueOnce(
      new Promise((res) => { resolveRefresh = () => res({ data: cartWithCoupon('SUMMER20', 100_000) }); }),
    );

    let pending;
    await act(async () => { pending = probe.ctx.applyCoupon('SUMMER20'); });
    expect(screen.getByTestId('loading').textContent).toBe('false'); // mid-refresh

    await act(async () => { resolveRefresh(); await pending; });
    expect(screen.getByTestId('loading').textContent).toBe('false');
    await waitFor(() => expect(screen.getByTestId('coupon').textContent).toBe('SUMMER20'));
  });

  it.each([
    ['a coupon error list', { coupon: ['This coupon has expired.'] }, 'This coupon has expired.'],
    ['a coupon error string', { coupon: 'Invalid coupon code.' }, 'Invalid coupon code.'],
    ['a code field error', { code: ['This field may not be blank.'] }, 'This field may not be blank.'],
    ['a detail message (e.g. throttling)', { detail: 'Request was throttled.' }, 'Request was throttled.'],
  ])('surfaces the backend message from %s', async (_label, data, expected) => {
    const probe = await setupProbe();
    applyCoupon.mockRejectedValueOnce({ response: { status: 400, data } });

    let result;
    await act(async () => { result = await probe.ctx.applyCoupon('X'); });

    expect(result).toEqual({ success: false, message: expected });
  });

  it.each([
    ['no response (network error)', new Error('Network Error')],
    ['an unrecognised error body', { response: { status: 500, data: { unexpected: true } } }],
    ['an empty error body', { response: { status: 500, data: '' } }],
  ])('falls back to a generic message for %s', async (_label, err) => {
    const probe = await setupProbe();
    applyCoupon.mockRejectedValueOnce(err);

    let result;
    await act(async () => { result = await probe.ctx.applyCoupon('X'); });

    expect(result).toEqual({
      success: false,
      message: 'Could not apply coupon. Please try again.',
    });
  });

  it('does not re-fetch the cart or change it when the coupon is rejected', async () => {
    const probe = await setupProbe();
    applyCoupon.mockRejectedValueOnce({ response: { data: { coupon: ['Nope.'] } } });

    await act(async () => { await probe.ctx.applyCoupon('X'); });

    expect(getCart).toHaveBeenCalledTimes(1); // only the mount fetch
    expect(screen.getByTestId('coupon').textContent).toBe('none');
    expect(screen.getByTestId('error').textContent).toBe('null');
  });

  it('still reports success if the follow-up refresh fails (the coupon WAS applied)', async () => {
    const probe = await setupProbe();
    applyCoupon.mockResolvedValueOnce({ data: {} });
    getCart.mockRejectedValueOnce(new Error('refresh failed'));

    let result;
    await act(async () => { result = await probe.ctx.applyCoupon('SUMMER20'); });

    expect(result).toEqual({ success: true });
    expect(screen.getByTestId('error').textContent).toBe('null');
  });
});

describe('removeCoupon', () => {
  it('deletes the coupon, re-fetches the cart, and clears the coupon fields', async () => {
    getCart.mockResolvedValueOnce({ data: cartWithCoupon('SUMMER20', 100_000) });
    const probe = await setupProbe();
    expect(screen.getByTestId('coupon').textContent).toBe('SUMMER20');
    removeCoupon.mockResolvedValueOnce({ status: 204 });
    getCart.mockResolvedValueOnce({ data: makeCart({ coupon_code: null, coupon_discount: '0', coupon_error: null }) });

    let result;
    await act(async () => { result = await probe.ctx.removeCoupon(); });

    expect(removeCoupon).toHaveBeenCalledTimes(1);
    expect(result).toEqual({ success: true });
    expect(getCart).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(screen.getByTestId('coupon').textContent).toBe('none'));
    expect(screen.getByTestId('discount').textContent).toBe('0');
    expect(screen.getByTestId('loading').textContent).toBe('false');
  });

  it('returns the backend message on failure and leaves the cart alone', async () => {
    getCart.mockResolvedValueOnce({ data: cartWithCoupon('SUMMER20', 100_000) });
    const probe = await setupProbe();
    removeCoupon.mockRejectedValueOnce({ response: { data: { detail: 'Not allowed.' } } });

    let result;
    await act(async () => { result = await probe.ctx.removeCoupon(); });

    expect(result).toEqual({ success: false, message: 'Not allowed.' });
    expect(getCart).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('coupon').textContent).toBe('SUMMER20');
  });

  it('falls back to a generic message when there is nothing specific', async () => {
    const probe = await setupProbe();
    removeCoupon.mockRejectedValueOnce(new Error('Network Error'));

    let result;
    await act(async () => { result = await probe.ctx.removeCoupon(); });

    expect(result).toEqual({
      success: false,
      message: 'Could not remove coupon. Please try again.',
    });
  });
});

describe('invalidateCart', () => {
  it('refetches without touching loading', async () => {
    const probe = await setupProbe();
    getCart.mockResolvedValueOnce({ data: cartWithCoupon('SUMMER20', 50_000) });

    await act(async () => { await probe.ctx.invalidateCart(); });

    await waitFor(() => expect(screen.getByTestId('coupon').textContent).toBe('SUMMER20'));
    expect(screen.getByTestId('loading').textContent).toBe('false');
  });

  it('neither throws nor sets the error state when the refetch fails', async () => {
    const probe = await setupProbe();
    getCart.mockRejectedValueOnce(new Error('boom'));

    await act(async () => { await probe.ctx.invalidateCart(); });

    expect(screen.getByTestId('error').textContent).toBe('null');
  });

  it('replaced the manual refetch functions on the context', async () => {
    const probe = await setupProbe();
    expect(probe.ctx).not.toHaveProperty('fetchCart');
    expect(probe.ctx).not.toHaveProperty('refreshCart');
  });

  it('a write during the FIRST load discards that older request', async () => {
    let finishStale;
    getCart
      .mockReturnValueOnce(new Promise((res) => { finishStale = () => res(cartOf(1)); }))
      .mockResolvedValue(cartOf(2));
    applyCoupon.mockResolvedValueOnce({ data: {} });
    const probe = {};
    const Probe = () => {
      probe.ctx = useCart();
      return <span data-testid="count">{probe.ctx.cartCount}</span>;
    };
    renderWithCart(<Probe />);

    await act(async () => { await probe.ctx.applyCoupon('X'); });
    await act(async () => { finishStale(); });

    expect(getCart).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(screen.getByTestId('count').textContent).toBe('2'));
  });
});

describe('analytics: add_to_cart', () => {
  beforeEach(() => { window.plausible = vi.fn(); });
  afterEach(() => { delete window.plausible; });

  it('fires only after the API accepts the add, with the server price', async () => {
    let accept;
    addToCart.mockReturnValue(new Promise((resolve) => { accept = resolve; }));
    renderWithCart(<TestConsumer />);
    await userEvent.click(screen.getByText('addToCart'));
    expect(window.plausible).not.toHaveBeenCalled();

    await act(async () => accept({
      data: makeCart({ items: [{ id: 10, quantity: 3, unit_price: 249_900, variant: { id: 501 } }] }),
    }));
    expect(window.plausible).toHaveBeenCalledTimes(1);
    expect(window.plausible).toHaveBeenCalledWith('add_to_cart', {
      props: { variant_id: 501, quantity: 3, price: 249_900 },
    });
  });

  it('does not fire when the API rejects the add', async () => {
    addToCart.mockRejectedValue({ response: { status: 400, data: {} } });
    renderWithCart(<TestConsumer />);
    await userEvent.click(screen.getByText('addToCart'));
    await waitFor(() => expect(addToCart).toHaveBeenCalled());
    expect(window.plausible).not.toHaveBeenCalled();
  });
});
