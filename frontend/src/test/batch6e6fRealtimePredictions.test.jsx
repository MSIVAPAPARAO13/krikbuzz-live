import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AppProviders from "../app/providers/AppProviders.jsx";
import {
  computePredictionOpportunity,
  formatSettlementLabel,
  mergeBallStreamEvent,
} from "../features/matches/predictionUtils.js";
import MainLayout from "../layouts/MainLayout.jsx";
import MatchDetailPage from "../pages/MatchDetailPage.jsx";
import api from "../services/api.js";
import * as matchesService from "../services/api/matchesService.js";
import * as predictionsService from "../services/api/predictionsService.js";
import * as scoringService from "../services/api/scoringService.js";
import { MatchWebSocketClient, WS_STATUS } from "../services/websocket/matchSocket.js";

class FakeWebSocket {
  static instances = [];
  constructor(url) {
    this.url = url;
    this.readyState = 1;
    this.sent = [];
    this.onopen = null;
    this.onmessage = null;
    this.onerror = null;
    this.onclose = null;
    FakeWebSocket.instances.push(this);
  }
  send(data) {
    this.sent.push(data);
  }
  close(code = 1000) {
    this.readyState = 3;
    this.onclose?.({ code });
  }
  emitOpen() {
    this.onopen?.({});
  }
  emitJson(obj) {
    this.onmessage?.({ data: JSON.stringify(obj) });
  }
}

function makeJwtWithExp(expSeconds) {
  const header = btoa(JSON.stringify({ alg: "HS256", typ: "JWT" }));
  const payload = btoa(JSON.stringify({ sub: "7", exp: expSeconds }));
  return `${header}.${payload}.sig`;
}

function seedSession(role = "fan", id = 7, name = "Ravi Fan") {
  window.sessionStorage.setItem(
    "krikbuzz_auth_session",
    JSON.stringify({
      token: makeJwtWithExp(Math.floor(Date.now() / 1000) + 3600),
      user: { id, email: `${role}@example.com`, name, role },
    })
  );
}

const MATCH_DEMO = {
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
};

const MATCH_OTHER = {
  ...MATCH_DEMO,
  id: "other-match",
  team_a: { id: 3, name: "India", short_name: "IND" },
  team_b: { id: 4, name: "Australia", short_name: "AUS" },
};

const INITIAL_SCOREBOARD = {
  match: "demo",
  innings: [
    {
      innings: 1,
      runs: 14,
      wickets: 0,
      legal_balls: 6,
      overs: "1.0",
      run_rate: 14.0,
      extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 0, penalties: 0 },
      batters: [
        { player_id: 101, name: "Aarav", runs: 10, balls_faced: 4, is_out: false },
        { player_id: 102, name: "Rohan", runs: 4, balls_faced: 2, is_out: false },
      ],
      bowlers: [{ player_id: 201, name: "Vikram", balls: 6, runs_conceded: 14 }],
    },
  ],
};

const UPDATED_SCOREBOARD = {
  match: "demo",
  innings: [
    {
      ...INITIAL_SCOREBOARD.innings[0],
      runs: 20,
      legal_balls: 7,
      overs: "1.1",
      run_rate: 17.14,
    },
  ],
};

const BALL_SEQ_6 = {
  event: "delivery",
  delivery: {
    sequence: 6,
    innings: 1,
    over: 1,
    delivery_number_in_over: 6,
    batter_id: 101,
    non_striker_id: 102,
    bowler_id: 201,
    runs_batter: 2,
    extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 0 },
    total_runs: 2,
    wicket: null,
    commentary: null,
  },
  penalty: null,
};

function SwitchMatchButton() {
  const navigate = useNavigate();
  return (
    <button type="button" onClick={() => navigate("/matches/other-match")}>
      Switch Match
    </button>
  );
}

