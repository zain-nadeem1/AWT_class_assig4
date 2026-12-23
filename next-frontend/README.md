# Next.js dashboard for Dukaan

This is a Next.js adaptation of the existing FastAPI dashboard. It currently supports a read-only overview of an existing shop and a sample-data preview. The original frontend has additional management features that have not yet been migrated. The FastAPI backend remains responsible for the WhatsApp assistant, business logic and data storage.

## Local setup

1. Configure and run the FastAPI backend as described in the parent README. Create a shop using the existing backend or original dashboard.
2. In this directory run `npm install`.
3. Copy `.env.example` to `.env.local`, set `ADMIN_TOKEN` to the same value as the backend, and set `BACKEND_URL` to the backend's server-side URL.
4. Run `npm run dev` and open http://localhost:3000. Enter the existing shop ID and admin key, or use sample-data preview.

The frontend forwards only allowlisted read requests to the configured backend. The admin token is held in an HttpOnly, SameSite cookie with a one-hour browser expiry, checked again in each proxy route. The token remains a shared administrative credential: this is not a per-user session system, revocation scheme, login rate limiter, or production-ready access-control model. HTTPS and an independently secured backend are required. Do not expose the backend admin API publicly without additional access controls.

## Deployment

Deploy this directory as the Vercel project root. Supply `ADMIN_TOKEN` and `BACKEND_URL` as server-side environment variables; a deployed frontend cannot reach a backend at localhost, so deploy the backend separately at a reachable HTTPS URL. Configure production origin and cookies on the real domain and test end-to-end. The preview mode does not require a backend.

The CSP uses `unsafe-inline` for compatibility with Next.js rendering. It is an interim policy, not a strict nonce-based CSP. Test a nonce-based policy before relying on CSP for XSS protection.
