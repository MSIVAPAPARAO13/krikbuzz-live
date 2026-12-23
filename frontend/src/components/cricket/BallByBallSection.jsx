import { useMemo } from "react";

import {
  describeStreamEvent,
  getStreamEventInnings,
} from "../../features/matches/matchCenterUtils.js";

export default function BallByBallSection({
  balls,
  selectedInningsNo,
  playerNames,
  teamNames,
}) {
  const inningsEvents = useMemo(() => {
    if (!Array.isArray(balls)) return [];
    return balls
      .filter((item) => {
        const inn = getStreamEventInnings(item);
        return selectedInningsNo == null || inn === selectedInningsNo;
      })
      .map((item) => describeStreamEvent(item, playerNames, teamNames))
      .filter(Boolean)
      .sort((a, b) => a.sequence - b.sequence);
  }, [balls, selectedInningsNo, playerNames, teamNames]);

  return (
    <section aria-labelledby="balls-heading" className="kb-card p-3 p-md-4">
      <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 pb-3 mb-3 border-bottom">
        <div>
          <h2 id="balls-heading" className="kb-section-title mb-1">
            Ball-by-Ball Commentary &amp; Events
          </h2>
          <p className="text-muted small mb-0">
            Chronological delivery and penalty log for Innings {selectedInningsNo}.
          </p>
        </div>
        <span className="badge text-bg-light border text-dark kb-tabular">
          {inningsEvents.length} {inningsEvents.length === 1 ? "event" : "events"}
        </span>
      </div>

      {inningsEvents.length === 0 ? (
        <p className="text-muted small mb-0">
          No deliveries or penalty events have been recorded in Innings {selectedInningsNo} yet.
        </p>
      ) : (
        <ol className="list-unstyled mb-0 d-flex flex-column gap-2">
          {inningsEvents.map((ev) => (
            <li
              key={ev.sequence}
              className="border rounded p-3 d-flex align-items-start gap-3 bg-white"
            >
              <span
                className={`kb-ball-chip kb-ball-${ev.badgeVariant} kb-tabular`}
                aria-label={ev.outcomeLabel}
              >
                {ev.badgeText}
              </span>

              <div className="min-w-0 flex-grow-1">
                <div className="d-flex flex-wrap align-items-center justify-content-between gap-2">
                  <span className="fw-semibold text-body text-break">{ev.headline}</span>
                  <span className="text-muted small kb-tabular">Seq #{ev.sequence}</span>
                </div>
                <div className="text-muted small mt-1 kb-tabular">{ev.subline}</div>
                {ev.wicketText && (
                  <div className="small fw-semibold text-danger mt-1">{ev.wicketText}</div>
                )}
                {ev.commentary && (
                  <p className="small text-body mb-0 mt-1">{ev.commentary}</p>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
