// Guard for Task 20.1.1.4: every plain <img> in the app makes an explicit
// loading decision (lazy below the fold, eager above it), so a new image can't
// silently fall back to the browser default. Images rendered through
// <ResponsiveImage> are covered by the component (lazy default, `loading` prop).
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

const SRC = join(__dirname, '..');

const sourceFiles = (dir) =>
  readdirSync(dir).flatMap((name) => {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      return name === '__tests__' || name === 'node_modules' ? [] : sourceFiles(full);
    }
    return /\.jsx$/.test(name) && !/\.test\./.test(name) ? [full] : [];
  });

// Every opening <img ...> tag, including multi-line ones and `>` inside {...}.
const imgTags = (rawCode) => {
  const code = rawCode.replace(/\/\*[\s\S]*?\*\//g, (c) => ' '.repeat(c.length)); // ignore comments
  const tags = [];
  const re = /<img\b/g;
  let m;
  while ((m = re.exec(code))) {
    let depth = 0;
    let i = m.index;
    for (; i < code.length; i += 1) {
      const c = code[i];
      if (c === '{') depth += 1;
      else if (c === '}') depth -= 1;
      else if (c === '>' && depth === 0) break;
    }
    tags.push(code.slice(m.index, i + 1));
  }
  return tags;
};

describe('image loading policy', () => {
  const files = sourceFiles(SRC).filter((f) => !f.endsWith('ResponsiveImage.jsx'));

  it('finds the plain <img> tags it is meant to police', () => {
    const total = files.reduce((n, f) => n + imgTags(readFileSync(f, 'utf8')).length, 0);
    expect(total).toBeGreaterThan(20);
  });

  it.each(files.map((f) => [relative(SRC, f), f]))(
    '%s: every <img> sets loading="lazy" or "eager" explicitly',
    (_name, file) => {
      const offenders = imgTags(readFileSync(file, 'utf8')).filter(
        (tag) => !/\bloading=(?:"(?:lazy|eager)"|\{)/.test(tag),
      );
      expect(offenders.map((t) => t.slice(0, 80))).toEqual([]);
    },
  );

  it('keeps the above-the-fold images eager (hero banner, PDP hero, blog covers)', () => {
    const hero = readFileSync(join(SRC, 'components/Hero.jsx'), 'utf8');
    expect(imgTags(hero).every((t) => /loading="eager"/.test(t))).toBe(true);
    const pdp = readFileSync(join(SRC, 'pages/ProductDetails.jsx'), 'utf8');
    expect(pdp).toMatch(/SIZES_PDP_HERO[\s\S]{0,80}loading="eager"/);
    const blogDetails = readFileSync(join(SRC, 'pages/BlogDetails.jsx'), 'utf8');
    expect(blogDetails).toMatch(/SIZES_BLOG_DETAIL_COVER[\s\S]{0,80}loading="eager"/);
  });
});
