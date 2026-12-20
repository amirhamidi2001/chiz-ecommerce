// src/__tests__/LoginReferral.test.jsx
// Referral code + welcome coupon on the register form of the Login page.
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

import Login from '../pages/Login';
import api, { parseErrors } from '../services/api';

const mockNavigate = vi.fn();
const mockHydrateUser = vi.fn();

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return { ...actual, useNavigate: () => mockNavigate };
});

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ login: vi.fn(), hydrateUser: mockHydrateUser, loginWithOtp: vi.fn() }),
}));

vi.mock('../services/api', () => ({
  default: { post: vi.fn() },
  setTokens: vi.fn(),
  parseErrors: vi.fn(),
  isAuthenticated: vi.fn(() => false),
  authAPI: { requestOtp: vi.fn(), verifyOtp: vi.fn() },
}));

const renderRegister = (search = '?mode=register') =>
  render(
    <MemoryRouter initialEntries={[`/login${search}`]}>
      <Login />
    </MemoryRouter>,
  );

const fillAndSubmit = async (user) => {
  await user.type(await screen.findByPlaceholderText('First name'), 'Sara');
  await user.type(screen.getByPlaceholderText('Last name'), 'Ahmadi');
  await user.type(screen.getByPlaceholderText('Email address'), 'sara@example.com');
  await user.type(screen.getByPlaceholderText('Create password'), 'Pass123!');
  await user.type(screen.getByPlaceholderText('Confirm password'), 'Pass123!');
  await user.click(screen.getByRole('checkbox'));
  await user.click(screen.getByRole('button', { name: /create account/i }));
};

const referralInput = () => screen.getByPlaceholderText('Referral code (optional)');

describe('Register form — referral code', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.post.mockResolvedValue({ data: { access: 'a', refresh: 'r', welcome_coupon_code: null } });
  });

  it('pre-fills the field from ?ref= so a shared link just works', async () => {
    renderRegister('?mode=register&ref=REF000042');

    expect(await screen.findByPlaceholderText('Referral code (optional)')).toHaveValue('REF000042');
  });

  it('leaves the field empty when there is no ref', async () => {
    renderRegister();

    expect(await screen.findByPlaceholderText('Referral code (optional)')).toHaveValue('');
  });

  it('sends the pre-filled code with the registration', async () => {
    const user = userEvent.setup();
    renderRegister('?mode=register&ref=REF000042');

    await fillAndSubmit(user);

    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/auth/register/', {
        email: 'sara@example.com',
        first_name: 'Sara',
        last_name: 'Ahmadi',
        password: 'Pass123!',
        referral_code: 'REF000042',
      }),
    );
  });

  it('lets the user type or change the code', async () => {
    const user = userEvent.setup();
    renderRegister();
    await screen.findByPlaceholderText('Referral code (optional)');

    await user.type(referralInput(), ' REF000007 ');
    await fillAndSubmit(user);

    await waitFor(() =>
      expect(api.post.mock.calls[0][1].referral_code).toBe('REF000007'),
    );
  });

  it('omits referral_code entirely when the field is blank', async () => {
    const user = userEvent.setup();
    renderRegister();

    await fillAndSubmit(user);

    await waitFor(() => expect(api.post).toHaveBeenCalled());
    expect(api.post.mock.calls[0][1]).not.toHaveProperty('referral_code');
  });

  it('shows the server error against the referral field', async () => {
    parseErrors.mockReturnValue({ referral_code: 'Referral code not found.' });
    api.post.mockRejectedValue(new Error('400'));
    const user = userEvent.setup();
    renderRegister('?mode=register&ref=REF999999');

    await fillAndSubmit(user);

    expect(await screen.findByText('Referral code not found.')).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();
  });
});

describe('Register form — welcome coupon', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('hands the welcome coupon to the account page', async () => {
    api.post.mockResolvedValue({
      data: { access: 'a', refresh: 'r', welcome_coupon_code: 'WELCOME-1A2B3C4D' },
    });
    const user = userEvent.setup();
    renderRegister();

    await fillAndSubmit(user);

    await waitFor(() =>
      expect(mockNavigate).toHaveBeenCalledWith('/account', {
        state: { welcomeCouponCode: 'WELCOME-1A2B3C4D' },
      }),
    );
  });

  it('goes to the account page without state when no coupon was issued', async () => {
    api.post.mockResolvedValue({ data: { access: 'a', refresh: 'r', welcome_coupon_code: null } });
    const user = userEvent.setup();
    renderRegister();

    await fillAndSubmit(user);

    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith('/account'));
  });
});
