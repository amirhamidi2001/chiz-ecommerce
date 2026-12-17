// src/pages/Checkout.jsx
import { useState, useEffect, useRef } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useCart } from '../context/CartContext';
import { createOrder, initiatePayment, isAuthenticated, dashboardAPI, getShippingQuote } from '../services/api';
import AddressPicker from '../components/AddressPicker';
import ShippingOptionPicker from '../components/ShippingOptionPicker';
import { NEW_ADDRESS } from '../utils/address';
import { IRAN_PROVINCES, isValidPostalCode } from '../constants/provinces';
import { formatToman, percentOfRial } from '../utils/money';
import { trackBeginCheckout } from '../utils/analytics';
import { TAX_BASIS_POINTS } from '../constants/pricing';

// Tax rate (basis points) and integer rounding: constants/pricing.js + utils/money.js.

// ─── Field component ──────────────────────────────────────────────────────────
const Field = ({ label, required, error, children }) => (
  <div>
    <label className="block text-sm font-medium mb-1">
      {label} {required && <span className="text-red-500">*</span>}
    </label>
    {children}
    {error && <p className="text-red-500 text-xs mt-1">{error}</p>}
  </div>
);

const inputCls = (err) =>
  `w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-teal-500 ${err ? 'border-red-400 bg-red-50' : 'border-gray-300'
  }`;

// ─── Step header ─────────────────────────────────────────────────────────────
const StepHeader = ({ num, title }) => (
  <div className="flex items-center gap-3 p-5 bg-gray-50 border-b">
    <div className="w-8 h-8 bg-teal-600 text-white rounded-full flex items-center justify-center text-sm font-bold flex-shrink-0">
      {num}
    </div>
    <h3 className="text-lg font-semibold">{title}</h3>
  </div>
);

