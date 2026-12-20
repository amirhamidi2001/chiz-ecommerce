// src/__tests__/ReferralTab.test.jsx
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import ReferralTab from '../components/ReferralTab';
import { authAPI } from '../services/api';

vi.mock('../services/api', () => ({
  authAPI: { getReferral: vi.fn() },
}));

const INFO = {
  referral_code: 'REF000042',
  referral_link: 'https://shop.example.com/register?ref=REF000042',
  referrals_count: 3,
};

describe('ReferralTab', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows the code, the shareable link and the referral count', async () => {
    authAPI.getReferral.mockResolvedValue({ data: INFO });
    render(<ReferralTab />);

    expect(await screen.findByLabelText('Your referral code')).toHaveValue('REF000042');
    expect(screen.getByLabelText('Your referral link')).toHaveValue(INFO.referral_link);
    expect(screen.getByTestId('referrals-count')).toHaveTextContent('3');
    expect(screen.getByText('Successful referrals')).toBeInTheDocument();
  });

  it('uses the singular label for exactly one referral', async () => {
    authAPI.getReferral.mockResolvedValue({ data: { ...INFO, referrals_count: 1 } });
    render(<ReferralTab />);

    expect(await screen.findByText('Successful referral')).toBeInTheDocument();
  });

  it('shows zero rather than hiding the count for a new member', async () => {
    authAPI.getReferral.mockResolvedValue({ data: { ...INFO, referrals_count: 0 } });
    render(<ReferralTab />);

    expect(await screen.findByTestId('referrals-count')).toHaveTextContent('0');
  });

  it('copies the link and confirms it', async () => {
    authAPI.getReferral.mockResolvedValue({ data: INFO });
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
    render(<ReferralTab />);

    await user.click(await screen.findByRole('button', { name: 'Copy link' }));

    expect(writeText).toHaveBeenCalledWith(INFO.referral_link);
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Copied!' })).toBeInTheDocument(),
    );
  });

  it('copies the code on its own button', async () => {
    authAPI.getReferral.mockResolvedValue({ data: INFO });
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
    render(<ReferralTab />);

    await user.click(await screen.findByRole('button', { name: 'Copy code' }));

    expect(writeText).toHaveBeenCalledWith('REF000042');
  });

  it('tells the user when the clipboard is unavailable', async () => {
    authAPI.getReferral.mockResolvedValue({ data: INFO });
    const user = userEvent.setup();
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'));
    render(<ReferralTab />);

    await user.click(await screen.findByRole('button', { name: 'Copy link' }));

    expect(await screen.findByText(/copy it manually/i)).toBeInTheDocument();
  });

  it('shows an error when the details cannot be loaded', async () => {
    authAPI.getReferral.mockRejectedValue(new Error('500'));
    render(<ReferralTab />);

    expect(await screen.findByRole('alert')).toHaveTextContent(/couldn.t load your referral details/i);
  });
});
