import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ConversionFunnel from '../components/admin/ConversionFunnel';
import { adminAPI } from '../services/api';

vi.mock('../services/api', () => ({ adminAPI: { getConversionFunnel: vi.fn() } }));

const funnel = (overrides = {}) => ({
  carts_with_items: 80,
  orders_created: 40,
  orders_completed: 30,
  cart_to_checkout_rate: 50,
  checkout_to_purchase_rate: 75,
  overall_cart_to_purchase_rate: 37.5,
  cart_tracking_since: '2026-01-01T00:00:00Z',
  ...overrides,
});

const show = async (data) => {
  adminAPI.getConversionFunnel.mockResolvedValue({ data });
  render(<ConversionFunnel period="7d" />);
  await screen.findByTestId('funnel-orders_created');
};
const stage = (key) => screen.getByTestId(`funnel-${key}`);
const bar = (key) => within(stage(key)).getByTestId('funnel-bar');

beforeEach(() => vi.clearAllMocks());

describe('ConversionFunnel', () => {
  it('shows each stage, its drop-off, and created vs paid', async () => {
    await show(funnel());

    expect(adminAPI.getConversionFunnel).toHaveBeenCalledWith('7d');
    expect(stage('orders_created')).toHaveTextContent('paid and unpaid');
    expect(stage('orders_created')).toHaveTextContent('Drop-off: 50.0%');
    expect(stage('orders_completed')).toHaveTextContent('Drop-off: 25.0%');
    expect(bar('orders_created')).toHaveStyle({ width: '50%' });
    expect(bar('orders_completed')).toHaveStyle({ width: '37.5%' });
    expect(bar('orders_created').className).not.toBe(bar('orders_completed').className);
    expect(screen.getByText(/created but not/)).toHaveTextContent('10 orders');
  });

  it('says when cart data is not available for the period', async () => {
    await show(funnel({
      carts_with_items: null, cart_to_checkout_rate: null, overall_cart_to_purchase_rate: null,
    }));

    expect(stage('carts_with_items')).toHaveTextContent('—');
    expect(stage('orders_created')).toHaveTextContent('Drop-off: not available');
    expect(screen.getByText(/recorded since/)).toBeInTheDocument();
  });

  it('does not show a negative drop-off', async () => {
    await show(funnel({ cart_to_checkout_rate: 125 }));
    expect(stage('orders_created')).toHaveTextContent('125% of the previous step');
  });

  it('reports a failed request', async () => {
    adminAPI.getConversionFunnel.mockRejectedValue(new Error('500'));
    render(<ConversionFunnel period="30d" />);
    expect(await screen.findByText(/Could not load/)).toBeInTheDocument();
  });
});
