// Django puts these into the page when it serves it (core.views.react_storefront), from the
// server's VITE_SUPABASE_* settings, so one image works without baking them in at build time.
// Values set at build time (frontend .env) are the fallback, e.g. under `npm run dev`.
const runtimeConfig =
  (typeof window !== "undefined" && window["__SIRDAVID_RUNTIME_CONFIG__"]) || {};

export const projectId =
  runtimeConfig.supabaseProjectId || import.meta.env.VITE_SUPABASE_PROJECT_ID || "";
export const publicAnonKey =
  runtimeConfig.supabaseAnonKey || import.meta.env.VITE_SUPABASE_ANON_KEY || "";
export const adminFunctionName = "make-server-bda4aae5";

export const adminApiBaseUrl = projectId
  ? `https://${projectId}.supabase.co/functions/v1/${adminFunctionName}`
  : "";
