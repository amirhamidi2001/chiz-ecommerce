import { expect, type Page, test } from '@playwright/test';

import { E2E_USER, resetCustomerCart } from './support';

/**
 * End-to-end checks of the core customer journey: browse -> add to cart ->
 * checkout, in a real browser against the real backend.
 *
 * Prerequisites (backend running + `python manage.py seed_e2e`) are verified by
 * e2e/global-setup.ts; see playwright.config.ts.
 *
 * DELIBERATE STOPPING POINT: the smoke test stops once the checkout page has
 * rendered with real data. It does NOT submit the order or pay: that needs
 * payment-gateway credentials and leaves Order rows behind, and the backend
 * integration suites already cover payment logic with controllable mocked
 * gateways. What only a browser can prove is that rendering, routing,
 * client-side cart state, login and the API really work together.
 */

// ── helpers ─────────────────────────────────────────────────────────────────

/**
 * Click the header's cart badge, as a customer clicking the cart icon does. The
 * badge is targeted rather than the icon-only link around it: that link's only
 * other content is an icon-font glyph loaded from a third-party CDN, so it has
 * no size (and Playwright rightly refuses to click it) whenever that CDN is slow
 * or unreachable. The badge is real, visible, clickable UI of its own.
 */
async function openCartFromHeader(page: Page) {
  await page.getByTestId('cart-count').click();
}

/**
 * Open the cart AND wait until the cart page has loaded the cart from the API.
 * The page fetches the cart on mount, and only if it stays on /cart: a page that
 * bounces the visitor elsewhere never makes the request. That makes this a
 * deterministic "the cart page really stayed up" signal. (Do not use
 * waitForLoadState('networkidle') for this: in a single-page app the document
 * never reloads, so it resolves instantly and the check races the redirect.)
 */
async function openCartAndWaitForItsData(page: Page) {
  const cartFetched = page.waitForResponse(
    (r) => r.request().method() === 'GET' && new URL(r.url()).pathname === '/api/cart/',
    { timeout: 10_000 },
  );
  await openCartFromHeader(page);
  await cartFetched;
}

/** Home -> Category -> the first product's page. Returns that product's name. */
async function openFirstProduct(page: Page): Promise<string> {
  await page.goto('/');
  await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible();

  await page.getByRole('navigation').getByRole('link', { name: 'Category', exact: true }).click();
  await expect(page).toHaveURL(/\/category/);

  const firstCard = page.getByTestId('product-card').first();
  await expect(firstCard).toBeVisible();
  const name = (await firstCard.getByRole('heading', { level: 4 }).innerText()).trim();
  expect(name).not.toBe('');

  await firstCard.getByRole('link', { name }).click();
  await expect(page).toHaveURL(/\/product\//);
  await expect(page.getByRole('heading', { name }).first()).toBeVisible();
  return name;
}

/**
 * The product page also renders related-product cards with their own Add to Cart
 * buttons, so the page's primary button is targeted by test id.
 */
async function addToCartFromProductPage(page: Page, expectedCount: string) {
  await page.getByTestId('add-to-cart').click();
  await expect(page.getByTestId('cart-count')).toHaveText(expectedCount);
}

/** Log in through the real form as the seeded customer; lands on /account. */
async function logIn(page: Page) {
  await page.goto('/login');
  await page.getByPlaceholder('Email address').fill(E2E_USER.email);
  await page.getByPlaceholder('Password').fill(E2E_USER.password);
  await page.getByRole('button', { name: /sign in/i }).click();
  await expect(page).toHaveURL(/\/account/);
}

// ── the smoke test ──────────────────────────────────────────────────────────

test('customer can browse, add to cart, log in, and reach checkout', async ({ page }) => {
  await resetCustomerCart(); // the account's cart persists server-side between runs

  await test.step('a guest browses and opens a product', async () => {
    await openFirstProduct(page);
    await expect(page.getByTestId('cart-count')).toHaveText('0');
  });

  await test.step('the guest adds it to the cart', async () => {
    await addToCartFromProductPage(page, '1');
  });

  await test.step('logging in merges the guest cart into the account cart', async () => {
    // /checkout is a ProtectedRoute, so a customer has to log in before it.
    // (Not reached via the cart link: see the known-issue test below.)
    await logIn(page);
    await expect(page.getByTestId('cart-count')).toHaveText('1');
  });

  await test.step('the cart shows the item and offers checkout', async () => {
    await openCartFromHeader(page);
    await expect(page).toHaveURL(/\/cart/);
    await expect(page.getByTestId('cart-item')).toHaveCount(1);
  });

  await test.step('proceed to checkout', async () => {
    await page.getByRole('link', { name: /proceed to checkout/i }).click();
    await expect(page).toHaveURL(/\/checkout/);
  });

  await test.step('the checkout page renders with real backend content', async () => {
    await expect(page.getByRole('heading', { level: 1, name: 'Checkout' })).toBeVisible();
    // Shipping options come from the backend's rate table for the saved Tehran address.
    const options = page.getByTestId('shipping-options');
    await expect(options).toBeVisible();
    await expect(options.getByRole('radio').first()).toBeVisible();
  });
});

// ── known issues this suite found ───────────────────────────────────────────
// Each test below describes the CORRECT behaviour and is marked test.fail():
// the suite stays green while the bug exists, and turns red ("expected to fail
// but passed") the moment it is fixed, which is the cue to delete the marker.
// They exist so the bugs are tracked by something executable rather than lost.

test.describe('known issues', () => {
  test('a guest can open their cart', async ({ page }) => {
    test.fail(
      true,
      'BUG: Cart.jsx redirects every unauthenticated visitor from /cart to /login on mount ' +
        '(src/pages/Cart.jsx, useEffect). That predates Epic 5 guest carts: CartContext says ' +
        'guests have "no auth gate, no redirect", and a guest CAN add items, but then cannot ' +
        'see them. src/__tests__/Cart.test.jsx asserts the old redirect and must change with it.',
    );
    await openFirstProduct(page);
    await addToCartFromProductPage(page, '1');

    // The cart briefly renders BEFORE its mount effect fires the redirect, so a bare
    // URL check can pass by luck; wait for the page's own data load instead.
    await openCartAndWaitForItsData(page);

    await expect(page).toHaveURL(/\/cart/);
    await expect(page.getByTestId('cart-item')).toHaveCount(1);
  });

  test('the cart contains the product the customer picked', async ({ page }) => {
    test.fail(
      true,
      'BUG: the listing card and the product page call addToCart(product.id), but the API ' +
        'expects a VARIANT id (POST /cart/ { variant_id }). Product and variant ids only ' +
        'coincide by luck, so the cart gets a different product (seeded data: the men\'s ' +
        'deodorant adds a lipstick). The listing API also returns variants: [], so the card ' +
        'cannot resolve a variant today. This is the unfinished Epic 3 frontend variant ' +
        'migration noted in ProductDetails.jsx.',
    );
    await resetCustomerCart();
    await logIn(page); // log in first so this test does not depend on the guest-cart bug
    const name = await openFirstProduct(page);
    await addToCartFromProductPage(page, '1');

    await openCartFromHeader(page);

    await expect(page.getByTestId('cart-item')).toHaveCount(1);
    await expect(page.getByTestId('cart-item')).toContainText(name);
  });
});
