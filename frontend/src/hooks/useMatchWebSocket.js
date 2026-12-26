import { useEffect, useRef, useState } from "react";

import { MatchWebSocketClient, WS_STATUS } from "../services/websocket/matchSocket.js";

/**
 * React hook managing a MatchWebSocketClient lifecycle for a match code.
 * Cleans up automatically on unmount or matchCode change.
 */
export function useMatchWebSocket({
  matchCode,
  initialSince = 0,
  enabled = true,
  WebSocketImpl,
  apiBaseUrl,
  onBall,
  onChatMessage,
  onCommentary,
  onInningsSummary,
  onPredictionSettled,
  onLeaderboardUpdate,
  onServerStatus,
} = {}) {
  const [status, setStatus] = useState(WS_STATUS.IDLE);
  const [lastBallSeq, setLastBallSeq] = useState(initialSince);
  const [error, setError] = useState(null);

  const handlersRef = useRef({
    onBall,
    onChatMessage,
    onCommentary,
    onInningsSummary,
    onPredictionSettled,
    onLeaderboardUpdate,
    onServerStatus,
  });
  handlersRef.current = {
    onBall,
    onChatMessage,
    onCommentary,
    onInningsSummary,
    onPredictionSettled,
    onLeaderboardUpdate,
    onServerStatus,
  };

  useEffect(() => {
    setLastBallSeq(initialSince);
    if (!enabled || !matchCode) {
      setStatus(WS_STATUS.IDLE);
      setError(null);
      return undefined;
    }

    let active = true;
    setError(null);
    const client = new MatchWebSocketClient({
      matchCode,
      initialSince,
      WebSocketImpl,
      apiBaseUrl,
      onStatusChange: (next) => {
        if (active) setStatus(next);
      },
      onBall: (payload) => {
        if (!active) return;
        setLastBallSeq(payload.seq);
        handlersRef.current.onBall?.(payload);
      },
      onChatMessage: (payload) => {
        if (active) handlersRef.current.onChatMessage?.(payload);
      },
      onCommentary: (payload) => {
        if (active) handlersRef.current.onCommentary?.(payload);
      },
      onInningsSummary: (payload) => {
        if (active) handlersRef.current.onInningsSummary?.(payload);
      },
      onPredictionSettled: (payload) => {
        if (active) handlersRef.current.onPredictionSettled?.(payload);
      },
      onLeaderboardUpdate: (payload) => {
        if (active) handlersRef.current.onLeaderboardUpdate?.(payload);
      },
      onServerStatus: (payload) => {
        if (!active) return;
        if (payload?.live === false) {
          setStatus(WS_STATUS.RECONNECTING);
        } else if (payload?.live === true) {
          setStatus(WS_STATUS.CONNECTED);
        }
        handlersRef.current.onServerStatus?.(payload);
      },
      onError: (err) => {
        if (active) setError(err);
      },
    });

    client.connect();
    return () => {
      active = false;
      client.disconnect();
    };
  }, [matchCode, initialSince, enabled, WebSocketImpl, apiBaseUrl]);

  return {
    status,
    lastBallSeq,
    error,
    isConnected: status === WS_STATUS.CONNECTED,
    isReconnecting: status === WS_STATUS.RECONNECTING,
  };
}
