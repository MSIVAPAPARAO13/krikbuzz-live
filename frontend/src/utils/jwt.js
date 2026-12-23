/**
 * Client-side JWT expiry inspection helpers.
 *
 * SECURITY: These helpers NEVER verify signatures and NEVER determine user
 * permissions. Server-side JWT verification and database role checks remain
 * authoritative. Client-side decoding is strictly for proactive expiry UX.
 */

export function decodeJwtPayload(token) {
  if (!token || typeof token !== "string") {
    return null;
  }
  const parts = token.split(".");
  if (parts.length !== 3) {
    return null;
  }
  try {
    const base64Url = parts[1];
    const base64 = base64Url.replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
    const json = atob(padded);
    const parsed = JSON.parse(json);
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}

export function decodeJwtExpiryMs(token) {
  const payload = decodeJwtPayload(token);
  if (!payload || typeof payload.exp !== "number") {
    return null;
  }
  return payload.exp * 1000;
}

export function isTokenExpired(token, nowMs = Date.now(), skewMs = 5000) {
  if (!token || typeof token !== "string") {
    return true;
  }
  const expMs = decodeJwtExpiryMs(token);
  if (expMs === null) {
    // Malformed token is treated as unusable client-side.
    return true;
  }
  return nowMs + skewMs >= expMs;
}
