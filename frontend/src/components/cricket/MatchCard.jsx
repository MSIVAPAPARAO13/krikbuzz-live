import { Calendar, ChevronRight, MapPin, Radio, Trophy } from "lucide-react";
import { Link } from "react-router-dom";

import { formatMatchStartTime } from "../../features/matches/matchUtils.js";
import StatusBadge from "../common/StatusBadge.jsx";

function TeamRow({ team, fallbackLabel }) {
  const name = team?.name || fallbackLabel;
  const shortName = team?.short_name;

  return (
    <div className="d-flex align-items-center gap-2 min-w-0">
      {shortName && (
        <span className="kb-team-chip kb-tabular" aria-hidden="true">
          {shortName}
        </span>
      )}
      <span className="fw-semibold text-body text-break">{name}</span>
    </div>
  );
}

export default function MatchCard({ match, featured = false }) {
  if (!match || !match.id) {
    return null;
  }

  const isLive = String(match.status || "").toLowerCase() === "live";
  const formattedStart = formatMatchStartTime(match.start_at);
  const teamAName = match.team_a?.name || "Team A";
  const teamBName = match.team_b?.name || "Team B";
  const metaSummary = [
    match.format || null,
    typeof match.overs_limit === "number" ? `${match.overs_limit} overs` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  const tossText =
    match.toss_winner?.short_name && match.toss_decision
      ? `${match.toss_winner.short_name} won toss, elected to ${match.toss_decision}`
      : match.toss_winner?.name && match.toss_decision
      ? `${match.toss_winner.name} won toss, elected to ${match.toss_decision}`
      : null;

  return (
    <article
      className={`kb-card kb-match-card position-relative p-3 p-sm-4 h-100 d-flex flex-column justify-content-between gap-3 ${
        isLive ? "kb-match-card-live" : ""
      } ${featured ? "shadow-sm" : ""}`.trim()}
    >
      <div className="d-flex flex-column gap-3 min-w-0">
        <div className="d-flex flex-wrap align-items-center justify-content-between gap-2">
          <span className="text-muted small fw-semibold kb-tabular">
            {metaSummary || "Cricket Match"}
          </span>
          <div className="d-inline-flex align-items-center gap-1">
            {isLive && (
              <Radio size={14} className="text-success" aria-hidden="true" />
            )}
            <StatusBadge status={match.status} />
          </div>
        </div>

        <h3 className="visually-hidden">
          {teamAName} vs {teamBName}
        </h3>

        <div className="d-flex flex-column gap-2 min-w-0">
          <TeamRow team={match.team_a} fallbackLabel="Team A" />
          <TeamRow team={match.team_b} fallbackLabel="Team B" />
        </div>

        {(match.venue || formattedStart) && (
          <div className="d-flex flex-column gap-1 text-muted small min-w-0">
            {match.venue && (
              <div className="d-flex align-items-start gap-2 min-w-0">
                <MapPin size={14} className="flex-shrink-0 mt-1" aria-hidden="true" />
                <span className="text-break">{match.venue}</span>
              </div>
            )}
            {formattedStart && (
              <div className="d-flex align-items-center gap-2 min-w-0">
                <Calendar size={14} className="flex-shrink-0" aria-hidden="true" />
                <span className="kb-tabular">{formattedStart}</span>
              </div>
            )}
          </div>
        )}

        {match.result_summary ? (
          <div className="small fw-medium text-success bg-light border rounded px-2 py-1 d-flex align-items-start gap-2">
            <Trophy size={14} className="flex-shrink-0 mt-1" aria-hidden="true" />
            <span className="text-break">{match.result_summary}</span>
          </div>
        ) : match.winner?.name ? (
          <div className="small fw-medium text-body bg-light border rounded px-2 py-1">
            Winner: {match.winner.name}
          </div>
        ) : tossText ? (
          <div className="small text-muted">{tossText}</div>
        ) : null}
      </div>

      <div className="d-flex align-items-center justify-content-between gap-2 pt-2 border-top">
        <span className="text-muted small kb-tabular text-truncate">
          Code: {match.id}
        </span>
        <Link
          to={`/matches/${encodeURIComponent(match.id)}`}
          className="btn btn-kb-secondary btn-sm d-inline-flex align-items-center gap-1 stretched-link flex-shrink-0"
          aria-label={`Open match centre for ${teamAName} vs ${teamBName}`}
        >
          <span>Match Centre</span>
          <ChevronRight size={15} aria-hidden="true" />
        </Link>
      </div>
    </article>
  );
}
