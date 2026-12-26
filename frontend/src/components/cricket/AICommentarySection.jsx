import { Sparkles } from "lucide-react";

import { formatTimeLabel } from "../../features/matches/communityUtils.js";
import EmptyState from "../feedback/EmptyState.jsx";

export default function AICommentarySection({ items, inningsSummaries = [] }) {
  const rows = Array.isArray(items) ? items : [];
  const summaries = Array.isArray(inningsSummaries) ? inningsSummaries : [];

  return (
    <section aria-labelledby="ai-commentary-heading" className="kb-card p-3 p-md-4">
      <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 pb-3 mb-3 border-bottom">
        <div className="d-flex align-items-center gap-2">
          <Sparkles size={18} className="text-primary flex-shrink-0" aria-hidden="true" />
          <div>
            <h2 id="ai-commentary-heading" className="kb-section-title mb-0">
              AI Ball-by-Ball Commentary
            </h2>
            <p className="text-muted small mb-0">
              Live asynchronous commentary for deliveries observed during this session.
            </p>
          </div>
        </div>
        <span className="badge text-bg-light border text-dark kb-tabular">
          {rows.length} {rows.length === 1 ? "note" : "notes"}
        </span>
      </div>

      {summaries.length > 0 && (
        <div className="d-flex flex-column gap-2 mb-3" aria-label="Innings AI summaries">
          {summaries.map((summary) => (
            <div
              key={`summary-${summary.innings}`}
              className="border border-success-subtle rounded p-3 bg-success-subtle bg-opacity-25"
            >
              <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2">
                <span className="badge text-bg-success kb-tabular">
                  Innings {summary.innings} Summary
                </span>
                {summary.score && (
                  <span className="small fw-semibold text-body kb-tabular">
                    {summary.battingTeam}: {summary.score.runs}/{summary.score.wickets} ({summary.score.overs} ov)
                  </span>
                )}
              </div>
              <ul className="small text-body mb-0 ps-3 d-flex flex-column gap-1">
                {summary.highlights.map((line, idx) => (
                  <li key={idx}>{line}</li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}

      {rows.length === 0 ? (
        <EmptyState
          title="No AI commentary yet"
          description="Commentary generates asynchronously after live deliveries are committed while you watch."
        />
      ) : (
        <ol
          className="list-unstyled mb-0 d-flex flex-column gap-2 kb-feed-scroll pe-1"
          role="log"
          aria-live="polite"
          aria-relevant="additions"
          aria-label="Live AI commentary"
        >
          {rows.map((item) => {
            const timeLabel = formatTimeLabel(item.createdAt);
            return (
              <li
                key={item.key}
                className="kb-commentary-card border rounded p-3 bg-light"
              >
                <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-1">
                  {item.sequenceNo !== null ? (
                    <span className="badge bg-success-subtle text-success border border-success-subtle kb-tabular">
                      Delivery Seq #{item.sequenceNo}
                    </span>
                  ) : (
                    <span className="badge text-bg-light border text-dark">
                      Live Note
                    </span>
                  )}
                  {timeLabel && (
                    <span className="text-muted small kb-tabular">{timeLabel}</span>
                  )}
                </div>
                <p className="small text-body mb-0 text-break">{item.text}</p>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
