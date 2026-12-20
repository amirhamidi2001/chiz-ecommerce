// src/__tests__/AccountReferral.test.jsx
// Account page wiring for this feature: the welcome-coupon banner and the
// Referral tab / sidebar entry.
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

import Account from '../pages/Account';
import AccountSidebar from '../components/AccountSidebar';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: { first_name: 'Sara' }, logout: vi.fn() }),
}));

vi.mock('../services/api', () => ({
  dashboardAPI: {
    getSummary: vi.fn().mockResolvedValue({ data: { total_orders: 0, wishlist_count: 0, reviews_count: 0 } }),
    getOrders: vi.fn().mockResolvedValue({ data: { results: [] } }),
    getProfile: vi.fn().mockResolvedValue({ data: { first_name: 'Sara', last_name: 'A', email: 's@x.com' } }),
  },
  authAPI: { getReferral: vi.fn().mockResolvedValue({
    data: { referral_code: 'REF000042', referral_link: 'https://x/register?ref=REF000042', referrals_count: 2 },
  }) },
}));

// The other tabs are not under test and pull in a lot of unrelated machinery.
vi.mock('../components/OrdersTab', () => ({ default: () => null }));
vi.mock('../components/WishlistTab', () => ({ default: () => null }));
vi.mock('../components/AddressesTab', () => ({ default: () => null }));
vi.mock('../components/ReviewsTab', () => ({ default: () => null }));
vi.mock('../components/SettingsTab', () => ({ default: () => null }));
vi.mock('../components/PaymentMethodsTab', () => ({ default: () => null }));

const renderAccount = (entry) =>
  render(
    <MemoryRouter initialEntries={[entry]}>
      <Account />
    </MemoryRouter>,
  );

describe('Account page — welcome coupon banner', () => {
  it('shows the new member their welcome coupon', async () => {
    renderAccount({ pathname: '/account', state: { welcomeCouponCode: 'WELCOME-1A2B3C4D' } });

    expect(await screen.findByTestId('welcome-coupon')).toHaveTextContent('WELCOME-1A2B3C4D');
  });

  it('shows nothing when there is no coupon', async () => {
    renderAccount('/account');

    await screen.findByText(/summary of your account activity/i);
    expect(screen.queryByTestId('welcome-coupon')).not.toBeInTheDocument();
  });
});

describe('Account page — Referral tab', () => {
  it('opens the referral tab from ?tab=referral', async () => {
    renderAccount('/account?tab=referral');

    expect(await screen.findByLabelText('Your referral code')).toHaveValue('REF000042');
    expect(screen.getByTestId('referrals-count')).toHaveTextContent('2');
  });

  it('has a sidebar entry for it', async () => {
    render(
      <MemoryRouter>
        <AccountSidebar activeTab="overview" setActiveTab={vi.fn()} />
      </MemoryRouter>,
    );

    expect(await screen.findByRole('button', { name: /refer a friend/i })).toBeInTheDocument();
  });
});
