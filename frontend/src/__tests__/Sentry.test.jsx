import { render, screen } from '@testing-library/react';
import * as Sentry from '@sentry/react';
import ErrorFallbackPage from '../components/ErrorFallbackPage';
import { scrubBreadcrumb, scrubEvent, scrubText } from '../utils/sentryScrub';

const Broken = () => {
  throw new Error('render exploded for 09123456789');
};

describe('Sentry error boundary', () => {
  it('shows the Persian fallback, not the error, when a component throws', () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    render(
      <Sentry.ErrorBoundary fallback={<ErrorFallbackPage />}>
        <Broken />
      </Sentry.ErrorBoundary>,
    );
    expect(screen.getByText('مشکلی پیش آمد')).toBeInTheDocument();
    expect(screen.queryByText(/exploded/)).not.toBeInTheDocument();
    consoleError.mockRestore();
  });

  it('is right-to-left Persian', () => {
    const { container } = render(<ErrorFallbackPage />);
    expect(container.firstChild).toHaveAttribute('dir', 'rtl');
    expect(container.firstChild).toHaveAttribute('lang', 'fa');
  });
});

describe('scrubbing', () => {
  it('removes phones (Western and Persian digits), emails and query strings', () => {
    expect(scrubText('call 09123456789 or ۰۹۱۲۳۴۵۶۷۸۹ a@b.co')).not.toMatch(/0912|۰۹۱۲|a@b/);
    expect(scrubText('/checkout?Authority=SECRET#x')).toBe('/checkout?[Filtered]#x');
  });

  it('removes reset-password tokens and keeps order numbers', () => {
    expect(scrubText('/reset-password/uid/TOKEN')).not.toContain('TOKEN');
    expect(scrubText('order ORD-0912AB')).toBe('order ORD-0912AB');
  });

  it('drops cookies, bodies and user from events', () => {
    const event = scrubEvent({
      request: { url: 'http://x/a?t=1', cookies: 'c', data: 'd' },
      user: { id: 1 },
      message: 'x',
    });
    expect(event).toEqual({ request: { url: 'http://x/a?[Filtered]' }, message: 'x' });
  });

  it('scrubs breadcrumbs', () => {
    const crumb = scrubBreadcrumb({ data: { url: '/api/search?q=secret' } });
    expect(crumb.data.url).toBe('/api/search?[Filtered]');
  });
});
