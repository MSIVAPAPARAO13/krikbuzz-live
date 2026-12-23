/**
 * Centralized frontend runtime configuration.
 * Never store backend secrets, Gemini API keys, or JWT secrets here.
 */

const DEFAULT_API_BASE_URL = "http://localhost:8000/api";

export const REQUEST_TIMEOUT_MS = 10000;

export function getApiBaseUrl() {
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (typeof configured === "string" && configured.trim()) {
    return configured.trim().replace(/\/+$/, "");
  }
  return DEFAULT_API_BASE_URL;
}

export function getSiteUrl() {
  const configured = import.meta.env.VITE_SITE_URL;
  if (typeof configured === "string" && configured.trim()) {
    return configured.trim().replace(/\/+$/, "");
  }
  if (typeof window !== "undefined" && window.location?.origin) {
    return window.location.origin;
  }
  return "http://localhost:5173";
}

/**
 * Derive the WebSocket URL for `/ws?matchId=...&since=...`.
 * Uses `wss:` when the target API or page origin is HTTPS and `ws:` locally.
 */
export function buildWebSocketUrl(matchCode, since = 0, apiBaseUrl = getApiBaseUrl()) {
  if (!matchCode || typeof matchCode !== "string" || !matchCode.trim()) {
    throw new Error("A valid match code is required to build a WebSocket URL.");
  }
  const safeSince = Number.isInteger(since) && since >= 0 ? since : 0;

  let origin;
  try {
    origin = new URL(apiBaseUrl).origin;
  } catch {
    origin =
      typeof window !== "undefined" && window.location?.origin
        ? window.location.origin
        : "http://localhost:8000";
  }

  const wsUrl = new URL("/ws", origin);
  wsUrl.protocol = wsUrl.protocol === "https:" ? "wss:" : "ws:";
  wsUrl.searchParams.set("matchId", matchCode.trim());
  wsUrl.searchParams.set("since", String(safeSince));
  return wsUrl.toString();
}
