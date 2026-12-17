import { useEffect } from 'react';
import { useLocation } from 'react-router-dom';
import { trackPageview } from '../utils/analytics';

// One pageview per path, including the first. Query-only changes (filters,
// account tabs) are not new pageviews. Use once, inside the router.
export function useAnalyticsPageviews() {
  const { pathname } = useLocation();
  useEffect(() => {
    trackPageview();
  }, [pathname]);
}
