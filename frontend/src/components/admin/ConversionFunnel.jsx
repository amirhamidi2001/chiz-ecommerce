import { useEffect, useState } from 'react';
import { adminAPI } from '../../services/api';
import { formatJalaliDate } from '../../utils/jalaliDate';

// Loads on its own so a failure here leaves the rest of Analytics intact.
// Plain CSS bars, like the other charts on this page.

const STAGES = [
  { key: 'carts_with_items', label: 'Carts with items', bar: 'bg-blue-500' },
  { key: 'orders_created', label: 'Orders created (paid and unpaid)', bar: 'bg-amber-400' },
  { key: 'orders_completed', label: 'Orders completed (paid)', bar: 'bg-teal-600' },
];

// The rate leading INTO each stage after the first.
const STEP_RATES = {
  orders_created: 'cart_to_checkout_rate',
  orders_completed: 'checkout_to_purchase_rate',
};

// A rate above 100 is possible (see get_conversion_funnel): no drop-off to show.
const stepLabel = (rate) => {
  if (rate == null) return 'Drop-off: not available';
  if (rate > 100) return `${rate}% of the previous step`;
  return `Drop-off: ${(100 - rate).toFixed(1)}%`;
};

const ConversionFunnel = ({ period }) => {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    adminAPI
      .getConversionFunnel(period)
      .then((res) => { if (active) setData(res.data); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [period]);

  const max = data ? Math.max(...STAGES.map((s) => data[s.key] ?? 0), 1) : 1;
  const unpaid = data ? data.orders_created - data.orders_completed : 0;

  return (
    <section aria-label="Conversion funnel" className="bg-white rounded-2xl border border-gray-100 p-6 shadow-sm">
      <div className="flex flex-wrap justify-between items-center gap-2 mb-4">
        <h3 className="font-bold text-gray-800">Conversion Funnel</h3>
        {data?.overall_cart_to_purchase_rate != null && (
          <span className="text-xs text-gray-500">
            Cart to purchase: {data.overall_cart_to_purchase_rate}%
          </span>
        )}
      </div>

      {failed && <p className="text-sm text-red-600">Could not load the conversion funnel.</p>}
      {!failed && !data && <div className="h-32 bg-gray-100 rounded-xl animate-pulse" />}

      {data && (
        <>
          <ol className="space-y-3">
            {STAGES.map((stage) => (
              <li key={stage.key} data-testid={`funnel-${stage.key}`}>
                {STEP_RATES[stage.key] && (
                  <p className="text-xs text-gray-400 mb-2">↓ {stepLabel(data[STEP_RATES[stage.key]])}</p>
                )}
                <div className="flex justify-between text-sm mb-1">
                  <span className="text-gray-700">{stage.label}</span>
                  <span className="font-bold text-gray-800">{data[stage.key] ?? '—'}</span>
                </div>
                <div className="w-full bg-gray-100 rounded-full h-3">
                  <div
                    data-testid="funnel-bar"
                    className={`h-3 rounded-full ${stage.bar}`}
                    style={{ width: `${((data[stage.key] ?? 0) / max) * 100}%` }}
                  />
                </div>
              </li>
            ))}
          </ol>

          {data.carts_with_items == null && (
            <p className="mt-4 text-xs text-gray-500">
              {data.cart_tracking_since
                ? `Cart activity has been recorded since ${formatJalaliDate(data.cart_tracking_since)}. Choose a period that starts after it.`
                : 'No cart activity has been recorded yet.'}
            </p>
          )}

          {unpaid > 0 && (
            <p className="mt-4 text-sm bg-amber-50 text-amber-800 border border-amber-200 rounded-xl p-3">
              <strong>{unpaid}</strong> {unpaid === 1 ? 'order was' : 'orders were'} created but not
              completed (pending or cancelled). A growing share can point to payment problems.
            </p>
          )}
        </>
      )}
    </section>
  );
};

export default ConversionFunnel;
