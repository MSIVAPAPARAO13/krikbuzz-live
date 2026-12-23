import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useParams } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AppProviders from "../app/providers/AppProviders.jsx";
import MatchCard from "../components/cricket/MatchCard.jsx";
import MainLayout from "../layouts/MainLayout.jsx";
import Home from "../pages/Home.jsx";
import MatchesPage from "../pages/MatchesPage.jsx";
import api from "../services/api.js";
import * as matchesService from "../services/api/matchesService.js";

function makeJwtWithExp(expSeconds) {
  const header = btoa(JSON.stringify({ alg: "HS256", typ: "JWT" }));
  const payload = btoa(JSON.stringify({ sub: "10", exp: expSeconds }));
  return `${header}.${payload}.sig`;
}

function seedSession(role = "fan") {
  window.sessionStorage.setItem(
    "krikbuzz_auth_session",
    JSON.stringify({
      token: makeJwtWithExp(Math.floor(Date.now() / 1000) + 3600),
      user: { id: 10, email: `${role}@example.com`, name: "Test User", role },
    })
  );
}

const SAMPLE_MATCHES = [
  {
    id: "demo",
    format: "T20",
    status: "live",
    team_a: { id: 1, name: "Coastal Cyclones", short_name: "CCY" },
    team_b: { id: 2, name: "Desert Dynamos", short_name: "DDY" },
    venue: "Wankhede Stadium, Mumbai",
    start_at: "2026-12-23T14:00:00Z",
    overs_limit: 20,
    toss_winner: { id: 1, name: "Coastal Cyclones", short_name: "CCY" },
    toss_decision: "bat",
    winner: null,
    result_summary: null,
  },
  {
    id: "ind-aus-odi-1",
    format: "ODI",
    status: "scheduled",
    team_a: { id: 3, name: "India", short_name: "IND" },
    team_b: { id: 4, name: "Australia", short_name: "AUS" },
    venue: "MCG, Melbourne",
    start_at: "2020-01-01T09:30:00Z", // Past date but status=scheduled: must NOT be shown as live
    overs_limit: 50,
    toss_winner: null,
    toss_decision: null,
    winner: null,
    result_summary: null,
  },
  {
    id: "eng-nz-t10",
    format: "T10",
    status: "completed",
    team_a: { id: 5, name: "England XI", short_name: "ENG" },
    team_b: { id: 6, name: "New Zealand XI", short_name: "NZ" },
    venue: "Lord's, London",
    start_at: "2026-12-20T18:00:00Z",
    overs_limit: 10,
    toss_winner: { id: 5, name: "England XI", short_name: "ENG" },
    toss_decision: "bowl",
    winner: { id: 6, name: "New Zealand XI", short_name: "NZ" },
    result_summary: "New Zealand XI won by 14 runs",
  },
];

function MatchTargetStub() {
  const { matchCode } = useParams();
  return <div>Navigated Match Code: {matchCode}</div>;
}

