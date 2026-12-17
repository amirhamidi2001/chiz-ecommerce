// The purchase rules and payload shapes. Where each event fires is tested in
// the page/context test files.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { trackAddToCart, trackPurchase } from '../utils/analytics';

let n = 0;
const order = (overrides = {}) => ({
  order_number: `ORD-${++n}`,
  status: 'processing',
  created_at: new Date().toISOString(),
  total: 1_021_900,
  items: [{}, {}],
  ...overrides,
});

beforeEach(() => { window.plausible = vi.fn(); localStorage.clear(); });
afterEach(() => { delete window.plausible; vi.restoreAllMocks(); });

describe('trackPurchase', () => {
  it.each(['pending', 'cancelled'])('ignores a %s order', (status) => {
    trackPurchase(order({ status }));
    expect(window.plausible).not.toHaveBeenCalled();
  });

  it('ignores an order placed more than a day ago', () => {
    trackPurchase(order({ created_at: '2024-06-01T10:00:00Z' }));
    expect(window.plausible).not.toHaveBeenCalled();
  });

  it('respects a marker left by an earlier page load', () => {
    const paid = order();
    localStorage.setItem(`purchase_tracked_${paid.order_number}`, '1');
    trackPurchase(paid);
    expect(window.plausible).not.toHaveBeenCalled();
  });

  it('still counts once when storage is blocked', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked'); });
    const paid = order();
    trackPurchase(paid);
    trackPurchase(paid);
    expect(window.plausible).toHaveBeenCalledTimes(1);
  });
});

describe('payload errors', () => {
  it('does not throw on a malformed cart', () => {
    expect(() => trackAddToCart({ items: 'nonsense' }, 1, 1)).not.toThrow();
  });
});
