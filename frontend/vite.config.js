import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { robotsPlugin } from './robots.js'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), robotsPlugin()],
  build: {
    rolldownOptions: {
      output: {
        // Vite 8 bundles with Rolldown. `manualChunks` still works there but is deprecated, and it
        // cannot do what this needs: its groups always drag in every dependency of their modules
        // (see includeDependenciesRecursively below).
        // Module ids reach the matchers with forward slashes on every OS, so no path.sep.
        codeSplitting: {
          // CRITICAL. With the default (true), the 'admin' group also swallows every module the
          // admin pages import: services/api, AuthContext, utils/money, react, axios, ... Then
          // the entry chunk, which needs those same modules, imports the 'admin' chunk on every
          // page load, which ships the whole admin panel to every storefront visitor.
          includeDependenciesRecursively: false,
          groups: [
            {
              // Form libraries: only lazy pages import them, so they must stay out of 'vendor',
              // which every page loads up front (it would break check-bundle's budget).
              name: 'forms',
              test: /[\\/]node_modules[\\/](react-hook-form|@hookform|@standard-schema|zod)[\\/]/,
              priority: 30,
            },
            {
              // All other third-party code in one chunk: it changes only when package-lock.json does,
              // so it stays cached across releases. No dependency is admin-only today (admin code
              // imports just react and react-router-dom), so there is no separate admin vendor chunk.
              name: 'vendor',
              test: /[\\/]node_modules[\\/]/,
              priority: 20,
            },
            {
              // Everything under pages/admin/ and components/admin/ (AdminLayout, DataTable,
              // Toast, ConfirmModal, StatCard, ...): shared admin UI is never duplicated and
              // never lands in the storefront bundle.
              // INVARIANT: the entry chunk must not statically import anything in here, so
              // App.jsx has to lazy() AdminLayout. scripts/check-bundle.mjs enforces this
              // against the real build output.
              name: 'admin',
              test: /[\\/](pages|components)[\\/]admin[\\/]/,
              priority: 10,
            },
          ],
        },
      },
    },
  },
})
