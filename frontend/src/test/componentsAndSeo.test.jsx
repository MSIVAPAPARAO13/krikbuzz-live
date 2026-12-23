import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import AppProviders from "../app/providers/AppProviders.jsx";
import AppRouter from "../app/router.jsx";
import StatusBadge from "../components/common/StatusBadge.jsx";
import ResponsiveTable from "../components/common/ResponsiveTable.jsx";
import EmptyState from "../components/feedback/EmptyState.jsx";
import ErrorBoundary from "../components/feedback/ErrorBoundary.jsx";
import ErrorMessage from "../components/feedback/ErrorMessage.jsx";
import AppNavbar from "../components/navigation/AppNavbar.jsx";
import SeoHead, { buildMatchSeo } from "../seo/SeoHead.jsx";
import api from "../services/api.js";

describe("Reusable UI components, navigation, and SEO", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders ErrorMessage, EmptyState, StatusBadge, and ResponsiveTable", () => {
    render(
      <div>
        <StatusBadge status="live" />
        <EmptyState title="No items" description="Nothing yet" />
        <ErrorMessage title="Failure" message="Try later" onRetry={() => {}} />
        <ResponsiveTable
          caption="Batters"
          columns={[
            { key: "name", header: "Batter" },
            { key: "runs", header: "Runs", align: "end", numeric: true },
          ]}
          rows={[{ name: "Aarav", runs: 42 }]}
        />
      </div>
    );

    expect(screen.getByText("Live")).toBeInTheDocument();
    expect(screen.getByText("No items")).toBeInTheDocument();
    expect(screen.getByText("Failure")).toBeInTheDocument();
    expect(screen.getByText("Aarav")).toBeInTheDocument();
    expect(screen.getByText("42")).toHaveClass("kb-tabular");
  });

  it("catches render errors cleanly in ErrorBoundary", () => {
    function Broken() {
      throw new Error("boom");
    }
    const spy = console.error;
    console.error = () => {};
    try {
      render(
        <ErrorBoundary>
          <Broken />
        </ErrorBoundary>
      );
      expect(screen.getByText("Unexpected display error")).toBeInTheDocument();
    } finally {
      console.error = spy;
    }
  });

  it("toggles mobile navbar cleanly and omits /profile from navigation", () => {
    render(
      <AppProviders>
        <MemoryRouter>
          <AppNavbar />
        </MemoryRouter>
      </AppProviders>
    );

    const toggle = screen.getByRole("button", { name: /toggle navigation menu/i });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.queryByText(/profile/i)).not.toBeInTheDocument();
  });

  it("sets match-specific SEO and marks /login as noindex", async () => {
    vi.spyOn(api, "get").mockResolvedValue({ data: { status: "ok" } });
    const matchSeo = buildMatchSeo({
      id: "demo",
      format: "T20",
      status: "live",
      venue: "Wankhede",
      team_a: { name: "Coastal Cyclones", short_name: "CCY" },
      team_b: { name: "Desert Dynamos", short_name: "DDY" },
    });
    expect(matchSeo.title).toContain("CCY vs DDY");
    expect(matchSeo.canonicalPath).toBe("/matches/demo");

    render(
      <AppProviders>
        <MemoryRouter initialEntries={["/login"]}>
          <AppRouter />
        </MemoryRouter>
      </AppProviders>
    );

    await waitFor(() => {
      expect(document.title).toContain("Log In");
    });
    const robots = document.querySelector('meta[name="robots"]');
    expect(robots?.getAttribute("content")).toBe("noindex,nofollow");
  });

  it("sets indexable metadata for public SeoHead pages", async () => {
    render(
      <AppProviders>
        <SeoHead
          title="Live Cricket"
          description="Live scores"
          canonicalPath="/matches"
        />
      </AppProviders>
    );

    await waitFor(() => {
      expect(document.title).toBe("Live Cricket | Krikbuzz Live");
    });
    const robots = document.querySelector('meta[name="robots"]');
    expect(robots?.getAttribute("content")).toBe("index,follow");
  });
});
