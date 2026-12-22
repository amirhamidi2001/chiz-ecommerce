// Task 29.1.2.1: App wraps the whole provider tree in a QueryClientProvider, and the dev-only
// devtools are wired to it.
import { StrictMode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { useQueryClient } from '@tanstack/react-query';
import App from '../App';
import { queryClient as appQueryClient } from '../queries/queryClient';
import { createTestQueryClient } from './queryTestUtils';

vi.mock('../components/Header', () => ({ default: () => null }));
vi.mock('../components/Footer', () => ({ default: () => null }));
vi.mock('../components/ChatWidget', () => ({ default: () => null }));

// A page deep inside every provider (HelmetProvider > SeoProvider > Router > Auth > ... > Routes).
// useQueryClient() throws without a QueryClientProvider above it, so rendering at all proves
// the provider wraps this far down. It reports which client it got.
let clientSeenByPage = null;
vi.mock('../pages/Faq', () => ({
  default: function FaqProbe() {
    clientSeenByPage = useQueryClient();
    return <div>faq page</div>;
  },
}));

// Stand-in for the real devtools package. The real one returns null unless NODE_ENV is
// 'development' and draws with Solid, which jsdom resolves to its server build, so it cannot mount
// under vitest. What is tested here is OUR wiring: when it renders, where, and with which client.
let devtoolsProps = null;
let clientSeenByDevtools = null;
vi.mock('@tanstack/react-query-devtools', () => ({
  ReactQueryDevtools: function DevtoolsStub(props) {
    devtoolsProps = props;
    clientSeenByDevtools = useQueryClient();
    return <div data-testid="devtools-stub" />;
  },
}));

const renderApp = (props) =>
  render(
    <StrictMode>
      <App {...props} />
    </StrictMode>,
  );

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
  clientSeenByPage = null;
  devtoolsProps = null;
  clientSeenByDevtools = null;
  window.history.pushState({}, '', '/');
});

describe('App and the QueryClientProvider', () => {
  it('gives every page the client it was given (tests inject a fresh one)', async () => {
    window.history.pushState({}, '', '/faq');
    const fresh = createTestQueryClient();
    renderApp({ queryClient: fresh });
    await screen.findByText('faq page');
    expect(clientSeenByPage).toBe(fresh);
  });

  it('uses the shared app client from queries/queryClient.js by default (what main.jsx renders)', async () => {
    window.history.pushState({}, '', '/faq');
    renderApp();
    await screen.findByText('faq page');
    expect(clientSeenByPage).toBe(appQueryClient);
  });
});

describe('React Query devtools (dev server only)', () => {
  it('are not rendered under vitest by default, so they do not change other App tests', async () => {
    window.history.pushState({}, '', '/faq');
    renderApp({ queryClient: createTestQueryClient() });
    await screen.findByText('faq page');
    await new Promise((r) => setTimeout(r, 200)); // give a stray lazy import time to show up
    expect(screen.queryByTestId('devtools-stub')).not.toBeInTheDocument();
  });

  it('render inside the provider, closed, with the same client as the app, in a dev build', async () => {
    vi.stubEnv('MODE', 'development');
    window.history.pushState({}, '', '/faq');
    const fresh = createTestQueryClient();
    renderApp({ queryClient: fresh });
    await screen.findByText('faq page');
    expect(await screen.findByTestId('devtools-stub')).toBeInTheDocument();
    expect(devtoolsProps).toMatchObject({ initialIsOpen: false });
    expect(clientSeenByDevtools).toBe(fresh);
  });
});
