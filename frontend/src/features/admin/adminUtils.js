/**
 * Pure validation, ID parsing, and diff builders for Batch 6I Admin Console.
 * Strictly mirrors backend MatchCreate, MatchUpdate, SquadMemberCreate, and
 * SquadMemberUpdate Pydantic schemas.
 */

export const MATCH_FORMAT_VALUES = ["T10", "T20", "ODI", "TEST"];
export const MATCH_STATUS_VALUES = ["scheduled", "live", "completed", "abandoned"];
export const TOSS_DECISION_VALUES = ["bat", "bowl"];
export const PLAYER_ROLE_VALUES = [
  { value: "", label: "Unspecified" },
  { value: "batter", label: "Batter" },
  { value: "bowler", label: "Bowler" },
  { value: "all_rounder", label: "All-rounder" },
  { value: "wicket_keeper", label: "Wicket-keeper" },
];

export function parsePositiveIntId(raw) {
  if (typeof raw === "number") {
    return Number.isInteger(raw) && raw >= 1 ? raw : null;
  }
  const str = String(raw ?? "").trim();
  if (!/^\d+$/.test(str)) {
    return null;
  }
  const parsed = Number.parseInt(str, 10);
  return Number.isSafeInteger(parsed) && parsed >= 1 ? parsed : null;
}

/**
 * Deduplicate participating teams observed across public GET /api/matches items.
 * Never fabricates teams; returns [] when no matches exist.
 */
export function extractKnownTeamsFromMatches(matches) {
  if (!Array.isArray(matches)) {
    return [];
  }
  const byId = new Map();
  for (const match of matches) {
    if (!match || typeof match !== "object") continue;
    for (const team of [match.team_a, match.team_b, match.toss_winner, match.winner]) {
      if (team && Number.isInteger(team.id) && team.id >= 1 && team.name) {
        if (!byId.has(team.id)) {
          byId.set(team.id, {
            id: team.id,
            name: team.name,
            short_name: team.short_name || "",
          });
        }
      }
    }
  }
  return Array.from(byId.values()).sort((a, b) => a.id - b.id);
}

export function toDateTimeLocalInput(isoString) {
  if (!isoString) return "";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(
    date.getDate()
  )}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function fromDateTimeLocalInput(localString) {
  const trimmed = String(localString || "").trim();
  if (!trimmed) return null;
  const date = new Date(trimmed);
  if (Number.isNaN(date.getTime())) return undefined;
  return date.toISOString();
}

export function validateCreateMatchInput({
  external_code,
  format,
  status,
  team_a_id,
  team_b_id,
  overs_limit,
  venue,
  start_at,
}) {
  const errors = {};
  const trimmedCode = String(external_code || "").trim();
  const trimmedVenue = String(venue || "").trim();
  const teamAInt = parsePositiveIntId(team_a_id);
  const teamBInt = parsePositiveIntId(team_b_id);
  const oversInt = parsePositiveIntId(overs_limit);

  if (!trimmedCode) {
    errors.external_code = "External match code is required.";
  } else if (trimmedCode.length > 30) {
    errors.external_code = "External match code must be 30 characters or fewer.";
  }

  if (!MATCH_FORMAT_VALUES.includes(format)) {
    errors.format = "Select a valid match format.";
  }

  if (!MATCH_STATUS_VALUES.includes(status)) {
    errors.status = "Select a valid initial match status.";
  }

  if (!teamAInt) {
    errors.team_a_id = "Team A ID must be a positive integer.";
  }
  if (!teamBInt) {
    errors.team_b_id = "Team B ID must be a positive integer.";
  } else if (teamAInt && teamAInt === teamBInt) {
    errors.team_b_id = "Team A and Team B must be different teams.";
  }

  if (!oversInt) {
    errors.overs_limit = "Overs limit must be a positive integer.";
  }

  if (trimmedVenue.length > 120) {
    errors.venue = "Venue must be 120 characters or fewer.";
  }

  let parsedStartAt = null;
  if (String(start_at || "").trim()) {
    parsedStartAt = fromDateTimeLocalInput(start_at);
    if (parsedStartAt === undefined) {
      errors.start_at = "Enter a valid start date and time.";
    }
  }

  const payload = {
    external_code: trimmedCode,
    format,
    status,
    team_a_id: teamAInt,
    team_b_id: teamBInt,
    overs_limit: oversInt,
    venue: trimmedVenue || null,
    start_at: parsedStartAt ?? null,
  };

  return {
    isValid: Object.keys(errors).length === 0,
    errors,
    payload,
  };
}

