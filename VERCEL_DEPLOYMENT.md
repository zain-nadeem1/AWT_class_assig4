# Vercel deployment

This repository uses Vercel Services: Next.js is the public frontend, and FastAPI is connected privately through BACKEND_URL. The public /webhook route reaches FastAPI for Meta verification and messages. Import the GitHub repository on Vercel with the repository root as Root Directory and the Services framework preset.

Set ADMIN_TOKEN to the same strong value for both services and APP_ENV=production. Set DATABASE_URL to a Vercel-connected PostgreSQL URL using the SQLAlchemy psycopg driver, for example postgresql+psycopg://..., and configure the WhatsApp and OpenAI environment variables documented in .env.example when those integrations are available. Never commit real keys or an existing database. Do not manually set BACKEND_URL in Vercel: the service binding supplies it.

The frontend sample preview can be viewed without a backend. The real ledger requires a persistent database; SQLite stored in a Vercel function is temporary and cannot be relied on across requests or restarts. The existing in-process background worker is not a reliable durable queue in a serverless environment, so WhatsApp processing has not been validated for production. Database migrations must be run and verified under controlled conditions; concurrent cold starts can race in the existing migration runner. The dashboard is currently a read-only subset of the original.

A Vercel account, connected GitHub repository, configured database, and environment variables are required before a full live test. Do not use real business data until authentication, background processing, migrations, backups, and recovery have been hardened and tested.
