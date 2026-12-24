// src/schemas/common.js
//
// Shared Zod primitives for react-hook-form (use with zodResolver from @hookform/resolvers/zod).
//
// CONVENTIONS
// 1. The backend is the source of truth. Each primitive names the rule it mirrors; change both
//    together. Never add a restriction the server does not have.
// 2. A schema returns the value to SEND: trimmed (DRF CharField trims too) and, for numbers,
//    with Persian / Arabic-Indic digits turned into 0-9. So submit handleSubmit's values, not
//    getValues(), and do not pass `raw: true` to zodResolver.
// 3. Primitives describe a REQUIRED value. Where the backend has allow_blank, allow it in the
//    form's schema: postalCodeSchema.or(z.literal('')).
// 4. A primitive belongs only on fields whose endpoint applies that rule (see each comment).
import { z } from 'zod';
import { toPersianDigits, toWesternDigits } from '../utils/numerals';

const typedNumber = (pattern, message) =>
  z.string({ error: message }).trim().overwrite(toWesternDigits).regex(pattern, message);

// Mirrors accounts/validators.py `iranian_phone_regex`.
// Applies to the OTP request/verify endpoints ONLY. Checkout `phone` is free text (max 30) and
// profile `phone_number` has a different, international rule: do not use this on either.
export const iranianPhoneSchema = typedNumber(/^(\+98|0098|0)?9\d{9}$/, 'شماره موبایل معتبر نیست');

// Mirrors dashboard/models.py `iran_postal_code_validator` (checkout `zip`, address `postal_code`).
export const postalCodeSchema = typedNumber(/^\d{10}$/, `کد پستی باید ${toPersianDigits(10)} رقم باشد`);

// Mirrors Django 5.2 `EmailValidator` (behind DRF's EmailField). z.email() is NOT used: it is
// stricter and would reject addresses the server accepts (user@localhost, non-Latin domains).
// The control characters are intentional: Django allows them inside a quoted local part.
const EMAIL_USER =
  // eslint-disable-next-line no-control-regex
  /^([-!#$%&'*+/=?^_`{}|~0-9A-Z]+(\.[-!#$%&'*+/=?^_`{}|~0-9A-Z]+)*|"([\x01-\x08\x0B\x0C\x0E-\x1F!#-[\]-\x7F]|\\[\x01-\x09\x0B\x0C\x0E-\x7F])*")$/i;
const LETTER = 'a-z\\u00a1-\\uffff';
const EMAIL_DOMAIN = new RegExp(
  `^[${LETTER}0-9](?:[${LETTER}0-9-]{0,61}[${LETTER}0-9])?` + // first label
    `(?:\\.(?!-)[${LETTER}0-9-]{1,63}(?<!-))*` + // middle labels
    `\\.(?!-)(?:[${LETTER}-]{2,63}|xn--[a-z0-9]{1,59})(?<!-)$`, // top-level domain
  'iu',
);

const isIpLiteral = (domain) => {
  const address = /^\[([A-F0-9:.]+)\]$/i.exec(domain)?.[1];
  if (!address) return false;
  if (!address.includes(':')) {
    return /^((25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.|$)){4}(?<!\.)$/.test(address);
  }
  try {
    new URL(`http://[${address}]`); // the platform's IPv6 parser
    return true;
  } catch {
    return false;
  }
};

const isDjangoEmail = (value) => {
  const at = value.lastIndexOf('@');
  // Django counts code points, not UTF-16 units.
  if (at < 0 || [...value].length > 320) return false;
  const domain = value.slice(at + 1);
  return (
    EMAIL_USER.test(value.slice(0, at)) &&
    (domain === 'localhost' || EMAIL_DOMAIN.test(domain) || isIpLiteral(domain))
  );
};

export const emailSchema = z
  .string({ error: 'ایمیل معتبر نیست' })
  .trim()
  .refine(isDjangoEmail, 'ایمیل معتبر نیست');

// A shared rule with a form's own wording (the pages are in English; the primitives above
// carry Persian messages). Output is the same as the wrapped schema's.
export const withMessage = (schema, message) =>
  z.string({ error: message }).transform((value, ctx) => {
    const result = schema.safeParse(value);
    if (result.success) return result.data;
    ctx.addIssue({ code: 'custom', message });
    return z.NEVER;
  });
