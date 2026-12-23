import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AuthProvider, useAuth } from "../context/AuthContext.jsx";

function makeJwtWithExp(expSeconds) {
  const header = btoa(JSON.stringify({ alg: "HS256", typ: "JWT" }));
  const payload = btoa(JSON.stringify({ sub: "7", exp: expSeconds }));
  return `${header}.${payload}.sig`;
}

describe("AuthContext foundation", () => {
  it("manages fan and admin sessions and clears expired tokens on boot", () => {
    const expired = makeJwtWithExp(Math.floor(Date.now() / 1000) - 100);
    window.sessionStorage.setItem(
      "krikbuzz_auth_session",
      JSON.stringify({
        token: expired,
        user: { id: 7, email: "fan@example.com", name: "Ravi", role: "fan" },
      })
    );

    const wrapper = ({ children }) => <AuthProvider>{children}</AuthProvider>;
    const { result } = renderHook(() => useAuth(), { wrapper });

    expect(result.current.isAuthenticated).toBe(false);
    expect(result.current.user).toBeNull();
    expect(window.sessionStorage.getItem("krikbuzz_auth_session")).toBeNull();

    const valid = makeJwtWithExp(Math.floor(Date.now() / 1000) + 3600);
    act(() => {
      result.current.setAuthSession({
        token: valid,
        user: { id: 7, email: "fan@example.com", name: "Ravi", role: "fan" },
      });
    });

    expect(result.current.isAuthenticated).toBe(true);
    expect(result.current.isFan).toBe(true);
    expect(result.current.isAdmin).toBe(false);

    act(() => {
      result.current.logout();
    });
    expect(result.current.isAuthenticated).toBe(false);
    expect(window.sessionStorage.getItem("krikbuzz_auth_session")).toBeNull();
  });
});
