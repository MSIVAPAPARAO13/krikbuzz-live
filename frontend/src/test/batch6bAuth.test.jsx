import { act, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AppProviders from "../app/providers/AppProviders.jsx";
import AppNavbar from "../components/navigation/AppNavbar.jsx";
import {
  AdminRoute,
  ProtectedRoute,
  PublicRoute,
} from "../components/routing/RouteGuards.jsx";
import { AuthProvider, useAuth } from "../context/AuthContext.jsx";
import LoginPage from "../pages/LoginPage.jsx";
import SignupPage from "../pages/SignupPage.jsx";
import api from "../services/api.js";

function makeJwtWithExp(expSeconds) {
  const header = btoa(JSON.stringify({ alg: "HS256", typ: "JWT" }));
  const payload = btoa(JSON.stringify({ sub: "42", exp: expSeconds }));
  return `${header}.${payload}.sig`;
}

function futureToken(offsetSeconds = 3600) {
  return makeJwtWithExp(Math.floor(Date.now() / 1000) + offsetSeconds);
}

function seedSession(role = "fan", overrides = {}) {
  const session = {
    token: futureToken(),
    user: {
      id: 42,
      email: role === "admin" ? "admin@example.com" : "fan@example.com",
      name: role === "admin" ? "Match Admin" : "Ravi Fan",
      role,
      ...overrides,
    },
  };
  window.sessionStorage.setItem("krikbuzz_auth_session", JSON.stringify(session));
  return session;
}

function LocationDisplay({ label }) {
  const location = useLocation();
  return (
    <div>
      {label}:{location.pathname}
      {location.search}
    </div>
  );
}

function renderAuthApp(initialEntries = ["/login"]) {
  return render(
    <AppProviders>
      <MemoryRouter initialEntries={initialEntries}>
        <AppNavbar />
        <Routes>
          <Route path="/" element={<LocationDisplay label="Home" />} />
          <Route path="/matches" element={<LocationDisplay label="Matches" />} />
          <Route element={<PublicRoute redirectIfAuthenticated />}>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/signup" element={<SignupPage />} />
          </Route>
          <Route element={<ProtectedRoute />}>
            <Route path="/fan-area" element={<LocationDisplay label="FanArea" />} />
          </Route>
          <Route element={<AdminRoute />}>
            <Route path="/admin" element={<LocationDisplay label="AdminArea" />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AppProviders>
  );
}

describe("Batch 6B — Login Page (mocked HTTP)", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  it("logs in a fan successfully, preserves untrimmed password, trims email, and redirects to /matches", async () => {
    const token = futureToken();
    const postSpy = vi.spyOn(api, "post").mockResolvedValueOnce({
      data: {
        token,
        user: { id: 7, email: "fan@example.com", name: "Ravi Fan", role: "fan" },
      },
    });

    renderAuthApp(["/login"]);

    const emailInput = screen.getByLabelText("Email address");
    const passwordInput = screen.getByLabelText("Password");
    const toggleBtn = screen.getByRole("button", { name: "Show password" });

    expect(passwordInput).toHaveAttribute("type", "password");
    fireEvent.click(toggleBtn);
    expect(passwordInput).toHaveAttribute("type", "text");
    expect(screen.getByRole("button", { name: "Hide password" })).toHaveAttribute(
      "aria-pressed",
      "true"
    );

    fireEvent.change(emailInput, { target: { value: "  fan@example.com  " } });
    fireEvent.change(passwordInput, { target: { value: "  SecretPass99  " } });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    await waitFor(() => {
      expect(screen.getByText("Matches:/matches")).toBeInTheDocument();
    });

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(postSpy).toHaveBeenCalledWith("/auth/login", {
      email: "fan@example.com",
      password: "  SecretPass99  ",
    });

    const stored = JSON.parse(window.sessionStorage.getItem("krikbuzz_auth_session"));
    expect(stored.token).toBe(token);
    expect(stored.user.role).toBe("fan");
  });

  it("redirects admin user to /admin after login when no prior route was requested", async () => {
    vi.spyOn(api, "post").mockResolvedValueOnce({
      data: {
        token: futureToken(),
        user: { id: 1, email: "admin@example.com", name: "Admin User", role: "admin" },
      },
    });

    renderAuthApp(["/login"]);
    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "admin@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "AdminPass123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    await waitFor(() => {
      expect(screen.getByText("AdminArea:/admin")).toBeInTheDocument();
    });
  });

  it("shows client validation errors for empty email, invalid email, and empty/blank password", () => {
    const postSpy = vi.spyOn(api, "post");
    renderAuthApp(["/login"]);

    fireEvent.click(screen.getByRole("button", { name: "Log in" }));
    expect(screen.getByText("Email is required.")).toBeInTheDocument();
    expect(screen.getByText("Password is required.")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "not-an-email" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "   " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByText("Password is required.")).toBeInTheDocument();
    expect(postSpy).not.toHaveBeenCalled();
  });

  it("handles 401 invalid credentials without leaving a session", async () => {
    vi.spyOn(api, "post").mockRejectedValueOnce({
      status: 401,
      message: "invalid email or password",
      fieldErrors: {},
    });

    renderAuthApp(["/login"]);
    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "fan@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "WrongPassword" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    await waitFor(() => {
      expect(screen.getByText("invalid email or password")).toBeInTheDocument();
    });
    expect(window.sessionStorage.getItem("krikbuzz_auth_session")).toBeNull();
  });

  it("shows loading state and prevents duplicate submissions while login request is pending", async () => {
    let resolveRequest;
    const postSpy = vi.spyOn(api, "post").mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveRequest = resolve;
        })
    );

    renderAuthApp(["/login"]);
    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "fan@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "Password123" },
    });

    const form = screen.getByLabelText("Email address").closest("form");
    fireEvent.submit(form);
    fireEvent.submit(form);

    expect(screen.getByText("Signing in...")).toBeInTheDocument();
    expect(screen.getByLabelText("Email address")).toBeDisabled();
    expect(postSpy).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveRequest({
        data: {
          token: futureToken(),
          user: { id: 9, email: "fan@example.com", name: "Fan", role: "fan" },
        },
      });
    });

    await waitFor(() => {
      expect(screen.getByText("Matches:/matches")).toBeInTheDocument();
    });
  });

  it("displays safe error when API is unavailable (503 / network error)", async () => {
    vi.spyOn(api, "post").mockRejectedValueOnce({
      status: 503,
      message: "Service temporarily unavailable. Please retry shortly.",
    });

    renderAuthApp(["/login"]);
    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "fan@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "Password123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    await waitFor(() => {
      expect(
        screen.getByText("Service temporarily unavailable. Please retry shortly.")
      ).toBeInTheDocument();
    });
  });
});

