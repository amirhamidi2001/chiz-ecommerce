// Shared helpers for page-level SEO tests (Task 15.1.1.2): the same provider stack App.jsx
// uses, so a test sees exactly what lands in the real document <head>.
import { useState } from 'react';
import { HelmetProvider } from 'react-helmet-async';
import { QueryClientProvider } from '@tanstack/react-query';
import DefaultSeo from '../components/DefaultSeo';
import SeoProvider from '../context/SeoProvider';
import { createTestQueryClient } from './queryTestUtils';

/**
 * Wrap `children` in QueryClientProvider + HelmetProvider + SeoProvider with the sitewide
 * <DefaultSeo> mounted (the order App.jsx uses). The QueryClient is created when this mounts, so
 * every render, and so every test, gets its own empty cache.
 */
export const WithSeo = ({ children }) => {
  const [queryClient] = useState(createTestQueryClient);
  return (
    <QueryClientProvider client={queryClient}>
      <HelmetProvider>
        <SeoProvider>
          <DefaultSeo />
          {children}
        </SeoProvider>
      </HelmetProvider>
    </QueryClientProvider>
  );
};
