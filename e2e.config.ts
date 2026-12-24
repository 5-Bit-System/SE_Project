import type { E2EConfig } from 'e2e';
import { web } from '@e2e-dev/web';
import { mobile } from '@e2e-dev/mobile';

// Run against a local app on a throwaway database (`npm run dev:app-only`):
// E2E_STUDENT_SESSION is a student session token of that database and
// E2E_ADMIN_PASSWORD the password of its e2e admin; then `npm run test:e2e`.
export default {
  targets: [
    {
      name: 'web',
      engine: web({ viewport: { width: 1440, height: 1000 } }),
      app: {
        // The FastAPI app serves the frontend and the API on one origin.
        url: process.env.APP_URL ?? 'http://127.0.0.1:8000',
      },
    },
    // Replace com.android.settings with your app's package name.
    { name: 'android', engine: mobile({ platform: 'android' }), app: { bundleId: 'com.android.settings' } },
  ],
  credentials: {
    // A throwaway admin of the local test database; never a real account.
    admin: {
      username: process.env.E2E_ADMIN_USERNAME ?? 'e2e-admin@sohoctap.test',
      password: () => process.env.E2E_ADMIN_PASSWORD ?? '',
    },
  },
  // RAG answers can take several seconds, LLM ones longer.
  assertionTimeout: 10_000,
  workers: 1,
} satisfies E2EConfig;
