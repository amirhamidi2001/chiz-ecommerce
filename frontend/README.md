# React + Vite

This template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the ESLint configuration

If you are developing a production application, we recommend using TypeScript with type-aware lint rules enabled. Check out the [TS template](https://github.com/vitejs/vite/tree/main/packages/create-vite/template-react-ts) for information on how to integrate TypeScript and [`typescript-eslint`](https://typescript-eslint.io) in your project.

## End-to-end tests (Playwright)

`src/__tests__` holds Vitest **component** tests: jsdom, mocked API. `e2e/` holds
**browser** tests: a real Chromium driving the real app against a real backend, to
prove that routing, the session cart, login and the API work together.

### Running them

The backend is **not** started by Playwright (its `webServer` manages one process,
the Vite dev server). Start it yourself, seed it, then run the suite:

```bash
# 1. backend: Postgres + Redis + Django   (from the repository root)
docker compose -f docker-compose.dev.yml up --build
#    ...or run Postgres/Redis and `python manage.py runserver` in backend/ yourself

# 2. seed the demo catalogue, the E2E customer and an active shipping rate
docker compose -f docker-compose.dev.yml exec backend python manage.py seed_e2e
#    (without Docker, from backend/:  python manage.py seed_e2e)

# 3. from frontend/ (first time only: npm ci && npx playwright install --with-deps chromium)
npm run test:e2e
```

`seed_e2e` is idempotent and refuses to run unless `DEBUG=True`. A pre-flight check
(`e2e/global-setup.ts`) fails fast with instructions if the backend is down or
unseeded, instead of letting the browser test time out.

Useful variations: `npx playwright test --headed`, `--ui`, `--debug`, and
`npx playwright show-report` after a CI-style run.

| Variable | Default | Meaning |
|---|---|---|
| `E2E_BASE_URL` | `http://localhost:5173` | frontend under test (the compose frontend is on `:3000`) |
| `E2E_API_URL` | `http://localhost:8000/api` | backend API; also passed to the Vite server Playwright starts |
| `E2E_USER_EMAIL` / `E2E_USER_PASSWORD` | see `e2e/support.ts` | the seeded customer; give `seed_e2e` the same values |
| `PLAYWRIGHT_CHROMIUM_EXECUTABLE` | unset | use your own Chromium instead of Playwright's download (locked-down networks only) |

### What the tests cover (and deliberately don't)

`e2e/checkout-flow.spec.ts` browses, adds to the cart as a guest, logs in (the guest
cart is merged), opens the cart and reaches the checkout page with real shipping
options. It **stops before submitting an order**: paying needs gateway credentials and
leaves orders behind, and the backend integration suites already cover payment logic
with mocked gateways. The E2E customer's server-side cart is emptied at the start of
each test that logs in (`resetCustomerCart`).

The spec also holds a small `known issues` block: tests for bugs this suite found,
written as the *correct* behaviour and marked `test.fail()`. They keep the run green
while the bug exists and fail ("expected to fail but passed") once it is fixed, which
is the cue to delete the marker. Read the comments there before touching them.
Playwright's `list` reporter prints a `✘` beside these tests even though they are
*expected* failures; the summary line (`3 passed`) is what counts.

### CI

`.github/workflows/e2e.yml` stands up Postgres + Redis + Django + Vite and runs the
suite. It is **non-blocking** (`continue-on-error: true`) for the initial rollout;
revisit once it has proven stable. Reports and the backend log are uploaded as
artifacts.
