// Sirdavid Multi-Store on Cloudflare Workers + Containers. This Worker answers
// sirdavidshop.sirdavid.site and hands every request to one container running the Django app
// (../Dockerfile) through a Durable Object named "main".
//
// - Secrets set on this Worker (`npx wrangler secret put NAME`, or push-secrets.sh) are copied
//   into the container's environment when it starts, using APP_ENV_NAMES as the allowlist.
// - The database stays on Supabase Postgres (DATABASE_URL); the container reaches it over the
//   internet.
// - Cloudflare drops the original Host header on the way to the container, so the Worker sends it
//   as X-Forwarded-Host (Django has USE_X_FORWARDED_HOST on), with X-Forwarded-Proto and the
//   visitor's IP from CF-Connecting-IP.
// - The container's disk is wiped when it sleeps or is replaced by a deploy. Django's cache (the
//   checkout payloads Paystack's webhook needs, email codes) lives there, so the container stays
//   awake as long as a checkout payload lasts (CHECKOUT_CACHE_TIMEOUT, an hour by default).
import { DurableObject } from "cloudflare:workers";

const PORT = 8080;
const BOOT_TIMEOUT_MS = 90_000;
// keep the container awake this long after the last request; the next visitor after that waits
// a few seconds while it boots again
const SLEEP_AFTER_MS = 60 * 60 * 1000;

// Every setting backend/config/settings.py reads, except DJANGO_DEBUG (always off here) and
// Vercel's own VERCEL / VERCEL_ENV.
const APP_ENV_NAMES = [
  "ADMIN_NOTIFICATION_EMAIL", "ADMIN_PORTAL_DEFAULT_STOCK", "CART_FREE_SHIPPING_THRESHOLD", "CART_SHIPPING_FEE", "CART_TAX_RATE",
  "CHECKOUT_CACHE_TIMEOUT", "DATABASE_URL", "DEFAULT_FROM_EMAIL", "DJANGO_ALLOWED_HOSTS",
  "DJANGO_CACHE_TIMEOUT", "DJANGO_CSRF_COOKIE_SECURE", "DJANGO_CSRF_TRUSTED_ORIGINS",
  "DJANGO_LOG_LEVEL", "DJANGO_SECRET_KEY", "DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS",
  "DJANGO_SECURE_HSTS_PRELOAD", "DJANGO_SECURE_HSTS_SECONDS", "DJANGO_SECURE_SSL_REDIRECT",
  "DJANGO_SESSION_COOKIE_SECURE", "EMAIL_HOST", "EMAIL_HOST_PASSWORD", "EMAIL_HOST_USER",
  "EMAIL_PORT", "EMAIL_TIMEOUT", "EMAIL_USE_SSL", "EMAIL_USE_TLS", "PAYSTACK_ALLOWED_CHANNELS",
  "PAYSTACK_CURRENCY", "PAYSTACK_PUBLIC_KEY", "PAYSTACK_SECRET_KEY",
  "POSTGRES_DISABLE_PREPARED_STATEMENTS", "POSTGRES_SSLMODE", "SERVER_EMAIL", "SITE_URL",
  "SUPPORT_EMAIL", "VITE_SUPABASE_ANON_KEY", "VITE_SUPABASE_PROJECT_ID",
] as const;

// The store doesn't start without these; until they're set every page explains what's missing.
const REQUIRED_SECRETS = ["DATABASE_URL", "DJANGO_SECRET_KEY"] as const;

// Used when no secret of the same name is set (the values Vercel had, or the README's).
const DEFAULTS: Record<string, string> = {
  SITE_URL: "https://sirdavidshop.sirdavid.site",
  DJANGO_ALLOWED_HOSTS: "sirdavidshop.sirdavid.site,www.sirdavidshop.sirdavid.site",
  DJANGO_CSRF_TRUSTED_ORIGINS: "https://sirdavidshop.sirdavid.site,https://www.sirdavidshop.sirdavid.site",
  // Supabase's transaction pooler (port 6543) needs both
  POSTGRES_SSLMODE: "require",
  POSTGRES_DISABLE_PREPARED_STATEMENTS: "True",
};

// Applied last, so a copied Vercel value can't override them.
const CONTAINER_SETTINGS: Record<string, string> = {
  PORT: String(PORT),
  DJANGO_DEBUG: "False",
  DJANGO_LOG_TO_FILE: "False",
  // same as on Vercel: sessions and carts live in signed cookies, so ones started there carry over
  DJANGO_SESSION_ENGINE: "django.contrib.sessions.backends.signed_cookies",
};

export interface Env {
  STORE: DurableObjectNamespace<StoreContainer>;
  // the workers.dev hostname, accepted by Django alongside the custom domain
  WORKERS_DEV_HOST?: string;
  [name: string]: unknown;
}

function appendToList(list: string, item: string): string {
  const items = list.split(",").map((value) => value.trim()).filter(Boolean);
  if (!items.includes(item)) items.push(item);
  return items.join(",");
}

