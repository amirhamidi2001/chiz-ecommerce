// Parity with the hand-written validate() that Checkout.jsx had before Task 29.1.3.2.
import { describe, it, expect } from 'vitest';
import { checkoutDefaults, checkoutSchema } from '../checkout';
import { NEW_ADDRESS } from '../../utils/address';
import { isValidPostalCode } from '../../constants/provinces';

/** The old function, verbatim in logic. Returns the names of the fields it rejected. */
const oldValidate = (form, selectedShipping, usingSavedAddress) => {
  const e = [];
  if (!form.email.trim()) e.push('email');
  if (!form.terms) e.push('terms');
  if (!selectedShipping) e.push('shipping');
  if (!usingSavedAddress) {
    for (const f of ['firstName', 'lastName', 'phone', 'address', 'city']) {
      if (!form[f].trim()) e.push(f);
    }
    if (!form.state) e.push('state');
    if (!form.zip.trim() || !isValidPostalCode(form.zip)) e.push('zip');
    if (!form.country) e.push('country');
  }
  return e.sort();
};

const rejected = (values) => {
  const result = checkoutSchema.safeParse(values);
  return result.success ? [] : result.error.issues.map((i) => i.path.join('.')).sort();
};

const valid = {
  ...checkoutDefaults,
  firstName: 'Jane', lastName: 'Doe', email: 'jane@example.com', phone: '021 8888 0000',
  address: '1 Main St', city: 'Tehran', state: 'tehran', zip: '1234567890', terms: true,
  shipping: { carrier_id: 1, rate_id: 2 },
};

const variants = {
  email: ['', '   ', 'jane@example.com'],
  firstName: ['', '  ', 'Jane'],
  lastName: ['', '  ', 'Doe'],
  // Any non-blank phone passes, whatever its format.
  phone: ['', '  ', '555-0100', 'abc', '09123456789', '+989123456789'],
  address: ['', '  ', 'x'],
  city: ['', '  ', 'x'],
  state: ['', 'tehran'],
  zip: ['', '  ', '123456789', '12345678901', '12345678ab', '1234567890', ' 1234567890 '],
  country: ['', 'IR'],
  terms: [false, true],
  shipping: [null, { carrier_id: 1, rate_id: 2 }],
};

describe.each([
  ['manual address', NEW_ADDRESS, false],
  ['saved address', 7, true],
])('parity with the old validate(): %s', (_label, addressId, saved) => {
  const check = (form) =>
    expect(rejected(form), JSON.stringify(form)).toEqual(oldValidate(form, form.shipping, saved));

  it.each(Object.keys(variants))('field: %s', (name) => {
    for (const value of variants[name]) check({ ...valid, addressId, [name]: value });
  });

  it('random combinations, so errors in several fields are all reported together', () => {
    let seed = 1;
    const pick = (list) => list[(seed = (seed * 48271) % 2147483647) % list.length];
    for (let i = 0; i < 3000; i += 1) {
      const form = { ...valid, addressId };
      for (const [name, values] of Object.entries(variants)) {
        if (pick([true, false, false])) form[name] = pick(values);
      }
      check(form);
    }
  });
});

describe('checkoutSchema: deliberate differences and output', () => {
  it('now rejects a malformed email, as the server does', () => {
    expect(rejected({ ...valid, email: 'not-an-email' })).toEqual(['email']);
  });

  it('now accepts Persian postal code digits, and outputs Western ones', () => {
    expect(checkoutSchema.parse({ ...valid, zip: '۱۲۳۴۵۶۷۸۹۰' }).zip).toBe('1234567890');
  });

  it('drops the hidden manual fields from a saved-address result', () => {
    const out = checkoutSchema.parse({ ...valid, addressId: 7 });
    expect(out).not.toHaveProperty('zip');
    expect(out).not.toHaveProperty('phone');
    expect(out.addressId).toBe(7);
  });
});