export function buildMatchUpdatePayload(originalMatch, draft) {
  const errors = {};
  const oversInt = parsePositiveIntId(draft.overs_limit);
  const trimmedVenue = String(draft.venue ?? "").trim();
  const trimmedResult = String(draft.result_summary ?? "").trim();

  if (!MATCH_FORMAT_VALUES.includes(draft.format)) {
    errors.format = "Select a valid match format.";
  }
  if (!MATCH_STATUS_VALUES.includes(draft.status)) {
    errors.status = "Select a valid match status.";
  }
  if (!oversInt) {
    errors.overs_limit = "Overs limit must be a positive integer.";
  }
  if (trimmedVenue.length > 120) {
    errors.venue = "Venue must be 120 characters or fewer.";
  }
  if (trimmedResult.length > 200) {
    errors.result_summary = "Result summary must be 200 characters or fewer.";
  }

  let parsedStartAt = null;
  if (String(draft.start_at || "").trim()) {
    parsedStartAt = fromDateTimeLocalInput(draft.start_at);
    if (parsedStartAt === undefined) {
      errors.start_at = "Enter a valid start date and time.";
    }
  }

  const tossWinnerInt = draft.toss_winner_id
    ? parsePositiveIntId(draft.toss_winner_id)
    : null;
  const winnerInt = draft.winner_id ? parsePositiveIntId(draft.winner_id) : null;
  const tossDecision = draft.toss_decision ? String(draft.toss_decision) : null;

  if (tossWinnerInt && !tossDecision) {
    errors.toss_decision = "Select bat or bowl when toss winner is set.";
  }
  if (tossDecision && !tossWinnerInt) {
    errors.toss_winner_id = "Select toss winner when toss decision is set.";
  }

  const candidate = {
    format: draft.format,
    status: draft.status,
    overs_limit: oversInt,
    venue: trimmedVenue || null,
    start_at: parsedStartAt ?? null,
    toss_winner_id: tossWinnerInt,
    toss_decision: tossDecision,
    winner_id: winnerInt,
    result_summary: trimmedResult || null,
  };

  const origStart = toDateTimeLocalInput(originalMatch?.start_at);
  const diff = {};
  if (candidate.format !== originalMatch?.format) diff.format = candidate.format;
  if (candidate.status !== originalMatch?.status) diff.status = candidate.status;
  if (candidate.overs_limit !== originalMatch?.overs_limit) {
    diff.overs_limit = candidate.overs_limit;
  }
  if (candidate.venue !== (originalMatch?.venue ?? null)) diff.venue = candidate.venue;
  if (String(draft.start_at || "") !== origStart) diff.start_at = candidate.start_at;
  if (candidate.toss_winner_id !== (originalMatch?.toss_winner?.id ?? null)) {
    diff.toss_winner_id = candidate.toss_winner_id;
  }
  if (candidate.toss_decision !== (originalMatch?.toss_decision ?? null)) {
    diff.toss_decision = candidate.toss_decision;
  }
  if (candidate.winner_id !== (originalMatch?.winner?.id ?? null)) {
    diff.winner_id = candidate.winner_id;
  }
  if (candidate.result_summary !== (originalMatch?.result_summary ?? null)) {
    diff.result_summary = candidate.result_summary;
  }

  return {
    isValid: Object.keys(errors).length === 0,
    errors,
    diff,
  };
}

export function validateSquadCreateInput({
  player_id,
  team_id,
  role_in_match,
  is_captain,
  is_wicket_keeper,
}) {
  const errors = {};
  const playerInt = parsePositiveIntId(player_id);
  const teamInt = String(team_id ?? "").trim() ? parsePositiveIntId(team_id) : null;

  if (!playerInt) {
    errors.player_id = "Player ID must be a positive integer.";
  }
  if (String(team_id ?? "").trim() && !teamInt) {
    errors.team_id = "Team ID must be a positive integer.";
  }

  const payload = {
    player_id: playerInt,
    role_in_match: role_in_match || null,
    is_captain: Boolean(is_captain),
    is_wicket_keeper: Boolean(is_wicket_keeper),
  };
  if (teamInt) {
    payload.team_id = teamInt;
  }

  return {
    isValid: Object.keys(errors).length === 0,
    errors,
    payload,
  };
}
