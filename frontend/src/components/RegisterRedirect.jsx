// src/components/RegisterRedirect.jsx
import { Navigate, useLocation } from 'react-router-dom';

/**
 * /register has no page of its own: sign-up is the "register" mode of /login.
 * Shared referral links point at /register?ref=REF000123, so forward there and
 * keep the code (Login pre-fills its referral field from ?ref=).
 */
const RegisterRedirect = () => {
  const { search } = useLocation();
  const ref = (new URLSearchParams(search).get('ref') || '').trim();
  const target = ref
    ? `/login?mode=register&ref=${encodeURIComponent(ref)}`
    : '/login?mode=register';
  return <Navigate to={target} replace />;
};

export default RegisterRedirect;
