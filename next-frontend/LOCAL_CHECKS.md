# Local checks

The Next.js production build completed successfully. Local HTTP checks observed:
- GET /: 200, Content-Security-Policy present, X-Frame-Options DENY.
- GET /api/shops/1/summary without cookie: 401.
- POST /api/login with empty JSON and same origin: 400.
- POST /api/login with a cross-origin Origin header: 403.
- POST /api/login with a matching test token and same origin: 200; cookie has HttpOnly, SameSite=Strict, and Max-Age=3600.

These results do not replace before/after screenshots, a full integration test, or a live Vercel deployment. The test used an ephemeral local test token.

Dependency audit: npm audit initially reported a high-severity Zod advisory (GHSA-mrhx-c7xc-m3w5). After upgrading Zod to 4.6.7, npm audit --omit=dev --audit-level=moderate reported 0 vulnerabilities. The production build succeeded again after the upgrade.