// The container's environment: defaults, then this Worker's secrets, then the fixed settings.
function containerEnv(workerEnv: Env): Record<string, string> {
  const env: Record<string, string> = { ...DEFAULTS };
  for (const name of APP_ENV_NAMES) {
    const value = workerEnv[name];
    if (typeof value === "string" && value.trim() !== "") env[name] = value.trim();
  }
  const workersDevHost = workerEnv.WORKERS_DEV_HOST?.trim();
  if (workersDevHost) {
    env.DJANGO_ALLOWED_HOSTS = appendToList(env.DJANGO_ALLOWED_HOSTS ?? "", workersDevHost);
    env.DJANGO_CSRF_TRUSTED_ORIGINS = appendToList(
      env.DJANGO_CSRF_TRUSTED_ORIGINS ?? "",
      `https://${workersDevHost}`,
    );
  }
  return { ...env, ...CONTAINER_SETTINGS };
}

function missingSecrets(env: Record<string, string>): string[] {
  return REQUIRED_SECRETS.filter((name) => !env[name]);
}

function plain(body: string, status: number, extra: Record<string, string> = {}): Response {
  return new Response(body, {
    status,
    headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store", ...extra },
  });
}

export class StoreContainer extends DurableObject<Env> {
  private booting: Promise<void> | null = null;

  // A running container keeps the environment it started with. Fingerprint that environment so a
  // changed secret (`wrangler secret put` or the dashboard) restarts it on the next request.
  private async fingerprint(env: Record<string, string>): Promise<string> {
    const data = new TextEncoder().encode(JSON.stringify(Object.entries(env).sort()));
    const digest = await crypto.subtle.digest("SHA-256", data);
    return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
  }

  private async ensureRunning(env: Record<string, string>): Promise<void> {
    const container = this.ctx.container;
    if (!container) throw new Error("This Durable Object has no container attached");
    const wanted = await this.fingerprint(env);
    if (container.running) {
      if ((await this.ctx.storage.get<string>("envFingerprint")) === wanted) return;
      console.log("settings changed; restarting the store container");
      await container.destroy("settings changed");
      const stopBy = Date.now() + 30_000;
      while (container.running && Date.now() < stopBy) {
        await new Promise((resolve) => setTimeout(resolve, 200));
      }
    }
    this.booting ??= (async () => {
      container.start({ env, enableInternet: true });
      await this.ctx.storage.put("envFingerprint", wanted);
      const deadline = Date.now() + BOOT_TIMEOUT_MS;
      while (Date.now() < deadline) {
        try {
          // any HTTP answer means gunicorn is up; if Django itself failed to load, app.py answers
          // with that error and it shows in the logs
          await container.getTcpPort(PORT).fetch("http://container/_health");
          return;
        } catch {
          // gunicorn isn't listening yet
        }
        await new Promise((resolve) => setTimeout(resolve, 300));
      }
      throw new Error(`The store container did not start listening within ${BOOT_TIMEOUT_MS / 1000}s`);
    })().finally(() => {
      this.booting = null;
    });
    await this.booting;
  }

  async fetch(request: Request): Promise<Response> {
    const env = containerEnv(this.env);
    const missing = missingSecrets(env);
    if (missing.length) {
      return plain(
        `The store isn't configured yet. Missing Worker secrets: ${missing.join(", ")}.`,
        503,
        { "Retry-After": "60" },
      );
    }
    try {
      await this.ensureRunning(env);
    } catch (error) {
      console.error("container start failed", error);
      return plain("The store is starting up. Try again in a few seconds.", 503, { "Retry-After": "5" });
    }
    const container = this.ctx.container!;
    await container.setInactivityTimeout(SLEEP_AFTER_MS);

    const incoming = new URL(request.url);
    const target = new URL(request.url);
    target.protocol = "http:";
    target.host = "container";

    const headers = new Headers(request.headers);
    headers.delete("host");
    headers.set("X-Forwarded-Host", incoming.host);
    headers.set("X-Forwarded-Proto", incoming.protocol.replace(":", ""));
    const visitorIp = request.headers.get("CF-Connecting-IP");
    if (visitorIp) headers.set("X-Forwarded-For", visitorIp);

    // redirect: "manual" so Django's own redirects (login, https, trailing slash) reach the browser
    const forwarded = new Request(target, {
      method: request.method,
      headers,
      body: request.method === "GET" || request.method === "HEAD" ? null : request.body,
      redirect: "manual",
    });
    return container.getTcpPort(PORT).fetch(forwarded);
  }
}

export default {
  // One container serves the whole store: Django's file cache (checkout payloads, email codes)
  // is shared by its gunicorn workers, which a second instance couldn't see.
  async fetch(request, env): Promise<Response> {
    return env.STORE.getByName("main").fetch(request);
  },
} satisfies ExportedHandler<Env>;
