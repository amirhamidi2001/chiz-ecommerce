import { render, screen, fireEvent } from '@testing-library/react';
import ResponsiveImage, { DEFAULT_WIDTHS } from '../components/ResponsiveImage';
import * as sizes from '../constants/imageSizes';

const S = 'https://cdn.test/s.webp';
const M = 'https://cdn.test/m.webp';
const L = 'https://cdn.test/l.webp';

const img = () => screen.getByRole('img');

describe('ResponsiveImage — srcset', () => {
  it('builds the srcset from all three variants, with their real widths', () => {
    render(<ResponsiveImage srcSmall={S} srcMedium={M} srcLarge={L} alt="Lipstick" />);
    expect(img()).toHaveAttribute('srcset', `${S} 200w, ${M} 400w, ${L} 1200w`);
    expect(DEFAULT_WIDTHS).toEqual({ small: 200, medium: 400, large: 1200 });
  });

  it('uses the medium variant as the plain src (for browsers without srcset)', () => {
    render(<ResponsiveImage srcSmall={S} srcMedium={M} srcLarge={L} alt="x" />);
    expect(img()).toHaveAttribute('src', M);
  });

  it.each([
    ['small', { srcSmall: null, srcMedium: M, srcLarge: L }, `${M} 400w, ${L} 1200w`],
    ['medium', { srcSmall: S, srcMedium: undefined, srcLarge: L }, `${S} 200w, ${L} 1200w`],
    ['large', { srcSmall: S, srcMedium: M, srcLarge: null }, `${S} 200w, ${M} 400w`],
    ['small and large', { srcMedium: M }, `${M} 400w`],
  ])('omits a missing %s variant without leaving an empty entry', (_n, props, expected) => {
    render(<ResponsiveImage {...props} alt="x" />);
    const srcset = img().getAttribute('srcset');
    expect(srcset).toBe(expected);
    expect(srcset).not.toMatch(/(^|,)\s*(,|$)/); // no empty entry
    expect(srcset).not.toMatch(/null|undefined/);
  });

  it('falls back to a valid src when only one variant exists', () => {
    const { rerender } = render(<ResponsiveImage srcLarge={L} alt="x" />);
    expect(img()).toHaveAttribute('src', L);
    rerender(<ResponsiveImage srcSmall={S} alt="x" />);
    expect(img()).toHaveAttribute('src', S);
  });

  it('prefers medium, then large, then small for src', () => {
    const { rerender } = render(<ResponsiveImage srcSmall={S} srcLarge={L} alt="x" />);
    expect(img()).toHaveAttribute('src', L);
    rerender(<ResponsiveImage srcSmall={S} alt="x" />);
    expect(img()).toHaveAttribute('src', S);
  });

  it('with no variants, uses src, then fallbackSrc, and renders no srcset/sizes', () => {
    const { rerender } = render(<ResponsiveImage src="/plain.jpg" fallbackSrc="/ph.webp" alt="x" />);
    expect(img()).toHaveAttribute('src', '/plain.jpg');
    expect(img()).not.toHaveAttribute('srcset');
    expect(img()).not.toHaveAttribute('sizes');
    rerender(<ResponsiveImage fallbackSrc="/ph.webp" alt="x" />);
    expect(img()).toHaveAttribute('src', '/ph.webp');
    expect(img()).not.toHaveAttribute('srcset');
  });

  it('lets a model with different variant sizes override the widths (blog covers)', () => {
    render(
      <ResponsiveImage
        srcMedium={M}
        srcLarge={L}
        widths={sizes.BLOG_COVER_WIDTHS}
        alt="x"
      />,
    );
    expect(img()).toHaveAttribute('srcset', `${M} 600w, ${L} 1200w`);
  });
});

