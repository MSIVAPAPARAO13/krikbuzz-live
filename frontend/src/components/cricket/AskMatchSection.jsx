import { useEffect, useRef, useState } from "react";
import { Bot, Send } from "lucide-react";

import { MAX_ASK_HISTORY } from "../../features/matches/communityUtils.js";
import { askMatch } from "../../services/api/askService.js";
import { PrimaryButton } from "../common/Buttons.jsx";
import ErrorMessage from "../feedback/ErrorMessage.jsx";
import LoadingSpinner from "../feedback/LoadingSpinner.jsx";

export default function AskMatchSection({ matchCode }) {
  const [question, setQuestion] = useState("");
  const [validationError, setValidationError] = useState(null);
  const [submitError, setSubmitError] = useState(null);
  const [isAsking, setIsAsking] = useState(false);
  const [history, setHistory] = useState([]);
  const inFlightRef = useRef(false);

  useEffect(() => {
    setQuestion("");
    setValidationError(null);
    setSubmitError(null);
    setHistory([]);
  }, [matchCode]);

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (inFlightRef.current) {
      return;
    }

    const trimmed = question.trim();
    if (!trimmed) {
      setValidationError("Please enter a question about this match.");
      setSubmitError(null);
      return;
    }
    if (trimmed.length > 500) {
      setValidationError("Question must be 500 characters or fewer.");
      setSubmitError(null);
      return;
    }

    setValidationError(null);
    setSubmitError(null);
    setIsAsking(true);
    inFlightRef.current = true;

    try {
      const response = await askMatch(matchCode, { question: trimmed });
      const answerText =
        typeof response?.answer === "string" && response.answer.trim()
          ? response.answer
          : "No answer was returned.";

      setHistory((prev) =>
        [{ id: `${Date.now()}-${prev.length}`, question: trimmed, answer: answerText }, ...prev].slice(
          0,
          MAX_ASK_HISTORY
        )
      );
      setQuestion("");
    } catch (err) {
      setSubmitError(
        err?.message || "Ask Match assistant is temporarily unavailable. Please try again."
      );
    } finally {
      inFlightRef.current = false;
      setIsAsking(false);
    }
  };

  return (
    <section aria-labelledby="ask-match-heading" className="kb-card p-3 p-md-4">
      <div className="d-flex align-items-center gap-2 pb-3 mb-3 border-bottom">
        <Bot size={18} className="text-primary flex-shrink-0" aria-hidden="true" />
        <div>
          <h2 id="ask-match-heading" className="kb-section-title mb-0">
            Ask Match AI Assistant
          </h2>
          <p className="text-muted small mb-0">
            Ask natural-language questions answered strictly from live match stats.
          </p>
        </div>
      </div>

      <form onSubmit={handleSubmit} noValidate className="mb-3">
        {submitError && (
          <div className="mb-2">
            <ErrorMessage title="Unable to answer right now" message={submitError} />
          </div>
        )}

        <label htmlFor="ask-match-input" className="form-label fw-medium small mb-1">
          Ask about this match
        </label>
        <div className="d-flex flex-column flex-sm-row gap-2 align-items-stretch">
          <div className="flex-grow-1">
            <input
              id="ask-match-input"
              name="question"
              type="text"
              maxLength={500}
              className={`form-control ${validationError ? "is-invalid" : ""}`.trim()}
              placeholder="e.g. Who is the highest scorer so far?"
              value={question}
              onChange={(e) => {
                setQuestion(e.target.value);
                if (validationError) setValidationError(null);
              }}
              disabled={isAsking}
              aria-invalid={Boolean(validationError)}
              aria-describedby={validationError ? "ask-match-error" : undefined}
            />
            {validationError && (
              <div id="ask-match-error" className="invalid-feedback d-block">
                {validationError}
              </div>
            )}
          </div>

          <PrimaryButton
            type="submit"
            disabled={isAsking}
            className="d-inline-flex align-items-center justify-content-center gap-1 flex-shrink-0"
          >
            {isAsking ? (
              <LoadingSpinner label="Asking..." />
            ) : (
              <>
                <Send size={14} aria-hidden="true" />
                <span>Ask</span>
              </>
            )}
          </PrimaryButton>
        </div>
      </form>

      {history.length === 0 ? (
        <p className="text-muted small mb-0">
          Ask about current batters, top scorers, bowling figures, boundaries, required run rate, or recent overs.
        </p>
      ) : (
        <div
          className="d-flex flex-column gap-2 kb-feed-scroll pe-1"
          aria-live="polite"
          aria-label="Ask Match answers"
        >
          {history.map((entry) => (
            <article key={entry.id} className="kb-ask-card border rounded p-3 bg-light">
              <div className="small fw-semibold text-muted mb-1 text-break">
                Q: {entry.question}
              </div>
              <p className="small text-body mb-0 text-break">{entry.answer}</p>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