function renderWithRouter(initialPath = "/") {
  return render(
    <AppProviders>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route element={<MainLayout />}>
            <Route path="/" element={<Home />} />
            <Route path="/matches" element={<MatchesPage />} />
            <Route path="/matches/:matchCode" element={<MatchTargetStub />} />
            <Route path="/login" element={<div>Login Route</div>} />
            <Route path="/signup" element={<div>Signup Route</div>} />
            <Route path="/admin" element={<div>Admin Route</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AppProviders>
  );
}

describe("Batch 6C — Home Page & Match Discovery", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    // Mock health ping used by AppFooter so only match calls are inspected cleanly.
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url === "/health") {
        return Promise.resolve({ data: { status: "ok" } });
      }
      return Promise.resolve({ data: { matches: [], meta: { page: 1, page_size: 20, total: 0 } } });
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  it("renders Home hero, auth CTAs, platform features, real matches, and SEO metadata", async () => {
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: SAMPLE_MATCHES,
      meta: { page: 1, page_size: 20, total: 3 },
    });

    renderWithRouter("/");

    expect(
      screen.getByRole("heading", { level: 1, name: /every delivery, prediction, and match insight/i })
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Explore Matches" })).toHaveAttribute(
      "href",
      "/matches"
    );
    expect(screen.getByRole("link", { name: "Sign Up" })).toHaveAttribute("href", "/signup");
    expect(screen.getByRole("link", { name: "Log In" })).toHaveAttribute("href", "/login");

    // Platform capabilities section
    expect(screen.getByText("Live Scores & Ball-by-Ball")).toBeInTheDocument();
    expect(screen.getByText("Over Predictions & Leaderboard")).toBeInTheDocument();
    expect(screen.getByText("Real-Time Fan Chat")).toBeInTheDocument();
    expect(screen.getByText("AI Ball-by-Ball Commentary")).toBeInTheDocument();
    expect(screen.getByText("Ask Match AI Assistant")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getAllByText("Coastal Cyclones").length).toBeGreaterThanOrEqual(1);
    });
    expect(screen.getByText("1 Live Match")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /view all matches/i })).toHaveAttribute(
      "href",
      "/matches"
    );

    await waitFor(() => {
      expect(document.title).toContain("Live Cricket Scores");
    });
  });

  it("does not fabricate a live match when only scheduled/completed matches exist", async () => {
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: [SAMPLE_MATCHES[1], SAMPLE_MATCHES[2]], // scheduled (past date) + completed
      meta: { page: 1, page_size: 20, total: 2 },
    });

    renderWithRouter("/");

    await waitFor(() => {
      expect(screen.getByText("No matches are live right now")).toBeInTheDocument();
    });
    expect(screen.queryByText(/Live Match$/)).not.toBeInTheDocument();
    expect(screen.getByText("India")).toBeInTheDocument();
  });

  it("handles an empty match list on the Home page cleanly", async () => {
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: [],
      meta: { page: 1, page_size: 20, total: 0 },
    });

    renderWithRouter("/");

    await waitFor(() => {
      expect(screen.getByText("No matches available yet")).toBeInTheDocument();
    });
  });

  it("adapts Home secondary hero CTA when authenticated", async () => {
    seedSession("admin");
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: [],
      meta: { page: 1, page_size: 20, total: 0 },
    });

    renderWithRouter("/");
    await waitFor(() => {
      expect(screen.getByRole("link", { name: "Admin Dashboard" })).toHaveAttribute(
        "href",
        "/admin"
      );
    });
    expect(screen.queryByRole("link", { name: "Sign Up" })).not.toBeInTheDocument();
  });

  it("fetches MatchesPage through matchesService, shows loading, and recovers on retry after error", async () => {
    let rejectFirst;
    const listSpy = vi
      .spyOn(matchesService, "listMatches")
      .mockImplementationOnce(
        () =>
          new Promise((_, reject) => {
            rejectFirst = reject;
          })
      )
      .mockResolvedValueOnce({
        matches: SAMPLE_MATCHES,
        meta: { page: 1, page_size: 100, total: 3 },
      });

    renderWithRouter("/matches");

    expect(screen.getByText("Loading matches...")).toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledWith({ limit: 100, offset: 0 });

    rejectFirst({ message: "Unable to reach the Krikbuzz Live server. Please try again." });

    await waitFor(() => {
      expect(screen.getByText("Could not load matches")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    await waitFor(() => {
      expect(screen.getByText("Coastal Cyclones")).toBeInTheDocument();
    });
    expect(listSpy).toHaveBeenCalledTimes(2);
    expect(document.title).toContain("Cricket Matches Directory");
  });

  it("supports search, status, format filtering, and clear filters on MatchesPage", async () => {
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: SAMPLE_MATCHES,
      meta: { page: 1, page_size: 100, total: 3 },
    });

    renderWithRouter("/matches");

    await waitFor(() => {
      expect(screen.getByText("Showing 3 of 3 loaded matches")).toBeInTheDocument();
    });

    // Search by short code
    const searchInput = screen.getByLabelText("Search matches");
    fireEvent.change(searchInput, { target: { value: "IND" } });
    expect(screen.getByText("India")).toBeInTheDocument();
    expect(screen.queryByText("Coastal Cyclones")).not.toBeInTheDocument();
    expect(screen.getByText("Showing 1 of 3 loaded matches")).toBeInTheDocument();

    // Status filter conflict yields empty filtered state
    const completedBtn = screen.getByRole("button", { name: "Completed (1)" });
    fireEvent.click(completedBtn);
    expect(completedBtn).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("No matches match your filters")).toBeInTheDocument();

    // Clear filters from EmptyState action
    fireEvent.click(screen.getAllByRole("button", { name: "Clear filters" })[1]);
    expect(screen.getByText("Showing 3 of 3 loaded matches")).toBeInTheDocument();

    // Format filter
    fireEvent.change(screen.getByLabelText("Format"), { target: { value: "T10" } });
    expect(screen.getByText("England XI")).toBeInTheDocument();
    expect(screen.queryByText("Coastal Cyclones")).not.toBeInTheDocument();
    expect(screen.getByText("Showing 1 of 3 loaded matches")).toBeInTheDocument();

    // Inline Clear filters resets format too
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByText("Showing 3 of 3 loaded matches")).toBeInTheDocument();
  });

  it("navigates to /matches/{external_code} when clicking a match card", async () => {
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: [SAMPLE_MATCHES[0]],
      meta: { page: 1, page_size: 100, total: 1 },
    });

    renderWithRouter("/matches");

    const cardLink = await screen.findByRole("link", {
      name: /open match centre for coastal cyclones vs desert dynamos/i,
    });
    expect(cardLink).toHaveAttribute("href", "/matches/demo");

    fireEvent.click(cardLink);
    expect(screen.getByText("Navigated Match Code: demo")).toBeInTheDocument();
  });

  it("does not crash when optional match fields are missing or null", () => {
    const minimalMatch = {
      id: "minimal-code",
      format: "T20",
      status: "scheduled",
      team_a: { id: 99, name: "Alpha Club" },
      team_b: { id: 100, name: "Beta Club" },
      venue: null,
      start_at: null,
      overs_limit: 20,
      toss_winner: null,
      toss_decision: null,
      winner: null,
      result_summary: null,
    };

    const { container } = render(
      <MemoryRouter>
        <div className="row g-3">
          <div className="col-12 col-md-6">
            <MatchCard match={minimalMatch} />
          </div>
        </div>
      </MemoryRouter>
    );

    expect(screen.getByText("Alpha Club")).toBeInTheDocument();
    expect(screen.getByText("Beta Club")).toBeInTheDocument();
    expect(screen.getByText("Code: minimal-code")).toBeInTheDocument();
    expect(screen.getByText("Scheduled")).toBeInTheDocument();
    expect(container.querySelector("article")).toHaveClass("kb-match-card", "position-relative");
  });
});
