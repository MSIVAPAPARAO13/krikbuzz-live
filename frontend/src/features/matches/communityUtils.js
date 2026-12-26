/**
 * Pure normalization, deduplication, chronological sorting, and error-mapping
 * helpers for Fan Chat, AI Commentary, and Ask Match (Batch 6G + 6H).
 */

export const MAX_CHAT_HISTORY = 200;
export const MAX_COMMENTARY_HISTORY = 200;
export const MAX_ASK_HISTORY = 20;

export function formatTimeLabel(isoTimestamp) {
  if (!isoTimestamp) {
    return null;
  }
  const date = new Date(isoTimestamp);
  if (Number.isNaN(date.getTime())) {
    return null;
  }
  try {
    return new Intl.DateTimeFormat(undefined, { timeStyle: "short" }).format(date);
  } catch {
    return null;
  }
}

/**
 * Normalize both REST ChatMessagePublic ({ message_id, user, text, created_at })
 * and WebSocket chat_message.message ({ id, user_id, display_name, text, created_at }).
 */
export function normalizeChatMessage(raw) {
  if (!raw || typeof raw !== "object") {
    return null;
  }
  const id = raw.message_id ?? raw.id;
  const text = typeof raw.text === "string" ? raw.text : null;
  const displayName =
    (typeof raw.user === "string" && raw.user) ||
    (typeof raw.display_name === "string" && raw.display_name) ||
    null;

  if (id == null || !text || !displayName) {
    return null;
  }

  return {
    id,
    userId: raw.user_id ?? null,
    displayName,
    text,
    createdAt: raw.created_at || null,
  };
}

/**
 * Merge chat messages chronologically ascending by (createdAt, id) without duplicates.
 */
export function mergeChatMessages(
  existing,
  incoming,
  maxMessages = MAX_CHAT_HISTORY
) {
  const base = Array.isArray(existing) ? existing : [];
  const items = Array.isArray(incoming) ? incoming : [incoming];

  const byId = new Map();
  for (const msg of base) {
    const norm = normalizeChatMessage(msg) || (msg?.id != null ? msg : null);
    if (norm && norm.id != null) {
      byId.set(norm.id, norm);
    }
  }
  for (const raw of items) {
    const norm = normalizeChatMessage(raw);
    if (norm) {
      const prev = byId.get(norm.id);
      byId.set(norm.id, {
        ...prev,
        ...norm,
        userId: norm.userId ?? prev?.userId ?? null,
      });
    }
  }

  const sorted = Array.from(byId.values()).sort((a, b) => {
    const tA = a.createdAt ? Date.parse(a.createdAt) : 0;
    const tB = b.createdAt ? Date.parse(b.createdAt) : 0;
    if (!Number.isNaN(tA) && !Number.isNaN(tB) && tA !== tB) {
      return tA - tB;
    }
    return Number(a.id) - Number(b.id);
  });

  if (sorted.length > maxMessages) {
    return sorted.slice(sorted.length - maxMessages);
  }
  return sorted;
}

export function mapChatSubmitError(err) {
  if (err?.isNetworkError || err?.isTimeout) {
    return {
      message: "Unable to send message right now. Check your connection and try again.",
      retryAfterSeconds: null,
    };
  }
  const status = err?.status;
  if (status === 422) {
    const rawDetail = String(err?.message || "").toLowerCase();
    if (rawDetail.includes("not active")) {
      return {
        message: "Chat is closed because this match is no longer active.",
        retryAfterSeconds: null,
      };
    }
    return {
      message: "This message cannot be sent. Please revise it.",
      retryAfterSeconds: null,
    };
  }
  if (status === 503) {
    return {
      message: "Chat moderation is temporarily unavailable. Please try again.",
      retryAfterSeconds: null,
    };
  }
  if (status === 429) {
    return {
      message: "You're sending messages too quickly. Please wait a moment.",
      retryAfterSeconds:
        typeof err?.retryAfterSeconds === "number" && err.retryAfterSeconds > 0
          ? err.retryAfterSeconds
          : 10,
    };
  }
  if (status === 401 || status === 403) {
    return {
      message: "Please log in with a fan account to send chat messages.",
      retryAfterSeconds: null,
    };
  }
  return {
    message: err?.message || "Unable to send message. Please try again.",
    retryAfterSeconds: null,
  };
}

