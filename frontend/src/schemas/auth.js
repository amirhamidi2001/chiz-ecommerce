// src/schemas/auth.js
//
// Login, OTP phone entry and OTP code entry. These check FORMAT only; whether a password or
// code is correct is the server's answer, shown through setError() in pages/Login.jsx.
import { z } from 'zod';
import { emailSchema, iranianPhoneSchema, withMessage } from './common';
import { toWesternDigits } from '../utils/numerals';

export const loginSchema = z.object({
  email: withMessage(emailSchema, 'Enter a valid email address.'),
  // Never trimmed or reshaped: it is sent exactly as typed.
  password: z.string().min(1, 'Password is required.'),
});

export const otpPhoneSchema = z.object({
  phoneNumber: withMessage(iranianPhoneSchema, 'Enter a valid mobile number (e.g. 09123456789).'),
});

const CODE_MESSAGE = 'Enter the 6-digit code.';

export const otpCodeSchema = z.object({
  code: z
    .string()
    .trim()
    .overwrite(toWesternDigits)
    .regex(/^\d{6}$/, CODE_MESSAGE),
});
