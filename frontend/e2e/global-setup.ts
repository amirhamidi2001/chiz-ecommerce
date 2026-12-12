import { request } from '@playwright/test';

import { API_URL, E2E_USER } from './support';

/**
 * Pre-flight check, run once before any test. Playwright's `webServer` only
 * starts the frontend, so a missing/unseeded backend would otherwise surface as
 * a confusing timeout deep inside the browser test. Fail here instead, saying
 * exactly what to do.
 */
export default async function globalSetup() {
  const api = await request.newContext({ baseURL: `${API_URL}/` });

  let products;
  try {
    products = await api.get('products/?page_size=1', { timeout: 10_000 });
  } catch (error) {
    throw new Error(
      `\nE2E pre-flight: cannot reach the backend API at ${API_URL}.\n` +
        `Start it first (it is NOT started by Playwright), e.g.\n` +
        `  docker compose -f docker-compose.dev.yml up --build\n` +
        `  docker compose -f docker-compose.dev.yml exec backend python manage.py seed_e2e\n` +
        `Underlying error: ${(error as Error).message}\n`,
    );
  }

  if (!products.ok()) {
    throw new Error(
      `\nE2E pre-flight: ${API_URL}/products/ answered HTTP ${products.status()}; ` +
        `the backend is up but unhealthy (is it migrated?).\n`,
    );
  }
  const catalogue = await products.json();
  if (!catalogue.count) {
    throw new Error(
      `\nE2E pre-flight: the backend has no products. Seed it:\n` +
        `  python manage.py seed_e2e   (run inside the backend container / backend/ directory)\n`,
    );
  }

  const login = await api.post('auth/login/', {
    data: { email: E2E_USER.email, password: E2E_USER.password },
  });
  if (!login.ok()) {
    throw new Error(
      `\nE2E pre-flight: could not log in as ${E2E_USER.email} (HTTP ${login.status()}).\n` +
        `Create/reset the E2E customer with: python manage.py seed_e2e\n` +
        `(If you changed E2E_USER_EMAIL/E2E_USER_PASSWORD, pass the same values to seed_e2e.)\n`,
    );
  }

  await api.dispose();
}