describe('ResponsiveImage — attributes', () => {
  it('passes sizes, alt and className through, defaulting sizes to 100vw', () => {
    const { rerender } = render(
      <ResponsiveImage srcMedium={M} alt="Rose" className="w-full h-72" sizes="(min-width: 1024px) 230px, 100vw" />,
    );
    expect(img()).toHaveAttribute('sizes', '(min-width: 1024px) 230px, 100vw');
    expect(img()).toHaveAttribute('alt', 'Rose');
    expect(img()).toHaveClass('w-full', 'h-72');
    rerender(<ResponsiveImage srcMedium={M} alt="Rose" />);
    expect(img()).toHaveAttribute('sizes', '100vw');
  });

  it('is lazy by default and can be made eager for above-the-fold images', () => {
    const { rerender } = render(<ResponsiveImage srcMedium={M} alt="x" />);
    expect(img()).toHaveAttribute('loading', 'lazy');
    rerender(<ResponsiveImage srcMedium={M} alt="x" loading="eager" />);
    expect(img()).toHaveAttribute('loading', 'eager');
  });

  it('lets an explicit loading="eager" replace the lazy default', () => {
    render(<ResponsiveImage srcMedium={M} alt="hero" loading="eager" />);
    expect(img()).toHaveAttribute('loading', 'eager');
    expect(img()).not.toHaveAttribute('loading', 'lazy');
  });

  it('keeps the override when the image falls back to the placeholder', () => {
    render(<ResponsiveImage srcMedium={M} fallbackSrc="/ph.webp" loading="eager" alt="hero" />);
    fireEvent.error(img());
    expect(img()).toHaveAttribute('src', '/ph.webp');
    expect(img()).toHaveAttribute('loading', 'eager');
  });

  it('forwards other props to the <img>', () => {
    render(<ResponsiveImage srcMedium={M} alt="x" data-testid="pic" draggable={false} />);
    expect(screen.getByTestId('pic')).toHaveAttribute('draggable', 'false');
  });
});

describe('ResponsiveImage — load failure', () => {
  it('drops the srcset and shows the placeholder when the image fails to load', () => {
    render(<ResponsiveImage srcSmall={S} srcMedium={M} srcLarge={L} fallbackSrc="/ph.webp" alt="x" />);
    fireEvent.error(img());
    expect(img()).toHaveAttribute('src', '/ph.webp');
    // Assigning `img.src` alone would NOT work while a srcset is present.
    expect(img()).not.toHaveAttribute('srcset');
  });

  it('does not loop if the placeholder itself fails', () => {
    render(<ResponsiveImage srcMedium={M} fallbackSrc="/ph.webp" alt="x" />);
    fireEvent.error(img());
    fireEvent.error(img());
    expect(img()).toHaveAttribute('src', '/ph.webp');
  });

  it('tries the new sources again when the props change', () => {
    const { rerender } = render(<ResponsiveImage srcMedium={M} fallbackSrc="/ph.webp" alt="x" />);
    fireEvent.error(img());
    rerender(<ResponsiveImage srcMedium="https://cdn.test/other.webp" fallbackSrc="/ph.webp" alt="x" />);
    expect(img()).toHaveAttribute('src', 'https://cdn.test/other.webp');
  });

  it('still calls a caller-supplied onError', () => {
    const onError = vi.fn();
    render(<ResponsiveImage srcMedium={M} fallbackSrc="/ph.webp" onError={onError} alt="x" />);
    fireEvent.error(img());
    expect(onError).toHaveBeenCalledTimes(1);
  });
});

describe('imageSizes constants', () => {
  it('are non-empty, widest-breakpoint-first strings (the browser takes the first match)', () => {
    const grids = Object.entries(sizes).filter(([k]) => k.startsWith('SIZES_'));
    expect(grids.length).toBeGreaterThan(8);
    for (const [name, value] of grids) {
      expect(typeof value, name).toBe('string');
      const mins = [...value.matchAll(/min-width:\s*(\d+)px/g)].map((m) => Number(m[1]));
      expect([...mins].sort((a, b) => b - a), name).toEqual(mins);
      expect(value.trim().endsWith(')') || /\d+px$/.test(value.trim()), name).toBe(true);
    }
  });
});