function renderMatchPage(initialPath = "/matches/demo") {
  return render(
    <AppProviders>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route element={<MainLayout />}>
            <Route
              path="/matches/:matchCode"
              element={
                <>
                  <SwitchMatchButton />
                  <MatchDetailPage
                    wsImpl={FakeWebSocket}
                    wsApiBaseUrl="http://localhost:8000/api"
                  />
                </>
              }
            />
            <Route path="/login" element={<div>Login Page</div>} />
            <Route path="/signup" element={<div>Signup Page</div>} />
            <Route path="/matches" element={<div>Matches Directory</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AppProviders>
  );
}

describe("Batch 6E/6F — WebSocket Client & Helpers Unit Tests", () => {
  beforeEach(() => {
    FakeWebSocket.instances = [];
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("handles out-of-order, unknown events, recoverable slow_consumer 1008 reconnect, and cleanup", () => {
    const balls = [];
    const errors = [];
    const client = new MatchWebSocketClient({
      matchCode: "demo",
      initialSince: 5,
      apiBaseUrl: "http://localhost:8000/api",
      WebSocketImpl: FakeWebSocket,
      baseReconnectDelayMs: 100,
      onBall: (b) => balls.push(b.seq),
      onError: (e) => errors.push(e),
    });

    client.connect();
    const ws1 = FakeWebSocket.instances[0];
    ws1.emitOpen();

    // Non-ball + unknown events do not advance lastBallSeq or crash
    ws1.emitJson({ type: "unknown_future_event", foo: "bar" });
    ws1.emitJson({ type: "prediction_settled", match_id: "demo", over: 1 });
    ws1.emitJson({ type: "leaderboard_update", match_id: "demo", entries: [] });
    expect(client.lastBallSeq).toBe(5);

    // Ball 7 arrives; stale out-of-order ball 6 is ignored; duplicate ball 7 is ignored
    ws1.emitJson({ type: "ball", seq: 7 });
    ws1.emitJson({ type: "ball", seq: 6 });
    ws1.emitJson({ type: "ball", seq: 7 });
    expect(balls).toEqual([7]);
    expect(client.lastBallSeq).toBe(7);

    // Recoverable slow_consumer error + close code 1008 triggers reconnect with since=7
    ws1.emitJson({
      type: "error",
      code: "slow_consumer",
      recoverable: true,
      detail: "client too slow; reconnect with last received seq",
    });
    ws1.close(1008);
    expect(client.status).toBe(WS_STATUS.RECONNECTING);

    vi.advanceTimersByTime(300);
    expect(FakeWebSocket.instances).toHaveLength(2);
    expect(FakeWebSocket.instances[1].url).toBe("ws://localhost:8000/ws?matchId=demo&since=7");

    // Replayed seq 8 recovers cleanly
    FakeWebSocket.instances[1].emitOpen();
    FakeWebSocket.instances[1].emitJson({ type: "ball", seq: 8 });
    expect(balls).toEqual([7, 8]);

    client.disconnect();
    expect(client.status).toBe(WS_STATUS.DISCONNECTED);
  });

  it("merges ball events in ascending sequence order without duplicates and derives prediction locking accurately", () => {
    const merged = mergeBallStreamEvent(
      [BALL_SEQ_6],
      {
        type: "ball",
        seq: 8,
        match_id: "demo",
        event: "delivery",
        delivery: { ...BALL_SEQ_6.delivery, sequence: 8, over: 2, delivery_number_in_over: 2 },
      }
    );
    const withOutOfOrder = mergeBallStreamEvent(merged, {
      type: "ball",
      seq: 7,
      match_id: "demo",
      event: "delivery",
      delivery: { ...BALL_SEQ_6.delivery, sequence: 7, over: 2, delivery_number_in_over: 1 },
    });
    const deduped = mergeBallStreamEvent(withOutOfOrder, {
      type: "ball",
      seq: 7,
      match_id: "demo",
      event: "delivery",
      delivery: { ...BALL_SEQ_6.delivery, sequence: 7, over: 2, delivery_number_in_over: 1 },
    });

    expect(deduped.map((e) => e.delivery.sequence)).toEqual([6, 7, 8]);

    // Over 2 not started -> targetOver is 2
    const oppOpen = computePredictionOpportunity({
      match: MATCH_DEMO,
      activeInnings: INITIAL_SCOREBOARD.innings[0],
      balls: [BALL_SEQ_6],
    });
    expect(oppOpen).toMatchObject({
      isMatchEligible: true,
      currentOver: 2,
      currentOverStarted: false,
      targetOver: 2,
    });

    // Over 2 has delivery -> over 2 locked, next eligible is 3
    const oppLocked = computePredictionOpportunity({
      match: MATCH_DEMO,
      activeInnings: INITIAL_SCOREBOARD.innings[0],
      balls: deduped,
    });
    expect(oppLocked).toMatchObject({
      isMatchEligible: true,
      currentOver: 2,
      currentOverStarted: true,
      targetOver: 3,
    });

    expect(formatSettlementLabel({ status: "scored", points: 10 })).toBe("Exact match (+10 pts)");
    expect(formatSettlementLabel({ status: "scored", points: 3 })).toBe("Adjacent bucket (+3 pts)");
    expect(formatSettlementLabel({ status: "scored", points: 0 })).toBe("No match (0 pts)");
  });
});

describe("Batch 6E/6F — Integrated Match Centre (WebSocket, Predictions & Leaderboard)", () => {
  beforeEach(() => {
    FakeWebSocket.instances = [];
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

  it("shows login/signup CTA to logged-out visitors and blocks admins from submitting predictions", async () => {
    vi.spyOn(scoringService, "getMatchScoreboard").mockResolvedValue(INITIAL_SCOREBOARD);
    vi.spyOn(scoringService, "getMatchBalls").mockResolvedValue({ balls: [BALL_SEQ_6] });
    vi.spyOn(matchesService, "listMatches").mockResolvedValue({
      matches: [MATCH_DEMO],
      meta: { page: 1, page_size: 100, total: 1 },
    });
    vi.spyOn(predictionsService, "getLeaderboard").mockResolvedValue({ entries: [] });

    // Logged-out visitor
    const loggedOut = renderMatchPage("/matches/demo");
    const predictionsRegion = await screen.findByRole("region", {
      name: /Over Predictions/i,
    });
    expect(
      within(predictionsRegion).getByRole("link", { name: "Log in to predict" })
    ).toHaveAttribute("href", "/login");
    expect(
      within(predictionsRegion).getByRole("link", { name: "Sign up" })
    ).toHaveAttribute("href", "/signup");
    expect(screen.getByText("No scored predictions yet")).toBeInTheDocument();
    loggedOut.unmount();

    // Admin cannot submit fan prediction
    seedSession("admin", 1, "Admin User");
    renderMatchPage("/matches/demo");
    await waitFor(() => {
      expect(
        screen.getByText(/Fan account required to submit over predictions/i)
      ).toBeInTheDocument();
    });
    expect(
      screen.queryByRole("button", { name: /Submit prediction/i })
    ).not.toBeInTheDocument();
  });

  it("allows fan prediction submission, prevents duplicate submits, handles settlement & leaderboard WS updates, and updates live ball feed", async () => {
    seedSession("fan", 7, "Ravi Fan");

    const sbSpy = vi
      .spyOn(scoringService, "getMatchScoreboard")
      .mockResolvedValueOnce(INITIAL_SCOREBOARD)
      .mockResolvedValueOnce(UPDATED_SCOREBOARD);
    vi.spyOn(scoringService, "getMatchBalls").mockResolvedValueOnce({ balls: [BALL_SEQ_6] });
    vi.spyOn(matchesService, "listMatches").mockResolvedValue({
      matches: [MATCH_DEMO],
      meta: { page: 1, page_size: 100, total: 1 },
    });
    vi.spyOn(predictionsService, "getLeaderboard").mockResolvedValueOnce({
      entries: [
        {
          rank: 1,
          user_id: 99,
          display_name: "Priya",
          points: 10,
          exact_hits: 1,
          adjacent_hits: 0,
          total_predictions: 1,
        },
        {
          rank: 2,
          user_id: 7,
          display_name: "Ravi Fan",
          points: 3,
          exact_hits: 0,
          adjacent_hits: 1,
          total_predictions: 1,
        },
      ],
    });

    let resolveSubmit;
    const submitSpy = vi
      .spyOn(predictionsService, "submitPrediction")
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveSubmit = resolve;
          })
      );

    renderMatchPage("/matches/demo");

    await waitFor(() => {
      expect(screen.getByText("14/0")).toBeInTheDocument();
    });

    // Leaderboard highlights current user
    expect(screen.getByText("Priya")).toBeInTheDocument();
    expect(screen.getByText("You")).toBeInTheDocument();
    expect(screen.getByText("You").closest("tr")).toHaveClass("kb-leaderboard-self");

    // WebSocket connects with since=6
    expect(FakeWebSocket.instances).toHaveLength(1);
    const ws = FakeWebSocket.instances[0];
    expect(ws.url).toBe("ws://localhost:8000/ws?matchId=demo&since=6");
    expect(screen.getByText("Connecting")).toBeInTheDocument();

    act(() => {
      ws.emitOpen();
    });
    expect(screen.getByText("Connected")).toBeInTheDocument();

    // Select 6-10 bucket & submit (loading + duplicate submit prevented)
    fireEvent.click(screen.getByRole("button", { name: /6–10 runs/i }));
    const form = screen.getByRole("button", { name: /Submit prediction for Over 2/i }).closest("form");
    fireEvent.submit(form);
    fireEvent.submit(form);
    expect(screen.getByText("Submitting prediction...")).toBeInTheDocument();
    expect(submitSpy).toHaveBeenCalledTimes(1);
    expect(submitSpy).toHaveBeenCalledWith("demo", {
      innings: 1,
      over: 2,
      bucket: "6-10",
    });

    await act(async () => {
      resolveSubmit({
        innings: 1,
        over: 2,
        bucket: "6-10",
        status: "open",
        points: 0,
        actual_bucket: null,
      });
    });

    await waitFor(() => {
      expect(
        screen.getByText(/Prediction locked in for Innings 1, Over 2: 6-10 runs/i)
      ).toBeInTheDocument();
    });

    // Live ball seq=7 arrives -> Over 2 becomes locked, ball appears, scoreboard refreshes
    await act(async () => {
      ws.emitJson({
        type: "ball",
        seq: 7,
        match_id: "demo",
        innings: 1,
        over: 2,
        event: "delivery",
        delivery: {
          sequence: 7,
          innings: 1,
          over: 2,
          delivery_number_in_over: 1,
          batter_id: 101,
          non_striker_id: 102,
          bowler_id: 201,
          runs_batter: 6,
          extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 0 },
          total_runs: 6,
          wicket: null,
          commentary: "Massive strike over cover!",
        },
      });
    });

    await waitFor(() => {
      expect(screen.getByText("20/0")).toBeInTheDocument();
    });
    expect(sbSpy).toHaveBeenCalledTimes(2);
    expect(screen.getByText(/Massive strike over cover!/)).toBeInTheDocument();
    expect(screen.getByText(/Over 2 is locked/i)).toBeInTheDocument();

    // Settlement + Leaderboard update WebSocket events (including duplicate settlement ignored)
    act(() => {
      const settlementMsg = {
        type: "prediction_settled",
        match_id: "demo",
        innings: 1,
        over: 2,
        actual_runs: 8,
        actual_bucket: "6-10",
        settled_count: 2,
        results: [
          {
            user_id: 7,
            bucket: "6-10",
            actual_bucket: "6-10",
            points: 10,
            status: "scored",
          },
        ],
      };
      ws.emitJson(settlementMsg);
      ws.emitJson(settlementMsg); // duplicate ignored
      ws.emitJson({
        type: "leaderboard_update",
        match_id: "demo",
        innings: 1,
        over: 2,
        entries: [
          {
            rank: 1,
            user_id: 7,
            display_name: "Ravi Fan",
            points: 13,
            exact_hits: 1,
            adjacent_hits: 1,
            total_predictions: 2,
          },
          {
            rank: 2,
            user_id: 99,
            display_name: "Priya",
            points: 10,
            exact_hits: 1,
            adjacent_hits: 0,
            total_predictions: 1,
          },
        ],
      });
    });

    expect(screen.getAllByText(/Exact match \(\+10 pts\)/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Updated after Innings 1, Over 2")).toBeInTheDocument();
    expect(screen.getByText("13")).toBeInTheDocument();
  });

  it("handles prediction API errors (422 locked) and leaderboard fetch error/retry", async () => {
    seedSession("fan", 7, "Ravi Fan");

    vi.spyOn(scoringService, "getMatchScoreboard").mockResolvedValue(INITIAL_SCOREBOARD);
    vi.spyOn(scoringService, "getMatchBalls").mockResolvedValue({ balls: [BALL_SEQ_6] });
    vi.spyOn(matchesService, "listMatches").mockResolvedValue({
      matches: [MATCH_DEMO],
      meta: { page: 1, page_size: 100, total: 1 },
    });

    const lbSpy = vi
      .spyOn(predictionsService, "getLeaderboard")
      .mockRejectedValueOnce({ message: "Leaderboard temporarily unavailable." })
      .mockResolvedValueOnce({ entries: [] });

    vi.spyOn(predictionsService, "submitPrediction").mockRejectedValueOnce({
      status: 422,
      message: "over 2 has already started",
    });

    renderMatchPage("/matches/demo");

    await waitFor(() => {
      expect(screen.getByText("Could not load leaderboard")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(screen.getByText("No scored predictions yet")).toBeInTheDocument();
    });
    expect(lbSpy).toHaveBeenCalledTimes(2);

    fireEvent.click(screen.getByRole("button", { name: /0–5 runs/i }));
    fireEvent.click(screen.getByRole("button", { name: /Submit prediction for Over 2/i }));

    await waitFor(() => {
      expect(screen.getByText("over 2 has already started")).toBeInTheDocument();
    });
  });

  it("disconnects old match WebSocket and connects new one when matchCode changes", async () => {
    vi.spyOn(scoringService, "getMatchScoreboard").mockResolvedValue(INITIAL_SCOREBOARD);
    vi.spyOn(scoringService, "getMatchBalls").mockResolvedValue({ balls: [BALL_SEQ_6] });
    vi.spyOn(matchesService, "listMatches").mockResolvedValue({
      matches: [MATCH_DEMO, MATCH_OTHER],
      meta: { page: 1, page_size: 100, total: 2 },
    });
    vi.spyOn(predictionsService, "getLeaderboard").mockResolvedValue({ entries: [] });

    const { unmount } = renderMatchPage("/matches/demo");

    await waitFor(() => {
      expect(FakeWebSocket.instances).toHaveLength(1);
    });
    const wsDemo = FakeWebSocket.instances[0];
    expect(wsDemo.url).toContain("matchId=demo");

    fireEvent.click(screen.getByRole("button", { name: "Switch Match" }));

    await waitFor(() => {
      expect(FakeWebSocket.instances).toHaveLength(2);
    });
    expect(wsDemo.readyState).toBe(3); // Closed cleanly
    expect(FakeWebSocket.instances[1].url).toContain("matchId=other-match");

    unmount();
    expect(FakeWebSocket.instances[1].readyState).toBe(3);
  });

  it("hydrates existing fan predictions on reload and recovers cleanly from 409 duplicate submit", async () => {
    seedSession("fan", 7, "Ravi Fan");

    vi.spyOn(scoringService, "getMatchScoreboard").mockResolvedValue(INITIAL_SCOREBOARD);
    vi.spyOn(scoringService, "getMatchBalls").mockResolvedValue({ balls: [BALL_SEQ_6] });
    vi.spyOn(matchesService, "listMatches").mockResolvedValue({
      matches: [MATCH_DEMO],
      meta: { page: 1, page_size: 100, total: 1 },
    });
    vi.spyOn(predictionsService, "getLeaderboard").mockResolvedValue({ entries: [] });

    // First load: getMyPredictions already has Innings 1 Over 2 locked in from earlier session
    const myPredSpy = vi
      .spyOn(predictionsService, "getMyPredictions")
      .mockResolvedValueOnce({
        predictions: [
          {
            innings: 1,
            over: 2,
            bucket: "11+",
            status: "open",
            points: 0,
            actual_bucket: null,
          },
        ],
      });

    const firstRender = renderMatchPage("/matches/demo");

    await waitFor(() => {
      expect(
        screen.getByText(/Prediction locked in for Innings 1, Over 2: 11\+ runs/i)
      ).toBeInTheDocument();
    });
    expect(myPredSpy).toHaveBeenCalledWith("demo");
    expect(
      screen.queryByRole("button", { name: /Submit prediction for Over 2/i })
    ).not.toBeInTheDocument();
    firstRender.unmount();

    // Second scenario: two-tab 409 conflict auto-hydrates instead of sticking on error
    vi.spyOn(predictionsService, "getMyPredictions")
      .mockResolvedValueOnce({ predictions: [] })
      .mockResolvedValueOnce({
        predictions: [
          {
            innings: 1,
            over: 2,
            bucket: "6-10",
            status: "open",
            points: 0,
            actual_bucket: null,
          },
        ],
      });
    vi.spyOn(predictionsService, "submitPrediction").mockRejectedValueOnce({
      status: 409,
      message: "you have already submitted a prediction for this over",
    });

    renderMatchPage("/matches/demo");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Submit prediction for Over 2/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /6–10 runs/i }));
    fireEvent.click(screen.getByRole("button", { name: /Submit prediction for Over 2/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/Prediction locked in for Innings 1, Over 2: 6-10 runs/i)
      ).toBeInTheDocument();
    });
    expect(screen.queryByText(/Prediction unavailable/i)).not.toBeInTheDocument();
  });
});
