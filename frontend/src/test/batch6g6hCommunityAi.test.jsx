import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AppProviders from "../app/providers/AppProviders.jsx";
import MainLayout from "../layouts/MainLayout.jsx";
import MatchDetailPage from "../pages/MatchDetailPage.jsx";
import api from "../services/api.js";
import * as askService from "../services/api/askService.js";
import * as chatService from "../services/api/chatService.js";
import * as matchesService from "../services/api/matchesService.js";
import * as predictionsService from "../services/api/predictionsService.js";
import * as scoringService from "../services/api/scoringService.js";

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

const SCOREBOARD_DEMO = {
  match: "demo",
  innings: [
    {
      innings: 1,
      runs: 18,
      wickets: 0,
      legal_balls: 6,
      overs: "1.0",
      run_rate: 18.0,
      extras: { wides: 0, noballs: 0, byes: 0, leg_byes: 0, penalties: 0 },
      batters: [{ player_id: 101, name: "Aarav", runs: 12, balls_faced: 4, is_out: false }],
      bowlers: [{ player_id: 201, name: "Vikram", balls: 6, runs_conceded: 18 }],
    },
  ],
};

const BALL_6 = {
  event: "delivery",
  delivery: {
    sequence: 6,
    innings: 1,
    over: 1,
    delivery_number_in_over: 6,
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
};

function renderMatchCentre() {
  return render(
    <AppProviders>
      <MemoryRouter initialEntries={["/matches/demo"]}>
        <Routes>
          <Route element={<MainLayout />}>
            <Route
              path="/matches/:matchCode"
              element={
                <MatchDetailPage
                  wsImpl={FakeWebSocket}
                  wsApiBaseUrl="http://localhost:8000/api"
                />
              }
            />
            <Route path="/login" element={<div>Login View</div>} />
            <Route path="/signup" element={<div>Signup View</div>} />
            <Route path="/matches" element={<div>Matches View</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AppProviders>
  );
}

describe("Batch 6G + 6H — Fan Chat, AI Commentary & Ask Match", () => {
  beforeEach(() => {
    FakeWebSocket.instances = [];
    window.sessionStorage.clear();
    vi.spyOn(api, "get").mockImplementation((url) => {
      if (url === "/health") {
        return Promise.resolve({ data: { status: "ok" } });
      }
      return Promise.resolve({ data: {} });
    });
    vi.spyOn(scoringService, "getMatchScoreboard").mockResolvedValue(SCOREBOARD_DEMO);
    vi.spyOn(scoringService, "getMatchBalls").mockResolvedValue({ balls: [BALL_6] });
    vi.spyOn(matchesService, "listMatches").mockResolvedValue({
      matches: [MATCH_DEMO],
      meta: { page: 1, page_size: 100, total: 1 },
    });
    vi.spyOn(predictionsService, "getLeaderboard").mockResolvedValue({ entries: [] });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  it("loads chat chronologically, reconciles REST + WS without duplicates, and handles logged-out / admin roles", async () => {
    // Backend returns newest-first (id 2 before id 1)
    vi.spyOn(chatService, "getChatHistory").mockResolvedValue({
      messages: [
        {
          message_id: 2,
          match_id: "demo",
          user: "Priya",
          text: "What a six!",
          created_at: "2026-12-23T14:05:00Z",
        },
        {
          message_id: 1,
          match_id: "demo",
          user: "Asha",
          text: "Match started!",
          created_at: "2026-12-23T14:01:00Z",
        },
      ],
      meta: { page: 1, page_size: 50, total: 2 },
    });

    // Logged-out visitor sees chat history + login CTA (no send form)
    const loggedOut = renderMatchCentre();
    const chatRegion = await screen.findByRole("region", { name: /Fan Chat/i });
    const items = within(chatRegion).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("Match started!");
    expect(items[1]).toHaveTextContent("What a six!");
    expect(within(chatRegion).getByRole("link", { name: "Log in to chat" })).toBeInTheDocument();
    expect(within(chatRegion).queryByLabelText("Send a message")).not.toBeInTheDocument();
    loggedOut.unmount();

    // Admin cannot send fan messages
    seedSession("admin", 1, "Match Admin");
    const adminView = renderMatchCentre();
    const adminChat = await screen.findByRole("region", { name: /Fan Chat/i });
    await waitFor(() => {
      expect(
        within(adminChat).getByText(/Fan account required to post chat messages/i)
      ).toBeInTheDocument();
    });
    expect(within(adminChat).queryByLabelText("Send a message")).not.toBeInTheDocument();
    adminView.unmount();
  });

  it("allows fan to send message, validates empty/whitespace, prevents duplicate submits, and deduplicates WS echo", async () => {
    seedSession("fan", 7, "Ravi Fan");
    vi.spyOn(chatService, "getChatHistory").mockResolvedValueOnce({
      messages: [],
      meta: { page: 1, page_size: 50, total: 0 },
    });

    let resolveSend;
    const sendSpy = vi.spyOn(chatService, "sendChatMessage").mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveSend = resolve;
        })
    );

    renderMatchCentre();

    const chatRegion = await screen.findByRole("region", { name: /Fan Chat/i });
    await waitFor(() => {
      expect(within(chatRegion).getByText("No fan messages yet")).toBeInTheDocument();
    });

    const input = within(chatRegion).getByLabelText("Send a message");
    const sendBtn = within(chatRegion).getByRole("button", { name: /Send/i });

    // Empty / whitespace rejected client-side
    fireEvent.change(input, { target: { value: "   " } });
    fireEvent.click(sendBtn);
    expect(within(chatRegion).getByText("Please enter a message before sending.")).toBeInTheDocument();
    expect(sendSpy).not.toHaveBeenCalled();

    // Valid send + duplicate submit guard while pending
    fireEvent.change(input, { target: { value: "  Brilliant boundary!  " } });
    const form = input.closest("form");
    fireEvent.submit(form);
    fireEvent.submit(form);

    expect(within(chatRegion).getByText("Sending...")).toBeInTheDocument();
    expect(sendSpy).toHaveBeenCalledTimes(1);
    expect(sendSpy).toHaveBeenCalledWith("demo", { text: "Brilliant boundary!" });

    await act(async () => {
      resolveSend({
        message_id: 10,
        match_id: "demo",
        user: "Ravi Fan",
        text: "Brilliant boundary!",
        created_at: "2026-12-23T14:10:00Z",
      });
    });

    await waitFor(() => {
      expect(input).toHaveValue("");
    });
    expect(within(chatRegion).getAllByRole("listitem")).toHaveLength(1);

    // WebSocket echoes message id=10 -> must NOT duplicate; new id=11 appends
    const ws = FakeWebSocket.instances[0];
    act(() => {
      ws.emitOpen();
      ws.emitJson({
        type: "chat_message",
        match_id: "demo",
        message: {
          id: 10,
          user_id: 7,
          display_name: "Ravi Fan",
          text: "Brilliant boundary!",
          created_at: "2026-12-23T14:10:00Z",
        },
      });
      ws.emitJson({
        type: "chat_message",
        match_id: "demo",
        message: {
          id: 11,
          user_id: 8,
          display_name: "Kiran",
          text: "What a shot!",
          created_at: "2026-12-23T14:11:00Z",
        },
      });
    });

    const listItems = within(chatRegion).getAllByRole("listitem");
    expect(listItems).toHaveLength(2);
    expect(listItems[0]).toHaveTextContent("Brilliant boundary!");
    expect(listItems[1]).toHaveTextContent("What a shot!");
  });

  it("handles moderation 422, unavailable 503, rate-limit 429, and network failures while preserving input", async () => {
    seedSession("fan", 7, "Ravi Fan");
    vi.spyOn(chatService, "getChatHistory").mockResolvedValueOnce({
      messages: [],
      meta: { page: 1, page_size: 50, total: 0 },
    });

    const sendSpy = vi
      .spyOn(chatService, "sendChatMessage")
      .mockRejectedValueOnce({ status: 422, message: "blocked by moderation" })
      .mockRejectedValueOnce({ status: 503, message: "moderation down" })
      .mockRejectedValueOnce({ isNetworkError: true, message: "Network Error" })
      .mockRejectedValueOnce({ status: 429, retryAfterSeconds: 8, message: "too fast" });

    renderMatchCentre();
    const chatRegion = await screen.findByRole("region", { name: /Fan Chat/i });
    const input = await within(chatRegion).findByLabelText("Send a message");

    // 422 moderation rejection preserves typed message
    fireEvent.change(input, { target: { value: "Bad text" } });
    fireEvent.submit(input.closest("form"));
    await waitFor(() => {
      expect(
        within(chatRegion).getByText("This message cannot be sent. Please revise it.")
      ).toBeInTheDocument();
    });
    expect(input).toHaveValue("Bad text");

    // 503 moderation unavailable preserves typed message
    fireEvent.change(input, { target: { value: "Nice shot" } });
    fireEvent.submit(input.closest("form"));
    await waitFor(() => {
      expect(
        within(chatRegion).getByText(
          "Chat moderation is temporarily unavailable. Please try again."
        )
      ).toBeInTheDocument();
    });
    expect(input).toHaveValue("Nice shot");

    // Network failure preserves typed message
    fireEvent.submit(input.closest("form"));
    await waitFor(() => {
      expect(
        within(chatRegion).getByText(
          "Unable to send message right now. Check your connection and try again."
        )
      ).toBeInTheDocument();
    });
    expect(input).toHaveValue("Nice shot");

    // 429 rate limit shows wait feedback & countdown
    fireEvent.submit(input.closest("form"));
    await waitFor(() => {
      expect(
        within(chatRegion).getByText(
          "You're sending messages too quickly. Please wait a moment."
        )
      ).toBeInTheDocument();
    });
    expect(within(chatRegion).getByText("Wait 8s")).toBeInTheDocument();
    expect(input).toHaveValue("Nice shot");
    expect(sendSpy).toHaveBeenCalledTimes(4);
  });

  it("renders AI commentary chronologically, handles delayed/duplicate events, and isolates lastBallSeq", async () => {
    vi.useFakeTimers();
    vi.spyOn(chatService, "getChatHistory").mockResolvedValueOnce({
      messages: [],
      meta: { page: 1, page_size: 50, total: 0 },
    });

    renderMatchCentre();

    await act(async () => {
      await vi.runOnlyPendingTimersAsync();
    });

    const commentaryRegion = screen.getByRole("region", {
      name: /AI Ball-by-Ball Commentary/i,
    });
    expect(within(commentaryRegion).getByText("No AI commentary yet")).toBeInTheDocument();

    const ws1 = FakeWebSocket.instances[0];
    expect(ws1.url).toBe("ws://localhost:8000/ws?matchId=demo&since=6");

    act(() => {
      ws1.emitOpen();
      // Delayed seq 7 arrives first, then seq 4 arrives later, plus duplicate seq 7, plus chat_message
      ws1.emitJson({
        type: "ai_commentary",
        match_id: "demo",
        sequence_no: 7,
        text: "Driven cleanly through covers.",
        created_at: "2026-12-23T14:06:00Z",
      });
      ws1.emitJson({
        type: "ai_commentary",
        match_id: "demo",
        sequence_no: 4,
        text: "Sharp bouncer beaten for pace.",
        created_at: "2026-12-23T14:04:00Z",
      });
      ws1.emitJson({
        type: "ai_commentary",
        match_id: "demo",
        sequence_no: 7,
        text: "Duplicate ignored.",
        created_at: "2026-12-23T14:06:01Z",
      });
      ws1.emitJson({
        type: "chat_message",
        match_id: "demo",
        message: {
          id: 99,
          user_id: 2,
          display_name: "Dev",
          text: "Go Cyclones!",
          created_at: "2026-12-23T14:06:05Z",
        },
      });
    });

    const notes = within(commentaryRegion).getAllByRole("listitem");
    expect(notes).toHaveLength(2);
    expect(notes[0]).toHaveTextContent("Delivery Seq #4");
    expect(notes[0]).toHaveTextContent("Sharp bouncer beaten for pace.");
    expect(notes[1]).toHaveTextContent("Delivery Seq #7");
    expect(notes[1]).toHaveTextContent("Driven cleanly through covers.");

    // Simulate WS drop -> reconnect URL MUST still use since=6 (non-ball events never changed lastBallSeq!)
    act(() => {
      ws1.onclose({ code: 1006 });
      vi.advanceTimersByTime(700);
    });
    expect(FakeWebSocket.instances).toHaveLength(2);
    expect(FakeWebSocket.instances[1].url).toBe("ws://localhost:8000/ws?matchId=demo&since=6");
    // Chat & Ask Match remain usable while WS reconnects
    expect(screen.getByText(/Live chat updates are reconnecting/i)).toBeInTheDocument();
  });

  it("handles Ask Match validation, loading, duplicate prevention, answers, unsupported response, and error preservation", async () => {
    vi.spyOn(chatService, "getChatHistory").mockResolvedValueOnce({
      messages: [],
      meta: { page: 1, page_size: 50, total: 0 },
    });

    let resolveAsk;
    const askSpy = vi
      .spyOn(askService, "askMatch")
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveAsk = resolve;
          })
      )
      .mockResolvedValueOnce({
        answer:
          "That information is not available. I can only answer match questions about scores, current batters...",
      })
      .mockRejectedValueOnce({ isNetworkError: true, message: "Network Error" });

    renderMatchCentre();
    const askRegion = await screen.findByRole("region", { name: /Ask Match AI Assistant/i });
    const input = within(askRegion).getByLabelText("Ask about this match");

    // Empty question validation
    fireEvent.change(input, { target: { value: "   " } });
    fireEvent.submit(input.closest("form"));
    expect(
      within(askRegion).getByText("Please enter a question about this match.")
    ).toBeInTheDocument();
    expect(askSpy).not.toHaveBeenCalled();

    // Valid question + duplicate submit prevention + loading state
    fireEvent.change(input, { target: { value: "Who is batting?" } });
    fireEvent.submit(input.closest("form"));
    fireEvent.submit(input.closest("form"));

    expect(within(askRegion).getByText("Asking...")).toBeInTheDocument();
    expect(askSpy).toHaveBeenCalledTimes(1);
    expect(askSpy).toHaveBeenCalledWith("demo", { question: "Who is batting?" });

    await act(async () => {
      resolveAsk({ answer: "Aarav is batting on 12 off 4 balls." });
    });

    await waitFor(() => {
      expect(input).toHaveValue("");
    });
    expect(within(askRegion).getByText("Q: Who is batting?")).toBeInTheDocument();
    expect(within(askRegion).getByText("Aarav is batting on 12 off 4 balls.")).toBeInTheDocument();

    // Unsupported question answered cleanly
    fireEvent.change(input, { target: { value: "What is the weather tomorrow?" } });
    fireEvent.submit(input.closest("form"));
    await waitFor(() => {
      expect(
        within(askRegion).getByText(/That information is not available/i)
      ).toBeInTheDocument();
    });

    // Network error preserves typed question
    fireEvent.change(input, { target: { value: "Current run rate?" } });
    fireEvent.submit(input.closest("form"));
    await waitFor(() => {
      expect(within(askRegion).getByText("Unable to answer right now")).toBeInTheDocument();
    });
    expect(input).toHaveValue("Current run rate?");
  });

  it("attaches live ai_commentary onto matching delivery row and renders 3-highlight ai_innings_summary", async () => {
    vi.spyOn(chatService, "getChatHistory").mockResolvedValueOnce({
      messages: [],
      meta: { page: 1, page_size: 50, total: 0 },
    });

    renderMatchCentre();
    const ballSection = await screen.findByRole("region", {
      name: /Ball-by-Ball Commentary & Events/i,
    });

    const ws = FakeWebSocket.instances[0];
    expect(ws).toBeTruthy();

    act(() => {
      ws.emitOpen();
      ws.emitJson({
        type: "ai_commentary",
        match_id: "demo",
        sequence_no: 6,
        text: "Cracking cover drive through the gap!",
        created_at: "2026-12-23T14:05:00Z",
      });
      ws.emitJson({
        type: "ai_innings_summary",
        match_id: "demo",
        innings: 1,
        batting_team: "Coastal Cyclones",
        bowling_team: "Desert Dynamos",
        score: { runs: 18, wickets: 0, overs: "1.0", run_rate: 18.0 },
        highlights: [
          "Coastal Cyclones posted 18/0 in 1.0 overs.",
          "Aarav scored an unbeaten 12 off 4 deliveries.",
          "Vikram conceded 18 runs in the opening over.",
        ],
        created_at: "2026-12-23T14:06:00Z",
      });
    });

    expect(
      within(ballSection).getByText("Cracking cover drive through the gap!")
    ).toBeInTheDocument();

    const summaryBox = screen.getByLabelText("Innings AI summaries");
    expect(within(summaryBox).getByText(/Innings 1 Summary/)).toBeInTheDocument();
    expect(
      within(summaryBox).getByText("Coastal Cyclones posted 18/0 in 1.0 overs.")
    ).toBeInTheDocument();
    expect(
      within(summaryBox).getByText("Vikram conceded 18 runs in the opening over.")
    ).toBeInTheDocument();
  });
});
