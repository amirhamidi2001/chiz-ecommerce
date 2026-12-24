import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useController, useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { setTokens, parseErrors, authAPI } from '../services/api';
import api from '../services/api';
import { useAuth } from '../context/AuthContext';
import { loginSchema, otpCodeSchema, otpPhoneSchema } from '../schemas/auth';
import { toWesternDigits } from '../utils/numerals';

// ─── Reusable micro-components ─────────────────────────────────────────────
const FieldError = ({ msg }) =>
  msg ? <p className="text-red-500 text-xs mt-1">{msg}</p> : null;

const AlertBanner = ({ msg, type = 'error' }) => {
  if (!msg) return null;
  const cls =
    type === 'success'
      ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
      : 'bg-red-50 border-red-200 text-red-600';
  const icon = type === 'success' ? 'bi-check-circle' : 'bi-exclamation-circle';
  return (
    <div className={`mb-4 px-4 py-3 border rounded-lg text-sm flex items-start gap-2 ${cls}`}>
      <i className={`bi ${icon} mt-0.5 shrink-0`} />
      <span>{msg}</span>
    </div>
  );
};

const Spinner = () => (
  <svg className="animate-spin h-4 w-4" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
  </svg>
);

const PwToggle = ({ show, onToggle }) => (
  <button
    type="button"
    onClick={onToggle}
    className="absolute end-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-teal-600 transition"
    aria-label="Toggle password visibility"
  >
    <i className={`bi ${show ? 'bi-eye-slash' : 'bi-eye'}`} />
  </button>
);

// Must match backend/core/settings/base.py's OTP_RESEND_COOLDOWN_SECONDS
// default (Task 2.1.2.2, currently 60s) — kept in sync manually since
// the frontend has no way to read Django settings directly. If that
// default ever changes, update this value too so the countdown here
// doesn't mislead the user into thinking they can resend before the
// backend will actually accept a new request.
const OTP_RESEND_COOLDOWN_SECONDS = 60;

const formatCountdown = (totalSeconds) => {
  const m = Math.floor(totalSeconds / 60);
  const s = totalSeconds % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
};

