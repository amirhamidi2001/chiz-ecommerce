// src/queries/cartCache.js
//
// The two ways code outside a query touches user-scoped cache entries. Every cart write (in
// CartContext, the wishlist, order history, ...) goes through refreshCartQuery; every auth
// transition goes through resetUserQueries.
import { normalizeCart } from '../utils/cartShape';
import { queryKeys } from './queryKeys';

/**
 * Call after a write that changed the cart. `cart` is the write's response body, if it has one.
 *
 * Cancel first: invalidateQueries only cancels an in-flight request when the query already has
 * data. During the very first load it would reuse that request, which was sent BEFORE the
 * write, and keep the old cart on screen.
 *
 * With `cart`, the screen is updated at once and the refetch runs in the background. Without
 * it (coupons, reorder, wishlist moves), the returned promise resolves after the refetch.
 * A failed refetch never rejects, so a successful write is never reported as a failure.
 */
export const refreshCartQuery = async (queryClient, cart) => {
  const queryKey = queryKeys.cart.current;
  await queryClient.cancelQueries({ queryKey });
  if (cart) queryClient.setQueryData(queryKey, normalizeCart(cart));
  const refetch = queryClient.invalidateQueries({ queryKey });
  if (!cart) await refetch;
};

/**
 * Call after login, registration or logout: drops the previous identity's data.
 * The cart is RESET (not just removed) so the mounted CartProvider refetches it, which after a
 * login returns the merged cart. Orders are only REMOVED: refetching them during a logout would
 * send an unauthenticated request and trigger the interceptor's redirect to /login.
 */
export const resetUserQueries = (queryClient) => {
  queryClient.removeQueries({ queryKey: queryKeys.orders.all });
  return queryClient.resetQueries({ queryKey: queryKeys.cart.current });
};
