// src/context/CartContext.jsx
import { createContext, useContext, useEffect, useCallback } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { queryKeys } from '../queries/queryKeys';
import { refreshCartQuery, resetUserQueries } from '../queries/cartCache';
import { normalizeCart } from '../utils/cartShape';
import { trackAddToCart } from '../utils/analytics';
import {
    getCart,
    addToCart,
    updateCartItem,
    removeCartItem,
    clearCart,
    applyCoupon as applyCouponRequest,
    removeCoupon as removeCouponRequest,
} from '../services/api';

// Surface the backend's own message (e.g. "This coupon has expired.") rather
// than a generic one. Coupon rejections arrive as { coupon: ["..."] }; a
// malformed request as { code: ["..."] }; throttling/other as { detail }.
const firstString = (v) => (Array.isArray(v) ? v[0] : v);
const couponErrorMessage = (err, fallback) => {
    const data = err.response?.data;
    const msg = firstString(data?.coupon) || firstString(data?.code) || firstString(data?.detail);
    return typeof msg === 'string' && msg ? msg : fallback;
};

// ─── Context ──────────────────────────────────────────────────────────────────
const CartContext = createContext(null);

// ─── Provider ─────────────────────────────────────────────────────────────────
export const CartProvider = ({ children }) => {
    const queryClient = useQueryClient();

    // No auth gate: the backend returns a valid (possibly empty) cart for anonymous sessions
    // too (Task 5.1.1.2). Login/logout reset this query from AuthContext.
    const cartQuery = useQuery({
        queryKey: queryKeys.cart.current,
        // Every payload goes through normalizeCart (see utils/cartShape.js): the API nests the
        // product inside `variant`, the pages read `item.product`.
        queryFn: () => getCart().then((res) => normalizeCart(res.data)),
        // Coupon validity, prices and stock can change server-side at any time.
        staleTime: 0,
    });

    const cart = cartQuery.data ?? null;
    // Total unit count used for the header badge
    const cartCount = cart?.total_items ?? 0;
    // isPending, not isLoading (queryKeys.js rule 8): true only while there is no cart to show,
    // so background refetches never swap a page for its skeleton.
    const loading = cartQuery.isPending;
    // Rule 9: a failed background refetch keeps the last good cart on screen.
    // 401 is handled by the axios interceptor (redirect to /login).
    const error =
        cartQuery.isError && !cartQuery.data && cartQuery.error?.response?.status !== 401
            ? 'Failed to load cart.'
            : null;

    // After a write made elsewhere: discard any older request and refetch.
    const invalidateCart = useCallback(() => refreshCartQuery(queryClient), [queryClient]);
    // Page mount / Retry: nothing was written, so an in-flight request is good enough.
    const revalidateCart = useCallback(
        () => queryClient.invalidateQueries(
            { queryKey: queryKeys.cart.current },
            { cancelRefetch: false },
        ),
        [queryClient],
    );

    // Login/logout in ANOTHER tab: AuthContext's methods did not run in this one.
    useEffect(() => {
        const onStorage = (e) => {
            if (e.key !== 'access_token') return;
            // A token appearing or disappearing is a new identity; a changed value is a refresh.
            if (!e.oldValue || !e.newValue) resetUserQueries(queryClient);
            else invalidateCart();
        };
        window.addEventListener('storage', onStorage);
        return () => window.removeEventListener('storage', onStorage);
    }, [queryClient, invalidateCart]);

    // ── Writes ────────────────────────────────────────────────────────────────
    // add/update/remove/clear answer with the new cart; the coupon endpoints do not.
    const syncFromResponse = (res) => refreshCartQuery(queryClient, res.data);

    const addMutation = useMutation({
        mutationFn: ({ variantId, quantity }) => addToCart(variantId, quantity),
        onSuccess: (res, { variantId, quantity }) => {
            trackAddToCart(res.data, variantId, quantity);
            return syncFromResponse(res);
        },
    });
    const updateMutation = useMutation({
        mutationFn: ({ itemId, quantity }) => updateCartItem(itemId, quantity),
        onSuccess: syncFromResponse,
    });
    const removeMutation = useMutation({
        mutationFn: (itemId) => removeCartItem(itemId),
        onSuccess: syncFromResponse,
    });
    const clearMutation = useMutation({
        mutationFn: () => clearCart(),
        onSuccess: syncFromResponse,
    });
    const applyCouponMutation = useMutation({
        mutationFn: (code) => applyCouponRequest(code),
        onSuccess: invalidateCart,
    });
    const removeCouponMutation = useMutation({
        mutationFn: () => removeCouponRequest(),
        onSuccess: invalidateCart,
    });

    // ── Add item ──────────────────────────────────────────────────────────────
    // Anonymous add-to-cart works now (Task 5.1.1.2) — no auth gate, no
    // redirect to /login. Hits the same API call as an authenticated user;
    // the backend resolves the correct cart (user- or session-based) itself.
    const handleAddToCart = async (variantId, quantity = 1) => {
        try {
            await addMutation.mutateAsync({ variantId, quantity });
            return { success: true, message: 'Item added to cart!' };
        } catch (err) {
            const msg =
                err.response?.data?.variant_id ||
                err.response?.data?.quantity ||
                err.response?.data?.detail ||
                'Failed to add item to cart.';
            return { success: false, message: msg };
        }
    };

    // ── Update quantity ───────────────────────────────────────────────────────
    const handleUpdateItem = async (itemId, quantity) => {
        try {
            await updateMutation.mutateAsync({ itemId, quantity });
            return { success: true };
        } catch (err) {
            const msg = err.response?.data?.quantity || 'Failed to update quantity.';
            return { success: false, message: msg };
        }
    };

    // ── Remove item ───────────────────────────────────────────────────────────
    const handleRemoveItem = async (itemId) => {
        try {
            await removeMutation.mutateAsync(itemId);
            return { success: true };
        } catch (err) {
            return { success: false, message: 'Failed to remove item.' };
        }
    };

    // ── Clear cart ────────────────────────────────────────────────────────────
    const handleClearCart = async () => {
        try {
            await clearMutation.mutateAsync();
            return { success: true };
        } catch (err) {
            return { success: false, message: 'Failed to clear cart.' };
        }
    };

    // ── Coupon ────────────────────────────────────────────────────────────────
    const handleApplyCoupon = async (code) => {
        try {
            await applyCouponMutation.mutateAsync(code);
        } catch (err) {
            return {
                success: false,
                message: couponErrorMessage(err, 'Could not apply coupon. Please try again.'),
            };
        }
        return { success: true };
    };

    const handleRemoveCoupon = async () => {
        try {
            await removeCouponMutation.mutateAsync();
        } catch (err) {
            return {
                success: false,
                message: couponErrorMessage(err, 'Could not remove coupon. Please try again.'),
            };
        }
        return { success: true };
    };

    const value = {
        cart,
        cartCount,
        loading,
        error,
        invalidateCart,
        revalidateCart,
        addToCart: handleAddToCart,
        updateItem: handleUpdateItem,
        removeItem: handleRemoveItem,
        clearCart: handleClearCart,
        applyCoupon: handleApplyCoupon,
        removeCoupon: handleRemoveCoupon,
    };

    return <CartContext.Provider value={value}>{children}</CartContext.Provider>;
};

// ─── Hook ─────────────────────────────────────────────────────────────────────
export const useCart = () => {
    const ctx = useContext(CartContext);
    if (!ctx) throw new Error('useCart must be used inside <CartProvider>');
    return ctx;
};

export default CartContext;
