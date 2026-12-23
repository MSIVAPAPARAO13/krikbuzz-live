/**
 * Pure cricket formatting and event-mapping helpers for Batch 6D Match Centre.
 * Strictly follows backend cricket semantics:
 * - Legal balls / 6 => overs in "O.B" notation (never decimal division)
 * - Retired hurt is NOT counted as a wicket
 * - Never fabricates missing optional fields
 */

export function selectDefaultInningsNo(inningsList) {
  if (!Array.isArray(inningsList) || inningsList.length === 0) {
    return 1;
  }
  for (let i = inningsList.length - 1; i >= 0; i -= 1) {
    const inn = inningsList[i];
    if (
      (inn?.legal_balls ?? 0) > 0 ||
      (inn?.runs ?? 0) > 0 ||
      (Array.isArray(inn?.batters) && inn.batters.length > 0) ||
      (Array.isArray(inn?.bowlers) && inn.bowlers.length > 0)
    ) {
      return inn.innings;
    }
  }
  return inningsList[0].innings;
}

export function formatOversFromBalls(legalBalls) {
  const safeBalls = Number.isFinite(legalBalls) && legalBalls > 0 ? Math.floor(legalBalls) : 0;
  const completedOvers = Math.floor(safeBalls / 6);
  const remainderBalls = safeBalls % 6;
  return `${completedOvers}.${remainderBalls}`;
}

export function computeStrikeRate(runs, ballsFaced) {
  if (!Number.isFinite(ballsFaced) || ballsFaced <= 0) {
    return "0.0";
  }
  const safeRuns = Number.isFinite(runs) ? runs : 0;
  return ((safeRuns / ballsFaced) * 100).toFixed(1);
}

export function computeEconomyRate(runsConceded, legalBalls) {
  if (!Number.isFinite(legalBalls) || legalBalls <= 0) {
    return "0.00";
  }
  const safeRuns = Number.isFinite(runsConceded) ? runsConceded : 0;
  return (safeRuns / (legalBalls / 6)).toFixed(2);
}

export function buildPlayerNameMap(scoreboard) {
  const map = new Map();
  if (!scoreboard || !Array.isArray(scoreboard.innings)) {
    return map;
  }
  for (const inn of scoreboard.innings) {
    for (const batter of inn?.batters || []) {
      if (batter?.player_id && batter?.name) {
        map.set(batter.player_id, batter.name);
      }
    }
    for (const bowler of inn?.bowlers || []) {
      if (bowler?.player_id && bowler?.name) {
        map.set(bowler.player_id, bowler.name);
      }
    }
  }
  return map;
}

export function buildTeamNameMap(match) {
  const map = new Map();
  if (!match || typeof match !== "object") {
    return map;
  }
  for (const team of [match.team_a, match.team_b, match.toss_winner, match.winner]) {
    if (team?.id && team?.name) {
      map.set(team.id, team.short_name ? `${team.name} (${team.short_name})` : team.name);
    }
  }
  return map;
}

export function resolvePlayerLabel(playerId, playerNames) {
  if (!playerId) return "Unknown player";
  return playerNames?.get(playerId) || `Player #${playerId}`;
}

export function formatWicketType(wicketType) {
  if (!wicketType) return "Out";
  const labels = {
    bowled: "Bowled",
    caught: "Caught",
    caught_behind: "Caught behind",
    lbw: "LBW",
    run_out: "Run out",
    stumped: "Stumped",
    hit_wicket: "Hit wicket",
    retired_hurt: "Retired hurt",
    retired_out: "Retired out",
    obstructing_the_field: "Obstructing the field",
  };
  return labels[wicketType] || String(wicketType).replaceAll("_", " ");
}

export function getStreamEventInnings(streamEvent) {
  if (!streamEvent) return null;
  if (streamEvent.event === "delivery") {
    return streamEvent.delivery?.innings ?? null;
  }
  if (streamEvent.event === "penalty") {
    return streamEvent.penalty?.innings ?? null;
  }
  return null;
}

