# SirDavid Gadgets

Production-lean Django e-commerce MVP for **SIRDAVID MULTI-TRADE LTD**, built for `sirdavidshop.sirdavid.site`.

## Project structure

- `backend/` contains the Django project config and all backend apps
- `frontend/` contains the Vite/React storefront source and its `dist/` build output
- `templates/`, `static/`, `.well-known/`, and deployment entrypoints stay at the repository root

## Features

- Product catalog with categories, featured items, search, filtering, stock tracking, and detailed product pages
- Session-backed cart with quantity updates, running totals, and responsive checkout access
- Four-step checkout with email verification, delivery address capture, payment method selection, and order review
- Paystack integration using hosted checkout plus webhook verification
- Order creation **only after** successful Paystack verification on the webhook path
- Guest checkout, public order tracking, logged-in customer history, Django admin order management, and a staff dashboard
- Branded order confirmation, admin alert, and order status update emails
- Apple Pay-ready verification endpoint at `/.well-known/apple-developer-merchantid-domain-association`

## Local setup

1. Create and activate a virtual environment.
2. Install dependencies with `pip install -r requirements.txt`.
3. Copy `.env.example` to `.env` and set Paystack, SMTP, and security values.
4. Run `python manage.py migrate`.
5. Create an admin account with `python manage.py createsuperuser`.
6. Optional: seed demo products with `python manage.py seed_store`.
7. Start the server with `python manage.py runserver`.
8. Build the React storefront with `cd frontend && npm run build` when you need updated frontend assets.

## Critical payment rule

This project does not write `Order` records during checkout initiation. Customer, address, and cart data are cached server-side and a Paystack transaction is created. The `payments/webhook/` endpoint verifies the webhook signature and transaction status. Only then is the order written to the database and email notifications sent.

## Deployment notes for sirdavidshop.sirdavid.site

The store runs on Cloudflare: a Worker in front of a Cloudflare Container built from `Dockerfile`
(Django under gunicorn, with the React storefront built inside the image). Setup, secrets and
deploys are described in [`cloudflare/README.md`](cloudflare/README.md).

- `SITE_URL` is `https://sirdavidshop.sirdavid.site`
- Paystack callback URL: `https://sirdavidshop.sirdavid.site/payments/callback/`
- Paystack webhook URL: `https://sirdavidshop.sirdavid.site/payments/webhook/`
- Replace `.well-known/apple-developer-merchantid-domain-association` with the real Apple Pay verification file
- The database is Supabase Postgres: `DATABASE_URL` is the transaction pooler URL on port `6543`,
  with `POSTGRES_SSLMODE=require` and `POSTGRES_DISABLE_PREPARED_STATEMENTS=True`
- Run `python manage.py migrate` against the Supabase database when a change adds migrations

## Admin workflow

- Products added in the admin portal (`/secure-admin-portal-xyz/`) show in the storefront and can be bought.
  The portal saves them through a Supabase Edge Function into the `kv_store_bda4aae5` table, and
  Django reads them from there (`backend/catalog/admin_portal.py`). Products saved without a stock
  count are treated as having `ADMIN_PORTAL_DEFAULT_STOCK` (10) in stock.
- Use `/admin/` for secure catalog and order management
- Use `/dashboard/` for a lightweight operations view
- Update order statuses from the admin to trigger customer status emails
