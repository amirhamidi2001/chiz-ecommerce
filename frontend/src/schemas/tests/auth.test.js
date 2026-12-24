import { describe, it, expect } from 'vitest';
import { loginSchema, otpCodeSchema, otpPhoneSchema } from '../auth';

const message = (schema, value) => schema.safeParse(value).error?.issues[0].message;

describe('loginSchema', () => {
  it('accepts an email and any non-empty password, leaving the password untouched', () => {
    expect(loginSchema.parse({ email: ' a@b.com ', password: ' pw ' }))
      .toEqual({ email: 'a@b.com', password: ' pw ' });
  });

  it.each(['', 'plain', 'a@b'])('rejects the email %j', (email) => {
    expect(message(loginSchema, { email, password: 'x' })).toBe('Enter a valid email address.');
  });

  it('requires a password', () => {
    expect(message(loginSchema, { email: 'a@b.com', password: '' })).toBe('Password is required.');
  });
});

describe('otpPhoneSchema', () => {
  it.each(['09123456789', '+989123456789', '00989123456789', '9123456789'])('accepts %s', (v) => {
    expect(otpPhoneSchema.parse({ phoneNumber: v }).phoneNumber).toBe(v);
  });

  it.each(['', '12345', '0912345678', 'abc'])('rejects %j', (phoneNumber) => {
    expect(message(otpPhoneSchema, { phoneNumber }))
      .toBe('Enter a valid mobile number (e.g. 09123456789).');
  });
});

describe('otpCodeSchema', () => {
  it('accepts six digits, converting Persian ones', () => {
    expect(otpCodeSchema.parse({ code: '123456' }).code).toBe('123456');
    expect(otpCodeSchema.parse({ code: '۱۲۳۴۵۶' }).code).toBe('123456');
  });

  it.each(['', '12345', '1234567', '12a456', 'abcdef'])('rejects %j', (code) => {
    expect(message(otpCodeSchema, { code })).toBe('Enter the 6-digit code.');
  });
});
