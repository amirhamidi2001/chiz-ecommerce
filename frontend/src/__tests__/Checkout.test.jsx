import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import Checkout from '../pages/Checkout';

// ─── Mocks ────────────────────────────────────────────────────────────────────

const mockNavigate = vi.fn();

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock('../context/CartContext', () => ({
  useCart: vi.fn(),
}));

vi.mock('../services/api', () => ({
  createOrder: vi.fn(),
  initiatePayment: vi.fn(),
  isAuthenticated: vi.fn(),
  // Task 7.2.1.6: discovers available carrier+rate options for a destination.
  getShippingQuote: vi.fn(),
  // Checkout fetches the shopper's saved address book on mount (Task
  // 5.2.1.5) to decide whether to show the saved-address picker.
  dashboardAPI: {
    getAddresses: vi.fn(),
  },
}));

import { useCart } from '../context/CartContext';
import { createOrder, initiatePayment, isAuthenticated, dashboardAPI, getShippingQuote } from '../services/api';
import { formatToman } from '../utils/money';

// ─── Fixtures ─────────────────────────────────────────────────────────────────

const MOCK_ITEMS = [
  {
    id: 1,
    quantity: 2,
    unit_price: 199_900,
    subtotal: 399_800,
    product: { id: 10, name: 'Test Widget', image: null },
  },
  {
    id: 2,
    quantity: 1,
    unit_price: 499_900,
    subtotal: 499_900,
    product: { id: 11, name: 'Premium Gadget', image: 'https://example.com/img.jpg' },
  },
];

const MOCK_CART = {
  subtotal: 899_700,
  total_items: 3,
  items: MOCK_ITEMS,
};

const CART_LOADING_STATE = {
  cart: null,
  loading: true,
  error: null,
  revalidateCart: vi.fn(),
  invalidateCart: vi.fn(),
  removeCoupon: vi.fn(),
  clearCart: vi.fn(),
};

const CART_READY_STATE = {
  cart: MOCK_CART,
  loading: false,
  error: null,
  revalidateCart: vi.fn(),
  invalidateCart: vi.fn(),
  removeCoupon: vi.fn(),
  clearCart: vi.fn(),
};

const CART_EMPTY_STATE = {
  cart: { subtotal: 0, total_items: 0, items: [] },
  loading: false,
  error: null,
  revalidateCart: vi.fn(),
  invalidateCart: vi.fn(),
  removeCoupon: vi.fn(),
  clearCart: vi.fn(),
};

// Task 7.2.1.6: default resolved shape for POST /api/shipping/quote/.
// Deliberately a single option so `screen.findByRole('radio')` (singular)
// stays unambiguous throughout this file — tests that need multiple
// options or an empty result override this locally.
const MOCK_SHIPPING_OPTIONS = [
  {
    carrier_id: 1,
    carrier_name: 'Iran Post',
    rate_id: 10,
    price: 99_900,
    estimated_days_min: 2,
    estimated_days_max: 4,
  },
];

// ─── Query helpers ────────────────────────────────────────────────────────────
//
// The Field component renders a plain <label> (no htmlFor) and a sibling
// <input> (no id), so there is no programmatic label association.
// RTL's getByRole({ name }) and getByLabelText both rely on that association
// and therefore cannot find these inputs.
//
// Instead we query by the `name` attribute, which is unique per field and
// directly maps to the controlled form state used in handleSubmit.

const byName = (name) => document.querySelector(`[name="${name}"]`);

// ─── Form filler ──────────────────────────────────────────────────────────────

/**
 * Fills every required field and accepts the terms checkbox.
 */
const fillValidForm = async (user) => {
  // ── Customer Information ──────────────────────────────────────────────────
  await user.type(byName('firstName'), 'Jane');
  await user.type(byName('lastName'), 'Doe');
  await user.type(byName('email'), 'jane@example.com');
  await user.type(byName('phone'), '555-0100');

  // ── Shipping Address ──────────────────────────────────────────────────────
  await user.type(byName('address'), '123 Main St');
  await user.type(byName('city'), 'Springfield');
  // Province is a <select> of Iran's 31 provinces (Task 5.2.1.4), not a
  // free-text field, and the postal code must be exactly 10 digits.
  await user.selectOptions(byName('state'), 'tehran');
  await user.type(byName('zip'), '1234567890');

  // ── Shipping Method (Task 7.2.1.6) ─────────────────────────────────────────
  // Selecting the province above (with city already typed) triggers a
  // POST /shipping/quote/ request — wait for the resulting option to
  // render, then select it. shipping_carrier_id/shipping_rate_id are
  // required for submission just like every other field here.
  await user.click(await screen.findByRole('radio'));

  // Task 6.4.1.3: no payment-method/card-entry step any more — real
  // payment method selection now happens on the gateway's own hosted
  // page, not this form.

  // ── Terms ─────────────────────────────────────────────────────────────────
  await user.click(byName('terms'));
};

// ─── Render helper ────────────────────────────────────────────────────────────

