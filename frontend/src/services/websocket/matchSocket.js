import { buildWebSocketUrl } from "../../config/env.js";

export const WS_STATUS = {
  IDLE: "idle",
  CONNECTING: "connecting",
  CONNECTED: "connected",
  RECONNECTING: "reconnecting",
  DISCONNECTED: "disconnected",
  ERROR: "error",
};

const NON_RECOVERABLE_CLOSE_CODES = new Set([1008]);

/**
 * Reusable live match WebSocket client.
 *
 * Guarantees:
 * - Tracks `lastBallSeq` solely from `"ball"` frames (never from chat,
 *   commentary, predictions, leaderboard, status, or ping frames).
 * - Deduplicates `"ball"` frames with `seq <= lastBallSeq`.
 * - Reconnects with bounded exponential backoff using `?matchId=...&since={lastBallSeq}`.
 * - Cleans up timers and socket listeners on `disconnect()`.
 */
export class MatchWebSocketClient {
  constructor({
    matchCode,
    initialSince = 0,
    apiBaseUrl,
    WebSocketImpl,
    baseReconnectDelayMs = 500,
    maxReconnectDelayMs = 15000,
    onStatusChange,
    onBall,
    onChatMessage,
    onCommentary,
    onInningsSummary,
    onPredictionSettled,
    onLeaderboardUpdate,
    onServerStatus,
    onError,
  }) {
    this.matchCode = matchCode;
    this.lastBallSeq =
      Number.isInteger(initialSince) && initialSince >= 0 ? initialSince : 0;
    this.apiBaseUrl = apiBaseUrl;
    this.WebSocketImpl =
      WebSocketImpl || (typeof WebSocket !== "undefined" ? WebSocket : null);
    this.baseReconnectDelayMs = baseReconnectDelayMs;
    this.maxReconnectDelayMs = maxReconnectDelayMs;

    this.callbacks = {
      onStatusChange,
      onBall,
      onChatMessage,
      onCommentary,
      onInningsSummary,
      onPredictionSettled,
      onLeaderboardUpdate,
      onServerStatus,
      onError,
    };

    this.socket = null;
    this.reconnectTimer = null;
    this.reconnectAttempt = 0;
    this.manuallyClosed = false;
    this.lastErrorRecoverable = false;
    this.status = WS_STATUS.IDLE;
  }

  _setStatus(nextStatus) {
    this.status = nextStatus;
    this.callbacks.onStatusChange?.(nextStatus);
  }

  _clearReconnectTimer() {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  _scheduleReconnect() {
    if (this.manuallyClosed) {
      return;
    }
    this._clearReconnectTimer();
    const exp = Math.min(
      this.baseReconnectDelayMs * 2 ** this.reconnectAttempt,
      this.maxReconnectDelayMs
    );
    const jitter = Math.floor(Math.random() * 150);
    this.reconnectAttempt += 1;
    this._setStatus(WS_STATUS.RECONNECTING);
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.connect();
    }, exp + jitter);
  }

  _handleMessage(rawData) {
    let payload;
    try {
      payload = JSON.parse(rawData);
    } catch {
      return;
    }
    if (!payload || typeof payload !== "object") {
      return;
    }

    switch (payload.type) {
      case "ball": {
        const seq = payload.seq;
        if (!Number.isInteger(seq) || seq <= this.lastBallSeq) {
          return; // Deduplicate or ignore malformed sequence.
        }
        this.lastBallSeq = seq;
        this.callbacks.onBall?.(payload);
        break;
      }
      case "chat_message":
        this.callbacks.onChatMessage?.(payload);
        break;
      case "ai_commentary":
        this.callbacks.onCommentary?.(payload);
        break;
      case "ai_innings_summary":
        this.callbacks.onInningsSummary?.(payload);
        break;
      case "prediction_settled":
        this.callbacks.onPredictionSettled?.(payload);
        break;
      case "leaderboard_update":
        this.callbacks.onLeaderboardUpdate?.(payload);
        break;
      case "status":
        this.callbacks.onServerStatus?.(payload);
        break;
      case "ping":
        if (this.socket && this.socket.readyState === 1) {
          try {
            this.socket.send(JSON.stringify({ type: "pong" }));
          } catch {
            // Ignore send failures during close.
          }
        }
        break;
      case "pong":
        break;
      case "error":
        this.lastErrorRecoverable = Boolean(payload.recoverable);
        this.callbacks.onError?.({
          code: payload.code || "ws_error",
          recoverable: Boolean(payload.recoverable),
          message:
            typeof payload.detail === "string" && payload.detail
              ? payload.detail
              : "Live stream encountered an error.",
        });
        break;
      default:
        break;
    }
  }

  connect() {
    if (!this.WebSocketImpl) {
      this._setStatus(WS_STATUS.ERROR);
      this.callbacks.onError?.({
        code: "ws_unsupported",
        recoverable: false,
        message: "WebSockets are not supported in this browser.",
      });
      return;
    }
    this._clearReconnectTimer();
    this.manuallyClosed = false;
    this.lastErrorRecoverable = false;
    this._setStatus(
      this.reconnectAttempt > 0 ? WS_STATUS.RECONNECTING : WS_STATUS.CONNECTING
    );

    let url;
    try {
      url = buildWebSocketUrl(this.matchCode, this.lastBallSeq, this.apiBaseUrl);
    } catch (err) {
      this._setStatus(WS_STATUS.ERROR);
      this.callbacks.onError?.({
        code: "invalid_match",
        recoverable: false,
        message: err.message,
      });
      return;
    }

    const ws = new this.WebSocketImpl(url);
    this.socket = ws;

    ws.onopen = () => {
      if (this.socket !== ws) return;
      this.reconnectAttempt = 0;
      this.lastErrorRecoverable = false;
      this._setStatus(WS_STATUS.CONNECTED);
    };

    ws.onmessage = (event) => {
      if (this.socket !== ws) return;
      this._handleMessage(event.data);
    };

    ws.onerror = () => {
      if (this.socket !== ws) return;
      // Close event handles reconnect/error transitions.
    };

    ws.onclose = (event) => {
      if (this.socket !== ws) return;
      this.socket = null;
      if (this.manuallyClosed || event?.code === 1000) {
        this._setStatus(WS_STATUS.DISCONNECTED);
        return;
      }
      if (NON_RECOVERABLE_CLOSE_CODES.has(event?.code) && !this.lastErrorRecoverable) {
        this._setStatus(WS_STATUS.ERROR);
        this.callbacks.onError?.({
          code: "connection_rejected",
          recoverable: false,
          message: "Live stream rejected this match or sequence parameter.",
        });
        return;
      }
      this._scheduleReconnect();
    };
  }

  disconnect() {
    this.manuallyClosed = true;
    this._clearReconnectTimer();
    const ws = this.socket;
    this.socket = null;
    if (ws) {
      ws.onopen = null;
      ws.onmessage = null;
      ws.onerror = null;
      ws.onclose = null;
      try {
        ws.close(1000, "client disconnect");
      } catch {
        // Ignore already-closed sockets.
      }
    }
    this._setStatus(WS_STATUS.DISCONNECTED);
  }
}
