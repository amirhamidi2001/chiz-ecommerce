// Task 29.1.2.1: the key convention in queries/queryKeys.js works the way its comments say.
// Invalidation by prefix is the whole reason for the factory shape, so it is tested for real.
import { describe, expect, it } from 'vitest';
import { hashKey } from '@tanstack/react-query';
import { createQueryClient } from '../queries/queryClient';
import { queryKeys } from '../queries/queryKeys';

describe('queryKeys', () => {
  it('has the documented shape', () => {
    expect(queryKeys.products.all).toEqual(['products']);
    expect(queryKeys.products.list({ page: 2 })).toEqual(['products', 'list', { page: 2 }]);
    expect(queryKeys.products.detail('a-b')).toEqual(['products', 'detail', 'a-b']);
    expect(queryKeys.cart.current).toEqual(['cart']);
    expect(queryKeys.orders.all).toEqual(['orders']);
    expect(queryKeys.orders.list({ status: 'paid' })).toEqual(['orders', 'list', { status: 'paid' }]);
    expect(queryKeys.orders.detail(7)).toEqual(['orders', 'detail', 7]);
  });

  it('has the keys added with the product page and listing migration', () => {
    expect(queryKeys.products.related('a')).toEqual(['products', 'related', 'a']);
    expect(queryKeys.products.frequentlyBoughtTogether('a')).toEqual(['products', 'frequentlyBoughtTogether', 'a']);
    expect(queryKeys.categories.all).toEqual(['categories']);
    expect(queryKeys.brands.list()).toEqual(['brands', 'list', { search: '' }]);
    expect(queryKeys.brands.list('nik')).toEqual(['brands', 'list', { search: 'nik' }]);
    expect(queryKeys.colors.all).toEqual(['colors']);
  });

  it('a product page\'s three queries are different keys for one slug, and per-slug for each', () => {
    const keys = [
      queryKeys.products.detail('a'),
      queryKeys.products.related('a'),
      queryKeys.products.frequentlyBoughtTogether('a'),
    ].map(hashKey);
    expect(new Set(keys).size).toBe(3);
    expect(hashKey(queryKeys.products.related('a'))).not.toBe(hashKey(queryKeys.products.related('b')));
  });

  it('every key starts with its resource `all` prefix', () => {
    const starts = (key, prefix) => prefix.every((part, i) => key[i] === part);
    expect(starts(queryKeys.products.list({}), queryKeys.products.all)).toBe(true);
    expect(starts(queryKeys.products.detail('x'), queryKeys.products.all)).toBe(true);
    expect(starts(queryKeys.orders.list({}), queryKeys.orders.all)).toBe(true);
    expect(starts(queryKeys.orders.detail(1), queryKeys.orders.all)).toBe(true);
  });

  describe('params (rule 3 in the convention)', () => {
    it('property order does not change the key', () => {
      expect(hashKey(queryKeys.products.list({ category: 'skin', page: 2 }))).toBe(
        hashKey(queryKeys.products.list({ page: 2, category: 'skin' })),
      );
    });

    it('undefined properties are ignored, so a filter object can be passed as it is', () => {
      expect(hashKey(queryKeys.products.list({ page: 2, brand: undefined }))).toBe(
        hashKey(queryKeys.products.list({ page: 2 })),
      );
    });

    it('list() and list({}) are the same key (params default to {})', () => {
      expect(hashKey(queryKeys.products.list())).toBe(hashKey(queryKeys.products.list({})));
      expect(hashKey(queryKeys.orders.list())).toBe(hashKey(queryKeys.orders.list({})));
    });

    it('different params are different keys', () => {
      expect(hashKey(queryKeys.products.list({ page: 1 }))).not.toBe(
        hashKey(queryKeys.products.list({ page: 2 })),
      );
      expect(hashKey(queryKeys.products.detail('a'))).not.toBe(hashKey(queryKeys.products.detail('b')));
      // The classic mistake rule 3 warns about: 2 and '2' are two cache entries.
      expect(hashKey(queryKeys.products.list({ page: 2 }))).not.toBe(
        hashKey(queryKeys.products.list({ page: '2' })),
      );
    });
  });

  describe('invalidation by prefix', () => {
    // A real QueryClient cache with one query of each kind. staleTime Infinity means nothing goes
    // stale on its own, so `isInvalidated` flips only because of the invalidateQueries call.
    const setup = () => {
      const client = createQueryClient({ staleTime: Infinity });
      const keys = {
        productList: queryKeys.products.list({ page: 1 }),
        productListFiltered: queryKeys.products.list({ category: 'skin' }),
        productDetail: queryKeys.products.detail('widget'),
        orderList: queryKeys.orders.list(),
        orderDetail: queryKeys.orders.detail(7),
        cart: queryKeys.cart.current,
      };
      Object.values(keys).forEach((key) => client.setQueryData(key, { cached: true }));
      const isInvalidated = (key) => client.getQueryState(key).isInvalidated;
      return { client, keys, isInvalidated };
    };

    it('products.all invalidates every products query and nothing else', async () => {
      const { client, keys, isInvalidated } = setup();
      await client.invalidateQueries({ queryKey: queryKeys.products.all, refetchType: 'none' });
      expect(isInvalidated(keys.productList)).toBe(true);
      expect(isInvalidated(keys.productListFiltered)).toBe(true);
      expect(isInvalidated(keys.productDetail)).toBe(true);
      expect(isInvalidated(keys.orderList)).toBe(false);
      expect(isInvalidated(keys.orderDetail)).toBe(false);
      expect(isInvalidated(keys.cart)).toBe(false);
    });

    it('products.all also reaches the related and "bought together" queries, not the sidebar data', async () => {
      const { client, isInvalidated } = setup();
      const related = queryKeys.products.related('widget');
      const together = queryKeys.products.frequentlyBoughtTogether('widget');
      [related, together, queryKeys.categories.all, queryKeys.brands.list(), queryKeys.colors.all]
        .forEach((key) => client.setQueryData(key, []));
      await client.invalidateQueries({ queryKey: queryKeys.products.all, refetchType: 'none' });
      expect(isInvalidated(related)).toBe(true);
      expect(isInvalidated(together)).toBe(true);
      expect(isInvalidated(queryKeys.categories.all)).toBe(false);
      expect(isInvalidated(queryKeys.brands.list())).toBe(false);
      expect(isInvalidated(queryKeys.colors.all)).toBe(false);
    });

    it('a detail key invalidates only that product', async () => {
      const { client, keys, isInvalidated } = setup();
      await client.invalidateQueries({ queryKey: queryKeys.products.detail('widget'), refetchType: 'none' });
      expect(isInvalidated(keys.productDetail)).toBe(true);
      expect(isInvalidated(keys.productList)).toBe(false);
      expect(isInvalidated(keys.productListFiltered)).toBe(false);
    });

    it('orders.all leaves products and the cart alone', async () => {
      const { client, keys, isInvalidated } = setup();
      await client.invalidateQueries({ queryKey: queryKeys.orders.all, refetchType: 'none' });
      expect(isInvalidated(keys.orderList)).toBe(true);
      expect(isInvalidated(keys.orderDetail)).toBe(true);
      expect(isInvalidated(keys.productList)).toBe(false);
      expect(isInvalidated(keys.cart)).toBe(false);
    });
  });
});
