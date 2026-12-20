// src/components/ReferralTab.jsx
import { useEffect, useState } from 'react';
import { authAPI } from '../services/api';

/**
 * "Refer a friend" tab of the account area: the user's own referral code, the
 * signup link that pre-fills it, and how many people have signed up with it.
 */
const ReferralTab = () => {
  const [info, setInfo] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [copied, setCopied] = useState(null); // 'link' | 'code' | 'failed' | null

  useEffect(() => {
    authAPI
      .getReferral()
      .then((res) => setInfo(res.data))
      .catch(() => setError(true))
      .finally(() => setLoading(false));
  }, []);

  const copy = async (what, text) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(what);
    } catch {
      setCopied('failed');
    }
    setTimeout(() => setCopied(null), 2500);
  };

  if (loading) {
    return (
      <div className="space-y-4" data-testid="referral-loading">
        <div className="h-24 bg-gray-100 rounded-xl animate-pulse" />
        <div className="h-16 bg-gray-100 rounded-xl animate-pulse" />
      </div>
    );
  }

  if (error || !info) {
    return (
      <div className="bg-red-50 border border-red-100 text-red-700 rounded-xl p-5 text-sm" role="alert">
        We couldn&apos;t load your referral details. Please try again later.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h3 className="text-lg font-bold text-gray-800">Refer a friend</h3>
        <p className="text-sm text-gray-500 mt-1">
          Share your link. When a friend signs up with it, you both get a personal discount coupon.
        </p>
      </div>

      <div className="bg-white border border-gray-100 rounded-xl p-5 shadow-sm">
        <div className="text-3xl font-bold text-teal-700" data-testid="referrals-count">
          {info.referrals_count}
        </div>
        <div className="text-xs text-gray-500 mt-0.5">
          {info.referrals_count === 1 ? 'Successful referral' : 'Successful referrals'}
        </div>
      </div>

      <div className="bg-white border border-gray-100 rounded-xl p-5 shadow-sm space-y-4">
        <div>
          <label htmlFor="referral-code" className="block text-xs font-medium text-gray-500 mb-1">
            Your referral code
          </label>
          <div className="flex gap-2">
            <input
              id="referral-code"
              readOnly
              dir="ltr"
              value={info.referral_code}
              className="flex-1 border border-gray-200 rounded-lg px-3 py-2 font-mono text-gray-800 bg-gray-50"
            />
            <button
              type="button"
              onClick={() => copy('code', info.referral_code)}
              className="px-4 py-2 border border-teal-600 text-teal-700 rounded-lg text-sm font-medium hover:bg-teal-50 transition"
            >
              {copied === 'code' ? 'Copied!' : 'Copy code'}
            </button>
          </div>
        </div>

        <div>
          <label htmlFor="referral-link" className="block text-xs font-medium text-gray-500 mb-1">
            Your referral link
          </label>
          <div className="flex gap-2">
            <input
              id="referral-link"
              readOnly
              dir="ltr"
              value={info.referral_link}
              className="flex-1 border border-gray-200 rounded-lg px-3 py-2 text-sm text-gray-800 bg-gray-50"
            />
            <button
              type="button"
              onClick={() => copy('link', info.referral_link)}
              className="px-4 py-2 bg-teal-600 text-white rounded-lg text-sm font-medium hover:bg-teal-700 transition"
            >
              {copied === 'link' ? 'Copied!' : 'Copy link'}
            </button>
          </div>
        </div>

        {copied === 'failed' && (
          <p className="text-xs text-red-600" role="status">
            Couldn&apos;t copy automatically — select the text and copy it manually.
          </p>
        )}
      </div>
    </div>
  );
};

export default ReferralTab;