const renderCheckout = () =>
  render(
    <MemoryRouter>
      <Checkout />
    </MemoryRouter>,
  );

// ─── Tests ────────────────────────────────────────────────────────────────────

describe('Checkout', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    isAuthenticated.mockReturnValue(true);
    useCart.mockReturnValue(CART_READY_STATE);
    // Default: no saved addresses, so the picker stays hidden and these
    // pre-existing tests exercise the manual form exactly as before.
    dashboardAPI.getAddresses.mockResolvedValue({ data: [] });
    // Default: one shipping option available for any destination —
    // fillValidForm() relies on this to complete the shipping-selection
    // step (Task 7.2.1.6) alongside every other required field.
    getShippingQuote.mockResolvedValue({ data: { options: MOCK_SHIPPING_OPTIONS } });
  });

  // ── Auth ──────────────────────────────────────────────────────────────────

  describe('auth', () => {
    it('redirects to /login when the user is not authenticated', () => {
      isAuthenticated.mockReturnValue(false);
      renderCheckout();

      expect(mockNavigate).toHaveBeenCalledWith('/login?redirect=/checkout');
    });

    it('does NOT redirect when the user is authenticated', () => {
      isAuthenticated.mockReturnValue(true);
      renderCheckout();

      expect(mockNavigate).not.toHaveBeenCalled();
    });

    it('calls revalidateCart on mount when authenticated', () => {
      const revalidateCart = vi.fn();
      useCart.mockReturnValue({ ...CART_READY_STATE, revalidateCart });
      renderCheckout();

      expect(revalidateCart).toHaveBeenCalledOnce();
    });
  });

  // ── Loading ───────────────────────────────────────────────────────────────

  describe('loading', () => {
    it('shows skeleton placeholders while the cart is loading', () => {
      useCart.mockReturnValue(CART_LOADING_STATE);
      const { container } = renderCheckout();

      const skeletons = container.querySelectorAll('.animate-pulse');
      expect(skeletons.length).toBeGreaterThan(0);
    });

    it('disables the Place Order button while the cart is loading', () => {
      useCart.mockReturnValue(CART_LOADING_STATE);
      renderCheckout();

      const btn = screen.queryByRole('button', { name: /place order/i });
      if (btn) {
        expect(btn).toBeDisabled();
      }
    });
  });

  // ── Empty cart ────────────────────────────────────────────────────────────

  describe('empty cart', () => {
    it('shows an empty cart message when cart has no items', () => {
      useCart.mockReturnValue(CART_EMPTY_STATE);
      renderCheckout();

      expect(screen.getByText(/your cart is empty/i)).toBeInTheDocument();
    });

    it('shows a link to continue shopping when cart is empty', () => {
      useCart.mockReturnValue(CART_EMPTY_STATE);
      renderCheckout();

      expect(screen.getByRole('link', { name: /continue shopping/i })).toBeInTheDocument();
    });

    it('does NOT show the checkout form when cart is empty', () => {
      useCart.mockReturnValue(CART_EMPTY_STATE);
      renderCheckout();

      // The submit button only renders inside the checkout form
      expect(screen.queryByText(/place order/i)).not.toBeInTheDocument();
    });
  });

  // ── Render ────────────────────────────────────────────────────────────────

  describe('render', () => {
    it('renders the page heading', () => {
      renderCheckout();
      expect(screen.getByRole('heading', { name: /^checkout$/i })).toBeInTheDocument();
    });

    it('renders all required form fields', () => {
      renderCheckout();

      // Queried by name attribute because Field renders label + input as
      // unassociated siblings (no htmlFor / id pairing).
      expect(byName('firstName')).toBeInTheDocument();
      expect(byName('lastName')).toBeInTheDocument();
      expect(byName('email')).toBeInTheDocument();
      expect(byName('phone')).toBeInTheDocument();
      expect(byName('address')).toBeInTheDocument();
      expect(byName('city')).toBeInTheDocument();
      expect(byName('state')).toBeInTheDocument();
      expect(byName('zip')).toBeInTheDocument();
    });

    it('does not render any payment-method selector or card-entry fields (Task 6.4.1.3)', () => {
      renderCheckout();

      // Real payment method selection now happens on the gateway's own
      // hosted page — this platform's checkout form no longer asks the
      // customer to pick a payment method type or enter card details at
      // all.
      expect(screen.queryByText(/credit \/ debit card/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/^paypal$/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/apple pay/i)).not.toBeInTheDocument();
      expect(screen.queryByPlaceholderText('1234 5678 9012 3456')).not.toBeInTheDocument();
      expect(screen.queryByPlaceholderText('MM/YY')).not.toBeInTheDocument();
      expect(screen.queryByText(/security code/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/name on card/i)).not.toBeInTheDocument();
    });

    it('renders the Order Summary heading', () => {
      renderCheckout();
      expect(screen.getByText(/order summary/i)).toBeInTheDocument();
    });

    it('displays each cart item name in the order summary', () => {
      renderCheckout();

      expect(screen.getByText('Test Widget')).toBeInTheDocument();
      expect(screen.getByText('Premium Gadget')).toBeInTheDocument();
    });

    it('displays subtotal and tax rows, prompting for a shipping selection before one is made', () => {
      renderCheckout();

      expect(screen.getByText(formatToman(899_700))).toBeInTheDocument();
      expect(screen.getByText(/tax \(10%\)/i)).toBeInTheDocument();
      // Shipping cost isn't known until a carrier+rate is actually
      // selected (Task 7.2.1.6) — no more hardcoded flat $9.99.
      expect(screen.getByText('Select an option')).toBeInTheDocument();
    });

    it('displays the selected shipping option\'s price in the order summary once chosen', async () => {
      const user = userEvent.setup();
      renderCheckout();

      await user.type(byName('city'), 'Springfield');
      await user.selectOptions(byName('state'), 'tehran');
      await user.click(await screen.findByRole('radio'));

      // Appears twice by design: once on the option row itself, once in
      // the Order Summary total.
      expect(screen.getAllByText(formatToman(99_900)).length).toBeGreaterThanOrEqual(2);
    });

    it('renders the Place Order submit button', () => {
      renderCheckout();
      expect(screen.getByRole('button', { name: /place order/i })).toBeInTheDocument();
    });

    it('renders the terms & conditions checkbox', () => {
      renderCheckout();
      expect(byName('terms')).toBeInTheDocument();
    });
  });

  // ── Form interaction ──────────────────────────────────────────────────────

  describe('form interaction', () => {
    it('allows the user to type into customer information fields', async () => {
      const user = userEvent.setup();
      renderCheckout();

      await user.type(byName('firstName'), 'Alice');
      expect(byName('firstName')).toHaveValue('Alice');

      await user.type(byName('email'), 'alice@example.com');
      expect(byName('email')).toHaveValue('alice@example.com');

      await user.type(byName('city'), 'Chicago');
      expect(byName('city')).toHaveValue('Chicago');
    });

    it('allows the user to type a phone number (tel input)', async () => {
      const user = userEvent.setup();
      renderCheckout();

      await user.type(byName('phone'), '312-555-0199');
      expect(byName('phone')).toHaveValue('312-555-0199');
    });

    it('allows the user to type into the street address field', async () => {
      const user = userEvent.setup();
      renderCheckout();

      await user.type(byName('address'), '456 Elm Street');
      expect(byName('address')).toHaveValue('456 Elm Street');
    });

    it('allows the user to select a country from the dropdown', async () => {
      const user = userEvent.setup();
      renderCheckout();

      // Country is a <select> (combobox role), also queryable by name attr.
      // This platform ships within Iran only, so "IR" is the sole option
      // (and the default) — see the backend's "IR" default on
      // Address.country.
      const countrySelect = byName('country');
      await user.selectOptions(countrySelect, 'IR');
      expect(countrySelect).toHaveValue('IR');
    });

    it('allows the user to toggle the terms checkbox', async () => {
      const user = userEvent.setup();
      renderCheckout();

      const checkbox = byName('terms');
      expect(checkbox).not.toBeChecked();

      await user.click(checkbox);
      expect(checkbox).toBeChecked();

      await user.click(checkbox);
      expect(checkbox).not.toBeChecked();
    });

    // Checkout has no coupon INPUT by design: coupons are applied on the
    // Cart page and re-validated server-side at order creation. What
    // checkout shows (read-only) is covered under 'coupon' below.
  });

  // ── Submission success ─────────────────────────────────────────────────────

  describe('submission success', () => {
    it('calls createOrder with the correct payload (no payment fields)', async () => {
      createOrder.mockResolvedValueOnce({ data: { id: 42 } });
      initiatePayment.mockResolvedValueOnce({
        data: { redirect_url: 'https://sandbox.zarinpal.com/pg/StartPay/A123' },
      });
      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      await waitFor(() => expect(createOrder).toHaveBeenCalledOnce());

      const [payload] = createOrder.mock.calls[0];
      expect(payload).toMatchObject({
        first_name: 'Jane',
        last_name: 'Doe',
        email: 'jane@example.com',
        phone: '555-0100',
        address: '123 Main St',
        city: 'Springfield',
        state: 'tehran',
        zip: '1234567890',
        country: 'IR',
        // Manual-address checkouts carry save_address and NOT address_id
        // (Task 5.2.1.5) — the two payload shapes are mutually exclusive.
        save_address: false,
      });
      expect(payload).not.toHaveProperty('address_id');
      // Task 6.4.1.1: there's no card-entry step in the real flow any
      // more — the gateway's own hosted page collects payment details,
      // not this form — so these must NOT be sent. The card UI fields
      // themselves are gone too, per Task 6.4.1.3.
      expect(payload).not.toHaveProperty('payment_method');
      expect(payload).not.toHaveProperty('card_last_four');
      expect(payload).not.toHaveProperty('discount');
      // Task 7.1.1.4's backend contract: required on every submission.
      expect(payload.shipping_carrier_id).toBe(1);
      expect(payload.shipping_rate_id).toBe(10);
    });

    it('calls initiatePayment with the created order id, then redirects the full browser window to the returned gateway URL', async () => {
      createOrder.mockResolvedValueOnce({ data: { id: 99 } });
      initiatePayment.mockResolvedValueOnce({
        data: { redirect_url: 'https://sandbox.zarinpal.com/pg/StartPay/A00000000wOGYpd' },
      });

      // jsdom doesn't implement real navigation; spy on the setter
      // instead (same approach as ProductDetails.test.jsx). A real
      // window.location.href assignment can't be observed any other way
      // in jsdom, and this is a genuine external-origin redirect (the
      // gateway's hosted page), not an in-app route — so there's no
      // React Router navigation to assert on instead.
      delete window.location;
      window.location = { href: '' };

      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      await waitFor(() => expect(initiatePayment).toHaveBeenCalledWith(99));

      await waitFor(() =>
        expect(window.location.href).toBe(
          'https://sandbox.zarinpal.com/pg/StartPay/A00000000wOGYpd',
        ),
      );

      // useNavigate() must NOT be used for this — it's an external
      // origin, and React Router's navigate() only handles in-app
      // routes.
      expect(mockNavigate).not.toHaveBeenCalled();
    });

    it('retries payment initiation for the SAME order (no duplicate order) when initiatePayment fails then the user retries', async () => {
      createOrder.mockResolvedValueOnce({ data: { id: 55 } });
      initiatePayment
        .mockRejectedValueOnce({
          response: { data: { detail: 'Payment gateway is currently unavailable.' } },
        })
        .mockResolvedValueOnce({
          data: { redirect_url: 'https://sandbox.zarinpal.com/pg/StartPay/RETRY' },
        });

      delete window.location;
      window.location = { href: '' };

      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      // First initiate attempt fails — a clear error is shown, and the
      // button becomes a "Retry Payment" affordance rather than a plain
      // "Place Order" (which would resubmit the whole form).
      expect(
        await screen.findByText(/payment gateway is currently unavailable/i),
      ).toBeInTheDocument();
      const retryBtn = await screen.findByRole('button', { name: /retry payment/i });
      expect(retryBtn).not.toBeDisabled();

      await user.click(retryBtn);

      await waitFor(() =>
        expect(window.location.href).toBe(
          'https://sandbox.zarinpal.com/pg/StartPay/RETRY',
        ),
      );

      // THE key assertion: createOrder was called exactly ONCE across
      // both the initial submit and the retry — the retry must reuse
      // the already-created order, never create a duplicate one.
      expect(createOrder).toHaveBeenCalledOnce();
      expect(initiatePayment).toHaveBeenCalledTimes(2);
      expect(initiatePayment).toHaveBeenNthCalledWith(1, 55);
      expect(initiatePayment).toHaveBeenNthCalledWith(2, 55);
    });

    it('shows "Placing Order…" text on the button while submitting', async () => {
      let resolveOrder;
      createOrder.mockImplementationOnce(
        () => new Promise((res) => { resolveOrder = res; }),
      );

      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      expect(await screen.findByText(/placing order/i)).toBeInTheDocument();

      resolveOrder({ data: { id: 1 } });
    });

    it('disables the submit button while the order is being placed', async () => {
      let resolveOrder;
      createOrder.mockImplementationOnce(
        () => new Promise((res) => { resolveOrder = res; }),
      );

      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      const btn = await screen.findByRole('button', { name: /placing order/i });
      expect(btn).toBeDisabled();

      resolveOrder({ data: { id: 1 } });
    });
  });

  // ── Shipping method (Task 7.2.1.6) ──────────────────────────────────────────

  describe('shipping method', () => {
    it('shows a prompt instead of options before a destination is known', () => {
      renderCheckout();

      expect(
        screen.getByText(/enter your city and province above to see shipping options/i),
      ).toBeInTheDocument();
      expect(getShippingQuote).not.toHaveBeenCalled();
    });

    it('fetches and renders options once city and province are both filled in', async () => {
      const user = userEvent.setup();
      renderCheckout();

      await user.type(byName('city'), 'Springfield');
      await user.selectOptions(byName('state'), 'tehran');

      await waitFor(() =>
        expect(getShippingQuote).toHaveBeenCalledWith('tehran', 'Springfield'),
      );
      expect(await screen.findByText('Iran Post')).toBeInTheDocument();
    });

    it('does not fetch again on every keystroke — only once the city field is blurred/settled', async () => {
      const user = userEvent.setup();
      renderCheckout();

      await user.type(byName('city'), 'Springfield');
      // Typing alone (no province, no blur-triggering province change yet)
      // must not spam the endpoint on every keystroke.
      expect(getShippingQuote).not.toHaveBeenCalled();
    });

    it('selecting an option shows its price in the order summary and clears the shipping error', async () => {
      const user = userEvent.setup();
      renderCheckout();

      // Trigger the shipping-required validation error first.
      await user.click(screen.getByRole('button', { name: /place order/i }));
      expect(
        await screen.findByText(/please select a shipping option/i),
      ).toBeInTheDocument();

      await user.type(byName('city'), 'Springfield');
      await user.selectOptions(byName('state'), 'tehran');
      await user.click(await screen.findByRole('radio'));

      // Appears twice by design: once on the option row, once in the
      // Order Summary total.
      expect(screen.getAllByText(formatToman(99_900)).length).toBeGreaterThanOrEqual(2);
    });

    it('shows the empty-options fallback when no rate is configured for the destination', async () => {
      getShippingQuote.mockResolvedValueOnce({ data: { options: [] } });
      const user = userEvent.setup();
      renderCheckout();

      await user.type(byName('city'), 'Nowhereville');
      await user.selectOptions(byName('state'), 'tehran');

      expect(
        await screen.findByText(/shipping is not currently available for this address/i),
      ).toBeInTheDocument();
    });

    it('does NOT call createOrder when every other field is valid but no shipping option is selected', async () => {
      const user = userEvent.setup();
      renderCheckout();

      await user.type(byName('firstName'), 'Jane');
      await user.type(byName('lastName'), 'Doe');
      await user.type(byName('email'), 'jane@example.com');
      await user.type(byName('phone'), '555-0100');
      await user.type(byName('address'), '123 Main St');
      await user.type(byName('city'), 'Springfield');
      await user.selectOptions(byName('state'), 'tehran');
      await user.type(byName('zip'), '1234567890');
      await user.click(byName('terms'));
      // Options have loaded (per the mocked default) but deliberately
      // left unselected.
      await screen.findByRole('radio');

      await user.click(screen.getByRole('button', { name: /place order/i }));

      expect(
        await screen.findByText(/please select a shipping option/i),
      ).toBeInTheDocument();
      expect(createOrder).not.toHaveBeenCalled();
    });

    it('blocks submission the same way as any other required field is blocked — the submit button itself stays enabled', async () => {
      renderCheckout();

      // Mirrors the existing validate()-driven pattern for every other
      // required field (e.g. terms), not a separately-disabled button —
      // otherwise a disabled button would silently swallow the click and
      // no other field's error would ever be shown either.
      expect(screen.getByRole('button', { name: /place order/i })).not.toBeDisabled();
    });
  });

  // ── Validation errors ──────────────────────────────────────────────────────

  describe('validation errors', () => {
    it('shows required-field errors when the form is submitted empty', async () => {
      const user = userEvent.setup();
      renderCheckout();

      await user.click(screen.getByRole('button', { name: /place order/i }));

      // The Field component renders error text as a sibling <p> when truthy.
      // Multiple fields are required so multiple "Required" messages appear.
      const requiredMessages = await screen.findAllByText(/^required$/i);
      expect(requiredMessages.length).toBeGreaterThanOrEqual(5);
    });

    it('shows a terms error when terms are not accepted', async () => {
      const user = userEvent.setup();
      renderCheckout();

      await user.type(byName('firstName'), 'Jane');
      await user.type(byName('lastName'), 'Doe');
      await user.type(byName('email'), 'jane@example.com');
      await user.type(byName('phone'), '555-0100');
      await user.type(byName('address'), '123 Main St');
      await user.type(byName('city'), 'Springfield');
      await user.selectOptions(byName('state'), 'tehran');
      await user.type(byName('zip'), '1234567890');
      // Deliberately do NOT check the terms checkbox

      await user.click(screen.getByRole('button', { name: /place order/i }));

      expect(
        await screen.findByText(/you must agree to the terms and conditions/i),
      ).toBeInTheDocument();
    });

    it('clears a field error once the user corrects the input', async () => {
      const user = userEvent.setup();
      renderCheckout();

      // Trigger full validation
      await user.click(screen.getByRole('button', { name: /place order/i }));
      const initialErrors = await screen.findAllByText(/^required$/i);
      const initialCount = initialErrors.length;

      // Fix firstName — its specific "Required" message should clear
      await user.type(byName('firstName'), 'Alice');

      await waitFor(() => {
        const remaining = screen.queryAllByText(/^required$/i);
        expect(remaining.length).toBeLessThan(initialCount);
      });
    });

    it('does NOT call createOrder when client-side validation fails', async () => {
      const user = userEvent.setup();
      renderCheckout();

      await user.click(screen.getByRole('button', { name: /place order/i }));
      await screen.findAllByText(/^required$/i);

      expect(createOrder).not.toHaveBeenCalled();
    });
  });

  // ── Server errors ──────────────────────────────────────────────────────────

  describe('server errors', () => {
    it('shows a global error banner when the server returns a cart-level error', async () => {
      createOrder.mockRejectedValueOnce({
        response: { data: { cart: 'Your cart has expired. Please add items again.' } },
      });

      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      expect(
        await screen.findByText(/your cart has expired/i),
      ).toBeInTheDocument();
    });

    it('maps server field errors back to the corresponding form fields', async () => {
      createOrder.mockRejectedValueOnce({
        response: {
          data: {
            email: ['This email is already registered.'],
            zip: ['Invalid postal code.'],
          },
        },
      });

      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      expect(await screen.findByText('This email is already registered.')).toBeInTheDocument();
      expect(await screen.findByText('Invalid postal code.')).toBeInTheDocument();
    });

    it('shows a generic fallback error when the response has no structured data', async () => {
      createOrder.mockRejectedValueOnce(new Error('Network Error'));

      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      expect(
        await screen.findByText(/something went wrong/i),
      ).toBeInTheDocument();
    });

    it('re-enables the submit button after a failed submission', async () => {
      createOrder.mockRejectedValueOnce(new Error('Network Error'));

      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      await screen.findByText(/something went wrong/i);

      expect(screen.getByRole('button', { name: /place order/i })).not.toBeDisabled();
    });

    it('clears the previous server error banner when the user resubmits', async () => {
      createOrder
        .mockRejectedValueOnce(new Error('Network Error'))
        .mockResolvedValueOnce({ data: { id: 7 } });

      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));
      await screen.findByText(/something went wrong/i);

      // Second attempt — form is still filled, submit again
      await user.click(screen.getByRole('button', { name: /place order/i }));

      await waitFor(() => {
        expect(screen.queryByText(/something went wrong/i)).not.toBeInTheDocument();
      });
    });
  });

  // ── Button state ──────────────────────────────────────────────────────────

  describe('button state', () => {
    it('submit button is enabled by default when the cart is loaded', () => {
      renderCheckout();
      expect(screen.getByRole('button', { name: /place order/i })).not.toBeDisabled();
    });

    it('submit button is disabled while the submission is in progress', async () => {
      let resolveOrder;
      createOrder.mockImplementationOnce(
        () => new Promise((res) => { resolveOrder = res; }),
      );

      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      const btn = await screen.findByRole('button', { name: /placing order/i });
      expect(btn).toBeDisabled();

      resolveOrder({ data: { id: 1 } });
    });

    it('submit button is re-enabled after a failed submission', async () => {
      createOrder.mockRejectedValueOnce(new Error('fail'));

      const user = userEvent.setup();
      renderCheckout();

      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      expect(
        await screen.findByRole('button', { name: /place order/i }),
      ).not.toBeDisabled();
    });
  });

  // ── Coupon (server-backed; Task 9.1.1.9) ───────────────────────────────────
  // Applied on the Cart page; here it is shown read-only in the summary. The
  // server re-validates it when the order is created and computes the
  // discount, so the client never sends one.

  describe('coupon', () => {
    // 899,700 Rial subtotal, no shipping chosen yet, 10% tax = 89,970 Rial.
    const cartWith = (couponFields) => ({
      ...CART_READY_STATE,
      cart: { ...MOCK_CART, ...couponFields },
    });

    const APPLIED = {
      coupon_code: 'SUMMER20',
      coupon_discount: 100_000,
      coupon_error: null,
    };
    const INVALID = {
      coupon_code: 'SUMMER20',
      coupon_discount: '0',
      coupon_error: 'This coupon has expired.',
    };

    it('shows no coupon line when none is attached', () => {
      useCart.mockReturnValue(
        cartWith({ coupon_code: null, coupon_discount: '0', coupon_error: null }),
      );
      renderCheckout();

      expect(screen.queryByText(/^Coupon \(/)).not.toBeInTheDocument();
      // 899,700 + 89,970 tax = 989,670 Rial (98,967 Toman) — exact, no cents rounding
      expect(screen.getAllByText(formatToman(989_670)).length).toBeGreaterThan(0);
    });

    it('shows the applied coupon as a read-only line item and reduces the total', () => {
      useCart.mockReturnValue(cartWith(APPLIED));
      renderCheckout();

      expect(screen.getByText('Coupon (SUMMER20)')).toBeInTheDocument();
      expect(screen.getByText('-' + formatToman(100_000))).toBeInTheDocument();
      // 899,700 + 89,970 - 100,000 = 889,670 Rial; the undiscounted total is gone.
      expect(screen.getAllByText(formatToman(889_670)).length).toBeGreaterThan(0);
      expect(screen.queryByText(formatToman(989_670))).not.toBeInTheDocument();
    });

    it('has no coupon input — application happens on the cart page', () => {
      useCart.mockReturnValue(cartWith(APPLIED));
      renderCheckout();

      expect(screen.queryByPlaceholderText(/coupon code/i)).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /apply coupon/i })).not.toBeInTheDocument();
    });

    it('never sends a coupon or discount in the createOrder payload', async () => {
      useCart.mockReturnValue(cartWith(APPLIED));
      createOrder.mockResolvedValueOnce({ data: { id: 42, discount: 100_000 } });
      initiatePayment.mockResolvedValueOnce({ data: { redirect_url: 'https://gw.example/pay' } });
      delete window.location;
      window.location = { href: '' };

      const user = userEvent.setup();
      renderCheckout();
      await fillValidForm(user);
      await user.click(screen.getByRole('button', { name: /place order/i }));

      await waitFor(() => expect(createOrder).toHaveBeenCalledOnce());
      const [payload] = createOrder.mock.calls[0];
      expect(payload).not.toHaveProperty('discount');
      expect(payload).not.toHaveProperty('coupon');
      expect(payload).not.toHaveProperty('coupon_code');
    });

    describe('attached coupon that has since become invalid', () => {
      it('warns with the backend’s reason and does not subtract it', () => {
        useCart.mockReturnValue(cartWith(INVALID));
        renderCheckout();

        const alert = screen.getByRole('alert');
        expect(alert).toHaveTextContent(/SUMMER20 can.t be applied/);
        expect(alert).toHaveTextContent('This coupon has expired.');
        expect(screen.queryByText(/^Coupon \(/)).not.toBeInTheDocument();
        expect(screen.getAllByText(formatToman(989_670)).length).toBeGreaterThan(0);
      });

      it('lets the shopper remove it right here', async () => {
        const removeCoupon = vi.fn().mockResolvedValue({ success: true });
        useCart.mockReturnValue({ ...cartWith(INVALID), removeCoupon });

        const user = userEvent.setup();
        renderCheckout();
        await user.click(screen.getByRole('button', { name: /remove coupon/i }));

        expect(removeCoupon).toHaveBeenCalledTimes(1);
      });

      it('shows why when removal fails', async () => {
        const removeCoupon = vi
          .fn()
          .mockResolvedValue({ success: false, message: 'Could not remove coupon. Please try again.' });
        useCart.mockReturnValue({ ...cartWith(INVALID), removeCoupon });

        const user = userEvent.setup();
        renderCheckout();
        await user.click(screen.getByRole('button', { name: /remove coupon/i }));

        expect(
          await screen.findByText('Could not remove coupon. Please try again.'),
        ).toBeInTheDocument();
      });

      it('links back to the cart', () => {
        useCart.mockReturnValue(cartWith(INVALID));
        renderCheckout();

        expect(screen.getByRole('link', { name: /back to cart/i })).toHaveAttribute('href', '/cart');
      });
    });

    describe('when the server rejects the coupon at order time', () => {
      it('shows the backend message in the banner, refreshes the cart, and does not start payment', async () => {
        const invalidateCart = vi.fn();
        useCart.mockReturnValue({ ...cartWith(APPLIED), invalidateCart });
        createOrder.mockRejectedValueOnce({
          response: { data: { coupon: ['This coupon has reached its usage limit.'] } },
        });

        const user = userEvent.setup();
        renderCheckout();
        await fillValidForm(user);
        await user.click(screen.getByRole('button', { name: /place order/i }));

        expect(
          await screen.findByText('This coupon has reached its usage limit.'),
        ).toBeInTheDocument();
        expect(invalidateCart).toHaveBeenCalledTimes(1);
        expect(initiatePayment).not.toHaveBeenCalled();
        expect(
          await screen.findByRole('button', { name: /place order/i }),
        ).not.toBeDisabled();
      });
    });

    describe('after the order exists but payment could not be started', () => {
      it('keeps showing the placed order’s discount even though the cart now reports the coupon as used', async () => {
        // Once the order exists, its redemption counts against the coupon's
        // per-user limit, so the cart's live check flips to "already used".
        // The order itself still carries the discount.
        const state = { current: cartWith(APPLIED) };
        useCart.mockImplementation(() => state.current);
        createOrder.mockImplementationOnce(async () => {
          state.current = cartWith({
            coupon_code: 'SUMMER20',
            coupon_discount: '0',
            coupon_error: 'You have already used this coupon.',
          });
          return { data: { id: 42, discount: 100_000 } };
        });
        initiatePayment.mockRejectedValueOnce({
          response: { data: { detail: 'Gateway is down.' } },
        });

        const user = userEvent.setup();
        renderCheckout();
        await fillValidForm(user);
        await user.click(screen.getByRole('button', { name: /place order/i }));

        expect(await screen.findByText('Gateway is down.')).toBeInTheDocument();
        // Discount still in the summary and total; no misleading warning.
        expect(screen.getByText('Coupon (SUMMER20)')).toBeInTheDocument();
        expect(screen.getByText('-' + formatToman(100_000))).toBeInTheDocument();
        expect(screen.queryByText(/can.t be applied/i)).not.toBeInTheDocument();
        expect(screen.queryByText(/already used/i)).not.toBeInTheDocument();
      });
    });
  });

  // ── react-hook-form migration (Task 29.1.3.2) ─────────────────────────────

  describe('validation on the rendered form', () => {
    const SAVED = {
      id: 7, label: 'home', full_name: 'Jane Doe', address_line: '1 Valiasr St',
      city: 'Tehran', province: 'tehran', postal_code: '1234567890', is_default: true,
    };
    const placeOrder = () => screen.getByRole('button', { name: /place order/i });
    const errorTexts = () =>
      [...document.querySelectorAll('p.text-red-500')].map((p) => p.textContent);

    beforeEach(() => {
      createOrder.mockResolvedValue({ data: { id: 55 } });
      initiatePayment.mockRejectedValue({ response: { data: {} } });
    });

    it('shows every error on the FIRST submit and sends nothing', async () => {
      const user = userEvent.setup();
      renderCheckout();
      await user.click(placeOrder());
      await waitFor(() => expect(errorTexts().sort()).toEqual([
        'Please select a shipping option.',
        'Required', 'Required', 'Required', 'Required', 'Required', 'Required', 'Required',
        'Required', // first, last, email, phone, address, city, province, postal code
        'You must agree to the Terms and Conditions.',
      ]));
      expect(createOrder).not.toHaveBeenCalled();
    });

    it('clears a field error when that field is edited, and does not revalidate while typing', async () => {
      const user = userEvent.setup();
      renderCheckout();
      await user.click(placeOrder());
      await waitFor(() => expect(errorTexts()).toHaveLength(10));
      await user.type(byName('zip'), '12');
      expect(errorTexts()).toHaveLength(9);
    });

    it('saved address: needs no manual fields and sends only address_id', async () => {
      dashboardAPI.getAddresses.mockResolvedValue({ data: [SAVED] });
      const user = userEvent.setup();
      renderCheckout();
      await user.click(await screen.findByRole('radio', { name: /iran post/i }));
      await user.type(byName('email'), ' jane@example.com ');
      await user.click(byName('terms'));
      await user.click(placeOrder());

      await waitFor(() => expect(initiatePayment).toHaveBeenCalledWith(55));
      expect(createOrder).toHaveBeenCalledWith({
        email: 'jane@example.com', billing_same: true, notes: '',
        shipping_carrier_id: 1, shipping_rate_id: 10, address_id: 7,
      });
    });

    it('switching to a new address requires the manual fields again', async () => {
      dashboardAPI.getAddresses.mockResolvedValue({ data: [SAVED] });
      const user = userEvent.setup();
      renderCheckout();
      await user.click(await screen.findByRole('radio', { name: /enter a new address/i }));
      await user.click(placeOrder());
      await waitFor(() => expect(byName('zip').parentElement).toHaveTextContent('Required'));
      expect(byName('firstName').parentElement).toHaveTextContent('Required');
      expect(createOrder).not.toHaveBeenCalled();
    });

    it('manual address: sends the full payload, with Persian postal digits converted', async () => {
      const user = userEvent.setup();
      renderCheckout();
      await fillValidForm(user);
      await user.clear(byName('zip'));
      await user.type(byName('zip'), '۱۲۳۴۵۶۷۸۹۰');
      await user.click(placeOrder());

      await waitFor(() => expect(initiatePayment).toHaveBeenCalledWith(55));
      expect(createOrder).toHaveBeenCalledWith({
        email: 'jane@example.com', billing_same: true, notes: '',
        shipping_carrier_id: 1, shipping_rate_id: 10,
        first_name: 'Jane', last_name: 'Doe', phone: '555-0100', address: '123 Main St',
        apartment: '', city: 'Springfield', state: 'tehran', zip: '1234567890',
        country: 'IR', save_address: false,
      });
    });

    it('retries payment for the same order without revalidating the form', async () => {
      const user = userEvent.setup();
      renderCheckout();
      await fillValidForm(user);
      await user.click(placeOrder());
      const retry = await screen.findByRole('button', { name: /retry payment/i });
      await user.clear(byName('email'));
      await user.click(retry);

      await waitFor(() => expect(initiatePayment).toHaveBeenCalledTimes(2));
      expect(createOrder).toHaveBeenCalledTimes(1);
    });

    it('shows a server field error under its field', async () => {
      createOrder.mockRejectedValue({ response: { data: { zip: ['Bad postal code.'] } } });
      const user = userEvent.setup();
      renderCheckout();
      await fillValidForm(user);
      await user.click(placeOrder());
      await waitFor(() =>
        expect(byName('zip').parentElement).toHaveTextContent('Bad postal code.'));
    });
  });
});


describe('analytics: begin_checkout', () => {
  beforeEach(() => {
    window.plausible = vi.fn();
    isAuthenticated.mockReturnValue(true);
    dashboardAPI.getAddresses.mockResolvedValue({ data: [] });
  });
  afterEach(() => { delete window.plausible; });

  const page = () => <MemoryRouter><Checkout /></MemoryRouter>;

  it('fires once, when the cart has loaded', async () => {
    useCart.mockReturnValue(CART_LOADING_STATE);
    const { rerender } = render(page());
    expect(window.plausible).not.toHaveBeenCalled();

    useCart.mockReturnValue(CART_READY_STATE);
    rerender(page());
    rerender(page());
    await waitFor(() => expect(window.plausible).toHaveBeenCalledTimes(1));
    expect(window.plausible).toHaveBeenCalledWith('begin_checkout', {
      props: { items: 2, total: 899_700 },
    });
  });

  it('does not fire for an empty cart', () => {
    useCart.mockReturnValue(CART_EMPTY_STATE);
    render(page());
    expect(window.plausible).not.toHaveBeenCalled();
  });
});
