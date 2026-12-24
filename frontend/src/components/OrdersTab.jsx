import { useRef, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { queryKeys } from "../queries/queryKeys";
import { refreshCartQuery } from "../queries/cartCache";
import { dashboardAPI } from "../services/api";
import { saveBlob } from "../utils/download";
import OrderTimeline from "./OrderTimeline";
import ShipmentTrackingWidget from "./ShipmentTrackingWidget";
import { formatToman } from '../utils/money';
import { formatJalaliDate } from '../utils/jalaliDate';

const STATUS_STYLES = {
  pending: "bg-gray-100 text-gray-700",
  processing: "bg-yellow-100 text-yellow-700",
  shipped: "bg-blue-100 text-blue-700",
  delivered: "bg-teal-100 text-teal-700",
  cancelled: "bg-red-100 text-red-700",
};

const fmt = (n) => formatToman(n);

// Reordering only makes sense for a finished order. Pending/processing/shipped
// orders are still in flight (the customer just bought these), so no button there;
// a cancelled one is a plausible "I changed my mind / fixed my cart, put it back".
const REORDER_STATUSES = ["delivered", "cancelled"];

// ─── Reorder ──────────────────────────────────────────────────────────────────
// Re-adds a past order's items to the cart. The server always partly succeeds, so
// the result says what went in AND what did not (and why), instead of leaving the
// customer wondering why their cart is missing something.
const ReorderButton = ({ order }) => {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const reorder = useMutation({
    mutationFn: () => dashboardAPI.reorderOrder(order.id).then((res) => res.data),
    // Not returned: the result summary must not wait for the refetches.
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.orders.all });
      if (data.added_count > 0) refreshCartQuery(queryClient);
    },
  });
  const { data: result, isPending: busy, isError } = reorder;
  const error = isError ? "Could not reorder these items. Please try again." : "";

  if (!REORDER_STATUSES.includes(order.status)) return null;

  const unavailable = result?.unavailable ?? [];

  return (
    <div data-testid="reorder">
      <button
        type="button"
        data-testid="reorder-button"
        onClick={() => reorder.mutate()}
        disabled={busy}
        aria-busy={busy}
        className="text-sm font-medium text-teal-700 hover:text-teal-900 disabled:opacity-50 flex items-center gap-1"
      >
        <i className="bi bi-arrow-repeat" aria-hidden="true"></i>
        {busy ? "Adding to cart…" : "Reorder"}
      </button>

      {error && (
        <p role="alert" className="mt-2 text-sm text-red-600">{error}</p>
      )}

      {result && (
        <div
          role="status"
          data-testid="reorder-result"
          className="mt-3 rounded-lg border border-gray-200 bg-gray-50 p-3 text-sm space-y-2"
        >
          <p
            data-testid="reorder-summary"
            className={result.added_count > 0 ? "font-medium text-teal-700" : "font-medium text-gray-700"}
          >
            {result.added_count > 0
              ? `${result.added_count} item${result.added_count > 1 ? "s" : ""} added to your cart`
              : "None of these items could be added to your cart"}
          </p>

          {unavailable.length > 0 && (
            <div data-testid="reorder-unavailable">
              <p className="text-gray-600">Not added:</p>
              <ul className="list-disc ps-5 text-gray-600">
                {unavailable.map((entry, i) => (
                  <li key={`${entry.product_name}-${i}`}>
                    <span className="font-medium">{entry.product_name}</span>
                    {" — "}{entry.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {result.added_count > 0 && (
            <button
              type="button"
              data-testid="reorder-go-to-cart"
              onClick={() => navigate("/cart")}
              className="bg-teal-600 hover:bg-teal-700 text-white text-sm font-semibold px-4 py-2 rounded-lg transition"
            >
              Go to cart
            </button>
          )}
        </div>
      )}
    </div>
  );
};

// ─── Order detail modal ───────────────────────────────────────────────────────
// An invoice only makes sense once payment is confirmed: pending (unpaid) and
// cancelled orders don't offer one.
const INVOICE_STATUSES = ["processing", "shipped", "delivered"];

const OrderDetailModal = ({ orderId, onClose }) => {
  const { data: order, isPending: loading } = useQuery({
    queryKey: queryKeys.orders.detail(orderId),
    queryFn: () => dashboardAPI.getOrder(orderId).then((res) => res.data),
    // Status and tracking move server-side: show the cached copy, always revalidate.
    staleTime: 0,
  });

  // Authenticated PDF download (Task 8.1.2.1): fetched via axios so the
  // Bearer token is attached, then saved from an object URL. A mutation for its
  // pending/error state only: it writes nothing, so there is nothing to invalidate.
  const invoice = useMutation({
    mutationFn: async () => {
      const { data } = await dashboardAPI.downloadInvoice(orderId);
      saveBlob(
        new Blob([data], { type: "application/pdf" }),
        `invoice_${order?.order_number || orderId}.pdf`,
      );
    },
  });
  const invoiceBusy = invoice.isPending;
  const invoiceError = invoice.isError
    ? "دانلود فاکتور با خطا مواجه شد. لطفاً دوباره تلاش کنید."
    : "";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 px-4"
      onClick={onClose}
    >
      <div
        className="bg-white rounded-2xl shadow-2xl w-full max-w-2xl max-h-[90vh] overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex justify-between items-center p-6 border-b">
          <h3 className="text-lg font-bold text-gray-800">
            {order ? `Order ${order.order_number}` : "Order Details"}
          </h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <i className="bi bi-x-lg text-xl"></i>
          </button>
        </div>

        {loading ? (
          <div className="flex justify-center p-12">
            <div className="w-8 h-8 border-4 border-teal-600 border-t-transparent rounded-full animate-spin" />
          </div>
        ) : order ? (
          <div className="p-6 space-y-6">
            {/* Status timeline (replaces the flat badge; the list rows keep theirs) */}
            <OrderTimeline status={order.status} />

            {/* Meta */}
            <div className="flex flex-wrap gap-3 items-center">
              <span className="text-sm text-gray-500">
                Placed {formatJalaliDate(order.created_at)}
              </span>
              {INVOICE_STATUSES.includes(order.status) && (
              <button
                type="button"
                data-testid="download-invoice"
                onClick={() => invoice.mutate()}
                disabled={invoiceBusy}
                aria-busy={invoiceBusy}
                className="ms-auto text-sm font-medium text-teal-700 hover:text-teal-900 disabled:opacity-50 flex items-center gap-1"
              >
                <i className="bi bi-file-earmark-pdf"></i>
                {invoiceBusy ? "Preparing…" : "Download Invoice"}
              </button>
              )}
            </div>
            {invoiceError && (
              <p role="alert" className="text-sm text-red-600 -mt-3">
                {invoiceError}
              </p>
            )}

            <ReorderButton order={order} />

            {/* Shipment tracking (Task 7.2.2.3). A cancelled order that never shipped has
                nothing to track, so "Not yet shipped" would be misleading there. */}
            {(order.shipment || order.status !== "cancelled") && (
              <div>
                <h5 className="font-semibold text-gray-700 mb-2">Shipment</h5>
                <ShipmentTrackingWidget shipment={order.shipment} />
              </div>
            )}

            {/* Items */}
            <div>
              <h5 className="font-semibold text-gray-700 mb-3">Items</h5>
              <div className="space-y-3">
                {order.items.map((item) => (
                  <div key={item.id} className="flex gap-3 items-center">
                    {item.product_image ? (
                      <img
                        src={item.product_image}
                        alt={item.product_name}
                        loading="lazy"
                        className="w-14 h-14 object-cover rounded-lg border"
                      />
                    ) : (
                      <div className="w-14 h-14 bg-gray-100 rounded-lg flex items-center justify-center">
                        <i className="bi bi-image text-gray-400 text-xl"></i>
                      </div>
                    )}
                    <div className="flex-1 min-w-0">
                      <p className="font-medium text-sm text-gray-800 truncate">
                        {item.product_name}
                      </p>
                      <p className="text-xs text-gray-500">Qty: {item.quantity}</p>
                    </div>
                    <div className="text-sm font-semibold text-gray-800">
                      {fmt(item.subtotal)}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Price breakdown */}
            <div className="bg-gray-50 rounded-xl p-4 space-y-2 text-sm">
              <div className="flex justify-between text-gray-600">
                <span>Subtotal</span><span>{fmt(order.subtotal)}</span>
              </div>
              <div className="flex justify-between text-gray-600">
                <span>Shipping</span><span>{fmt(order.shipping_cost)}</span>
              </div>
              <div className="flex justify-between text-gray-600">
                <span>Tax</span><span>{fmt(order.tax)}</span>
              </div>
              {parseFloat(order.discount) > 0 && (
                <div className="flex justify-between text-green-600">
                  <span>Discount</span><span>-{fmt(order.discount)}</span>
                </div>
              )}
              <div className="flex justify-between font-bold text-gray-800 pt-2 border-t border-gray-200">
                <span>Total</span><span>{fmt(order.total)}</span>
              </div>
            </div>

            {/* Shipping address */}
            <div>
              <h5 className="font-semibold text-gray-700 mb-2">Shipping Address</h5>
              <p className="text-sm text-gray-600 leading-relaxed">
                {order.first_name} {order.last_name}<br />
                {order.shipping_address}
                {order.shipping_apartment && `, ${order.shipping_apartment}`}<br />
                {order.shipping_city}, {order.shipping_state} {order.shipping_zip}<br />
                {order.shipping_country}
              </p>
            </div>

            {/* Payment */}
            <div>
              <h5 className="font-semibold text-gray-700 mb-2">Payment</h5>
              <p className="text-sm text-gray-600 capitalize">
                {order.payment_method?.replace("_", " ")}
                {order.card_last_four && ` (**** ${order.card_last_four})`}
              </p>
            </div>
          </div>
        ) : (
          <div className="p-8 text-center text-gray-500">Order not found.</div>
        )}
      </div>
    </div>
  );
};

const PAGE_SIZE = 8;

// ─── Main component ───────────────────────────────────────────────────────────
const OrdersTab = () => {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedOrderId, setSelectedOrderId] = useState(null);
  const searchTimeout = useRef(null);

  const params = { page, search, status: statusFilter || undefined, page_size: PAGE_SIZE };
  const ordersQuery = useQuery({
    queryKey: queryKeys.orders.list(params),
    queryFn: () =>
      dashboardAPI.getOrders(params).then(({ data }) => ({
        results: data.results ?? data,
        count: data.count ?? 0,
      })),
    // Keeps the pagination bar in place while the next page loads.
    placeholderData: keepPreviousData,
    staleTime: 0,
  });
  const orders = ordersQuery.data?.results ?? [];
  const totalPages = Math.ceil((ordersQuery.data?.count ?? 0) / PAGE_SIZE);
  const loading = ordersQuery.isPending || ordersQuery.isPlaceholderData;
  const loadFailed = ordersQuery.isError && !ordersQuery.data;

  const handleSearch = (e) => {
    clearTimeout(searchTimeout.current);
    searchTimeout.current = setTimeout(() => {
      setSearch(e.target.value);
      setPage(1);
    }, 400);
  };

  return (
    <div>
      {selectedOrderId && (
        <OrderDetailModal
          orderId={selectedOrderId}
          onClose={() => setSelectedOrderId(null)}
        />
      )}

      {/* Header */}
      <div className="flex flex-wrap justify-between items-center gap-3 mb-6">
        <h2 className="text-2xl font-bold text-gray-800">My Orders</h2>
        <div className="flex gap-2 flex-wrap">
          <div className="relative">
            <i className="bi bi-search absolute start-3 top-1/2 -translate-y-1/2 text-gray-400 text-sm"></i>
            <input
              type="text"
              placeholder="Search orders…"
              onChange={handleSearch}
              className="ps-9 pe-4 py-2 text-sm border border-gray-200 rounded-lg focus:outline-none focus:border-teal-500 w-48"
            />
          </div>
          <select
            className="px-3 py-2 text-sm border border-gray-200 rounded-lg bg-white"
            onChange={(e) => { setStatusFilter(e.target.value); setPage(1); }}
          >
            <option value="">All Statuses</option>
            <option value="pending">Pending</option>
            <option value="processing">Processing</option>
            <option value="shipped">Shipped</option>
            <option value="delivered">Delivered</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </div>
      </div>

      {/* Order list */}
      {loading ? (
        <div className="space-y-4">
          {[...Array(3)].map((_, i) => (
            <div key={i} className="h-24 bg-gray-100 rounded-xl animate-pulse" />
          ))}
        </div>
      ) : loadFailed ? (
        <div role="alert" className="text-center py-16 text-gray-500">
          <p className="mb-3">Could not load your orders.</p>
          <button type="button" onClick={() => ordersQuery.refetch()} className="text-teal-600 underline">
            Try again
          </button>
        </div>
      ) : orders.length === 0 ? (
        <div className="text-center py-16 text-gray-400">
          <i className="bi bi-box-seam text-5xl mb-4 block"></i>
          <p className="text-lg font-medium">No orders found</p>
        </div>
      ) : (
        <div className="space-y-4">
          {orders.map((order) => (
            <div
              key={order.id}
              className="bg-white border border-gray-100 rounded-xl p-5 shadow-sm hover:shadow-md transition"
            >
              <div className="flex flex-wrap justify-between gap-3">
                <div>
                  <span className="font-bold text-gray-800 text-sm">
                    {order.order_number}
                  </span>
                  <p className="text-xs text-gray-500 mt-0.5">
                    {formatJalaliDate(order.created_at, "D MMMM YYYY")}
                    {" · "}{order.items_count} item{order.items_count !== 1 ? "s" : ""}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  <span
                    className={`text-xs font-semibold px-3 py-1 rounded-full capitalize ${STATUS_STYLES[order.status]}`}
                  >
                    {order.status}
                  </span>
                  <span className="font-bold text-gray-800">{fmt(order.total)}</span>
                </div>
              </div>

              {/* Product thumbnails */}
              {/* Task 14.3.3.1: skip blank snapshots - <img src=""> draws an empty bordered box and
                  makes React warn ("empty string passed to the src attribute"). */}
              {order.preview_images?.some(Boolean) && (
                <div className="flex gap-2 mt-3">
                  {order.preview_images.filter(Boolean).map((img, idx) => (
                    <img
                      key={idx}
                      src={img}
                      alt=""
                      loading="lazy"
                      className="w-12 h-12 object-cover rounded-lg border"
                    />
                  ))}
                </div>
              )}

              <div className="mt-3 flex flex-wrap items-start gap-x-5 gap-y-2">
                <button
                  onClick={() => setSelectedOrderId(order.id)}
                  className="text-sm text-teal-600 hover:underline font-medium"
                >
                  View Details <span className="icon-directional" aria-hidden="true">→</span>
                </button>
                <ReorderButton order={order} />
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex justify-center gap-2 mt-8">
          <button
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            disabled={page === 1}
            className="px-3 py-1.5 border rounded-lg text-sm disabled:opacity-40 hover:bg-gray-50"
          >
            ‹
          </button>
          {[...Array(totalPages)].map((_, i) => (
            <button
              key={i}
              onClick={() => setPage(i + 1)}
              className={`px-3 py-1.5 border rounded-lg text-sm ${page === i + 1
                  ? "bg-teal-600 text-white border-teal-600"
                  : "hover:bg-gray-50"
                }`}
            >
              {i + 1}
            </button>
          ))}
          <button
            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            disabled={page === totalPages}
            className="px-3 py-1.5 border rounded-lg text-sm disabled:opacity-40 hover:bg-gray-50"
          >
            ›
          </button>
        </div>
      )}
    </div>
  );
};

export default OrdersTab;