export function normalizeCommentaryEvent(payload) {
  if (!payload || payload.type !== "ai_commentary") {
    return null;
  }
  const text = typeof payload.text === "string" ? payload.text.trim() : "";
  if (!text) {
    return null;
  }
  const sequenceNo = Number.isInteger(payload.sequence_no)
    ? payload.sequence_no
    : null;
  const key =
    sequenceNo !== null
      ? `seq:${sequenceNo}`
      : `txt:${payload.created_at || ""}:${text}`;

  return {
    key,
    sequenceNo,
    text,
    createdAt: payload.created_at || null,
  };
}

/**
 * Deduplicate and order session AI commentary chronologically by sequence_no.
 */
export function mergeCommentaryEvents(
  existing,
  payload,
  maxItems = MAX_COMMENTARY_HISTORY
) {
  const norm = normalizeCommentaryEvent(payload);
  const base = Array.isArray(existing) ? existing : [];
  if (!norm) {
    return base;
  }
  if (base.some((item) => item.key === norm.key)) {
    return base;
  }

  const next = [...base, norm].sort((a, b) => {
    if (a.sequenceNo !== null && b.sequenceNo !== null && a.sequenceNo !== b.sequenceNo) {
      return a.sequenceNo - b.sequenceNo;
    }
    const tA = a.createdAt ? Date.parse(a.createdAt) : 0;
    const tB = b.createdAt ? Date.parse(b.createdAt) : 0;
    return tA - tB;
  });

  if (next.length > maxItems) {
    return next.slice(next.length - maxItems);
  }
  return next;
}

/**
 * Attach incoming live AI commentary text onto the matching delivery item
 * in the BallByBallSection stream so commentary appears inline immediately.
 */
export function attachCommentaryToBalls(existingBalls, commentaryPayload) {
  if (
    !Array.isArray(existingBalls) ||
    !commentaryPayload ||
    commentaryPayload.type !== "ai_commentary"
  ) {
    return existingBalls;
  }
  const seq = commentaryPayload.sequence_no;
  const text =
    typeof commentaryPayload.text === "string"
      ? commentaryPayload.text.trim()
      : "";
  if (!Number.isInteger(seq) || !text) {
    return existingBalls;
  }

  let changed = false;
  const next = existingBalls.map((item) => {
    if (item?.event === "delivery" && item?.delivery?.sequence === seq) {
      if (item.delivery.commentary === text) {
        return item;
      }
      changed = true;
      return {
        ...item,
        delivery: {
          ...item.delivery,
          commentary: text,
        },
      };
    }
    return item;
  });
  return changed ? next : existingBalls;
}

/**
 * Normalize and deduplicate ai_innings_summary WebSocket payloads by innings number.
 */
export function mergeInningsSummaries(existing, payload) {
  if (!payload || payload.type !== "ai_innings_summary") {
    return Array.isArray(existing) ? existing : [];
  }
  const innings = Number.isInteger(payload.innings) ? payload.innings : null;
  const highlights = Array.isArray(payload.highlights)
    ? payload.highlights
        .map((h) => (typeof h === "string" ? h.trim() : ""))
        .filter(Boolean)
        .slice(0, 3)
    : [];
  if (innings === null || highlights.length === 0) {
    return Array.isArray(existing) ? existing : [];
  }

  const normalized = {
    innings,
    battingTeam: payload.batting_team || "Batting Team",
    bowlingTeam: payload.bowling_team || "Bowling Team",
    score: payload.score || null,
    highlights,
    createdAt: payload.created_at || null,
  };

  const base = Array.isArray(existing) ? existing : [];
  const filtered = base.filter((item) => item.innings !== innings);
  return [...filtered, normalized].sort((a, b) => a.innings - b.innings);
}