export function describeStreamEvent(streamEvent, playerNames, teamNames) {
  if (!streamEvent || typeof streamEvent !== "object") {
    return null;
  }

  if (streamEvent.event === "penalty" && streamEvent.penalty) {
    const p = streamEvent.penalty;
    const teamLabel =
      p.scoring_team_name ||
      teamNames?.get(p.scoring_team_id) ||
      `Team #${p.scoring_team_id}`;
    return {
      sequence: p.sequence,
      innings: p.innings,
      over: p.over,
      kind: "penalty",
      badgeText: `+${p.penalty_runs}P`,
      badgeVariant: "penalty",
      outcomeLabel: "Penalty",
      headline: `Penalty: ${p.penalty_runs} run${p.penalty_runs === 1 ? "" : "s"} awarded to ${teamLabel}`,
      subline: `Over ${p.over} · Standalone penalty event (no legal ball consumed)`,
      wicketText: null,
      commentary: null,
    };
  }

  if (streamEvent.event === "delivery" && streamEvent.delivery) {
    const d = streamEvent.delivery;
    const batter = resolvePlayerLabel(d.batter_id, playerNames);
    const bowler = resolvePlayerLabel(d.bowler_id, playerNames);
    const extras = d.extras || {};
    const wides = extras.wides || 0;
    const noballs = extras.noballs || 0;
    const byes = extras.byes || 0;
    const legByes = extras.leg_byes || 0;

    const wicket = d.wicket || null;
    const isRetiredHurt = wicket?.type === "retired_hurt";
    const isActualWicket = Boolean(wicket && !isRetiredHurt);

    let badgeText = String(d.total_runs ?? 0);
    let badgeVariant = "runs";
    let outcomeLabel = d.total_runs === 1 ? "1 run" : `${d.total_runs ?? 0} runs`;

    if (isActualWicket) {
      badgeText = "W";
      badgeVariant = "wicket";
      outcomeLabel = formatWicketType(wicket.type);
    } else if (isRetiredHurt) {
      badgeText = "RH";
      badgeVariant = "extra";
      outcomeLabel = "Retired hurt";
    } else if (wides > 0) {
      badgeText = wides > 1 ? `${wides}Wd` : "Wd";
      badgeVariant = "extra";
      outcomeLabel = `Wide (${wides})`;
    } else if (noballs > 0) {
      badgeText = "Nb";
      badgeVariant = "extra";
      outcomeLabel =
        d.runs_batter > 0
          ? `No-ball + ${d.runs_batter} off bat`
          : `No-ball (${noballs})`;
    } else if (byes > 0) {
      badgeText = `${byes}B`;
      badgeVariant = "extra";
      outcomeLabel = `Byes (${byes})`;
    } else if (legByes > 0) {
      badgeText = `${legByes}Lb`;
      badgeVariant = "extra";
      outcomeLabel = `Leg-byes (${legByes})`;
    } else if (d.runs_batter === 6) {
      badgeText = "6";
      badgeVariant = "six";
      outcomeLabel = "Six";
    } else if (d.runs_batter === 4) {
      badgeText = "4";
      badgeVariant = "boundary";
      outcomeLabel = "Four";
    } else if ((d.total_runs ?? 0) === 0) {
      badgeText = "0";
      badgeVariant = "dot";
      outcomeLabel = "Dot ball";
    }

    const extraParts = [];
    if (wides > 0) extraParts.push(`${wides}w`);
    if (noballs > 0) extraParts.push(`${noballs}nb`);
    if (byes > 0) extraParts.push(`${byes}b`);
    if (legByes > 0) extraParts.push(`${legByes}lb`);

    let wicketText = null;
    if (wicket) {
      const outName = wicket.player_out_id
        ? resolvePlayerLabel(wicket.player_out_id, playerNames)
        : null;
      const fielderName = wicket.fielder_id
        ? resolvePlayerLabel(wicket.fielder_id, playerNames)
        : null;
      const parts = [formatWicketType(wicket.type)];
      if (outName) parts.push(outName);
      if (fielderName) parts.push(`fielder: ${fielderName}`);
      wicketText = parts.join(" · ");
    }

    return {
      sequence: d.sequence,
      innings: d.innings,
      over: d.over,
      deliveryNumberInOver: d.delivery_number_in_over,
      kind: "delivery",
      badgeText,
      badgeVariant,
      outcomeLabel,
      headline: `${bowler} to ${batter} — ${outcomeLabel}`,
      subline: [
        `Over ${d.over} · Attempt #${d.delivery_number_in_over}`,
        `${d.total_runs ?? 0} total`,
        extraParts.length > 0 ? `Extras: ${extraParts.join(", ")}` : null,
      ]
        .filter(Boolean)
        .join(" · "),
      wicketText,
      commentary: d.commentary || null,
    };
  }

  return null;
}
