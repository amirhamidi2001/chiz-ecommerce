import { describe, it, expect } from 'vitest';
import { z } from 'zod';
import { emailSchema, iranianPhoneSchema, postalCodeSchema } from '../common';

const ok = (schema, value) => schema.safeParse(value).success;

describe('iranianPhoneSchema (accounts/validators.py iranian_phone_regex)', () => {
  // The three documented formats, the bare form from accounts/tests/test_migrations.py and
  // the numbers used by accounts/tests/test_throttles.py.
  it.each([
    '09123456789', '+989123456789', '00989123456789', '9123456789',
    '+989121234567', '00989121234567',
  ])('accepts %s', (value) => expect(ok(iranianPhoneSchema, value)).toBe(true));

  it.each([
    '', '12345', 'abc', 'not-a-number', // from the backend tests
    '0912345678', '091234567890', '08123456789', '989123456789', '+9809123456789',
    '0912 345 6789', '0912-345-6789', undefined,
  ])('rejects %j', (value) => expect(ok(iranianPhoneSchema, value)).toBe(false));

  it.each([
    [' 09123456789 ', '09123456789'],
    ['۰۹۱۲۳۴۵۶۷۸۹', '09123456789'],
    ['٠٩١٢٣٤٥٦٧٨٩', '09123456789'],
    ['+۹۸۹۱۲۳۴۵۶۷۸۹', '+989123456789'],
  ])('sends %s as %s', (typed, sent) => expect(iranianPhoneSchema.parse(typed)).toBe(sent));
});

describe('postalCodeSchema (dashboard/models.py iran_postal_code_validator)', () => {
  // order/tests/test_order.py and dashboard/tests/test_migrations.py cases.
  it.each(['9876543210', '1234567890', '8134567890', '0000000000'])('accepts %s', (value) =>
    expect(ok(postalCodeSchema, value)).toBe(true));

  it.each(['123456789', '12345678901', '12345678ab', '90001', 'abcdefghij', '', '12345-6789', undefined])(
    'rejects %j',
    (value) => expect(ok(postalCodeSchema, value)).toBe(false),
  );

  it('sends Persian digits as Western ones', () => {
    expect(postalCodeSchema.parse('۹۸۷۶۵۴۳۲۱۰')).toBe('9876543210');
  });

  it('can be made optional for allow_blank fields', () => {
    const optional = postalCodeSchema.or(z.literal(''));
    expect(ok(optional, '')).toBe(true);
    expect(ok(optional, '123')).toBe(false);
  });
});

describe('emailSchema (Django EmailValidator)', () => {
  it.each([
    'user@example.com', 'first.last+tag@sub.example.co', 'user@localhost', 'user@مثال.ایران',
    '"john"@example.com', 'user@[192.168.0.1]', 'user@[2001:db8::1]',
  ])('accepts %s', (value) => expect(ok(emailSchema, value)).toBe(true));

  it.each([
    '', 'plain', 'a@b', '@example.com', 'user@', 'a..b@example.com', '.a@example.com',
    'a b@example.com', '"john doe"@example.com', 'user@-example.com', 'user@example.com.', 'کاربر@example.com',
    'user@[999.1.1.1]', `${'a'.repeat(320)}@example.com`, undefined,
  ])('rejects %j', (value) => expect(ok(emailSchema, value)).toBe(false));

  it('trims', () => expect(emailSchema.parse(' a@example.com ')).toBe('a@example.com'));
});

describe('error messages', () => {
  it.each([
    [iranianPhoneSchema, 'شماره موبایل معتبر نیست'],
    [postalCodeSchema, 'کد پستی باید ۱۰ رقم باشد'],
    [emailSchema, 'ایمیل معتبر نیست'],
  ])('uses the Persian message for bad and missing values', (schema, message) => {
    for (const value of ['x', undefined]) {
      expect(schema.safeParse(value).error.issues[0].message).toBe(message);
    }
  });
});
