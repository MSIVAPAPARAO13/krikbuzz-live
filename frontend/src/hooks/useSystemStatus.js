import { useEffect, useState } from "react";

import { checkHealth } from "../services/api/healthService.js";

/**
 * Polls the backend health endpoint and reports overall system readiness.
 * States: "checking" (initial) -> "ready" (health check passed) or "down".
 */
export default function useSystemStatus() {
  const [status, setStatus] = useState("checking");

  useEffect(() => {
    let cancelled = false;

    const check = async () => {
      try {
        const data = await checkHealth();
        if (!cancelled) {
          setStatus(data && data.status === "ok" ? "ready" : "down");
        }
      } catch {
        if (!cancelled) setStatus("down");
      }
    };

    check();
    const interval = setInterval(check, 30000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, []);

  const message =
    status === "ready"
      ? "Ready"
      : status === "checking"
        ? "Connecting..."
        : "Backend unreachable";

  return { status, message };
}