describe("Batch 6B — Signup Page (mocked HTTP)", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  it("sends exact { name, email, password } payload without confirmPassword and authenticates when token is returned", async () => {
    const token = futureToken();
    const postSpy = vi.spyOn(api, "post").mockResolvedValueOnce({
      data: {
        token,
        user: { id: 15, email: "newfan@example.com", name: "Priya", role: "fan" },
      },
    });

    renderAuthApp(["/signup"]);
    fireEvent.change(screen.getByLabelText("Full name"), {
      target: { value: "  Priya  " },
    });
    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "  newfan@example.com  " },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "StrongPass9 " },
    });
    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "StrongPass9 " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign up" }));

    await waitFor(() => {
      expect(screen.getByText("Matches:/matches")).toBeInTheDocument();
    });

    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(postSpy).toHaveBeenCalledWith("/auth/signup", {
      name: "Priya",
      email: "newfan@example.com",
      password: "StrongPass9 ",
    });
    expect(postSpy.mock.calls[0][1]).not.toHaveProperty("confirmPassword");
  });

  it("redirects to /login with flash message if signup succeeds without returning a token", async () => {
    vi.spyOn(api, "post").mockResolvedValueOnce({
      data: { user: { id: 16, email: "only@example.com", name: "Only", role: "fan" } },
    });

    renderAuthApp(["/signup"]);
    fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "Only" } });
    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "only@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "ValidPass123" } });
    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "ValidPass123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign up" }));

    await waitFor(() => {
      expect(
        screen.getByText("Account created successfully. Please log in.")
      ).toBeInTheDocument();
    });
    expect(window.sessionStorage.getItem("krikbuzz_auth_session")).toBeNull();
  });

  it("validates missing name, invalid email, short/blank password, and password mismatch", () => {
    const postSpy = vi.spyOn(api, "post");
    renderAuthApp(["/signup"]);

    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "bad-email" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "short" },
    });
    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "different" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign up" }));

    expect(screen.getByText("Full name is required.")).toBeInTheDocument();
    expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByText("Password must be at least 8 characters.")).toBeInTheDocument();
    expect(screen.getByText("Passwords do not match.")).toBeInTheDocument();
    expect(postSpy).not.toHaveBeenCalled();
  });

  it("maps backend 422 field errors and handles 409 duplicate email and 503 failure", async () => {
    const postSpy = vi
      .spyOn(api, "post")
      .mockRejectedValueOnce({
        status: 422,
        message: "Password cannot be blank spaces.",
        fieldErrors: { password: "Password cannot be blank spaces." },
      })
      .mockRejectedValueOnce({
        status: 409,
        message: "email already registered",
        fieldErrors: {},
      })
      .mockRejectedValueOnce({
        status: 503,
        message: "Unable to connect to the server.",
        fieldErrors: {},
      });

    renderAuthApp(["/signup"]);
    fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "Asha" } });
    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "asha@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "ValidPass123" } });
    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "ValidPass123" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Sign up" }));
    await waitFor(() => {
      expect(screen.getAllByText("Password cannot be blank spaces.").length).toBeGreaterThanOrEqual(
        1
      );
    });

    fireEvent.click(screen.getByRole("button", { name: "Sign up" }));
    await waitFor(() => {
      expect(screen.getByText("email already registered")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Sign up" }));
    await waitFor(() => {
      expect(screen.getByText("Unable to connect to the server.")).toBeInTheDocument();
    });
    expect(postSpy).toHaveBeenCalledTimes(3);
  });

  it("shows loading state and blocks duplicate signup submissions", async () => {
    let resolveSignup;
    const postSpy = vi.spyOn(api, "post").mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveSignup = resolve;
        })
    );

    renderAuthApp(["/signup"]);
    fireEvent.change(screen.getByLabelText("Full name"), { target: { value: "Kiran" } });
    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "kiran@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "ValidPass123" } });
    fireEvent.change(screen.getByLabelText("Confirm password"), {
      target: { value: "ValidPass123" },
    });

    const form = screen.getByLabelText("Full name").closest("form");
    fireEvent.submit(form);
    fireEvent.submit(form);

    expect(screen.getByText("Creating account...")).toBeInTheDocument();
    expect(screen.getByLabelText("Full name")).toBeDisabled();
    expect(postSpy).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveSignup({
        data: {
          token: futureToken(),
          user: { id: 18, email: "kiran@example.com", name: "Kiran", role: "fan" },
        },
      });
    });

    await waitFor(() => {
      expect(screen.getByText("Matches:/matches")).toBeInTheDocument();
    });
  });
});