// Code-entry step (Task 2.3.2.2). Deliberately self-contained: it never
// touches AuthContext/localStorage itself. The actual verify submission
// is delegated to `onSubmitCode` (a promise-returning function the
// parent supplies) rather than calling authAPI.verifyOtp() directly here
// — the parent wires that to AuthContext's loginWithOtp() (Task 2.3.2.3),
// which is what actually calls authAPI.verifyOtp(), stores tokens, and
// hydrates the user in one step. Calling authAPI.verifyOtp() from BOTH
// this component and loginWithOtp() would submit the (single-use) code
// twice — the second attempt would always fail since OTPVerifyView marks
// a code used after its first successful check — so there must be
// exactly one call site, and this component keeps that call site in the
// parent rather than duplicating it here.
const OTPCodeStep = ({ phoneNumber, onSubmitCode, onVerified, onBack }) => {
  const {
    control, handleSubmit, setValue, setError, clearErrors,
    formState: { errors, isSubmitting: verifying },
  } = useForm({
    resolver: zodResolver(otpCodeSchema),
    defaultValues: { code: '' },
    reValidateMode: 'onSubmit',
  });
  const { field: codeField } = useController({ name: 'code', control });
  // One slot under the input: the schema's format error, or the server's verdict.
  const codeError = errors.code?.message;

  const [secondsLeft, setSecondsLeft] = useState(OTP_RESEND_COOLDOWN_SECONDS);
  const [resending, setResending] = useState(false);
  const [resendError, setResendError] = useState('');
  const [resendSuccess, setResendSuccess] = useState(false);

  // Ticks the countdown down every second, starting as soon as this
  // step mounts, until it reaches 0.
  useEffect(() => {
    if (secondsLeft <= 0) return undefined;
    const id = setTimeout(() => setSecondsLeft((s) => s - 1), 1000);
    return () => clearTimeout(id);
  }, [secondsLeft]);

  const handleVerify = async ({ code }) => {
    try {
      const result = await onSubmitCode(code);
      onVerified(result);
    } catch (err) {
      const serverErrors = parseErrors(err);
      // OTPVerifyView returns { code: "<specific message>" } for every
      // failure mode — not-found, expired, max-attempts, or wrong code
      // (Task 2.3.1.2) — and the message text itself already tells the
      // user what to do next (e.g. "...please request a new one."), so
      // surfacing it verbatim is enough; no need for a separate generic
      // fallback per failure type.
      setError('code', {
        type: 'server',
        message:
          serverErrors.code || serverErrors.detail || serverErrors.non_field_errors ||
          'Verification failed. Please try again.',
      });
    }
  };

  const handleResend = async () => {
    if (secondsLeft > 0 || resending) return;
    setResending(true);
    setResendError('');
    setResendSuccess(false);
    try {
      await authAPI.requestOtp(phoneNumber);
      setSecondsLeft(OTP_RESEND_COOLDOWN_SECONDS);
      setValue('code', '');
      clearErrors('code');
      setResendSuccess(true);
    } catch (err) {
      const serverErrors = parseErrors(err);
      setResendError(
        err.response?.status === 429
          ? serverErrors.detail || 'Please wait before requesting another code.'
          : serverErrors.detail || serverErrors.non_field_errors || 'Could not resend code. Please try again.'
      );
    } finally {
      setResending(false);
    }
  };

  return (
    <>
      <div className="text-center mb-6">
        <i className="bi bi-shield-check text-teal-600 text-4xl mb-3 block" />
        <h3 className="text-2xl font-bold text-gray-800">Enter Verification Code</h3>
        <p className="text-gray-500 text-sm mt-1">
          We sent a 6-digit code to <span className="font-medium text-gray-700">{phoneNumber}</span>
        </p>
      </div>

      <AlertBanner msg={resendError} />
      <AlertBanner msg={resendSuccess ? 'A new code has been sent.' : ''} type="success" />

      <form onSubmit={handleSubmit(handleVerify)} noValidate>
        <div className="relative mb-4">
          <i className="bi bi-shield-lock absolute start-3 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
          <input
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            {...codeField}
            onChange={(e) => {
              // Digits only; Persian/Arabic keyboards type their own, so convert first.
              codeField.onChange(toWesternDigits(e.target.value).replace(/\D/g, '').slice(0, 6));
              clearErrors('code');
            }}
            className={`w-full border rounded-lg ps-10 pe-3 py-3 text-center text-lg tracking-[0.5em] focus:outline-none focus:border-teal-500 transition ${codeError ? 'border-red-400' : 'border-gray-300'}`}
            placeholder="••••••"
            required
          />
          <FieldError msg={codeError} />
        </div>

        <button
          type="submit"
          disabled={verifying}
          className="w-full bg-teal-600 text-white py-3 rounded-lg font-semibold hover:bg-teal-700 transition flex items-center justify-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {verifying
            ? <><Spinner /> Verifying…</>
            : <>Verify <i className="bi bi-arrow-right icon-directional" /></>}
        </button>

        <div className="text-center mt-6 text-sm">
          {secondsLeft > 0 ? (
            <span className="text-gray-500">
              Resend code in {formatCountdown(secondsLeft)}
            </span>
          ) : (
            <button
              type="button"
              onClick={handleResend}
              disabled={resending}
              className="text-teal-600 font-medium hover:underline disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {resending ? 'Resending…' : 'Resend code'}
            </button>
          )}
        </div>

        <div className="text-center mt-3 text-sm">
          <button type="button" onClick={onBack} className="text-gray-500 hover:underline">
            <i className="bi bi-arrow-left icon-directional me-1" /> Use a different number
          </button>
        </div>
      </form>
    </>
  );
};

// ──────────────────────────────────────────────────────────────────────────

