// src/schemas/checkout.js
//
// The checkout form. Two shapes, as in the backend contract (OrderCreateSerializer): a saved
// address, or the full set of manual fields. A discriminated union rather than one .refine():
// each manual field gets its own error, the saved-address branch drops the hidden fields from
// the result, and Zod would skip the refine while e.g. the terms box is still unticked.
import { z } from 'zod';
import { emailSchema, postalCodeSchema, withMessage } from './common';
import { NEW_ADDRESS } from '../utils/address';

const required = (message = 'Required') => z.string({ error: message }).trim().min(1, message);

// A shared rule from ./common, reported as "Required" when blank and with this form's
// (English) wording when malformed.
const requiredAs = (schema, message) => required().pipe(withMessage(schema, message));

const text = z.string().trim();

const common = {
  email: requiredAs(emailSchema, 'Enter a valid email address.'),
  // The option picked in ShippingOptionPicker ({ carrier_id, rate_id, price, ... }).
  shipping: z.custom(Boolean, 'Please select a shipping option.'),
  terms: z.literal(true, { error: 'You must agree to the Terms and Conditions.' }),
  billingSame: z.boolean(),
  notes: z.string(),
};

const savedAddress = z.object({
  ...common,
  addressMode: z.literal('saved'),
  addressId: z.union([z.number(), z.string()]),
});

const newAddress = z.object({
  ...common,
  addressMode: z.literal('new'),
  firstName: required(),
  lastName: required(),
  // Deliberately NOT iranianPhoneSchema: the order endpoint takes any text here (that rule
  // belongs to OTP login), so a landline or a spaced number is a valid contact phone.
  phone: required(),
  address: required(),
  apartment: text,
  city: required(),
  state: required(),
  zip: requiredAs(postalCodeSchema, 'Enter a valid 10-digit Iranian postal code.'),
  country: required(),
  saveAddress: z.boolean(),
});

export const checkoutSchema = z.preprocess(
  (values) => ({
    ...values,
    addressMode:
      values.addressId === NEW_ADDRESS || values.addressId == null ? 'new' : 'saved',
  }),
  z.discriminatedUnion('addressMode', [savedAddress, newAddress]),
);

export const checkoutDefaults = {
  addressId: NEW_ADDRESS,
  shipping: null,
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
};
