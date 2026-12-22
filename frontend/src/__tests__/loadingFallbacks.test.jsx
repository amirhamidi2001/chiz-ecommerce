// Task 29.1.1.3: the generic route fallback and the page-shaped skeletons render cleanly, expose
// loading state to assistive tech, and stay in step with the real Category markup.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import PageLoadingFallback from '../components/PageLoadingFallback';
import ProductListSkeleton, {
  ProductCardSkeleton,
  ProductGridSkeleton,
} from '../components/skeletons/ProductListSkeleton';
import ProductDetailsSkeleton from '../components/skeletons/ProductDetailsSkeleton';

describe('PageLoadingFallback', () => {
  it('renders the project spinner as an accessible status', () => {
    const { container } = render(<PageLoadingFallback />);
    expect(screen.getByRole('status', { name: /loading/i })).toBeInTheDocument();
    expect(screen.getByTestId('page-loading-fallback')).toHaveAttribute('aria-busy', 'true');
    // The same teal spinner the route guards and the pages' own loading states use.
    const spinner = container.querySelector('.animate-spin');
    expect(spinner).toBeInTheDocument();
    expect(spinner).toHaveClass('border-teal-600');
  });
});

describe('ProductListSkeleton', () => {
  it('renders the whole listing page shape with six card placeholders by default', () => {
    const { container } = render(<ProductListSkeleton />);
    expect(screen.getByRole('status', { name: /loading products/i })).toHaveAttribute('aria-busy', 'true');
    expect(screen.getByTestId('product-list-skeleton')).toBeInTheDocument();
    expect(container.querySelector('aside')).toBeInTheDocument(); // filter sidebar
    expect(screen.getAllByTestId('product-card-skeleton')).toHaveLength(6);
  });

  it('honours a custom card count', () => {
    render(<ProductListSkeleton count={3} />);
    expect(screen.getAllByTestId('product-card-skeleton')).toHaveLength(3);
  });

  it('pulses from one root only (no nested animate-pulse doubling the animation)', () => {
    const { container } = render(<ProductListSkeleton />);
    expect(container.querySelectorAll('.animate-pulse')).toHaveLength(1);
  });
});

describe('ProductGridSkeleton (Category.jsx\'s own loading state)', () => {
  it('renders placeholder cards, hidden from assistive tech and without a status role', () => {
    render(<ProductGridSkeleton />);
    expect(screen.getAllByTestId('product-card-skeleton')).toHaveLength(6);
    expect(screen.getByTestId('product-grid-skeleton')).toHaveAttribute('aria-hidden', 'true');
    // Category.jsx's flash-sale banner owns role="status" on that page.
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('ProductCardSkeleton renders on its own', () => {
    render(<ProductCardSkeleton />);
    expect(screen.getByTestId('product-card-skeleton')).toBeInTheDocument();
  });
});

describe('ProductDetailsSkeleton', () => {
  it('renders the gallery and info columns as an accessible status', () => {
    const { container } = render(<ProductDetailsSkeleton />);
    expect(screen.getByRole('status', { name: /loading product/i })).toHaveAttribute('aria-busy', 'true');
    expect(screen.getByTestId('product-details-skeleton')).toBeInTheDocument();
    expect(container.querySelector('.lg\\:w-7\\/12')).toBeInTheDocument(); // gallery
    expect(container.querySelector('.lg\\:w-5\\/12')).toBeInTheDocument(); // info
  });
});

// A skeleton only prevents layout shift while it is shaped like the page. These do not measure
// pixels (jsdom has no layout); they fail when the real markup changes and the skeleton is left
// behind, which is how the two drift apart.
describe('skeleton / real page layout contract', () => {
  const read = (rel) =>
    fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), rel), 'utf8');
  const category = read('../pages/Category.jsx');
  const listSkeleton = read('../components/skeletons/ProductListSkeleton.jsx');
  const pdp = read('../pages/ProductDetails.jsx');
  const pdpSkeleton = read('../components/skeletons/ProductDetailsSkeleton.jsx');

  it.each([
    ['product grid columns and gap', 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6'],
    ['sidebar width', 'lg:w-1/4 xl:w-1/5'],
    ['product card image height', 'h-64'],
    ['page frame', 'flex flex-col lg:flex-row gap-8'],
    ['title bar', 'bg-gray-50 py-12 border-b'],
  ])('listing skeleton and Category.jsx share the %s', (_name, classes) => {
    expect(category).toContain(classes);
    expect(listSkeleton).toContain(classes);
  });

  it.each([
    ['gallery width', 'lg:w-7/12'],
    ['info width', 'lg:w-5/12'],
    ['page frame', 'flex flex-col lg:flex-row gap-8'],
    ['title bar', 'bg-gray-50 py-12 border-b'],
    ['hero image cap', 'max-h-[520px]'],
  ])('details skeleton and ProductDetails.jsx share the %s', (_name, classes) => {
    expect(pdp).toContain(classes);
    expect(pdpSkeleton).toContain(classes);
  });
});
