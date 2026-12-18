// src/__tests__/NewsletterSignup.test.jsx
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';

import Footer from '../components/Footer';
import NewsletterSignup from '../components/NewsletterSignup';
import { NEWSLETTER_COPY } from '../constants/newsletterCopy';
import { newsletterAPI } from '../services/api';

vi.mock('../services/api', () => ({
  newsletterAPI: { subscribe: vi.fn() },
}));

const emailInput = () => screen.getByLabelText(NEWSLETTER_COPY.label);
const submitButton = () => screen.getByRole('button', { name: NEWSLETTER_COPY.submit });

describe('NewsletterSignup', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders the Persian heading, an email field and a submit button', () => {
    render(<NewsletterSignup />);
    expect(screen.getByRole('heading', { name: NEWSLETTER_COPY.heading })).toBeInTheDocument();
    expect(emailInput()).toHaveAttribute('type', 'email');
    expect(submitButton()).toBeInTheDocument();
  });

  it('subscribes with the trimmed email, shows success and clears the field', async () => {
    newsletterAPI.subscribe.mockResolvedValue({ data: { detail: 'Subscribed.' } });
    const user = userEvent.setup();
    render(<NewsletterSignup />);

    await user.type(emailInput(), '  guest@example.com ');
    await user.click(submitButton());

    await waitFor(() => expect(screen.getByText(NEWSLETTER_COPY.success)).toBeInTheDocument());
    expect(newsletterAPI.subscribe).toHaveBeenCalledWith('guest@example.com');
    expect(emailInput()).toHaveValue('');
  });

  it('shows the same success message whatever the server says (no account-existence leak)', async () => {
    newsletterAPI.subscribe.mockResolvedValue({ data: { detail: 'anything at all' } });
    const user = userEvent.setup();
    render(<NewsletterSignup />);

    await user.type(emailInput(), 'has-account@example.com');
    await user.click(submitButton());

    await waitFor(() => expect(screen.getByText(NEWSLETTER_COPY.success)).toBeInTheDocument());
    expect(screen.queryByText('anything at all')).not.toBeInTheDocument();
  });

  it.each([
    ['empty', ''],
    ['malformed', 'not-an-email'],
  ])('rejects a %s email without calling the API', async (_name, value) => {
    const user = userEvent.setup();
    render(<NewsletterSignup />);

    if (value) await user.type(emailInput(), value);
    await user.click(submitButton());

    expect(screen.getByRole('alert')).toHaveTextContent(NEWSLETTER_COPY.invalidEmail);
    expect(newsletterAPI.subscribe).not.toHaveBeenCalled();
  });

  it.each([
    [429, NEWSLETTER_COPY.tooManyRequests],
    [400, NEWSLETTER_COPY.invalidEmail],
    [500, NEWSLETTER_COPY.failure],
    [undefined, NEWSLETTER_COPY.failure],
  ])('maps a %s response to the right error message', async (code, expected) => {
    newsletterAPI.subscribe.mockRejectedValue(code ? { response: { status: code } } : new Error('offline'));
    const user = userEvent.setup();
    render(<NewsletterSignup />);

    await user.type(emailInput(), 'guest@example.com');
    await user.click(submitButton());

    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(expected));
    // The address stays so the visitor can retry without retyping.
    expect(emailInput()).toHaveValue('guest@example.com');
  });

  it('disables the form while the request is in flight and ignores a second submit', async () => {
    let resolve;
    newsletterAPI.subscribe.mockReturnValue(new Promise((r) => { resolve = r; }));
    const user = userEvent.setup();
    render(<NewsletterSignup />);

    await user.type(emailInput(), 'guest@example.com');
    await user.click(submitButton());

    const busy = screen.getByRole('button', { name: NEWSLETTER_COPY.submitting });
    expect(busy).toBeDisabled();
    expect(emailInput()).toBeDisabled();
    expect(newsletterAPI.subscribe).toHaveBeenCalledTimes(1);

    resolve({ data: {} });
    await waitFor(() => expect(screen.getByText(NEWSLETTER_COPY.success)).toBeInTheDocument());
  });

  it('clears an earlier error when a later attempt succeeds', async () => {
    newsletterAPI.subscribe
      .mockRejectedValueOnce({ response: { status: 500 } })
      .mockResolvedValueOnce({ data: {} });
    const user = userEvent.setup();
    render(<NewsletterSignup />);

    await user.type(emailInput(), 'guest@example.com');
    await user.click(submitButton());
    await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument());

    await user.click(submitButton());
    await waitFor(() => expect(screen.getByText(NEWSLETTER_COPY.success)).toBeInTheDocument());
    expect(screen.queryByText(NEWSLETTER_COPY.failure)).not.toBeInTheDocument();
  });
});

describe('Footer', () => {
  it('includes the newsletter signup', () => {
    render(<MemoryRouter><Footer /></MemoryRouter>);
    expect(screen.getByTestId('newsletter-signup')).toBeInTheDocument();
  });
});
