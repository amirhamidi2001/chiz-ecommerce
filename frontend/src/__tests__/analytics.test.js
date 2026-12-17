import { afterEach, describe, expect, it, vi } from 'vitest';
import { prepareRequest, sanitizeUrl, trackEvent, trackPageview } from '../utils/analytics';

afterEach(() => { delete window.plausible; });

describe('analytics never breaks the app', () => {
  it('does nothing, without throwing, when window.plausible is undefined', () => {
    delete window.plausible;
    expect(() => trackPageview()).not.toThrow();
    expect(() => trackEvent('Add to Cart', { variant: 1 })).not.toThrow();
  });

  it('swallows an error thrown by the tracking library', () => {
    window.plausible = vi.fn(() => { throw new Error('boom'); });
    expect(() => trackPageview()).not.toThrow();
    expect(() => trackEvent('Add to Cart')).not.toThrow();
  });

  it('forwards event names and props', () => {
    window.plausible = vi.fn();
    trackEvent('Add to Cart', { variant: 1 });
    expect(window.plausible).toHaveBeenCalledWith('Add to Cart', { props: { variant: 1 } });
  });
});

describe('what is sent', () => {
  it.each([
    ['https://chiz.com/reset-password/MQ/abc-123', 'https://chiz.com/reset-password/:uid/:token'],
    ['https://chiz.com/order-confirmation/58', 'https://chiz.com/order-confirmation/:id'],
    ['https://chiz.com/confirm-email?token=secret', 'https://chiz.com/confirm-email'],
    ['https://chiz.com/search?q=09121234567#x', 'https://chiz.com/search'],
    ['https://chiz.com/?utm_source=telegram&x=1', 'https://chiz.com/?utm_source=telegram'],
  ])('sanitizes %s', (raw, expected) => {
    expect(sanitizeUrl(raw)).toBe(expected);
  });

  it('sanitizes the referrer and drops admin traffic', () => {
    expect(prepareRequest({ u: 'https://chiz.com/', r: 'https://chiz.com/confirm-email?token=s' }).r)
      .toBe('https://chiz.com/confirm-email');
    expect(prepareRequest({ u: 'https://chiz.com/admin/orders' })).toBeNull();
    expect(prepareRequest({ u: 'https://chiz.com/administration' })).not.toBeNull();
  });
});
