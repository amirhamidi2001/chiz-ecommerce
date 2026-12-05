import { BLOG_COVER_WIDTHS } from '../constants/imageSizes';

// Props for <ResponsiveImage> from a blog post API object: the card (600w) and
// hero (1200w) cover variants. `src` keeps the single-URL `cover_image_url` (and
// then the stock placeholder) so posts without variants — or without a cover at
// all — still render.
export const postCoverSources = (post, fallbackSrc) => ({
  srcMedium: post?.cover_image_thumbnail_url,
  srcLarge: post?.cover_image_hero_url,
  widths: BLOG_COVER_WIDTHS,
  src: post?.cover_image_url || fallbackSrc,
  fallbackSrc,
});
