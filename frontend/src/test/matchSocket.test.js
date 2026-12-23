import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buildWebSocketUrl } from "../config/env.js";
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

describe("WebSocket foundation", () => {
  beforeEach(() => {
    FakeWebSocket.instances = [];
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("constructs ws:// locally and wss:// for HTTPS origins", () => {
    expect(buildWebSocketUrl("demo", 0, "http://localhost:8000/api")).toBe(
      "ws://localhost:8000/ws?matchId=demo&since=0"
    );
    expect(buildWebSocketUrl("demo", 42, "https://api.krikbuzz.live/api")).toBe(
      "wss://api.krikbuzz.live/ws?matchId=demo&since=42"
    );
    expect(() => buildWebSocketUrl("")).toThrow();
  });

  it("tracks lastBallSeq independently, deduplicates balls, and reconnects with last seq", () => {
    const balls = [];
    const chats = [];
    const commentary = [];
    const statuses = [];
    const errors = [];

    const client = new MatchWebSocketClient({
      matchCode: "demo",
      initialSince: 10,
      apiBaseUrl: "http://localhost:8000/api",
      WebSocketImpl: FakeWebSocket,
      baseReconnectDelayMs: 200,
      onStatusChange: (s) => statuses.push(s),
      onBall: (b) => balls.push(b.seq),
      onChatMessage: (c) => chats.push(c),
      onCommentary: (m) => commentary.push(m),
      onError: (e) => errors.push(e),
    });

    client.connect();
    const ws1 = FakeWebSocket.instances[0];
    expect(ws1.url).toBe("ws://localhost:8000/ws?matchId=demo&since=10");
    ws1.emitOpen();
    expect(client.status).toBe(WS_STATUS.CONNECTED);

    // Ball seq=11 updates lastBallSeq; duplicate seq=11 ignored
    ws1.emitJson({ type: "ball", seq: 11, match_id: "demo", innings: 1, over: 2 });
    ws1.emitJson({ type: "ball", seq: 11, match_id: "demo", innings: 1, over: 2 });
    // Non-ball events must NOT mutate lastBallSeq
    ws1.emitJson({ type: "chat_message", match_id: "demo", message: { text: "Six!" } });
    ws1.emitJson({ type: "ai_commentary", match_id: "demo", sequence_no: 11, text: "Boom!" });
    ws1.emitJson({ type: "prediction_settled", match_id: "demo", over: 1 });
    ws1.emitJson({ type: "leaderboard_update", match_id: "demo", entries: [] });
    ws1.emitJson({ type: "ping" });

    expect(balls).toEqual([11]);
    expect(client.lastBallSeq).toBe(11);
    expect(chats).toHaveLength(1);
    expect(commentary).toHaveLength(1);
    expect(ws1.sent).toContain(JSON.stringify({ type: "pong" }));

    // Unexpected close triggers reconnect with ?since=11
    ws1.onclose({ code: 1006 });
    expect(client.status).toBe(WS_STATUS.RECONNECTING);
    vi.advanceTimersByTime(400);

    expect(FakeWebSocket.instances).toHaveLength(2);
    const ws2 = FakeWebSocket.instances[1];
    expect(ws2.url).toBe("ws://localhost:8000/ws?matchId=demo&since=11");

    // Policy rejection (1008) stops reconnection and reports error
    ws2.onclose({ code: 1008 });
    expect(client.status).toBe(WS_STATUS.ERROR);
    expect(errors).toHaveLength(1);

    client.disconnect();
    expect(client.status).toBe(WS_STATUS.DISCONNECTED);
  });
});
