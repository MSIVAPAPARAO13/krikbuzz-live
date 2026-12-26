import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AppProviders from "../app/providers/AppProviders.jsx";
import AppRouter from "../app/router.jsx";
import api from "../services/api.js";
import * as adminService from "../services/api/adminService.js";
import * as matchesService from "../services/api/matchesService.js";

function makeJwtWithExp(expSeconds) {
  const header = btoa(JSON.stringify({ alg: "HS256", typ: "JWT" }));
  const payload = btoa(JSON.stringify({ sub: "1", exp: expSeconds }));
  return `${header}.${payload}.sig`;
}

function seedSession(role = "admin", id = 1, name = "Match Admin") {
  window.sessionStorage.setItem(
    "krikbuzz_auth_session",
    JSON.stringify({
      token: makeJwtWithExp(Math.floor(Date.now() / 1000) + 3600),
      user: { id, email: `${role}@example.com`, name, role },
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
    venue: "Wankhede Stadium",
    start_at: "2026-12-23T14:00:00Z",
    overs_limit: 20,
    toss_winner: null,
    toss_decision: null,
    winner: null,
    result_summary: null,
  },
  {
    id: "ind-aus-odi",
    format: "ODI",
    status: "scheduled",
    team_a: { id: 3, name: "India", short_name: "IND" },
    team_b: { id: 4, name: "Australia", short_name: "AUS" },
    venue: "MCG",
    start_at: "2026-12-25T09:00:00Z",
    overs_limit: 50,
    toss_winner: null,
    toss_decision: null,
    winner: null,
    result_summary: null,
  },
];

const SAMPLE_SQUAD = [
  {
    match_id: 1,
    player: { id: 11, name: "Aarav Mehta", role: "batter", team_id: 1 },
    team: { id: 1, name: "Coastal Cyclones", short_name: "CCY" },
    role_in_match: "batter",
    is_captain: true,
    is_wicket_keeper: false,
  },
];

function renderApp(initialPath = "/admin") {
  return render(
    <AppProviders>
      <MemoryRouter initialEntries={[initialPath]}>
        <AppRouter />
      </MemoryRouter>
    </AppProviders>
  );
}

describe("Batch 6I + 6J — Admin Console, Match/Squad Management & Polish", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url === "/health") {
        return Promise.resolve({ data: { status: "ok" } });
      }
      return Promise.resolve({ data: {} });
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  it("enforces admin route protection for unauthenticated visitors and fans", async () => {
    renderApp("/admin");
    expect(screen.getByRole("heading", { name: "Welcome back" })).toBeInTheDocument();

    seedSession("fan", 7, "Ravi Fan");
    renderApp("/admin/matches");
    expect(screen.getByText("Administrator access required")).toBeInTheDocument();
  });

  it("renders AdminDashboardPage with real status counts, partial warning, and error/retry", async () => {
    seedSession("admin");
    const listSpy = vi
      .spyOn(matchesService, "listMatches")
      .mockRejectedValueOnce({ message: "Database temporarily unreachable." })
      .mockResolvedValueOnce({
        matches: SAMPLE_MATCHES,
        meta: { page: 1, page_size: 100, total: 120 },
      });

    renderApp("/admin");

    await waitFor(() => {
      expect(screen.getByText("Could not load admin dashboard")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    await waitFor(() => {
      expect(screen.getByText("Coastal Cyclones vs Desert Dynamos")).toBeInTheDocument();
    });
    expect(screen.getByText(/Showing statistics for the first 2 matches returned out of/i)).toBeInTheDocument();
    expect(screen.getByText("Loaded Matches").closest(".kb-card")).toHaveTextContent("2");
    expect(screen.getByRole("link", { name: "Create Match" })).toHaveAttribute(
      "href",
      "/admin/matches?create=1"
    );
    expect(listSpy).toHaveBeenCalledTimes(2);
    expect(
      document.querySelector('meta[name="robots"]')?.getAttribute("content")
    ).toBe("noindex,nofollow");
  });

  it("validates, creates, and handles API errors on match creation", async () => {
    seedSession("admin");
    const listSpy = vi
      .spyOn(matchesService, "listMatches")
      .mockResolvedValue({
        matches: SAMPLE_MATCHES,
        meta: { page: 1, page_size: 100, total: 2 },
      });

    const createSpy = vi
      .spyOn(adminService, "createMatch")
      .mockRejectedValueOnce({
        status: 409,
        message: "a match with this external code already exists",
      })
      .mockResolvedValueOnce({
        ...SAMPLE_MATCHES[0],
        id: "new-t20",
      });

    renderApp("/admin/matches?create=1");

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Create New Match" })).toBeInTheDocument();
    });

    // Client validation rejects missing code & identical teams
    fireEvent.change(screen.getByLabelText(/Team A ID/i), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText(/Team B ID/i), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "Create Match" }));

    expect(screen.getByText("External match code is required.")).toBeInTheDocument();
    expect(screen.getByText("Team A and Team B must be different teams.")).toBeInTheDocument();
    expect(createSpy).not.toHaveBeenCalled();

    // Submit valid form -> 409 error first
    fireEvent.change(screen.getByLabelText(/External match code/i), {
      target: { value: "  new-t20  " },
    });
    fireEvent.change(screen.getByLabelText(/Team B ID/i), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText(/Venue \(optional\)/i), {
      target: { value: "Eden Gardens" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Match" }));

    await waitFor(() => {
      expect(
        screen.getByText("a match with this external code already exists")
      ).toBeInTheDocument();
    });

    // Retry -> 201 created
    fireEvent.click(screen.getByRole("button", { name: "Create Match" }));
    await waitFor(() => {
      expect(screen.getByText(/new-t20/i)).toBeInTheDocument();
    });
    expect(createSpy).toHaveBeenCalledWith({
      external_code: "new-t20",
      format: "T20",
      status: "scheduled",
      team_a_id: 1,
      team_b_id: 2,
      overs_limit: 20,
      venue: "Eden Gardens",
      start_at: null,
    });
    expect(listSpy).toHaveBeenCalledTimes(2);
  });

  it("enforces internal integer match_id lookup, updates match details, and manages squads", async () => {
    seedSession("admin");
    vi.spyOn(matchesService, "listMatches").mockResolvedValue({
      matches: SAMPLE_MATCHES,
      meta: { page: 1, page_size: 100, total: 2 },
    });

    // Visiting /admin/matches/demo must reject non-integer external_code without calling admin API
    const getAdminSpy = vi.spyOn(adminService, "getAdminMatch");
    const nonIntRender = renderApp("/admin/matches/demo");
    await waitFor(() => {
      expect(
        screen.getByText(/Internal match ID must be a positive integer/i)
      ).toBeInTheDocument();
    });
    expect(getAdminSpy).not.toHaveBeenCalled();
    nonIntRender.unmount();

    // Valid numeric match_id = 1 loads admin match & squad
    getAdminSpy.mockResolvedValue(SAMPLE_MATCHES[0]);
    const squadListSpy = vi
      .spyOn(adminService, "listMatchSquad")
      .mockResolvedValueOnce({ squad: SAMPLE_SQUAD })
      .mockResolvedValueOnce({
        squad: [
          ...SAMPLE_SQUAD,
          {
            match_id: 1,
            player: { id: 12, name: "Rohan Verma", role: "bowler", team_id: 2 },
            team: { id: 2, name: "Desert Dynamos", short_name: "DDY" },
            role_in_match: "bowler",
            is_captain: false,
            is_wicket_keeper: false,
          },
        ],
      })
      .mockResolvedValueOnce({
        squad: [
          { ...SAMPLE_SQUAD[0], is_wicket_keeper: true },
          {
            match_id: 1,
            player: { id: 12, name: "Rohan Verma", role: "bowler", team_id: 2 },
            team: { id: 2, name: "Desert Dynamos", short_name: "DDY" },
            role_in_match: "bowler",
            is_captain: false,
            is_wicket_keeper: false,
          },
        ],
      });

    const updateMatchSpy = vi.spyOn(adminService, "updateAdminMatch").mockResolvedValue({
      ...SAMPLE_MATCHES[0],
      venue: "Updated Stadium",
      status: "completed",
      result_summary: "Coastal Cyclones won by 10 runs",
    });
    const addSquadSpy = vi.spyOn(adminService, "addSquadMember").mockResolvedValue({
      match_id: 1,
      player: { id: 12, name: "Rohan Verma", role: "bowler", team_id: 2 },
      team: { id: 2, name: "Desert Dynamos", short_name: "DDY" },
      role_in_match: "bowler",
      is_captain: false,
      is_wicket_keeper: false,
    });
    const updateSquadSpy = vi.spyOn(adminService, "updateSquadMember").mockResolvedValue({
      ...SAMPLE_SQUAD[0],
      is_wicket_keeper: true,
    });

    renderApp("/admin/matches/1");

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Edit Match #1" })).toBeInTheDocument();
    });
    expect(getAdminSpy).toHaveBeenCalledWith(1);
    expect(squadListSpy).toHaveBeenCalledWith(1);
    const squadSection = screen.getByRole("region", { name: /Squad Management/i });
    expect(within(squadSection).getByText("Aarav Mehta")).toBeInTheDocument();
    expect(
      within(within(squadSection).getByRole("table")).getByText("Captain")
    ).toBeInTheDocument();
    // Ensure NO delete squad button exists
    expect(screen.queryByRole("button", { name: /delete/i })).not.toBeInTheDocument();

    // Update match sends ONLY changed editable fields (no immutable external_code/team IDs)
    const editSection = screen.getByRole("region", { name: /Edit Match #1/i });
    fireEvent.change(within(editSection).getByLabelText("Status"), {
      target: { value: "completed" },
    });
    fireEvent.change(within(editSection).getByLabelText("Venue"), {
      target: { value: "Updated Stadium" },
    });
    fireEvent.change(within(editSection).getByLabelText("Result summary"), {
      target: { value: "Coastal Cyclones won by 10 runs" },
    });
    fireEvent.click(within(editSection).getByRole("button", { name: "Save Match Changes" }));

    await waitFor(() => {
      expect(screen.getByText(/Match #1 \(demo\) updated successfully/i)).toBeInTheDocument();
    });
    expect(updateMatchSpy).toHaveBeenCalledWith(1, {
      status: "completed",
      venue: "Updated Stadium",
      result_summary: "Coastal Cyclones won by 10 runs",
    });

    // Add squad member
    fireEvent.change(within(squadSection).getByLabelText(/Player ID/i), {
      target: { value: "12" },
    });
    fireEvent.change(within(squadSection).getByLabelText(/Team \(optional\)/i), {
      target: { value: "2" },
    });
    fireEvent.change(within(squadSection).getByLabelText("Role in match"), {
      target: { value: "bowler" },
    });
    fireEvent.click(within(squadSection).getByRole("button", { name: "Add to Squad" }));

    await waitFor(() => {
      expect(within(squadSection).getByText("Rohan Verma")).toBeInTheDocument();
    });
    expect(addSquadSpy).toHaveBeenCalledWith(1, {
      player_id: 12,
      team_id: 2,
      role_in_match: "bowler",
      is_captain: false,
      is_wicket_keeper: false,
    });

    // Update existing squad member
    fireEvent.click(
      within(squadSection).getByRole("button", {
        name: "Edit squad assignment for Aarav Mehta",
      })
    );
    const editSquadForm = within(squadSection).getByRole("form", {
      name: /Update squad assignment for Aarav Mehta/i,
    });
    fireEvent.click(within(editSquadForm).getByLabelText("Wicket-keeper"));
    fireEvent.click(within(editSquadForm).getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(within(squadSection).getByText("WK")).toBeInTheDocument();
    });
    expect(updateSquadSpy).toHaveBeenCalledWith(1, 11, {
      role_in_match: "batter",
      is_captain: true,
      is_wicket_keeper: true,
    });
  });

  it("supports directory filtering, ConfirmDialog Escape & simulator trigger, and 401/403 handling", async () => {
    seedSession("admin");
    vi.spyOn(matchesService, "listMatches").mockResolvedValue({
      matches: SAMPLE_MATCHES,
      meta: { page: 1, page_size: 100, total: 2 },
    });
    const simSpy = vi
      .spyOn(adminService, "simulateDelivery")
      .mockResolvedValueOnce({ sequence: 25, over: 5 });

    renderApp("/admin/matches");

    await waitFor(() => {
      expect(screen.getByText(/Showing 2 of 2 loaded matches/i)).toBeInTheDocument();
    });

    // Filter by format
    fireEvent.change(screen.getByLabelText("Format"), { target: { value: "T20" } });
    expect(screen.getByText(/Showing 1 of 2 loaded matches/i)).toBeInTheDocument();

    // Open simulator confirmation & close via Escape key
    fireEvent.click(screen.getByRole("button", { name: "Simulate 1 delivery for demo" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(simSpy).not.toHaveBeenCalled();

    // Re-open & confirm simulation
    fireEvent.click(screen.getByRole("button", { name: "Simulate 1 delivery for demo" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Simulate 1 Delivery" }));

    await waitFor(() => {
      expect(
        screen.getByText(/Simulated 1 delivery for "demo" \(sequence #25, over 5\)/i)
      ).toBeInTheDocument();
    });
    expect(simSpy).toHaveBeenCalledTimes(1);
    expect(simSpy).toHaveBeenCalledWith("demo");

    // 401 interceptor clears session and redirects to /login
    const responseRejected = api.interceptors.response.handlers[0].rejected;
    await act(async () => {
      await expect(
        responseRejected({
          response: { status: 401, data: { detail: "expired" }, headers: {} },
        })
      ).rejects.toMatchObject({ status: 401 });
    });

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
    });
  });

  it("allows admin to create teams, navigate via Manage link, create innings, and register players", async () => {
    seedSession("admin");
    vi.spyOn(matchesService, "listMatches").mockResolvedValue({
      matches: SAMPLE_MATCHES,
      meta: { page: 1, page_size: 100, total: 2 },
    });
    vi.spyOn(adminService, "listAdminMatches").mockResolvedValue({
      matches: [{ ...SAMPLE_MATCHES[0], match_id: 1 }],
      meta: { page: 1, page_size: 100, total: 1 },
    });
    vi.spyOn(adminService, "listAdminTeams").mockResolvedValue({
      teams: [
        { id: 1, name: "Coastal Cyclones", short_name: "CCY" },
        { id: 2, name: "Desert Dynamos", short_name: "DDY" },
      ],
      total: 2,
    });
    const createTeamSpy = vi.spyOn(adminService, "createTeam").mockResolvedValueOnce({
      id: 7,
      name: "Mumbai Mavericks",
      short_name: "MMV",
    });

    const view1 = renderApp("/admin/matches?create=1");

    await waitFor(() => {
      expect(screen.getByRole("link", { name: "Manage" })).toHaveAttribute(
        "href",
        "/admin/matches/1"
      );
    });

    fireEvent.click(screen.getByRole("button", { name: "+ Create New Team" }));
    fireEvent.change(screen.getByLabelText("Team name"), {
      target: { value: "Mumbai Mavericks" },
    });
    fireEvent.change(screen.getByLabelText("Short code"), {
      target: { value: "mmv" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Team" }));

    await waitFor(() => {
      expect(createTeamSpy).toHaveBeenCalledWith({
        name: "Mumbai Mavericks",
        short_name: "MMV",
      });
    });
    expect(
      screen.getByText(/Team "Mumbai Mavericks" \(MMV, ID #7\) created\./i)
    ).toBeInTheDocument();
    view1.unmount();

    // Test Create Innings & Register New Player inside /admin/matches/1
    vi.spyOn(adminService, "getAdminMatch").mockResolvedValue(SAMPLE_MATCHES[0]);
    vi.spyOn(adminService, "listMatchSquad").mockResolvedValue({ squad: SAMPLE_SQUAD });
    vi.spyOn(matchesService, "listInnings").mockResolvedValue({ innings: [] });
    vi.spyOn(adminService, "listAdminPlayers").mockResolvedValue({ players: [], total: 0 });
    const createInningsSpy = vi
      .spyOn(adminService, "createInnings")
      .mockResolvedValueOnce({
        innings: 1,
        batting_team: SAMPLE_MATCHES[0].team_a,
        bowling_team: SAMPLE_MATCHES[0].team_b,
        target_runs: null,
        status: "in_progress",
      });
    const createPlayerSpy = vi
      .spyOn(adminService, "createPlayer")
      .mockResolvedValueOnce({
        id: 55,
        name: "Suryakumar Test",
        role: "batter",
        team_id: 1,
      });

    renderApp("/admin/matches/1");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Innings Setup" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Create Innings" }));
    await waitFor(() => {
      expect(createInningsSpy).toHaveBeenCalledWith(1, {
        batting_team_id: 1,
        bowling_team_id: 2,
        target_runs: null,
      });
    });

    fireEvent.click(screen.getByRole("button", { name: "+ Register New Player" }));
    fireEvent.change(screen.getByLabelText("Player name"), {
      target: { value: "Suryakumar Test" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Player" }));
    await waitFor(() => {
      expect(createPlayerSpy).toHaveBeenCalledWith({
        team_id: 1,
        name: "Suryakumar Test",
        role: "all_rounder",
      });
    });
    expect(screen.getByLabelText(/Player ID/i)).toHaveValue(55);
  });
});
