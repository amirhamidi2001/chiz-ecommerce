// src/components/NewsletterSignup.jsx
// ─────────────────────────────────────────────────────────────────────────────
// Footer newsletter box: an email field + submit button that works for visitors
// with NO account (POST /api/auth/newsletter/subscribe/). The footer had no
// newsletter UI at all before this, so this is the whole thing, not a wiring job.
//
//   • The server deliberately answers the same generic 200 whether the email is
//     new, already subscribed, or already has an account (no account-existence
//     leak), so the success message here is equally generic and never says which.
//   • The email field sets no explicit text direction: index.css lays email
//     inputs out by their own content (Task 14.3.3.1, guarded by rtlBidiGuards).
//   • Copy is Persian and kept in constants/newsletterCopy.js until the SPA gets
//     a translation layer (UI strings are inline literals elsewhere today).

import { useState } from 'react';
import { NEWSLETTER_COPY } from '../constants/newsletterCopy';
import { newsletterAPI } from '../services/api';

// Deliberately loose (the server is the authority): catches an empty box and
// obvious typos without a second, stricter opinion on what an email is.
const LOOKS_LIKE_EMAIL = /^\S+@\S+\.\S+$/;

const NewsletterSignup = () => {
  const [email, setEmail] = useState('');
  const [status, setStatus] = useState('idle'); // idle | submitting | success | error
  const [message, setMessage] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (status === 'submitting') return;

    const trimmed = email.trim();
    if (!LOOKS_LIKE_EMAIL.test(trimmed)) {
      setStatus('error');
      setMessage(NEWSLETTER_COPY.invalidEmail);
      return;
    }

    setStatus('submitting');
    setMessage('');
    try {
      await newsletterAPI.subscribe(trimmed);
      setStatus('success');
      setMessage(NEWSLETTER_COPY.success);
      setEmail('');
    } catch (err) {
      const code = err?.response?.status;
      setStatus('error');
      if (code === 429) setMessage(NEWSLETTER_COPY.tooManyRequests);
      else if (code === 400) setMessage(NEWSLETTER_COPY.invalidEmail);
      else setMessage(NEWSLETTER_COPY.failure);
    }
  };

  const submitting = status === 'submitting';

  return (
    <section
      aria-labelledby="newsletter-heading"
      data-testid="newsletter-signup"
      className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between"
    >
      <div className="md:max-w-md">
        <h4 id="newsletter-heading" className="text-white font-semibold text-lg">
          {NEWSLETTER_COPY.heading}
        </h4>
        <p className="mt-1 text-sm text-emerald-400">{NEWSLETTER_COPY.description}</p>
      </div>

      <div className="w-full md:max-w-md">
        <form onSubmit={handleSubmit} noValidate className="flex gap-2">
          <label htmlFor="newsletter-email" className="sr-only">
            {NEWSLETTER_COPY.label}
          </label>
          <input
            id="newsletter-email"
            type="email"
            name="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder={NEWSLETTER_COPY.placeholder}
            aria-invalid={status === 'error'}
            aria-describedby="newsletter-feedback"
            disabled={submitting}
            className="min-w-0 flex-1 rounded-lg border border-emerald-700 bg-emerald-800 px-4 py-2 text-sm text-white placeholder-emerald-400 focus:border-teal-400 focus:outline-none disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={submitting}
            className="shrink-0 rounded-lg bg-teal-600 px-5 py-2 text-sm font-semibold text-white transition hover:bg-teal-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? NEWSLETTER_COPY.submitting : NEWSLETTER_COPY.submit}
          </button>
        </form>

        {/* Always mounted so assistive tech announces the text when it appears. */}
        <p
          id="newsletter-feedback"
          role={status === 'error' ? 'alert' : 'status'}
          aria-live={status === 'error' ? 'assertive' : 'polite'}
          className={`mt-2 min-h-[1.25rem] text-sm ${
            status === 'error' ? 'text-red-300' : 'text-teal-300'
          }`}
        >
          {message}
        </p>
      </div>
    </section>
  );
};

export default NewsletterSignup;
