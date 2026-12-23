import { describe, expect, it, vi } from "vitest";

import api, {
  ApiError,
  normalizeApiError,
  setAuthTokenProvider,
  setUnauthorizedHandler,
} from "../services/api.js";
import * as services from "../services/api/index.js";

function makeJwtWithExp(expSeconds) {
  const header = btoa(JSON.stringify({ alg: "HS256", typ: "JWT" }));
  const payload = btoa(JSON.stringify({ sub: "1", exp: expSeconds }));
  return `${header}.${payload}.sig`;
}

describe("API client & service foundation", () => {
  it("configures sensible baseURL and timeout defaults", () => {
    expect(api.defaults.baseURL).toBe("http://localhost:8000/api");
    expect(api.defaults.timeout).toBe(10000);
  });

  it("attaches valid Bearer token and skips expired token", async () => {
    const validToken = makeJwtWithExp(Math.floor(Date.now() / 1000) + 3600);
    const expiredToken = makeJwtWithExp(Math.floor(Date.now() / 1000) - 60);

    const requestFulfilled = api.interceptors.request.handlers[0].fulfilled;

    setAuthTokenProvider(() => validToken);
    const cfg1 = await requestFulfilled({ headers: {} });
    expect(cfg1.headers.Authorization).toBe(`Bearer ${validToken}`);

    setAuthTokenProvider(() => expiredToken);
    const cfg2 = await requestFulfilled({ headers: {} });
    expect(cfg2.headers.Authorization).toBeUndefined();

    setAuthTokenProvider(() => null);
  });

  it("normalizes 401, 403, 404, 422, 429, 503, timeout, and network errors safely", async () => {
    const on401 = vi.fn();
    setUnauthorizedHandler(on401);
    const responseRejected = api.interceptors.response.handlers[0].rejected;

    await expect(
      responseRejected({
        response: { status: 401, data: { detail: "could not validate credentials" }, headers: {} },
      })
    ).rejects.toMatchObject({ status: 401, code: "unauthorized" });
    expect(on401).toHaveBeenCalledTimes(1);

    const err403 = normalizeApiError({
      response: { status: 403, data: { detail: "insufficient permissions" }, headers: {} },
    });
    expect(err403).toBeInstanceOf(ApiError);
    expect(err403.status).toBe(403);
    expect(err403.code).toBe("forbidden");

    const err404 = normalizeApiError({
      response: { status: 404, data: { detail: "match not found" }, headers: {} },
    });
    expect(err404.status).toBe(404);

    const err422 = normalizeApiError({
      response: { status: 422, data: { detail: "message rejected by moderation" }, headers: {} },
    });
    expect(err422.status).toBe(422);

    const err422Array = normalizeApiError({
      response: {
        status: 422,
        data: {
          detail: [
            { loc: ["body", "email"], msg: "value is not a valid email address" },
            { loc: ["body", "password"], msg: "String should have at least 8 characters" },
          ],
        },
        headers: {},
      },
    });
    expect(err422Array.status).toBe(422);
    expect(err422Array.fieldErrors).toEqual({
      email: "value is not a valid email address",
      password: "String should have at least 8 characters",
    });

    const err400 = normalizeApiError({
      response: { status: 400, data: { detail: "invalid payload" }, headers: {} },
    });
    expect(err400.status).toBe(400);
    expect(err400.code).toBe("bad_request");

    const err429 = normalizeApiError({
      response: { status: 429, data: { detail: "rate limit exceeded" }, headers: { "retry-after": "7" } },
    });
    expect(err429.status).toBe(429);
    expect(err429.retryAfterSeconds).toBe(7);

    const err503 = normalizeApiError({
      response: { status: 503, data: { detail: "AI provider unavailable" }, headers: {} },
    });
    expect(err503.status).toBe(503);

    const leakedSql = normalizeApiError({
      response: {
        status: 500,
        data: { detail: "sqlalchemy.exc.OperationalError SELECT * FROM users" },
        headers: {},
      },
    });
    expect(leakedSql.message.toLowerCase()).not.toContain("sqlalchemy");
    expect(leakedSql.message.toLowerCase()).not.toContain("select");

    const errTimeout = normalizeApiError({ code: "ECONNABORTED", message: "timeout of 10000ms exceeded" });
    expect(errTimeout.isTimeout).toBe(true);

    const errNetwork = normalizeApiError({ message: "Network Error" });
    expect(errNetwork.isNetworkError).toBe(true);

    setUnauthorizedHandler(null);
  });

  it("wires all service modules to exact backend routes", async () => {
    const getSpy = vi.spyOn(api, "get").mockResolvedValue({ data: {} });
    const postSpy = vi.spyOn(api, "post").mockResolvedValue({ data: {} });
    const patchSpy = vi.spyOn(api, "patch").mockResolvedValue({ data: {} });

    await services.checkHealth();
    expect(getSpy).toHaveBeenCalledWith("/health");

    await services.listMatches({ status: "live", limit: 10, offset: 0 });
    expect(getSpy).toHaveBeenCalledWith("/matches", {
      params: { status: "live", limit: 10, offset: 0 },
    });

    await services.getMatchBalls("demo", { since: 12 });
    expect(getSpy).toHaveBeenCalledWith("/matches/demo/balls", { params: { since: 12 } });

    await services.getMatchScoreboard("demo");
    expect(getSpy).toHaveBeenCalledWith("/matches/demo/scoreboard");

    await services.getLeaderboard("demo", { limit: 20, offset: 0 });
    expect(getSpy).toHaveBeenCalledWith("/matches/demo/leaderboard", {
      params: { limit: 20, offset: 0 },
    });

    await services.submitPrediction("demo", { innings: 1, over: 4, bucket: "6-10" });
    expect(postSpy).toHaveBeenCalledWith("/matches/demo/predictions", {
      innings: 1,
      over: 4,
      bucket: "6-10",
    });

    await services.getChatHistory("demo", { limit: 50, offset: 0 });
    expect(getSpy).toHaveBeenCalledWith("/matches/demo/chat", {
      params: { limit: 50, offset: 0 },
    });

    await services.sendChatMessage("demo", { text: "Six!" });
    expect(postSpy).toHaveBeenCalledWith("/matches/demo/chat", { text: "Six!" });

    await services.askMatch("demo", { question: "Who is batting?" });
    expect(postSpy).toHaveBeenCalledWith("/matches/demo/ask", { question: "Who is batting?" });

    await services.simulateDelivery("demo");
    expect(postSpy).toHaveBeenCalledWith("/matches/demo/simulate");

    await services.updateAdminMatch(5, { status: "live" });
    expect(patchSpy).toHaveBeenCalledWith("/admin/matches/5", { status: "live" });

    getSpy.mockRestore();
    postSpy.mockRestore();
    patchSpy.mockRestore();
  });
});
