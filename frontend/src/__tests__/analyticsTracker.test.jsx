// @vitest-environment-options { "url": "https://chiz.com/" }
// Runs the real Plausible package (only fetch is faked), from a non-localhost
// origin because the tracker ignores localhost.
import { act, render } from '@testing-library/react';
import { useEffect } from 'react';
import { BrowserRouter, useNavigate } from 'react-router-dom';
import { afterAll, describe, expect, it, vi } from 'vitest';
import { useAnalyticsPageviews } from '../hooks/useAnalyticsPageviews';
import { initAnalytics, trackEvent } from '../utils/analytics';

const fetchMock = vi.fn(() => Promise.reject(new Error('blocked')));
vi.stubGlobal('fetch', fetchMock);
// The tracker needs it at init; jsdom has none.
vi.stubGlobal('ResizeObserver', class { observe() {} });
afterAll(() => vi.unstubAllGlobals());

const router = {};
function Probe() {
  const navigate = useNavigate();
  useEffect(() => { router.navigate = navigate; }, [navigate]);
  useAnalyticsPageviews();
  return null;
}

const sent = () => fetchMock.mock.calls.map(([, options]) => JSON.parse(options.body));
const pageviews = () => sent().filter((e) => e.n === 'pageview').map((e) => e.u);

describe('real tracker', () => {
  it('sends one sanitized pageview per path to the same-origin endpoint', async () => {
    initAnalytics(''); // no domain configured: stays off
    expect(window.plausible).toBeUndefined();

    initAnalytics('chiz.com');
    render(<BrowserRouter><Probe /></BrowserRouter>);
    await act(() => router.navigate('/category'));
    await act(() => router.navigate('/category?brand=2')); // query only
    await act(() => router.navigate('/reset-password/MQ/secret-token'));
    await act(() => router.navigate('/admin'));
    trackEvent('Add to Cart'); // on /admin: dropped

    expect(pageviews()).toEqual([
      'https://chiz.com/',
      'https://chiz.com/category',
      'https://chiz.com/reset-password/:uid/:token',
    ]);
    expect(JSON.stringify(sent())).not.toContain('secret-token');
    expect(fetchMock.mock.calls[0][0]).toBe('/stats/api/event');
    expect(sent().every((e) => e.d === 'chiz.com')).toBe(true);
  });
});