// ─── Main component ───────────────────────────────────────────────────────────
const Checkout = () => {
  const navigate = useNavigate();
  const { cart, loading: cartLoading, fetchCart, refreshCart, removeCoupon } = useCart();

  // ── Redirect unauthenticated users ────────────────────────────────────────
  useEffect(() => {
    if (!isAuthenticated()) {
      navigate('/login?redirect=/checkout');
    }
  }, []);

  // ── Reload cart on mount ───────────────────────────────────────────────────
  useEffect(() => {
    fetchCart();
  }, []);

  // ── Form state ─────────────────────────────────────────────────────────────
  const [form, setForm] = useState({
    firstName: '',
    lastName: '',
    email: '',
    phone: '',
    address: '',
    apartment: '',
    city: '',
    state: '',
    zip: '',
    country: 'IR',
    billingSame: true,
    saveAddress: false,
    terms: false,
    notes: '',
  });

  // ── Saved address book (Task 5.2.1.3/5.2.1.5) ──────────────────────────────
  // Checkout is authenticated-only (the effect above redirects anonymous
  // visitors, and the backend's POST /api/orders/ is IsAuthenticated), so
  // there's no guest branch here: every shopper who reaches this page can
  // have saved addresses. Anonymous users get as far as a guest CART, but
  // not to order placement.
  const [addresses, setAddresses] = useState([]);
  // Initialised from auth state rather than defaulting to true and
  // immediately setting it false in the effect — that synchronous
  // setState triggers a cascading re-render (and React's lint rule).
  const [addressesLoading, setAddressesLoading] = useState(() => isAuthenticated());
  // Which saved address is selected, or NEW_ADDRESS for the manual form.
  const [selectedAddressId, setSelectedAddressId] = useState(NEW_ADDRESS);

  useEffect(() => {
    if (!isAuthenticated()) return;
    dashboardAPI
      .getAddresses()
      .then(({ data }) => {
        const list = data?.results ?? data ?? [];
        setAddresses(list);
        // Preselect the user's default address if they have one — the
        // common case is shipping to the same place as last time.
        const preferred = list.find((a) => a.is_default) ?? list[0];
        if (preferred) setSelectedAddressId(preferred.id);
      })
      .catch(() => {
        // A failure here is non-fatal: fall back to the manual form
        // rather than blocking checkout entirely.
        setAddresses([]);
      })
      .finally(() => setAddressesLoading(false));
  }, []);

  const usingSavedAddress =
    selectedAddressId !== NEW_ADDRESS && selectedAddressId != null;

  // ── Shipping options (Task 7.2.1.6) ───────────────────────────────────────
  // Task 7.1.1.4 made shipping_carrier_id/shipping_rate_id REQUIRED on
  // POST /api/orders/ — the customer must pick a specific carrier+rate
  // here before submitting, resolved via POST /api/shipping/quote/ against
  // whatever destination (province+city) they've entered/selected so far.
  const [shippingOptions, setShippingOptions] = useState([]);
  const [shippingLoading, setShippingLoading] = useState(false);
  const [shippingError, setShippingError] = useState('');
  const [selectedShipping, setSelectedShipping] = useState(null);
  // Distinguishes "never queried yet" (show a prompt) from "queried and
  // got zero options back" (ShippingOptionPicker's own empty-state
  // message) — both look like an empty shippingOptions array otherwise.
  const [hasShippingDestination, setHasShippingDestination] = useState(false);

  const fetchShippingOptions = async (province, city) => {
    if (!province || !city) return;
    setHasShippingDestination(true);
    setShippingLoading(true);
    setShippingError('');
    setSelectedShipping(null);
    try {
      const { data } = await getShippingQuote(province, city);
      setShippingOptions(data?.options ?? []);
    } catch {
      setShippingOptions([]);
      setShippingError('Could not load shipping options. Please try again.');
    } finally {
      setShippingLoading(false);
    }
  };

  // Switching between "saved address" and "new address" changes the
  // destination entirely — any previously-fetched options/selection no
  // longer necessarily apply, so clear them rather than leave a stale
  // choice sitting in state.
  useEffect(() => {
    setSelectedShipping(null);
    setShippingOptions([]);
    setShippingError('');
    setHasShippingDestination(false);
  }, [usingSavedAddress]);

  // Saved addresses already carry a complete province+city, so fetch
  // options as soon as one is selected — no blur/submit step needed.
  useEffect(() => {
    if (!usingSavedAddress) return;
    const addr = addresses.find((a) => String(a.id) === String(selectedAddressId));
    if (addr) fetchShippingOptions(addr.province, addr.city);
  }, [usingSavedAddress, selectedAddressId, addresses]);

  // Manual entry: city is free text, so firing on every keystroke would
  // spam the endpoint — fetch on blur instead (once the shopper has
  // finished typing), and also when province changes afterward.
  const handleCityBlur = () => {
    if (!usingSavedAddress && form.city.trim() && form.state) {
      fetchShippingOptions(form.state, form.city.trim());
    }
  };

  const handleProvinceChange = (e) => {
    handleChange(e);
    if (!usingSavedAddress && form.city.trim() && e.target.value) {
      fetchShippingOptions(e.target.value, form.city.trim());
    }
  };

  // "Try a different address" from the empty-options fallback: send the
  // shopper back to whichever address input actually determines the
  // destination, rather than leaving them stuck looking at a dead end.
  const handleChangeShippingAddress = () => {
    if (usingSavedAddress) {
      setSelectedAddressId(NEW_ADDRESS);
      return;
    }
    const cityField = document.querySelector('[name="city"]');
    cityField?.focus();
    cityField?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  const [errors, setErrors] = useState({});
  const [submitting, setSubmitting] = useState(false);
  const [serverError, setServerError] = useState('');
  // Task 6.4.1.1: set once createOrder() succeeds, so a failed
  // initiatePayment() call (e.g. the gateway is down) can be retried
  // against the SAME already-created PENDING order, instead of
  // resubmitting the form and creating a duplicate order.
  const [pendingOrderId, setPendingOrderId] = useState(null);
  const [paymentInitError, setPaymentInitError] = useState('');
  // The order createOrder() returned. Once it exists its discount is final
  // (server-computed and baked into the order); the cart's own live coupon
  // check can no longer be trusted for display, because the new order's
  // redemption now counts against the coupon's per-user limit.
  const [placedOrder, setPlacedOrder] = useState(null);
  const [removingCoupon, setRemovingCoupon] = useState(false);
  const [couponRemoveError, setCouponRemoveError] = useState('');

  // ── Derived totals ─────────────────────────────────────────────────────────
  // The discount is never client-controlled and never sent to the server —
  // checkout submits no coupon field at all. The coupon is applied to the
  // cart on the Cart page; the server re-validates it and computes the
  // discount when the order is created. What's shown here is read-only:
  // the cart's live coupon_discount, or — once the order exists — that
  // order's own final discount.
  const subtotal = Number(cart?.subtotal ?? 0);
  const shippingCost = selectedShipping ? Number(selectedShipping.price) : 0;
  const tax = percentOfRial(subtotal, TAX_BASIS_POINTS);
  const couponCode = cart?.coupon_code ?? null;
  const couponError = cart?.coupon_error ?? null;
  const liveDiscount = couponCode && !couponError ? Number(cart?.coupon_discount) || 0 : 0;
  const discount = placedOrder ? Number(placedOrder.discount ?? 0) || 0 : liveDiscount;
  // An attached coupon that no longer applies is NOT reducing the total;
  // say so (and offer removal) rather than silently showing a higher price.
  const showCouponProblem = Boolean(couponCode && couponError && !placedOrder);
  const total = subtotal + shippingCost + tax - discount;
  const items = cart?.items ?? [];

  // Once per visit, when the page first has something to check out. An empty
  // cart or a signed-out visitor (redirected above) is not a checkout.
  const beganCheckout = useRef(false);
  useEffect(() => {
    if (beganCheckout.current || cartLoading || items.length === 0 || !isAuthenticated()) return;
    beganCheckout.current = true;
    trackBeginCheckout(cart);
  }, [cart, cartLoading, items.length]);

  // ── Input handlers ──────────────────────────────────────────────────────────
  const handleChange = (e) => {
    const { name, value, type, checked } = e.target;
    setForm((prev) => ({ ...prev, [name]: type === 'checkbox' ? checked : value }));
    if (errors[name]) setErrors((prev) => ({ ...prev, [name]: '' }));
  };

  // ── Validation ──────────────────────────────────────────────────────────────
  const validate = () => {
    const e = {};
    if (!form.email.trim()) e.email = 'Required';
    if (!form.terms) e.terms = 'You must agree to the Terms and Conditions.';
    // Mirrors every other required-field check here — clicking submit
    // without a selection is blocked the same way an empty required text
    // field is: a validate() error, not a separately-disabled button.
    if (!selectedShipping) e.shipping = 'Please select a shipping option.';

    // Address fields are only required when the shopper is typing a new
    // address — with a saved address selected, the server resolves every
    // one of these from the stored Address (and ignores anything typed
    // here), so demanding them would block a perfectly valid checkout.
    if (!usingSavedAddress) {
      if (!form.firstName.trim()) e.firstName = 'Required';
      if (!form.lastName.trim()) e.lastName = 'Required';
      if (!form.phone.trim()) e.phone = 'Required';
      if (!form.address.trim()) e.address = 'Required';
      if (!form.city.trim()) e.city = 'Required';
      if (!form.state) e.state = 'Required';
      if (!form.zip.trim()) e.zip = 'Required';
      else if (!isValidPostalCode(form.zip)) {
        // Mirrors the backend's 10-digit Iranian postal code validator.
        e.zip = 'Enter a valid 10-digit Iranian postal code.';
      }
      if (!form.country) e.country = 'Required';
    }

    return e;
  };

  // ── Submit ──────────────────────────────────────────────────────────────────
  // Task 6.4.1.1: real payment flow. Create the order (now PENDING, per
  // Task 6.2.1.2 — payment hasn't happened yet), then ask the backend to
  // initiate payment against the configured gateway and do a REAL browser
  // navigation to its hosted page. There's no card-entry step here at all
  // any more: the gateway's own page collects payment details, not this
  // form. (The old fake card-entry UI/state itself was removed in Task
  // 6.4.1.3.)
  const initiateAndRedirect = async (orderId) => {
    try {
      const { data: paymentInit } = await initiatePayment(orderId);
      // Deliberately window.location.href, NOT navigate(): the gateway's
      // URL is a different origin entirely, and React Router's
      // useNavigate() only handles in-app SPA routes. A true external
      // redirect requires a real browser navigation. Left disabled/
      // submitting on success — the page is about to unload anyway, and
      // re-enabling the button for the brief moment before that happens
      // would just invite a double-click.
      window.location.href = paymentInit.redirect_url;
    } catch (err) {
      setPaymentInitError(
        err.response?.data?.detail
          || 'Payment could not be started, please try again.',
      );
      setSubmitting(false);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setServerError('');
    setPaymentInitError('');

    if (pendingOrderId) {
      // The order already exists (a previous initiatePayment() call
      // failed) — retry payment initiation for that SAME order rather
      // than resubmitting the form and creating a duplicate.
      setSubmitting(true);
      await initiateAndRedirect(pendingOrderId);
      return;
    }

    const validationErrors = validate();
    if (Object.keys(validationErrors).length) {
      setErrors(validationErrors);
      // Scroll to first error
      const firstField = document.querySelector('[data-error="true"]');
      firstField?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }

    if (items.length === 0) {
      setServerError('Your cart is empty. Add items before checking out.');
      return;
    }

    setSubmitting(true);
    let orderId;
    try {
      // Two mutually exclusive shapes, matching the backend contract
      // (Task 5.2.1.3): either address_id referencing a saved Address, or
      // the full set of manual fields. The server treats address_id as
      // authoritative when both are present, but sending only what's
      // actually in use keeps the request honest about intent.
      // payment_method / card_last_four are gone from this payload
      // entirely (Task 6.4.1.1) — there's no card-entry step any more.
      const payload = {
        email: form.email,
        billing_same: form.billingSame,
        notes: form.notes,
        // Task 7.1.1.4's backend contract: required regardless of whether
        // the destination came from a saved address or manual fields.
        shipping_carrier_id: selectedShipping.carrier_id,
        shipping_rate_id: selectedShipping.rate_id,
      };

      if (usingSavedAddress) {
        payload.address_id = selectedAddressId;
      } else {
        Object.assign(payload, {
          first_name: form.firstName,
          last_name: form.lastName,
          phone: form.phone,
          address: form.address,
          apartment: form.apartment,
          city: form.city,
          state: form.state,
          zip: form.zip,
          country: form.country,
          save_address: form.saveAddress,
        });
      }

      const { data: order } = await createOrder(payload);
      orderId = order.id;
      setPendingOrderId(orderId);
      setPlacedOrder(order);
    } catch (err) {
      const data = err.response?.data;
      if (data && typeof data === 'object') {
        // Map server field errors back to form
        const mapped = {};
        Object.entries(data).forEach(([key, val]) => {
          mapped[key] = Array.isArray(val) ? val[0] : String(val);
        });
        // The server re-validates the cart's coupon at order time, so it can
        // reject one that looked fine a moment ago (expired, limit hit by
        // another checkout…). There's no form field for it, so show the
        // backend's message in the banner and refresh the cart so the
        // summary reflects the coupon's real state.
        const { coupon: couponMessage, ...fieldErrors } = mapped;
        if (couponMessage) {
          setServerError(couponMessage);
          refreshCart();
        }
        if (fieldErrors.cart) {
          setServerError(fieldErrors.cart);
        } else {
          setErrors(fieldErrors);
        }
      } else {
        setServerError('Something went wrong. Please try again.');
      }
      setSubmitting(false);
      return;
    }

    await initiateAndRedirect(orderId);
  };

  const handleRemoveCoupon = async () => {
    setRemovingCoupon(true);
    setCouponRemoveError('');
    const result = await removeCoupon();
    setRemovingCoupon(false);
    if (!result.success) setCouponRemoveError(result.message);
  };

  // ── Empty cart redirect ─────────────────────────────────────────────────────
  if (!cartLoading && items.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[60vh] text-center px-4">
        <i className="bi bi-cart-x text-6xl text-gray-300 mb-4"></i>
        <h2 className="text-2xl font-bold text-gray-700 mb-2">Your cart is empty</h2>
        <p className="text-gray-500 mb-6">Add items to your cart before checking out.</p>
        <Link to="/category" className="bg-teal-600 text-white px-6 py-3 rounded-xl hover:bg-teal-700 transition">
          Continue Shopping
        </Link>
      </div>
    );
  }

  return (
    <>
      {/* Page Title */}
      <div className="bg-gray-50 py-12 border-b">
        <div className="container mx-auto px-4 flex flex-col md:flex-row justify-between items-center">
          <h1 className="text-3xl font-bold text-gray-900 mb-2 md:mb-0">Checkout</h1>
          <nav className="text-sm">
            <ol className="flex gap-2">
              <li><Link to="/" className="text-teal-700 hover:underline">Home</Link></li>
              <li className="text-gray-500">/</li>
              <li><Link to="/cart" className="text-teal-700 hover:underline">Cart</Link></li>
              <li className="text-gray-500">/</li>
              <li className="text-gray-600">Checkout</li>
            </ol>
          </nav>
        </div>
      </div>

      <section className="py-12 bg-white">
        <div className="container mx-auto px-4">
          {/* Server error banner */}
          {serverError && (
            <div className="mb-6 flex items-center gap-3 bg-red-50 border border-red-200 text-red-700 px-5 py-4 rounded-xl">
              <i className="bi bi-exclamation-triangle"></i>
              <span>{serverError}</span>
            </div>
          )}

          {/* Payment initiation error — order already exists (pendingOrderId),
              so the button below retries payment for that same order rather
              than resubmitting the form. */}
          {paymentInitError && (
            <div className="mb-6 flex items-center gap-3 bg-red-50 border border-red-200 text-red-700 px-5 py-4 rounded-xl">
              <i className="bi bi-exclamation-triangle"></i>
              <span>{paymentInitError}</span>
            </div>
          )}

          <div className="flex flex-col lg:flex-row gap-8">

            {/* ── Checkout Form ─────────────────────────────────────────── */}
            <div className="lg:w-7/12">
              <form onSubmit={handleSubmit} noValidate>

                {/* 1 — Customer Information */}
                <div className="bg-white border border-gray-100 rounded-xl shadow-sm mb-6 overflow-hidden">
                  <StepHeader num="1" title="Customer Information" />
                  <div className="p-6 space-y-4">
                    {/* Name and phone come from the saved Address when one
                        is selected (the server resolves them from it), so
                        they're only collected for a new address. Email is
                        always needed — it isn't part of an Address. */}
                    {!usingSavedAddress && (
                      <div className="grid md:grid-cols-2 gap-4">
                        <Field label="First Name" required error={errors.firstName}>
                          <input
                            type="text" name="firstName" value={form.firstName}
                            onChange={handleChange} className={inputCls(errors.firstName)}
                            data-error={!!errors.firstName} required
                          />
                        </Field>
                        <Field label="Last Name" required error={errors.lastName}>
                          <input
                            type="text" name="lastName" value={form.lastName}
                            onChange={handleChange} className={inputCls(errors.lastName)}
                            data-error={!!errors.lastName} required
                          />
                        </Field>
                      </div>
                    )}
                    <Field label="Email Address" required error={errors.email}>
                      <input
                        type="email" name="email" value={form.email}
                        onChange={handleChange} className={inputCls(errors.email)}
                        data-error={!!errors.email} required
                      />
                    </Field>
                    {!usingSavedAddress && (
                      <Field label="Phone Number" required error={errors.phone}>
                        <input
                          type="tel" name="phone" value={form.phone}
                          onChange={handleChange} className={inputCls(errors.phone)}
                          data-error={!!errors.phone} required
                        />
                      </Field>
                    )}
                  </div>
                </div>

                {/* 2 — Shipping Address */}
                <div className="bg-white border border-gray-100 rounded-xl shadow-sm mb-6 overflow-hidden">
                  <StepHeader num="2" title="Shipping Address" />

                  {/* Saved-address picker. Renders nothing at all when the
                      shopper has no saved addresses, leaving just the
                      manual form below. */}
                  <AddressPicker
                    addresses={addresses}
                    selectedId={selectedAddressId}
                    onSelect={setSelectedAddressId}
                    loading={addressesLoading}
                  />

                  {usingSavedAddress ? null : (
                    <div className="p-6 space-y-4">
                      <Field label="Street Address" required error={errors.address}>
                        <input
                          type="text" name="address" value={form.address}
                          onChange={handleChange} className={inputCls(errors.address)}
                          data-error={!!errors.address} required
                        />
                      </Field>
                      <Field label="Apartment, Suite, etc." error={errors.apartment}>
                        <input
                          type="text" name="apartment" value={form.apartment}
                          onChange={handleChange} className={inputCls(false)}
                        />
                      </Field>
                      <div className="grid md:grid-cols-3 gap-4">
                        <Field label="City" required error={errors.city}>
                          <input
                            type="text" name="city" value={form.city}
                            onChange={handleChange} onBlur={handleCityBlur}
                            className={inputCls(errors.city)}
                            data-error={!!errors.city} required
                          />
                        </Field>
                        {/* Province choices mirror the backend's IranProvince
                            enum via the shared constant — see
                            src/constants/provinces.js. */}
                        <Field label="Province" required error={errors.state}>
                          <select
                            name="state" value={form.state}
                            onChange={handleProvinceChange} className={inputCls(errors.state)}
                            data-error={!!errors.state} required
                          >
                            <option value="">Select Province</option>
                            {IRAN_PROVINCES.map((p) => (
                              <option key={p.value} value={p.value}>{p.label}</option>
                            ))}
                          </select>
                        </Field>
                        <Field label="Postal Code" required error={errors.zip}>
                          <input
                            type="text" name="zip" value={form.zip}
                            onChange={handleChange} className={inputCls(errors.zip)}
                            data-error={!!errors.zip} required
                            inputMode="numeric" maxLength={10}
                            placeholder="10 digits"
                          />
                        </Field>
                      </div>
                      <Field label="Country" required error={errors.country}>
                        <select
                          name="country" value={form.country}
                          onChange={handleChange} className={inputCls(errors.country)} required
                        >
                          <option value="">Select Country</option>
                          <option value="IR">Iran</option>
                        </select>
                      </Field>
                      <div className="space-y-2 pt-1">
                        <label className="flex items-center gap-2 cursor-pointer select-none">
                          <input
                            type="checkbox" name="saveAddress"
                            checked={form.saveAddress} onChange={handleChange}
                            className="rounded text-teal-600"
                          />
                          <span className="text-sm">Save this address for future orders</span>
                        </label>
                        <label className="flex items-center gap-2 cursor-pointer select-none">
                          <input
                            type="checkbox" name="billingSame"
                            checked={form.billingSame} onChange={handleChange}
                            className="rounded text-teal-600"
                          />
                          <span className="text-sm">Billing address same as shipping</span>
                        </label>
                      </div>
                    </div>
                  )}

                  {usingSavedAddress && (
                    <div className="p-6 pt-0">
                      <label className="flex items-center gap-2 cursor-pointer select-none">
                        <input
                          type="checkbox" name="billingSame"
                          checked={form.billingSame} onChange={handleChange}
                          className="rounded text-teal-600"
                        />
                        <span className="text-sm">Billing address same as shipping</span>
                      </label>
                    </div>
                  )}

                  {/* Shipping Method (Task 7.2.1.6) — always rendered,
                      regardless of manual vs. saved address, since both
                      paths converge on a resolved province+city. */}
                  <div className="p-6 pt-0 space-y-2" data-error={!!errors.shipping}>
                    <h4 className="text-sm font-semibold text-gray-700 mb-1">
                      Shipping Method
                    </h4>
                    {hasShippingDestination ? (
                      <ShippingOptionPicker
                        loading={shippingLoading}
                        error={shippingError}
                        options={shippingOptions}
                        selected={selectedShipping}
                        onSelect={setSelectedShipping}
                        onChangeAddress={handleChangeShippingAddress}
                      />
                    ) : (
                      <p className="text-sm text-gray-500">
                        Enter your city and province above to see shipping options.
                      </p>
                    )}
                    {errors.shipping && (
                      <p className="text-red-500 text-xs mt-1">{errors.shipping}</p>
                    )}
                  </div>
                </div>

                {/* 3 — Review & Place Order */}
                <div className="bg-white border border-gray-100 rounded-xl shadow-sm overflow-hidden">
                  <StepHeader num="3" title="Review & Place Order" />
                  <div className="p-6">
                    <Field label="" error={errors.terms}>
                      <label className="flex items-start gap-2 cursor-pointer select-none" data-error={!!errors.terms}>
                        <input
                          type="checkbox" name="terms" checked={form.terms}
                          onChange={handleChange}
                          className={`mt-1 rounded text-teal-600 ${errors.terms ? 'ring-2 ring-red-400' : ''}`}
                        />
                        <span className="text-sm">
                          I agree to the{' '}
                          <button type="button" onClick={() => document.getElementById('termsModal')?.showModal()}
                            className="text-teal-600 hover:underline">
                            Terms and Conditions
                          </button>{' '}
                          and{' '}
                          <button type="button" onClick={() => document.getElementById('privacyModal')?.showModal()}
                            className="text-teal-600 hover:underline">
                            Privacy Policy
                          </button>
                        </span>
                      </label>
                    </Field>

                    <button
                      type="submit"
                      disabled={submitting || cartLoading}
                      className="mt-6 w-full bg-teal-600 text-white py-3.5 rounded-xl font-semibold hover:bg-teal-700 transition flex justify-between items-center px-6 disabled:opacity-60 disabled:cursor-not-allowed"
                    >
                      <span className="flex items-center gap-2">
                        {submitting ? (
                          <><i className="bi bi-arrow-clockwise animate-spin"></i> Placing Order…</>
                        ) : pendingOrderId && paymentInitError ? (
                          <><i className="bi bi-arrow-repeat"></i> Retry Payment</>
                        ) : (
                          <><i className="bi bi-bag-check"></i> Place Order</>
                        )}
                      </span>
                      <span className="bg-white/20 px-3 py-1 rounded-lg text-sm font-bold">
                        {formatToman(total)}
                      </span>
                    </button>
                  </div>
                </div>

              </form>
            </div>

            {/* ── Order Summary ──────────────────────────────────────────── */}
            <div className="lg:w-5/12">
              <div className="bg-gray-50 rounded-xl p-6 sticky top-24">
                <div className="flex justify-between items-center border-b pb-4 mb-5">
                  <h3 className="text-xl font-bold">Order Summary</h3>
                  <span className="text-sm text-gray-500">
                    {cartLoading ? '…' : `${cart?.total_items ?? 0} items`}
                  </span>
                </div>

                {/* Items */}
                {cartLoading ? (
                  <div className="space-y-4 mb-6">
                    {[...Array(2)].map((_, i) => (
                      <div key={i} className="flex gap-3 animate-pulse">
                        <div className="w-16 h-16 bg-gray-200 rounded-lg flex-shrink-0" />
                        <div className="flex-1 space-y-2">
                          <div className="h-4 bg-gray-200 rounded w-3/4" />
                          <div className="h-3 bg-gray-200 rounded w-1/2" />
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="space-y-4 mb-6 max-h-64 overflow-y-auto pe-1">
                    {items.map((item) => (
                      <div key={item.id} className="flex gap-3">
                        <div className="w-16 h-16 rounded-lg border bg-gray-100 flex-shrink-0 overflow-hidden">
                          {item.product.image ? (
                            <img
                              src={item.product.image}
                              alt={item.product.name}
                              loading="eager"
                              className="w-full h-full object-cover"
                            />
                          ) : (
                            <div className="w-full h-full flex items-center justify-center text-gray-300">
                              <i className="bi bi-image text-xl"></i>
                            </div>
                          )}
                        </div>
                        <div className="flex-1 min-w-0">
                          <h4 className="font-medium text-sm line-clamp-2">{item.product.name}</h4>
                          <div className="flex justify-between mt-1">
                            <span className="text-xs text-gray-500">
                              {item.quantity} × {formatToman(item.unit_price)}
                            </span>
                            <span className="text-sm font-semibold">
                              {formatToman(item.subtotal)}
                            </span>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {/* No coupon INPUT here by design: coupons are applied on the
                    Cart page and re-validated by the server when the order is
                    created. Checkout only shows what's applied (read-only),
                    plus a way out if the applied coupon has stopped working. */}
                {showCouponProblem && (
                  <div
                    role="alert"
                    className="mb-4 border border-amber-300 bg-amber-50 rounded-lg px-4 py-3 text-sm"
                  >
                    <p className="font-semibold text-amber-800">
                      Coupon {couponCode} can&apos;t be applied
                    </p>
                    <p className="text-amber-700 mt-1">{couponError}</p>
                    <p className="text-amber-700 mt-1">
                      It isn&apos;t reducing your total, and your order will be rejected
                      while it&apos;s attached.
                    </p>
                    <div className="flex items-center gap-3 mt-2">
                      <button
                        type="button"
                        onClick={handleRemoveCoupon}
                        disabled={removingCoupon}
                        className="border border-amber-400 text-amber-800 px-3 py-1.5 rounded-lg text-xs font-medium hover:bg-amber-100 transition disabled:opacity-50"
                      >
                        {removingCoupon ? 'Removing…' : 'Remove coupon'}
                      </button>
                      <Link to="/cart" className="text-xs text-amber-800 underline">
                        Back to cart
                      </Link>
                    </div>
                    {couponRemoveError && (
                      <p className="text-red-600 text-xs mt-2">{couponRemoveError}</p>
                    )}
                  </div>
                )}

                {/* Totals */}
                <div className="space-y-2 text-sm border-t pt-4">
                  <div className="flex justify-between">
                    <span className="text-gray-600">Subtotal</span>
                    <span>{formatToman(subtotal)}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-gray-600">Shipping</span>
                    <span>
                      {selectedShipping ? `${formatToman(shippingCost)}` : 'Select an option'}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-gray-600">Tax (10%)</span>
                    <span>{formatToman(tax)}</span>
                  </div>
                  {discount > 0 && (
                    <div className="flex justify-between text-teal-600">
                      <span className="flex items-center gap-1">
                        <i className="bi bi-tag-fill"></i>
                        {couponCode ? `Coupon (${couponCode})` : 'Coupon discount'}
                      </span>
                      <span className="font-semibold">-{formatToman(discount)}</span>
                    </div>
                  )}
                  <div className="flex justify-between text-base font-bold pt-3 border-t mt-2">
                    <span>Total</span>
                    <span className="text-teal-700">{formatToman(total)}</span>
                  </div>
                </div>

                {/* Trust badges */}
                <div className="mt-6 text-center">
                  <div className="flex items-center justify-center gap-2 text-sm text-gray-500 mb-3">
                    <i className="bi bi-shield-lock text-teal-600"></i>
                    <span>Secure Checkout — SSL Encrypted</span>
                  </div>
                  <div className="flex justify-center gap-3 text-2xl text-gray-400">
                    <i className="bi bi-credit-card-2-front"></i>
                    <i className="bi bi-credit-card"></i>
                    <i className="bi bi-paypal"></i>
                    <i className="bi bi-apple"></i>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── Terms & Privacy Modals ─────────────────────────────────────────── */}
      <dialog id="termsModal" className="rounded-xl shadow-2xl p-0 backdrop:bg-black/50">
        <div className="max-w-md w-[90vw] p-6">
          <h2 className="text-xl font-bold mb-4">Terms and Conditions</h2>
          <div className="text-sm text-gray-600 space-y-2 max-h-72 overflow-y-auto">
            <p>By placing an order you agree to our standard terms of service. All sales are subject to availability. Prices and availability are subject to change without notice.</p>
            <p>We reserve the right to cancel orders that appear fraudulent. Returns are accepted within 30 days of delivery in original condition.</p>
          </div>
          <div className="mt-6 flex justify-end">
            <button
              onClick={() => document.getElementById('termsModal').close()}
              className="bg-teal-600 text-white px-4 py-2 rounded-lg hover:bg-teal-700"
            >
              I Understand
            </button>
          </div>
        </div>
      </dialog>

      <dialog id="privacyModal" className="rounded-xl shadow-2xl p-0 backdrop:bg-black/50">
        <div className="max-w-md w-[90vw] p-6">
          <h2 className="text-xl font-bold mb-4">Privacy Policy</h2>
          <div className="text-sm text-gray-600 space-y-2 max-h-72 overflow-y-auto">
            <p>We collect personal information only as needed to process and fulfill your order. Your data is never sold to third parties.</p>
            <p>Payment card details are not stored on our servers. We use industry-standard encryption to protect your information.</p>
          </div>
          <div className="mt-6 flex justify-end">
            <button
              onClick={() => document.getElementById('privacyModal').close()}
              className="bg-teal-600 text-white px-4 py-2 rounded-lg hover:bg-teal-700"
            >
              I Understand
            </button>
          </div>
        </div>
      </dialog>
    </>
  );
};

export default Checkout;
