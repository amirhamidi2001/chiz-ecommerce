import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ProductCard } from '../components/BestSellers';
import { productThumbSources } from '../utils/productImages';
import { postCoverSources } from '../utils/blogImages';
import { SIZES_PRODUCT_GRID_4, SIZES_CATEGORY_GRID } from '../constants/imageSizes';

const S = 'http://api.test/media/CACHE/images/p/s.webp';
const M = 'http://api.test/media/CACHE/images/p/m.webp';
const L = 'http://api.test/media/CACHE/images/p/l.webp';

const product = {
  id: 1,
  name: 'Velvet Lipstick',
  slug: 'velvet-lipstick',
  price: 250000,
  rating: 4.2,
  reviews_count: 3,
  thumbnail_url: M,
  thumbnail_small_url: S,
  thumbnail_medium_url: M,
  thumbnail_large_url: L,
};

describe('product card image (BestSellers ProductCard)', () => {
  const renderCard = (p, props) =>
    render(
      <MemoryRouter>
        <ProductCard product={p} {...props} />
      </MemoryRouter>,
    );

  it('offers the browser all three size variants with the grid layout sizes', () => {
    renderCard(product);
    const img = screen.getByAltText('Velvet Lipstick');
    expect(img).toHaveAttribute('srcset', `${S} 200w, ${M} 400w, ${L} 1200w`);
    expect(img).toHaveAttribute('sizes', SIZES_PRODUCT_GRID_4);
    expect(img).toHaveAttribute('loading', 'lazy');
  });

  it('lets a host page pass its own layout sizes', () => {
    renderCard(product, { imageSizes: SIZES_CATEGORY_GRID });
    expect(screen.getByAltText('Velvet Lipstick')).toHaveAttribute('sizes', SIZES_CATEGORY_GRID);
  });

  it('still renders from an older payload that only has thumbnail_url', () => {
    renderCard({ ...product, thumbnail_small_url: undefined, thumbnail_medium_url: undefined, thumbnail_large_url: undefined });
    const img = screen.getByAltText('Velvet Lipstick');
    expect(img).toHaveAttribute('src', M);
    expect(img).not.toHaveAttribute('srcset');
  });

  it('shows the placeholder (no srcset) for a product without any image', () => {
    renderCard({ id: 2, name: 'Bare', slug: 'bare', price: 10, rating: 0, reviews_count: 0 });
    const img = screen.getByAltText('Bare');
    expect(img.getAttribute('src')).toContain('/assets/img/product/product-2.webp');
    expect(img).not.toHaveAttribute('srcset');
  });
});

describe('productThumbSources / postCoverSources', () => {
  it('maps the API fields onto ResponsiveImage props', () => {
    expect(productThumbSources(product, '/ph.webp')).toEqual({
      srcSmall: S,
      srcMedium: M,
      srcLarge: L,
      src: M,
      fallbackSrc: '/ph.webp',
    });
  });

  it('blog covers carry their own 600w/1200w widths and fall back to cover_image_url, then the stock image', () => {
    const withVariants = postCoverSources(
      { cover_image_url: M, cover_image_thumbnail_url: M, cover_image_hero_url: L },
      '/stock.webp',
    );
    expect(withVariants).toMatchObject({ srcMedium: M, srcLarge: L, src: M, widths: { medium: 600, large: 1200 } });
    expect(postCoverSources({ cover_image_url: M }, '/stock.webp').src).toBe(M);
    expect(postCoverSources({}, '/stock.webp').src).toBe('/stock.webp');
  });
});