const Login = () => {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [activeForm, setActiveForm] = useState('login');

  // ── FIX: pull login + hydrateUser from AuthContext ──────────────────────
  // login()       → POST /auth/login/ + GET /auth/user/ + setUser()
  // hydrateUser() → GET /auth/user/ + setUser()  (used after register)
  const { login, loginWithOtp, hydrateUser } = useAuth();

  useEffect(() => {
    setActiveForm(searchParams.get('mode') === 'register' ? 'register' : 'login');
  }, [searchParams]);

  // ── Login ────────────────────────────────────────────────────────────────
  const loginForm = useForm({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: '', password: '', remember: false },
    reValidateMode: 'onSubmit',
  });
  const loginErrors = loginForm.formState.errors;
  const loginLoading = loginForm.formState.isSubmitting;
  const [showLoginPw, setShowLoginPw] = useState(false);

  const handleLogin = async ({ email, password }) => {
    try {
      // FIX: use context login() — it stores tokens AND sets AuthContext.user
      // before we navigate, so ProtectedRoute sees isAuthenticated = true.
      await login({ email, password });
      navigate('/account');
    } catch (err) {
      const errors = parseErrors(err);
      loginForm.setError('root.server', {
        message: errors.detail || errors.non_field_errors || 'Invalid email or password.',
      });
    }
  };

  // ── Register ─────────────────────────────────────────────────────────────
  // referralCode is pre-filled from a shared link (/register?ref=REF000123 is
  // redirected here as ?mode=register&ref=...). It stays editable and optional.
  const [regData, setRegData] = useState(() => ({
    firstName: '', lastName: '', email: '', password: '', confirmPassword: '', terms: false,
    referralCode: (searchParams.get('ref') || '').trim(),
  }));
  const [regErrors, setRegErrors] = useState({});
  const [regLoading, setRegLoading] = useState(false);
  const [showRegPw, setShowRegPw] = useState(false);
  const [showRegConf, setShowRegConf] = useState(false);

  const handleRegister = async (e) => {
    e.preventDefault();
    setRegErrors({});

    if (regData.password !== regData.confirmPassword) {
      setRegErrors({ confirmPassword: 'Passwords do not match.' });
      return;
    }
    if (!regData.terms) {
      setRegErrors({ terms: 'You must agree to the Terms of Service and Privacy Policy.' });
      return;
    }

    setRegLoading(true);
    try {
      // Step 1 — create the account; response includes access + refresh tokens
      const referralCode = regData.referralCode.trim();
      const { data } = await api.post('/auth/register/', {
        email: regData.email,
        first_name: regData.firstName,
        last_name: regData.lastName,
        password: regData.password,
        // Optional: omitted entirely when blank.
        ...(referralCode ? { referral_code: referralCode } : {}),
      });

      // Step 2 — persist the tokens so the Axios interceptor can attach them
      setTokens({ access: data.access, refresh: data.refresh });

      // FIX: Step 3 — hydrate AuthContext.user via GET /auth/user/
      // Without this, user stays null → isAuthenticated false → redirect loop.
      await hydrateUser();

      // The personal welcome coupon (null when none is configured) is shown on
      // the account page; it is also in the welcome email.
      if (data.welcome_coupon_code) {
        navigate('/account', { state: { welcomeCouponCode: data.welcome_coupon_code } });
      } else {
        navigate('/account');
      }
    } catch (err) {
      setRegErrors(parseErrors(err));
    } finally {
      setRegLoading(false);
    }
  };

  const handleGoogleLogin = () => alert('Google login demo. Implement OAuth in a real app.');

  // ── Phone / OTP login ───────────────────────────────────────────────────
  // `step` covers just this task's scope: 'phone' (enter number) ->
  // 'code' (a placeholder confirming we transitioned — the real
  // code-entry UI is built in Task 2.3.2.2). A local state toggle is
  // sufficient for a 2-step flow; no routing needed.
  const [phoneStep, setPhoneStep] = useState('phone');
  // The number a code was sent to; the code step verifies and resends against it.
  const [phone, setPhone] = useState('');
  const phoneForm = useForm({
    resolver: zodResolver(otpPhoneSchema),
    defaultValues: { phoneNumber: '' },
    reValidateMode: 'onSubmit',
  });
  const phoneErrors = phoneForm.formState.errors;
  const phoneLoading = phoneForm.formState.isSubmitting;

  const handlePhoneSubmit = async ({ phoneNumber }) => {
    try {
      await authAPI.requestOtp(phoneNumber);
      setPhone(phoneNumber);
      setPhoneStep('code');
    } catch (err) {
      const errors = parseErrors(err);
      if (err.response?.status === 429) {
        // Covers both the service-level resend cooldown and the
        // DRF-level throttle — both return { detail: "..." } on a 429.
        phoneForm.setError('root.server', {
          message: errors.detail || 'Please wait before requesting another code.',
        });
      } else if (errors.phone_number) {
        // 400: field-level validation error from OTPRequestSerializer.
        phoneForm.setError('phoneNumber', { type: 'server', message: errors.phone_number });
      } else {
        phoneForm.setError('root.server', {
          message:
            errors.detail || errors.non_field_errors || 'Something went wrong. Please try again.',
        });
      }
    }
  };

  const pageTitle = activeForm === 'register' ? 'Register' : 'Login';

  return (
    <>
      {/* Breadcrumb bar */}
      <div className="bg-gray-50 py-12 border-b">
        <div className="container mx-auto px-4 flex flex-col md:flex-row justify-between items-center">
          <h1 className="text-3xl font-bold text-gray-900 mb-2 md:mb-0">{pageTitle}</h1>
          <nav className="text-sm">
            <ol className="flex gap-2">
              <li><Link to="/" className="text-teal-700 hover:underline">Home</Link></li>
              <li className="text-gray-400">/</li>
              <li className="text-gray-600">{pageTitle}</li>
            </ol>
          </nav>
        </div>
      </div>

      <section className="py-16 bg-white">
        <div className="container mx-auto px-4">
          <div className="max-w-md mx-auto">
            <div className="bg-white rounded-2xl shadow-xl border border-gray-100 overflow-hidden">

              {/* ════════════ LOGIN FORM ════════════ */}
              {activeForm === 'login' && (
                <div className="p-6 md:p-8">
                  <div className="text-center mb-6">
                    <h3 className="text-2xl font-bold text-gray-800">Welcome Back</h3>
                    <p className="text-gray-500 text-sm mt-1">Sign in to your account</p>
                  </div>

                  <AlertBanner msg={loginErrors.root?.server?.message} />

                  <form onSubmit={loginForm.handleSubmit(handleLogin)} noValidate>
                    {/* Email */}
                    <div className="relative mb-4">
                      <i className="bi bi-envelope absolute start-3 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
                      <input
                        type="email"
                        {...loginForm.register('email')}
                        className={`w-full border rounded-lg ps-10 pe-3 py-3 focus:outline-none focus:border-teal-500 transition ${loginErrors.email ? 'border-red-400' : 'border-gray-300'}`}
                        placeholder="Email address"
                        autoComplete="email"
                        required
                      />
                      <FieldError msg={loginErrors.email?.message} />
                    </div>

                    {/* Password */}
                    <div className="relative mb-4">
                      <i className="bi bi-lock absolute start-3 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
                      <input
                        type={showLoginPw ? 'text' : 'password'}
                        {...loginForm.register('password')}
                        className={`w-full border rounded-lg ps-10 pe-10 py-3 focus:outline-none focus:border-teal-500 transition ${loginErrors.password ? 'border-red-400' : 'border-gray-300'}`}
                        placeholder="Password"
                        autoComplete="current-password"
                        required
                      />
                      <PwToggle show={showLoginPw} onToggle={() => setShowLoginPw(!showLoginPw)} />
                      <FieldError msg={loginErrors.password?.message} />
                    </div>

                    <div className="flex justify-between items-center mb-6 text-sm">
                      <label className="flex items-center gap-2 cursor-pointer select-none">
                        <input
                          type="checkbox"
                          {...loginForm.register('remember')}
                          className="rounded text-teal-600 focus:ring-teal-500"
                        />
                        <span className="text-gray-600">Remember me</span>
                      </label>
                      <Link to="/forgot-password" className="text-teal-600 hover:underline">
                        Forgot password?
                      </Link>
                    </div>

                    <button
                      type="submit"
                      disabled={loginLoading}
                      className="w-full bg-teal-600 text-white py-3 rounded-lg font-semibold hover:bg-teal-700 transition flex items-center justify-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      {loginLoading
                        ? <><Spinner /> Signing in…</>
                        : <>Sign In <i className="bi bi-arrow-right icon-directional" /></>}
                    </button>

                    <div className="relative my-6">
                      <div className="absolute inset-0 flex items-center"><div className="w-full border-t border-gray-200" /></div>
                      <div className="relative flex justify-center text-sm"><span className="px-3 bg-white text-gray-500">or</span></div>
                    </div>

                    <button type="button" onClick={handleGoogleLogin}
                      className="w-full border border-gray-300 text-gray-700 py-3 rounded-lg font-semibold hover:bg-gray-50 transition flex items-center justify-center gap-2">
                      <i className="bi bi-google" /> Continue with Google
                    </button>

                    <button
                      type="button"
                      onClick={() => { setActiveForm('phone'); setPhoneStep('phone'); phoneForm.clearErrors(); }}
                      className="w-full border border-gray-300 text-gray-700 py-3 rounded-lg font-semibold hover:bg-gray-50 transition flex items-center justify-center gap-2 mt-3"
                    >
                      <i className="bi bi-phone" /> Continue with Phone
                    </button>

                    <div className="text-center mt-6 text-sm">
                      <span className="text-gray-500">Don't have an account?</span>
                      <button type="button" onClick={() => setActiveForm('register')}
                        className="ms-2 text-teal-600 font-medium hover:underline">
                        Create account
                      </button>
                    </div>
                  </form>
                </div>
              )}

              {/* ════════════ REGISTER FORM ════════════ */}
              {activeForm === 'register' && (
                <div className="p-6 md:p-8">
                  <div className="text-center mb-6">
                    <h3 className="text-2xl font-bold text-gray-800">Create Account</h3>
                    <p className="text-gray-500 text-sm mt-1">Join us today and get started</p>
                  </div>

                  <AlertBanner msg={regErrors.non_field_errors} />

                  <form onSubmit={handleRegister} noValidate>
                    {/* Name row */}
                    <div className="flex flex-col sm:flex-row gap-3 mb-4">
                      {[
                        { field: 'firstName', label: 'First name', errorKey: 'first_name', auto: 'given-name' },
                        { field: 'lastName', label: 'Last name', errorKey: 'last_name', auto: 'family-name' },
                      ].map(({ field, label, errorKey, auto }) => (
                        <div key={field} className="relative flex-1">
                          <i className="bi bi-person absolute start-3 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
                          <input
                            type="text"
                            value={regData[field]}
                            onChange={(e) => setRegData({ ...regData, [field]: e.target.value })}
                            className={`w-full border rounded-lg ps-10 pe-3 py-3 focus:outline-none focus:border-teal-500 transition ${regErrors[errorKey] ? 'border-red-400' : 'border-gray-300'}`}
                            placeholder={label}
                            autoComplete={auto}
                            required
                          />
                          <FieldError msg={regErrors[errorKey]} />
                        </div>
                      ))}
                    </div>

                    {/* Email */}
                    <div className="relative mb-4">
                      <i className="bi bi-envelope absolute start-3 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
                      <input
                        type="email"
                        value={regData.email}
                        onChange={(e) => setRegData({ ...regData, email: e.target.value })}
                        className={`w-full border rounded-lg ps-10 pe-3 py-3 focus:outline-none focus:border-teal-500 transition ${regErrors.email ? 'border-red-400' : 'border-gray-300'}`}
                        placeholder="Email address"
                        autoComplete="email"
                        required
                      />
                      <FieldError msg={regErrors.email} />
                    </div>

                    {/* Password */}
                    <div className="relative mb-4">
                      <i className="bi bi-lock absolute start-3 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
                      <input
                        type={showRegPw ? 'text' : 'password'}
                        value={regData.password}
                        onChange={(e) => setRegData({ ...regData, password: e.target.value })}
                        className={`w-full border rounded-lg ps-10 pe-10 py-3 focus:outline-none focus:border-teal-500 transition ${regErrors.password ? 'border-red-400' : 'border-gray-300'}`}
                        placeholder="Create password"
                        autoComplete="new-password"
                        required
                      />
                      <PwToggle show={showRegPw} onToggle={() => setShowRegPw(!showRegPw)} />
                      <FieldError msg={regErrors.password} />
                    </div>

                    {/* Confirm Password */}
                    <div className="relative mb-4">
                      <i className="bi bi-lock-fill absolute start-3 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
                      <input
                        type={showRegConf ? 'text' : 'password'}
                        value={regData.confirmPassword}
                        onChange={(e) => setRegData({ ...regData, confirmPassword: e.target.value })}
                        className={`w-full border rounded-lg ps-10 pe-10 py-3 focus:outline-none focus:border-teal-500 transition ${regErrors.confirmPassword ? 'border-red-400' : 'border-gray-300'}`}
                        placeholder="Confirm password"
                        autoComplete="new-password"
                        required
                      />
                      <PwToggle show={showRegConf} onToggle={() => setShowRegConf(!showRegConf)} />
                      <FieldError msg={regErrors.confirmPassword} />
                    </div>

                    {/* Referral code (optional) */}
                    <div className="relative mb-4">
                      <i className="bi bi-gift absolute start-3 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
                      <input
                        type="text"
                        value={regData.referralCode}
                        onChange={(e) => setRegData({ ...regData, referralCode: e.target.value })}
                        className={`w-full border rounded-lg ps-10 pe-3 py-3 focus:outline-none focus:border-teal-500 transition ${regErrors.referral_code ? 'border-red-400' : 'border-gray-300'}`}
                        placeholder="Referral code (optional)"
                        autoComplete="off"
                        dir="ltr"
                      />
                      <FieldError msg={regErrors.referral_code} />
                    </div>

                    {/* Terms */}
                    <div className="mb-6">
                      <label className="flex items-start gap-2 cursor-pointer select-none">
                        <input
                          type="checkbox"
                          checked={regData.terms}
                          onChange={(e) => setRegData({ ...regData, terms: e.target.checked })}
                          className="mt-1 rounded text-teal-600 focus:ring-teal-500"
                          required
                        />
                        <span className="text-sm text-gray-600">
                          I agree to the{' '}
                          <Link to="/tos" className="text-teal-600 hover:underline">Terms of Service</Link>
                          {' '}and{' '}
                          <Link to="/privacy" className="text-teal-600 hover:underline">Privacy Policy</Link>
                        </span>
                      </label>
                      <FieldError msg={regErrors.terms} />
                    </div>

                    <button
                      type="submit"
                      disabled={regLoading}
                      className="w-full bg-teal-600 text-white py-3 rounded-lg font-semibold hover:bg-teal-700 transition flex items-center justify-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      {regLoading
                        ? <><Spinner /> Creating account…</>
                        : <>Create Account <i className="bi bi-arrow-right icon-directional" /></>}
                    </button>

                    <div className="relative my-6">
                      <div className="absolute inset-0 flex items-center"><div className="w-full border-t border-gray-200" /></div>
                      <div className="relative flex justify-center text-sm"><span className="px-3 bg-white text-gray-500">or</span></div>
                    </div>

                    <button type="button" onClick={handleGoogleLogin}
                      className="w-full border border-gray-300 text-gray-700 py-3 rounded-lg font-semibold hover:bg-gray-50 transition flex items-center justify-center gap-2">
                      <i className="bi bi-google" /> Sign up with Google
                    </button>

                    <div className="text-center mt-6 text-sm">
                      <span className="text-gray-500">Already have an account?</span>
                      <button type="button" onClick={() => setActiveForm('login')}
                        className="ms-2 text-teal-600 font-medium hover:underline">
                        Sign in
                      </button>
                    </div>
                  </form>
                </div>
              )}

              {/* ════════════ PHONE / OTP LOGIN ════════════ */}
              {activeForm === 'phone' && (
                <div className="p-6 md:p-8">
                  {phoneStep === 'phone' && (
                    <>
                      <div className="text-center mb-6">
                        <h3 className="text-2xl font-bold text-gray-800">Continue with Phone</h3>
                        <p className="text-gray-500 text-sm mt-1">
                          We'll text you a verification code
                        </p>
                      </div>

                      <AlertBanner msg={phoneErrors.root?.server?.message} />

                      <form onSubmit={phoneForm.handleSubmit(handlePhoneSubmit)} noValidate>
                        <div className="relative mb-4">
                          <i className="bi bi-phone absolute start-3 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
                          <input
                            type="tel"
                            inputMode="numeric"
                            {...phoneForm.register('phoneNumber')}
                            className={`w-full border rounded-lg ps-10 pe-3 py-3 focus:outline-none focus:border-teal-500 transition ${phoneErrors.phoneNumber ? 'border-red-400' : 'border-gray-300'}`}
                            placeholder="09123456789"
                            autoComplete="tel"
                            required
                          />
                          <FieldError msg={phoneErrors.phoneNumber?.message} />
                        </div>

                        <button
                          type="submit"
                          disabled={phoneLoading}
                          className="w-full bg-teal-600 text-white py-3 rounded-lg font-semibold hover:bg-teal-700 transition flex items-center justify-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
                        >
                          {phoneLoading
                            ? <><Spinner /> Sending code…</>
                            : <>Send Code <i className="bi bi-arrow-right icon-directional" /></>}
                        </button>

                        <div className="text-center mt-6 text-sm">
                          <button type="button" onClick={() => setActiveForm('login')}
                            className="text-teal-600 font-medium hover:underline">
                            <i className="bi bi-arrow-left icon-directional me-1" /> Back to email login
                          </button>
                        </div>
                      </form>
                    </>
                  )}

                  {phoneStep === 'code' && (
                    <OTPCodeStep
                      phoneNumber={phone}
                      onBack={() => { setPhoneStep('phone'); phoneForm.clearErrors(); }}
                      onSubmitCode={(code) => loginWithOtp(phone, code)}
                      onVerified={({ isNewUser }) => {
                        // New phone-only accounts have no first/last name
                        // yet (Task 2.3.1.3) — nudge them straight to the
                        // profile settings tab to fill it in.
                        navigate(isNewUser ? '/account?tab=settings' : '/account');
                      }}
                    />
                  )}
                </div>
              )}

            </div>
          </div>
        </div>
      </section>
    </>
  );
};

export default Login;
