/**
 * Prediction constants, eligibility derivation, and real-time event merging helpers.
 * Mirrors backend/app/schemas/prediction.py and backend/app/services/prediction_service.py.
 */

export const PREDICTION_BUCKETS = [
  { value: "0-5", label: "0–5 runs", hint: "Quiet over" },
  { value: "6-10", label: "6–10 runs", hint: "Steady scoring" },
  { value: "11+", label: "11+ runs", hint: "Big over" },
];

export const MAX_CLIENT_BALL_HISTORY = 300;

export function getMaxBallSequence(balls) {
  if (!Array.isArray(balls) || balls.length === 0) {
    return 0;
  }
  let maxSeq = 0;
  for (const item of balls) {
    const seq =
      item?.event === "delivery"
        ? item?.delivery?.sequence
        : item?.event === "penalty"
        ? item?.penalty?.sequence
        : null;
    if (Number.isInteger(seq) && seq > maxSeq) {
      maxSeq = seq;
    }
  }
  return maxSeq;
}

/**
 * Convert an incoming WebSocket `ball` frame into a BallStreamEvent and merge
 * chronologically without duplicates, bounded to `maxEvents`.
 */
export function mergeBallStreamEvent(
  existingBalls,
  wsPayload,
  maxEvents = MAX_CLIENT_BALL_HISTORY
) {
  if (!wsPayload || wsPayload.type !== "ball") {
    return existingBalls;
  }

  let normalized = null;
  if (wsPayload.event === "delivery" && wsPayload.delivery) {
    normalized = {
      event: "delivery",
      delivery: wsPayload.delivery,
      penalty: null,
    };
  } else if (wsPayload.event === "penalty" && wsPayload.penalty) {
    normalized = {
      event: "penalty",
      delivery: null,
      penalty: wsPayload.penalty,
    };
  }

  if (!normalized) {
    return existingBalls;
  }

  const incomingSeq =
    normalized.event === "delivery"
      ? normalized.delivery.sequence
      : normalized.penalty.sequence;

  if (!Number.isInteger(incomingSeq) || incomingSeq < 1) {
    return existingBalls;
  }

  const base = Array.isArray(existingBalls) ? existingBalls : [];
  const exists = base.some((item) => {
    const seq =
      item?.event === "delivery"
        ? item?.delivery?.sequence
        : item?.penalty?.sequence;
    return seq === incomingSeq;
  });

  if (exists) {
    return base;
  }

  const next = [...base, normalized].sort((a, b) => {
    const seqA = a?.event === "delivery" ? a.delivery.sequence : a.penalty.sequence;
    const seqB = b?.event === "delivery" ? b.delivery.sequence : b.penalty.sequence;
    return seqA - seqB;
  });

  if (next.length > maxEvents) {
    return next.slice(next.length - maxEvents);
  }
  return next;
}

/**
 * Derive current prediction window from scoreboard + ball history, matching
 * PredictionService.submit_prediction eligibility checks.
 */
export function computePredictionOpportunity({ match, activeInnings, balls }) {
  const matchStatus = String(match?.status || "").toLowerCase();
  if (matchStatus === "completed" || matchStatus === "abandoned") {
    return {
      isMatchEligible: false,
      targetOver: null,
      currentOver: null,
      currentOverStarted: false,
      reason: `Predictions are closed because this match is ${matchStatus}.`,
    };
  }

  if (!activeInnings || typeof activeInnings.innings !== "number") {
    return {
      isMatchEligible: false,
      targetOver: null,
      currentOver: null,
      currentOverStarted: false,
      reason: "Waiting for an active innings to begin.",
    };
  }

  const legalBalls = Number.isFinite(activeInnings.legal_balls)
    ? activeInnings.legal_balls
    : 0;
  const currentOver = Math.floor(legalBalls / 6) + 1;
  const currentOverStarted = Array.isArray(balls)
    ? balls.some(
        (b) =>
          b?.event === "delivery" &&
          b?.delivery?.innings === activeInnings.innings &&
          b?.delivery?.over === currentOver
      )
    : false;

  const targetOver = currentOverStarted ? currentOver + 1 : currentOver;
  const oversLimit = match?.overs_limit;
  const format = String(match?.format || "").toUpperCase();

  if (
    format !== "TEST" &&
    typeof oversLimit === "number" &&
    targetOver > oversLimit
  ) {
    return {
      isMatchEligible: false,
      targetOver: null,
      currentOver,
      currentOverStarted,
      reason: "All overs in this innings have started or finished.",
    };
  }

  return {
    isMatchEligible: true,
    targetOver,
    currentOver,
    currentOverStarted,
    reason: null,
  };
}

export function formatSettlementLabel(prediction) {
  if (!prediction || prediction.status !== "scored") {
    return null;
  }
  if (prediction.points === 10) {
    return "Exact match (+10 pts)";
  }
  if (prediction.points === 3) {
    return "Adjacent bucket (+3 pts)";
  }
  return "No match (0 pts)";
}
