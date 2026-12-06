# Sirdavid Multi-Store on Cloudflare Workers + Containers

The Django app runs unchanged in a container built from `../Dockerfile`, which also builds the
React storefront. The Worker in `src/index.ts` answers `sirdavidshop.sirdavid.site` and forwards
every request to that container through a Durable Object named `main`. The database stays on
Supabase Postgres.

| Piece | Where |
|---|---|
| Django, gunicorn, the built React storefront | Container, `basic` instance (1/4 vCPU, 1 GiB), port 8080 |
| Settings and secrets | Worker secrets, copied into the container's environment at start |
| Database | Supabase Postgres (`DATABASE_URL`, transaction pooler on port 6543), unchanged from Vercel |
| Sessions and carts | Signed cookies, as on Vercel (same `DJANGO_SECRET_KEY`, so they carry over) |
| Django cache (checkout payloads, email codes) | Files on the container's disk, shared by its gunicorn workers |
| Static files | Served by the container (WhiteNoise and `app.py`) |

The container sleeps after an hour without requests (`SLEEP_AFTER_MS`); the next visitor waits a
few seconds while it boots. Its disk, and so Django's cache, is wiped when it sleeps or a deploy
replaces it. The hour matches `CHECKOUT_CACHE_TIMEOUT`, so a checkout's payload is still there
when Paystack's webhook arrives.

## Settings

The Worker copies these secrets into the container (`APP_ENV_NAMES` in `src/index.ts`).

Required (every page answers 503 and names the missing ones until they are set):

- `DATABASE_URL`: the Supabase transaction-pooler URL Vercel used
- `DJANGO_SECRET_KEY`: the **same** value as Vercel, or every session and cart is reset

Needed for payments and the admin portal:

- `PAYSTACK_SECRET_KEY`, `PAYSTACK_PUBLIC_KEY`
- `VITE_SUPABASE_PROJECT_ID`, `VITE_SUPABASE_ANON_KEY`: the admin portal's Supabase function. On
  Vercel these were baked into the frontend build; here Django puts them into the page when it
  serves it, so the image has no keys in it.

Optional: `SUPPORT_EMAIL`, `SITE_URL`, `POSTGRES_SSLMODE`, `POSTGRES_DISABLE_PREPARED_STATEMENTS`,
the `EMAIL_*` SMTP settings, and the others in `APP_ENV_NAMES`. Defaults that match Vercel apply
when they're not set (`SITE_URL=https://sirdavidshop.sirdavid.site`, `POSTGRES_SSLMODE=require`,
`POSTGRES_DISABLE_PREPARED_STATEMENTS=True`). `DJANGO_DEBUG` is always `False` here.

Set them one at a time from this folder:

```bash
npx wrangler secret put DATABASE_URL
```

or copy them all from Vercel, then delete the file:

```bash
npx vercel env pull ../.env.production --environment=production
./push-secrets.sh ../.env.production
rm ../.env.production
```

or in the dashboard: Workers & Pages → `sirdavid-store` → Settings → Variables and Secrets, type
**Secret**. A running container restarts with the new values on the next request.

## Deploy

### From GitHub (recommended)

`.github/workflows/cloudflare.yml` runs on every pull request and push to `main`: the Django
tests, the image build, a smoke test of the running container, and a dry run of the Worker.

To deploy, the repository needs one Actions secret (Settings → Secrets and variables → Actions),
`CLOUDFLARE_API_TOKEN`: a Cloudflare API token from the **Edit Cloudflare Workers** template, plus
**Account → Containers → Edit** and **Zone → DNS → Edit** for `sirdavid.site` (so the deploy can
attach the custom domain). The account ID is in `wrangler.jsonc`.

Then Actions → **Cloudflare container** → Run workflow, with **deploy** ticked
(`gh workflow run cloudflare.yml --ref main -f deploy=true`).

### From this computer

Docker must be running, and `npx wrangler login` must have granted the Containers scope. The
deploy uploads the image (a few hundred MB), so a slow connection takes a while.

```bash
npm install
npm run deploy
```

## Custom domain

`sirdavidshop.sirdavid.site` is a Custom Domain of this Worker (`routes` in `wrangler.jsonc`), so
each deploy keeps its DNS record and certificate in place. A deploy fails if the name already has
a DNS record Cloudflare didn't create for the Worker (such as the old one pointing at Vercel):
delete that record first. `workers_dev` stays on, at
`https://sirdavid-store.itssirdavid.workers.dev`, which Django also accepts (`WORKERS_DEV_HOST`).

`sirdavid.site` and `www.sirdavid.site` belong to the portfolio Worker `sirdavid-portfolio`;
nothing here touches them.

## Paystack

The callback and webhook URLs stay the same:
`https://sirdavidshop.sirdavid.site/payments/callback/` and
`https://sirdavidshop.sirdavid.site/payments/webhook/`.

## Vercel

Vercel no longer hosts the store. `../vercel.json` turns off its Git deployments, so pushes stop
building there, and the domain is removed from the Vercel project. To remove it completely, delete
the `store` project in Vercel.
