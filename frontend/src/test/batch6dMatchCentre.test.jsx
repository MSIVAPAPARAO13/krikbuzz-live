import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AppProviders from "../app/providers/AppProviders.jsx";
import MainLayout from "../layouts/MainLayout.jsx";
import MatchDetailPage from "../pages/MatchDetailPage.jsx";
import api from "../services/api.js";
import * as matchesService from "../services/api/matchesService.js";
import * as scoringService from "../services/api/scoringService.js";
import {
  computeEconomyRate,
  computeStrikeRate,
  formatOversFromBalls,
  selectDefaultInningsNo,
} from "../features/matches/matchCenterUtils.js";

const LIVE_MATCH = {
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
};

const TWO_INNINGS_SCOREBOARD = {
  match: "demo",
  innings: [
    {
      innings: 1,
      runs: 162,
      wickets: 5,
      legal_balls: 120,
      overs: "20.0",
      run_rate: 8.1,
      extras: { wides: 4, noballs: 1, byes: 2, leg_byes: 3, penalties: 5 },
      batters: [
        { player_id: 101, name: "Aarav Mehta", runs: 64, balls_faced: 40, is_out: true },
        { player_id: 102, name: "Rohan Verma", runs: 32, balls_faced: 25, is_out: false },
      ],
      bowlers: [
        { player_id: 201, name: "Vikram Nair", balls: 24, runs_conceded: 30 },
      ],
    },
    {
      innings: 2,
      runs: 94,
      wickets: 2,
      legal_balls: 63,
      overs: "10.3",
      run_rate: 8.95,
      extras: { wides: 2, noballs: 1, byes: 1, leg_byes: 0, penalties: 0 },
      batters: [
        { player_id: 202, name: "Karan Gill", runs: 48, balls_faced: 30, is_out: false },
        { player_id: 203, name: "Siddharth Rao", runs: 30, balls_faced: 22, is_out: true },
      ],
      bowlers: [
        { player_id: 103, name: "Harsh Patel", balls: 15, runs_conceded: 19 },
      ],
    },
  ],
};

const SAMPLE_BALLS = [
  {
    event: "delivery",
    delivery: {
      sequence: 1,
      innings: 1,
      over: 1,
      delivery_number_in_over: 1,
      batter_id: 101,
      non_striker_id: 102,
      bowler_id: 201,
      runs_batter: 0,
      extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 0 },
      total_runs: 0,
      wicket: null,
      commentary: "Good length outside off, left alone.",
    },
    penalty: null,
  },
  {
    event: "delivery",
    delivery: {
      sequence: 2,
      innings: 1,
      over: 1,
      delivery_number_in_over: 2,
      batter_id: 101,
      non_striker_id: 102,
      bowler_id: 201,
      runs_batter: 4,
      extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 0 },
      total_runs: 4,
      wicket: null,
      commentary: null,
    },
    penalty: null,
  },
  {
    event: "penalty",
    delivery: null,
    penalty: {
      sequence: 3,
      innings: 1,
      over: 1,
      penalty_runs: 5,
      scoring_team_id: 1,
      scoring_team_name: null,
    },
  },
  {
    event: "delivery",
    delivery: {
      sequence: 10,
      innings: 2,
      over: 1,
      delivery_number_in_over: 1,
      batter_id: 202,
      non_striker_id: 203,
      bowler_id: 103,
      runs_batter: 0,
      extras: { wides: 1, noballs: 0, byes: 0, leg_byes: 0 },
      total_runs: 1,
      wicket: null,
      commentary: null,
    },
    penalty: null,
  },
  {
    event: "delivery",
    delivery: {
      sequence: 11,
      innings: 2,
      over: 1,
      delivery_number_in_over: 2,
      batter_id: 202,
      non_striker_id: 203,
      bowler_id: 103,
      runs_batter: 6,
      extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 0 },
      total_runs: 6,
      wicket: null,
      commentary: "Launched high over long-on!",
    },
    penalty: null,
  },
  {
    event: "delivery",
    delivery: {
      sequence: 12,
      innings: 2,
      over: 1,
      delivery_number_in_over: 3,
      batter_id: 203,
      non_striker_id: 202,
      bowler_id: 103,
      runs_batter: 0,
      extras: { wides: 0, noballs: 1, byes: 1, leg_byes: 0 },
      total_runs: 2,
      wicket: null,
      commentary: null,
    },
    penalty: null,
  },
  {
    event: "delivery",
    delivery: {
      sequence: 13,
      innings: 2,
      over: 1,
      delivery_number_in_over: 4,
      batter_id: 203,
      non_striker_id: 202,
      bowler_id: 103,
      runs_batter: 0,
      extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 1 },
      total_runs: 1,
      wicket: null,
      commentary: null,
    },
    penalty: null,
  },
  {
    event: "delivery",
    delivery: {
      sequence: 14,
      innings: 2,
      over: 1,
      delivery_number_in_over: 5,
      batter_id: 203,
      non_striker_id: 202,
      bowler_id: 103,
      runs_batter: 0,
      extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 0 },
      total_runs: 0,
      wicket: { type: "bowled", player_out_id: 203, fielder_id: null },
      commentary: null,
    },
    penalty: null,
  },
  {
    event: "delivery",
    delivery: {
      sequence: 15,
      innings: 2,
      over: 2,
      delivery_number_in_over: 1,
      batter_id: 202,
      non_striker_id: 204,
      bowler_id: 103,
      runs_batter: 0,
      extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 0 },
      total_runs: 0,
      wicket: { type: "retired_hurt", player_out_id: 202, fielder_id: null },
      commentary: null,
    },
    penalty: null,
  },
];

