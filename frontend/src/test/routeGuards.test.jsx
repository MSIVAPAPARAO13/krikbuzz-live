import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";

import AppProviders from "../app/providers/AppProviders.jsx";
import {
  AdminRoute,
  ProtectedRoute,
  PublicRoute,
} from "../components/routing/RouteGuards.jsx";

function makeJwtWithExp(expSeconds) {
  const header = btoa(JSON.stringify({ alg: "HS256", typ: "JWT" }));
  const payload = btoa(JSON.stringify({ sub: "1", exp: expSeconds }));
  return `${header}.${payload}.sig`;
}

function seedSession(role) {
  window.sessionStorage.setItem(
    "krikbuzz_auth_session",
    JSON.stringify({
      token: makeJwtWithExp(Math.floor(Date.now() / 1000) + 3600),
      user: { id: 1, email: "u@example.com", name: "Test User", role },
    })
  );
}

function renderWithRoutes(initialPath) {
  return render(
    <AppProviders>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route element={<PublicRoute />}>
            <Route path="/public" element={<div>Public Content</div>} />
          </Route>
          <Route element={<PublicRoute redirectIfAuthenticated redirectTo="/matches" />}>
            <Route path="/login" element={<div>Login View</div>} />
          </Route>
          <Route path="/matches" element={<div>Matches View</div>} />
          <Route element={<ProtectedRoute />}>
            <Route path="/fan-only" element={<div>Protected Content</div>} />
          </Route>
          <Route element={<AdminRoute />}>
            <Route path="/admin" element={<div>Admin View</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AppProviders>
  );
}

describe("Route guards", () => {
  it("redirects unauthenticated users from protected and admin routes to /login", () => {
    renderWithRoutes("/fan-only");
    expect(screen.getByText("Login View")).toBeInTheDocument();

    renderWithRoutes("/admin");
    expect(screen.getAllByText("Login View").length).toBeGreaterThanOrEqual(1);
  });

  it("allows fan on ProtectedRoute and blocks fan from AdminRoute", () => {
    seedSession("fan");
    renderWithRoutes("/fan-only");
    expect(screen.getByText("Protected Content")).toBeInTheDocument();

    renderWithRoutes("/admin");
    expect(screen.getByText("Administrator access required")).toBeInTheDocument();
  });

  it("allows admin on AdminRoute and redirects authenticated user from /login", () => {
    seedSession("admin");
    renderWithRoutes("/admin");
    expect(screen.getByText("Admin View")).toBeInTheDocument();

    renderWithRoutes("/login");
    expect(screen.getByText("Matches View")).toBeInTheDocument();
  });
});
