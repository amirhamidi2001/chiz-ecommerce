/**
 * Values shared by the E2E config, global setup and specs.
 * The credential defaults mirror backend/accounts/management/commands/seed_e2e.py,
 * which creates this account; override BOTH sides with the same two variables.
 */
export const API_URL = process.env.E2E_API_URL ?? 'http://localhost:8000/api';

export const E2E_USER = {
  email: process.env.E2E_USER_EMAIL ?? 'e2e-customer@example.com',
  password: process.env.E2E_USER_PASSWORD ?? 'E2e-Test-Passw0rd!', // gitleaks:allow
};

/**
 * Empty the E2E customer's server-side cart.
 *
 * The cart belongs to the ACCOUNT, lives in the database, and (because these
 * tests deliberately never place an order) is never emptied by the app. Without
 * a reset, items pile up across tests and across runs and every count assertion
 * becomes order-dependent. Call this at the start of any test that logs in.
 * (Done over the API, not the UI, so it is fast and not a thing under test.)
 */
export async function resetCustomerCart() {
  const { request } = await import('@playwright/test');
  const api = await request.newContext({ baseURL: `${API_URL}/` });
  try {
    const login = await api.post('auth/login/', { data: E2E_USER });
    if (!login.ok()) {
      throw new Error(`E2E cart reset: login failed (HTTP ${login.status()}). Run seed_e2e.`);
    }
    const { access } = await login.json();
    const cleared = await api.delete('cart/clear/', {
      headers: { Authorization: `Bearer ${access}` },
    });
    if (!cleared.ok()) {
      throw new Error(`E2E cart reset: DELETE cart/clear/ answered HTTP ${cleared.status()}.`);
    }
  } finally {
    await api.dispose();
  }
}