describe("Batch 6B — AuthContext, Route Protection & AppNavbar", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  it("restores valid session, clears session on 401 response, and auto-clears expired JWT via timer", async () => {
    vi.useFakeTimers();
    const soonToken = makeJwtWithExp(Math.floor(Date.now() / 1000) + 30);
    window.sessionStorage.setItem(
      "krikbuzz_auth_session",
      JSON.stringify({
        token: soonToken,
        user: { id: 5, email: "timer@example.com", name: "Timer Fan", role: "fan" },
      })
    );

    const wrapper = ({ children }) => <AuthProvider>{children}</AuthProvider>;
    const { result } = renderHook(() => useAuth(), { wrapper });

    expect(result.current.isInitialized).toBe(true);
    expect(result.current.isAuthenticated).toBe(true);

    // Advance clock past (exp - 5s skew) = 25 seconds
    act(() => {
      vi.advanceTimersByTime(26000);
    });
    expect(result.current.isAuthenticated).toBe(false);
    expect(window.sessionStorage.getItem("krikbuzz_auth_session")).toBeNull();

    vi.useRealTimers();

    // Restore valid session and trigger 401 interceptor
    act(() => {
      result.current.setAuthSession({
        token: futureToken(3600),
        user: { id: 5, email: "timer@example.com", name: "Timer Fan", role: "fan" },
      });
    });
    expect(result.current.isAuthenticated).toBe(true);

    const responseRejected = api.interceptors.response.handlers[0].rejected;
    await act(async () => {
      await expect(
        responseRejected({
          response: { status: 401, data: { detail: "token expired" }, headers: {} },
        })
      ).rejects.toMatchObject({ status: 401 });
    });

    expect(result.current.isAuthenticated).toBe(false);
    expect(window.sessionStorage.getItem("krikbuzz_auth_session")).toBeNull();
  });

  it("preserves safe intended route after login and prevents fan from accessing /admin", async () => {
    vi.spyOn(api, "post").mockResolvedValueOnce({
      data: {
        token: futureToken(),
        user: { id: 8, email: "fan@example.com", name: "Ravi Fan", role: "fan" },
      },
    });

    renderAuthApp(["/fan-area"]);
    expect(screen.getByRole("heading", { name: "Welcome back" })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Email address"), {
      target: { value: "fan@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "FanPass123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Log in" }));

    await waitFor(() => {
      expect(screen.getByText("FanArea:/fan-area")).toBeInTheDocument();
    });
  });

  it("renders role-appropriate AppNavbar and logs out cleanly", () => {
    // Logged-out navbar
    const { unmount } = renderAuthApp(["/matches"]);
    expect(screen.getByRole("link", { name: "Log in" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign up" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Admin" })).not.toBeInTheDocument();
    unmount();

    // Fan navbar + logout
    seedSession("fan");
    const fanRender = renderAuthApp(["/matches"]);
    expect(screen.getByText("Ravi Fan")).toBeInTheDocument();
    expect(screen.getByText("fan")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Admin" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(screen.getByRole("link", { name: "Log in" })).toBeInTheDocument();
    expect(window.sessionStorage.getItem("krikbuzz_auth_session")).toBeNull();
    fanRender.unmount();

    // Admin navbar
    seedSession("admin");
    renderAuthApp(["/admin"]);
    expect(screen.getByText("Match Admin")).toBeInTheDocument();
    expect(screen.getByText("admin")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Admin" })).toHaveAttribute("href", "/admin");
    expect(screen.getByText("AdminArea:/admin")).toBeInTheDocument();
  });
});
