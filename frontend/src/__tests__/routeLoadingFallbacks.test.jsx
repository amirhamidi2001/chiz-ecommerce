// Task 29.1.1.3: which fallback shows while a route's chunk is still downloading.
// Page chunks that never arrive keep the Suspense fallback on screen, so each route's
// fallback can be inspected on the REAL App (real routes, real nested boundaries).
import { StrictMode } from 'react';
import { afterEach, describe, it, expect, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import App from '../App';

vi.mock('../components/Header', () => ({ default: () => <div data-testid="header" /> }));
vi.mock('../components/Footer', () => ({ default: () => <div data-testid="footer" /> }));
vi.mock('../components/ChatWidget', () => ({ default: () => null }));
// A page chunk that is still downloading: the import() never settles.
vi.mock('../pages/Category', () => new Promise(() => {}));
vi.mock('../pages/ProductDetails', () => new Promise(() => {}));
vi.mock('../pages/Faq', () => new Promise(() => {}));
vi.mock('../pages/SearchResults', () => new Promise(() => {}));
vi.mock('../pages/ProductLists', () => new Promise(() => {}));

const visit = (url) => {
  window.history.pushState({}, '', url);
  return render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
};

afterEach(() => {
  cleanup();
  window.history.pushState({}, '', '/');
});

const GENERIC = 'page-loading-fallback';
const LIST = 'product-list-skeleton';
const DETAILS = 'product-details-skeleton';

describe('route loading fallbacks', () => {
  it('/category shows the listing skeleton inside the layout, not the generic fallback', () => {
    visit('/category');
    expect(screen.getByTestId(LIST)).toBeInTheDocument();
    expect(screen.queryByTestId(GENERIC)).not.toBeInTheDocument();
    expect(screen.queryByTestId(DETAILS)).not.toBeInTheDocument();
    // The nested boundary sits inside MainLayout: header and footer stay put.
    expect(screen.getByTestId('header')).toBeInTheDocument();
    expect(screen.getByTestId('footer')).toBeInTheDocument();
  });

  it.each(['/product/some-product', '/product-details'])(
    '%s shows the product details skeleton, not the generic fallback',
    (url) => {
      visit(url);
      expect(screen.getByTestId(DETAILS)).toBeInTheDocument();
      expect(screen.queryByTestId(GENERIC)).not.toBeInTheDocument();
      expect(screen.queryByTestId(LIST)).not.toBeInTheDocument();
      expect(screen.getByTestId('header')).toBeInTheDocument();
    },
  );

  it.each(['/faq', '/search', '/product-lists'])(
    '%s (no skeleton of its own) falls back to the generic fallback',
    (url) => {
      visit(url);
      expect(screen.getByTestId(GENERIC)).toBeInTheDocument();
      expect(screen.queryByTestId(LIST)).not.toBeInTheDocument();
      expect(screen.queryByTestId(DETAILS)).not.toBeInTheDocument();
    },
  );
});
