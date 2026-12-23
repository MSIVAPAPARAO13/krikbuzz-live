import { useEffect, useRef, useState } from "react";
import { MessageSquare, Send } from "lucide-react";
import { Link, useLocation } from "react-router-dom";

import { useAuth } from "../../context/AuthContext.jsx";
import {
  formatTimeLabel,
  mapChatSubmitError,
} from "../../features/matches/communityUtils.js";
import { sendChatMessage } from "../../services/api/chatService.js";
import { PrimaryButton } from "../common/Buttons.jsx";
import EmptyState from "../feedback/EmptyState.jsx";
import ErrorMessage from "../feedback/ErrorMessage.jsx";
import LoadingSpinner from "../feedback/LoadingSpinner.jsx";

export default function FanChatSection({
  matchCode,
  matchStatus,
  messages,
  loading,
  error,
  wsReconnecting,
  onRetry,
  onMessageSent,
}) {
  const { isAuthenticated, isFan, user } = useAuth();
  const location = useLocation();

  const [text, setText] = useState("");
  const [validationError, setValidationError] = useState(null);
  const [submitError, setSubmitError] = useState(null);
  const [cooldownSeconds, setCooldownSeconds] = useState(0);
  const [isSending, setIsSending] = useState(false);
  const inFlightRef = useRef(false);

  useEffect(() => {
    setText("");
    setValidationError(null);
    setSubmitError(null);
    setCooldownSeconds(0);
  }, [matchCode]);

  useEffect(() => {
    if (cooldownSeconds <= 0) {
      return undefined;
    }
    const timer = setTimeout(() => {
      setCooldownSeconds((prev) => Math.max(0, prev - 1));
    }, 1000);
    return () => clearTimeout(timer);
  }, [cooldownSeconds]);

  const statusNormalized = String(matchStatus || "").toLowerCase();
  const isChatOpen =
    statusNormalized !== "completed" && statusNormalized !== "abandoned";

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (inFlightRef.current || !isFan || !isChatOpen || cooldownSeconds > 0) {
      return;
    }

    const trimmed = text.trim();
    if (!trimmed) {
      setValidationError("Please enter a message before sending.");
      setSubmitError(null);
      return;
    }
    if (trimmed.length > 500) {
      setValidationError("Message must be 500 characters or fewer.");
      setSubmitError(null);
      return;
    }

    setValidationError(null);
    setSubmitError(null);
    setIsSending(true);
    inFlightRef.current = true;

    try {
      const saved = await sendChatMessage(matchCode, { text: trimmed });
      onMessageSent?.(saved);
      setText("");
    } catch (err) {
      const mapped = mapChatSubmitError(err);
      setSubmitError(mapped.message);
      if (mapped.retryAfterSeconds) {
        setCooldownSeconds(mapped.retryAfterSeconds);
      }
    } finally {
      inFlightRef.current = false;
      setIsSending(false);
    }
  };

  const rows = Array.isArray(messages) ? messages : [];

  return (
    <section aria-labelledby="fan-chat-heading" className="kb-card p-3 p-md-4 d-flex flex-column">
      <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 pb-3 mb-3 border-bottom">
        <div className="d-flex align-items-center gap-2">
          <MessageSquare size={18} className="text-primary flex-shrink-0" aria-hidden="true" />
          <div>
            <h2 id="fan-chat-heading" className="kb-section-title mb-0">
              Fan Chat
            </h2>
            <p className="text-muted small mb-0">
              Moderated real-time match discussion (limit: 5 messages / 10s).
            </p>
          </div>
        </div>
        <span className="badge text-bg-light border text-dark kb-tabular">
          {rows.length} {rows.length === 1 ? "message" : "messages"}
        </span>
      </div>

      {wsReconnecting && (
        <div className="alert alert-light border small py-2 mb-3 text-muted" role="status">
          Live chat updates are reconnecting — submitted messages still save directly.
        </div>
      )}

      <div className="flex-grow-1 mb-3">
        {loading && (
          <div className="py-3">
            <LoadingSpinner label="Loading chat messages..." />
          </div>
        )}

        {!loading && error && (
          <ErrorMessage
            title="Could not load fan chat"
            message={error}
            onRetry={onRetry}
          />
        )}

        {!loading && !error && rows.length === 0 && (
          <EmptyState
            title="No fan messages yet"
            description="Approved messages from supporters watching this match appear here."
          />
        )}

        {!loading && !error && rows.length > 0 && (
          <ol
            className="list-unstyled mb-0 d-flex flex-column gap-2 kb-feed-scroll pe-1"
            role="log"
            aria-live="polite"
            aria-relevant="additions"
            aria-label="Fan chat messages"
          >
            {rows.map((msg) => {
              const isOwn =
                (user?.id != null && msg.userId === user.id) ||
                (user?.name && msg.displayName === user.name);
              const timeLabel = formatTimeLabel(msg.createdAt);
              return (
                <li
                  key={msg.id}
                  className={`kb-chat-msg p-2 px-3 rounded border ${
                    isOwn ? "kb-chat-msg-own" : "bg-light"
                  }`}
                >
                  <div className="d-flex align-items-center justify-content-between gap-2 mb-1">
                    <span className="small fw-semibold text-body">
                      {msg.displayName}
                      {isOwn ? " (You)" : ""}
                    </span>
                    {timeLabel && (
                      <span className="text-muted small kb-tabular">{timeLabel}</span>
                    )}
                  </div>
                  <p className="small text-body mb-0 text-break">{msg.text}</p>
                </li>
              );
            })}
          </ol>
        )}
      </div>

      <div className="pt-3 border-top">
        {!isChatOpen ? (
          <div className="alert alert-light border small mb-0 text-muted" role="status">
            Chat is closed because this match is {statusNormalized}.
          </div>
        ) : !isAuthenticated ? (
          <div className="border rounded p-3 bg-light">
            <p className="small text-muted mb-2">
              Log in or sign up with a fan account to post in live chat.
            </p>
            <div className="d-flex flex-wrap gap-2">
              <Link
                to="/login"
                state={{ from: location }}
                className="btn btn-kb-primary btn-sm"
              >
                Log in to chat
              </Link>
              <Link
                to="/signup"
                state={{ from: location }}
                className="btn btn-kb-secondary btn-sm"
              >
                Sign up
              </Link>
            </div>
          </div>
        ) : !isFan ? (
          <div className="alert alert-info small mb-0" role="status">
            Fan account required to post chat messages. Administrator accounts cannot send fan messages.
          </div>
        ) : (
          <form onSubmit={handleSubmit} noValidate>
            {submitError && (
              <div className="mb-2">
                <ErrorMessage title="Message not sent" message={submitError} />
              </div>
            )}

            <label htmlFor="fan-chat-input" className="form-label fw-medium small mb-1">
              Send a message
            </label>
            <div className="d-flex flex-column flex-sm-row gap-2 align-items-stretch">
              <div className="flex-grow-1">
                <input
                  id="fan-chat-input"
                  name="chatText"
                  type="text"
                  maxLength={500}
                  className={`form-control ${validationError ? "is-invalid" : ""}`.trim()}
                  placeholder="Share your reaction to the match..."
                  value={text}
                  onChange={(e) => {
                    setText(e.target.value);
                    if (validationError) setValidationError(null);
                  }}
                  disabled={isSending || cooldownSeconds > 0}
                  aria-invalid={Boolean(validationError)}
                  aria-describedby={validationError ? "fan-chat-error" : undefined}
                />
                {validationError && (
                  <div id="fan-chat-error" className="invalid-feedback d-block">
                    {validationError}
                  </div>
                )}
              </div>

              <PrimaryButton
                type="submit"
                disabled={isSending || cooldownSeconds > 0}
                className="d-inline-flex align-items-center justify-content-center gap-1 flex-shrink-0"
              >
                {isSending ? (
                  <LoadingSpinner label="Sending..." />
                ) : cooldownSeconds > 0 ? (
                  <span className="kb-tabular">Wait {cooldownSeconds}s</span>
                ) : (
                  <>
                    <Send size={14} aria-hidden="true" />
                    <span>Send</span>
                  </>
                )}
              </PrimaryButton>
            </div>
          </form>
        )}
      </div>
    </section>
  );
}