function renderMatchCentre(matchCode = "demo") {
  return render(
    <AppProviders>
      <MemoryRouter initialEntries={[`/matches/${matchCode}`]}>
        <Routes>
          <Route element={<MainLayout />}>
            <Route path="/matches" element={<div>Matches List Stub</div>} />
            <Route path="/matches/:matchCode" element={<MatchDetailPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AppProviders>
  );
}

describe("Batch 6D — Match Centre & Cricket Scoreboard", () => {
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

  it("computes cricket overs, strike rate, economy rate, and default innings selection accurately", () => {
    expect(formatOversFromBalls(0)).toBe("0.0");
    expect(formatOversFromBalls(63)).toBe("10.3");
    expect(formatOversFromBalls(15)).toBe("2.3");
    expect(computeStrikeRate(64, 40)).toBe("160.0");
    expect(computeStrikeRate(0, 0)).toBe("0.0");
    expect(computeEconomyRate(19, 15)).toBe("7.60");
    expect(computeEconomyRate(0, 0)).toBe("0.00");
    expect(
      selectDefaultInningsNo([
        { innings: 1, runs: 0, legal_balls: 0, batters: [], bowlers: [] },
        { innings: 2, runs: 0, legal_balls: 0, batters: [], bowlers: [] },
      ])
    ).toBe(1);
    expect(selectDefaultInningsNo(TWO_INNINGS_SCOREBOARD.innings)).toBe(2);
  });

  it("renders match header, live scoreboard, batting/bowling tables, innings tabs, and ball-by-ball using external_code", async () => {
    const sbSpy = vi
      .spyOn(scoringService, "getMatchScoreboard")
      .mockResolvedValueOnce(TWO_INNINGS_SCOREBOARD);
    const ballsSpy = vi
      .spyOn(scoringService, "getMatchBalls")
      .mockResolvedValueOnce({ balls: SAMPLE_BALLS });
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: [LIVE_MATCH],
      meta: { page: 1, page_size: 100, total: 1 },
    });

    renderMatchCentre("demo");

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { level: 1, name: "Coastal Cyclones vs Desert Dynamos" })
      ).toBeInTheDocument();
    });

    expect(sbSpy).toHaveBeenCalledWith("demo");
    expect(ballsSpy).toHaveBeenCalledWith("demo", { since: 0 });

    // Header metadata
    expect(screen.getByText(/Wankhede Stadium, Mumbai/)).toBeInTheDocument();
    expect(
      screen.getByText(/Coastal Cyclones won the toss and elected to bat/i)
    ).toBeInTheDocument();
    expect(screen.getByText("Live")).toBeInTheDocument();

    // Defaults to Innings 2 (latest innings)
    expect(screen.getByText("94/2")).toBeInTheDocument();
    expect(screen.getByText("(10.3 ov)")).toBeInTheDocument();
    expect(screen.getByText("8.95")).toBeInTheDocument();
    expect(screen.getByText("4 total")).toBeInTheDocument();

    // Batting scorecard & Bowling figures (Innings 2)
    expect(screen.getByText("Karan Gill")).toBeInTheDocument();
    expect(screen.getByText("160.0")).toBeInTheDocument(); // 48 / 30 * 100
    expect(screen.getByText("Harsh Patel")).toBeInTheDocument();
    expect(screen.getByText("2.3")).toBeInTheDocument(); // 15 legal balls -> 2.3 overs
    expect(screen.getByText("7.60")).toBeInTheDocument();

    // Ball-by-ball Innings 2 events (wides, six, noball+byes, leg-byes, wicket, retired hurt)
    expect(screen.getAllByText(/Launched high over long-on!/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Wd")).toBeInTheDocument();
    expect(screen.getByText("Nb")).toBeInTheDocument();
    expect(screen.getByText("1Lb")).toBeInTheDocument();
    expect(screen.getByText("W")).toBeInTheDocument();
    expect(screen.getByText("RH")).toBeInTheDocument();

    // Switch to Innings 1 tab
    const inn1Tab = screen.getByRole("tab", { name: /Innings 1 \(162\/5\)/i });
    fireEvent.click(inn1Tab);
    expect(inn1Tab).toHaveAttribute("aria-selected", "true");

    expect(screen.getByText("162/5")).toBeInTheDocument();
    expect(screen.getByText("(20.0 ov)")).toBeInTheDocument();
    expect(screen.getByText("Aarav Mehta")).toBeInTheDocument();
    expect(screen.getByText("Vikram Nair")).toBeInTheDocument();
    expect(screen.getByText("4.0")).toBeInTheDocument();

    // Innings 1 ball-by-ball includes dot, 4, and standalone penalty
    expect(screen.getAllByText("Good length outside off, left alone.").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("+5P")).toBeInTheDocument();
    expect(
      screen.getByText(/Penalty: 5 runs awarded to Coastal Cyclones \(CCY\)/)
    ).toBeInTheDocument();

    await waitFor(() => {
      expect(document.title).toContain("CCY vs DDY");
    });
  });

  it("handles loading, API errors, retry recovery, and manual refresh", async () => {
    let rejectFirst;
    const sbSpy = vi
      .spyOn(scoringService, "getMatchScoreboard")
      .mockImplementationOnce(
        () =>
          new Promise((_, reject) => {
            rejectFirst = reject;
          })
      )
      .mockResolvedValue({
        match: "demo",
        innings: [TWO_INNINGS_SCOREBOARD.innings[0]],
      });
    vi.spyOn(scoringService, "getMatchBalls").mockResolvedValue({ balls: [] });
    vi.spyOn(matchesService, "listMatches").mockResolvedValue({
      matches: [LIVE_MATCH],
      meta: { page: 1, page_size: 100, total: 1 },
    });

    renderMatchCentre("demo");

    expect(screen.getByText("Loading match centre...")).toBeInTheDocument();
    rejectFirst({ message: "Temporary server failure." });

    await waitFor(() => {
      expect(screen.getByText("Could not load match")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    await waitFor(() => {
      expect(screen.getByText("162/5")).toBeInTheDocument();
    });

    fireEvent.click(
      screen.getByRole("button", { name: /refresh match scoreboard and deliveries/i })
    );
    await waitFor(() => {
      expect(sbSpy).toHaveBeenCalledTimes(3);
    });
  });

  it("renders dedicated 404 Not Found view when match does not exist", async () => {
    vi.spyOn(scoringService, "getMatchScoreboard").mockRejectedValueOnce({
      status: 404,
      message: "match not found",
    });
    vi.spyOn(scoringService, "getMatchBalls").mockRejectedValueOnce({
      status: 404,
      message: "match not found",
    });
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: [],
      meta: { page: 1, page_size: 100, total: 0 },
    });

    renderMatchCentre("unknown-code");

    await waitFor(() => {
      expect(screen.getByText("Match not found")).toBeInTheDocument();
    });
    expect(screen.getByRole("link", { name: "Browse Matches" })).toHaveAttribute(
      "href",
      "/matches"
    );
  });

  it("handles scheduled, completed, and abandoned match statuses without fabricating data", async () => {
    // 1) Scheduled match (past start_at must still render Scheduled, not Live, and hide fake 0/0 scoreboard)
    const scheduledMatch = {
      ...LIVE_MATCH,
      id: "sched-1",
      status: "scheduled",
      start_at: "2020-01-01T10:00:00Z",
      toss_winner: null,
      toss_decision: null,
    };
    const zeroScoreboard = {
      match: "sched-1",
      innings: [
        {
          innings: 1,
          runs: 0,
          wickets: 0,
          legal_balls: 0,
          overs: "0.0",
          run_rate: 0,
          extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 0, penalties: 0 },
          batters: [],
          bowlers: [],
        },
      ],
    };

    vi.spyOn(scoringService, "getMatchScoreboard").mockResolvedValueOnce(zeroScoreboard);
    vi.spyOn(scoringService, "getMatchBalls").mockResolvedValueOnce({ balls: [] });
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: [scheduledMatch],
      meta: { page: 1, page_size: 100, total: 1 },
    });

    const firstRender = renderMatchCentre("sched-1");
    await waitFor(() => {
      expect(screen.getByText("Scheduled")).toBeInTheDocument();
    });
    expect(screen.getByText(/Match is scheduled/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Scorecard statistics will populate automatically/i)
    ).toBeInTheDocument();
    expect(screen.queryByText("Live")).not.toBeInTheDocument();
    firstRender.unmount();

    // 2) Completed match with optional fields omitted
    const completedMatch = {
      id: "comp-1",
      format: "ODI",
      status: "completed",
      team_a: { id: 1, name: "India", short_name: "IND" },
      team_b: { id: 2, name: "Australia", short_name: "AUS" },
      venue: null,
      start_at: null,
      overs_limit: 50,
      toss_winner: null,
      toss_decision: null,
      winner: { id: 1, name: "India", short_name: "IND" },
      result_summary: "India won by 24 runs",
    };
    vi.spyOn(scoringService, "getMatchScoreboard").mockResolvedValueOnce({
      match: "comp-1",
      innings: [
        {
          innings: 1,
          runs: 280,
          wickets: 7,
          legal_balls: 300,
          overs: "50.0",
          run_rate: 5.6,
          extras: { wides: 5, noballs: 0, byes: 0, leg_byes: 2, penalties: 0 },
          batters: [{ player_id: 1, name: null, runs: 88, balls_faced: 95, is_out: true }],
          bowlers: [{ player_id: 2, name: null, balls: 60, runs_conceded: 52 }],
        },
      ],
    });
    vi.spyOn(scoringService, "getMatchBalls").mockResolvedValueOnce({ balls: [] });
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: [completedMatch],
      meta: { page: 1, page_size: 100, total: 1 },
    });

    const secondRender = renderMatchCentre("comp-1");
    await waitFor(() => {
      expect(screen.getByText("Completed")).toBeInTheDocument();
    });
    expect(screen.getByText("India won by 24 runs")).toBeInTheDocument();
    expect(screen.getByText("Player #1")).toBeInTheDocument();
    expect(screen.getByText("Player #2")).toBeInTheDocument();
    secondRender.unmount();

    // 3) Abandoned match
    const abandonedMatch = {
      ...completedMatch,
      id: "aban-1",
      status: "abandoned",
      winner: null,
      result_summary: null,
    };
    vi.spyOn(scoringService, "getMatchScoreboard").mockResolvedValueOnce({
      match: "aban-1",
      innings: [zeroScoreboard.innings[0]],
    });
    vi.spyOn(scoringService, "getMatchBalls").mockResolvedValueOnce({ balls: [] });
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: [abandonedMatch],
      meta: { page: 1, page_size: 100, total: 1 },
    });

    renderMatchCentre("aban-1");
    await waitFor(() => {
      expect(screen.getByText("Abandoned")).toBeInTheDocument();
    });
    expect(screen.getByText("This match was abandoned.")).toBeInTheDocument();
  });

  it("renders optional batting and bowling fields only when supplied and enforces responsive table structure", async () => {
    vi.spyOn(scoringService, "getMatchScoreboard").mockResolvedValueOnce({
      match: "opt-1",
      innings: [
        {
          innings: 1,
          runs: 45,
          wickets: 1,
          legal_balls: 30,
          overs: "5.0",
          run_rate: 9.0,
          extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 0, penalties: 0 },
          batters: [
            {
              player_id: 1,
              name: "Striker A",
              runs: 26,
              balls_faced: 14,
              is_out: false,
              is_striker: true,
              fours: 3,
              sixes: 2,
            },
          ],
          bowlers: [
            {
              player_id: 2,
              name: "Bowler B",
              balls: 18,
              runs_conceded: 21,
              maidens: 1,
              wickets: 1,
              wides: 2,
              noballs: 0,
            },
          ],
        },
      ],
    });
    vi.spyOn(scoringService, "getMatchBalls").mockResolvedValueOnce({ balls: [] });
    vi.spyOn(matchesService, "listMatches").mockResolvedValueOnce({
      matches: [{ ...LIVE_MATCH, id: "opt-1" }],
      meta: { page: 1, page_size: 100, total: 1 },
    });

    const { container } = renderMatchCentre("opt-1");

    await waitFor(() => {
      expect(screen.getByText("Striker A *")).toBeInTheDocument();
    });
    expect(screen.getByRole("columnheader", { name: "4s" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "6s" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "M" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "W" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Wd/Nb" })).toBeInTheDocument();
    expect(screen.getByText("2/0")).toBeInTheDocument();
    expect(container.querySelectorAll(".table-responsive").length).toBe(2);
  });
});
