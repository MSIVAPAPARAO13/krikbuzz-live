import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Calendar, MapPin, RefreshCw, Trophy } from "lucide-react";
import { Link, useParams } from "react-router-dom";

import PageHeader from "../components/common/PageHeader.jsx";
import StatusBadge from "../components/common/StatusBadge.jsx";
import BallByBallSection from "../components/cricket/BallByBallSection.jsx";
import AICommentarySection from "../components/cricket/AICommentarySection.jsx";
import AskMatchSection from "../components/cricket/AskMatchSection.jsx";
import FanChatSection from "../components/cricket/FanChatSection.jsx";
import LeaderboardSection from "../components/cricket/LeaderboardSection.jsx";
import LiveStatusIndicator from "../components/cricket/LiveStatusIndicator.jsx";
import PredictionsSection from "../components/cricket/PredictionsSection.jsx";
import ScoreboardSection from "../components/cricket/ScoreboardSection.jsx";
import EmptyState from "../components/feedback/EmptyState.jsx";
import ErrorMessage from "../components/feedback/ErrorMessage.jsx";
import LoadingSpinner from "../components/feedback/LoadingSpinner.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import {
  buildPlayerNameMap,
  buildTeamNameMap,
  selectDefaultInningsNo,
} from "../features/matches/matchCenterUtils.js";
import { formatMatchStartTime } from "../features/matches/matchUtils.js";
import {
  attachCommentaryToBalls,
  mergeChatMessages,
  mergeCommentaryEvents,
  mergeInningsSummaries,
} from "../features/matches/communityUtils.js";
import {
  getMaxBallSequence,
  mergeBallStreamEvent,
} from "../features/matches/predictionUtils.js";
import { useMatchWebSocket } from "../hooks/useMatchWebSocket.js";
import SeoHead, { buildMatchSeo } from "../seo/SeoHead.jsx";
import { getChatHistory } from "../services/api/chatService.js";
import { listMatches } from "../services/api/matchesService.js";
import { getLeaderboard, getMyPredictions } from "../services/api/predictionsService.js";
import { getMatchBalls, getMatchScoreboard } from "../services/api/scoringService.js";

export default function MatchDetailPage({ wsImpl, wsApiBaseUrl } = {}) {
  const { matchCode } = useParams();
  const { user, isAuthenticated, isFan } = useAuth();

  const [match, setMatch] = useState(null);
  const [scoreboard, setScoreboard] = useState(null);
  const [balls, setBalls] = useState([]);
  const [selectedInningsNo, setSelectedInningsNo] = useState(1);

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState(null);

  // Batch 6E: Real-time WebSocket initial cursor captured once per match load.
  const [wsInitialSince, setWsInitialSince] = useState(null);

  // Batch 6F: Predictions & Leaderboard state.
  const [predictionsByKey, setPredictionsByKey] = useState({});
  const [lastSettlement, setLastSettlement] = useState(null);
  const [leaderboardEntries, setLeaderboardEntries] = useState([]);
  const [leaderboardLoading, setLeaderboardLoading] = useState(true);
  const [leaderboardRefreshing, setLeaderboardRefreshing] = useState(false);
  const [leaderboardError, setLeaderboardError] = useState(null);
  const [leaderboardNote, setLeaderboardNote] = useState(null);

  // Batch 6G/6H: Fan Chat & AI Commentary state.
  const [chatMessages, setChatMessages] = useState([]);
  const [chatLoading, setChatLoading] = useState(true);
  const [chatError, setChatError] = useState(null);
  const [commentaryItems, setCommentaryItems] = useState([]);
  const [inningsSummaries, setInningsSummaries] = useState([]);

  const mountedRef = useRef(true);
  const scoreboardSyncRef = useRef({ inFlight: false, pending: false });
  const settledKeysRef = useRef(new Set());
  const leaderboardEventKeyRef = useRef(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadLeaderboard = useCallback(
    async ({ silent = false } = {}) => {
      if (silent) {
        setLeaderboardRefreshing(true);
      } else {
        setLeaderboardLoading(true);
      }
      setLeaderboardError(null);
      try {
        const board = await getLeaderboard(matchCode, { limit: 20, offset: 0 });
        if (!mountedRef.current) return;
        setLeaderboardEntries(Array.isArray(board?.entries) ? board.entries : []);
      } catch (err) {
        if (!mountedRef.current) return;
        if (err?.status !== 404) {
          setLeaderboardError(err?.message || "Unable to load leaderboard.");
        }
      } finally {
        if (mountedRef.current) {
          setLeaderboardLoading(false);
          setLeaderboardRefreshing(false);
        }
      }
    },
    [matchCode]
  );

  const loadChat = useCallback(async () => {
    setChatLoading(true);
    setChatError(null);
    try {
      const data = await getChatHistory(matchCode, { limit: 50, offset: 0 });
      if (!mountedRef.current) return;
      const incoming = Array.isArray(data?.messages) ? data.messages : [];
      setChatMessages((prev) => mergeChatMessages(prev, incoming));
    } catch (err) {
      if (!mountedRef.current) return;
      if (err?.status !== 404) {
        setChatError(err?.message || "Unable to load fan chat.");
      }
    } finally {
      if (mountedRef.current) {
        setChatLoading(false);
      }
    }
  }, [matchCode]);

  const loadMatchCentre = useCallback(
    async ({ silent = false } = {}) => {
      if (silent) {
        setRefreshing(true);
      } else {
        setLoading(true);
        setWsInitialSince(null);
      }
      setError(null);
      setNotFound(false);

      try {
        const [sb, ballData, list] = await Promise.all([
          getMatchScoreboard(matchCode),
          getMatchBalls(matchCode, { since: 0 }),
          listMatches({ limit: 100, offset: 0 }).catch(() => null),
        ]);

        if (!mountedRef.current) return;

        const found =
          (list?.matches || []).find((m) => m.id === matchCode) || null;
        const incomingBalls = Array.isArray(ballData?.balls) ? ballData.balls : [];

        setMatch(found);
        setScoreboard(sb);
        setBalls(incomingBalls);

        const persistedCommentary = incomingBalls
          .filter(
            (ev) =>
              ev?.event === "delivery" &&
              ev?.delivery?.commentary &&
              String(ev.delivery.commentary).trim()
          )
          .map((ev) => ({
            type: "ai_commentary",
            match_id: matchCode,
            sequence_no: ev.delivery.sequence,
            text: String(ev.delivery.commentary).trim(),
            created_at: null,
          }));
        if (persistedCommentary.length > 0) {
          setCommentaryItems((prev) => {
            let next = prev;
            for (const note of persistedCommentary) {
              next = mergeCommentaryEvents(next, note);
            }
            return next;
          });
        }

        if (!silent) {
          setWsInitialSince(getMaxBallSequence(incomingBalls));
        }

        const inningsList = Array.isArray(sb?.innings) ? sb.innings : [];
        if (inningsList.length > 0) {
          setSelectedInningsNo((prev) => {
            if (!silent) {
              return selectDefaultInningsNo(inningsList);
            }
            const stillExists = inningsList.some((inn) => inn.innings === prev);
            return stillExists ? prev : selectDefaultInningsNo(inningsList);
          });
        }
      } catch (err) {
        if (!mountedRef.current) return;
        if (err?.status === 404) {
          setNotFound(true);
        } else {
          setError(err?.message || "Unable to load match details.");
        }
      } finally {
        if (mountedRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [matchCode]
  );

  useEffect(() => {
    setPredictionsByKey({});
    setLastSettlement(null);
    setLeaderboardEntries([]);
    setLeaderboardNote(null);
    setChatMessages([]);
    setChatError(null);
    setCommentaryItems([]);
    setInningsSummaries([]);
    settledKeysRef.current = new Set();
    leaderboardEventKeyRef.current = null;
    scoreboardSyncRef.current = { inFlight: false, pending: false };

    loadMatchCentre({ silent: false });
    loadLeaderboard({ silent: false });
    loadChat();
  }, [matchCode, loadMatchCentre, loadLeaderboard, loadChat]);

  const loadMyPredictions = useCallback(async () => {
    if (!isAuthenticated || !isFan || !matchCode) {
      setPredictionsByKey({});
      return;
    }
    try {
      const data = await getMyPredictions(matchCode);
      if (!mountedRef.current) return;
      const items = Array.isArray(data?.predictions) ? data.predictions : [];
      if (items.length === 0) return;
      setPredictionsByKey((prev) => {
        const next = { ...prev };
        for (const item of items) {
          if (typeof item?.innings === "number" && typeof item?.over === "number") {
            next[`${item.innings}:${item.over}`] = item;
          }
        }
        return next;
      });
    } catch {
      // Ignore transient hydration failures; user can still submit or retry.
    }
  }, [matchCode, isAuthenticated, isFan]);

  useEffect(() => {
    loadMyPredictions();
  }, [loadMyPredictions]);

  const refreshScoreboardCoalesced = useCallback(async () => {
    if (scoreboardSyncRef.current.inFlight) {
      scoreboardSyncRef.current.pending = true;
      return;
    }
    scoreboardSyncRef.current.inFlight = true;
    try {
      do {
        scoreboardSyncRef.current.pending = false;
        const sb = await getMatchScoreboard(matchCode);
        if (!mountedRef.current) return;
        setScoreboard(sb);
      } while (scoreboardSyncRef.current.pending && mountedRef.current);
    } catch {
      // Preserve last valid scoreboard on transient refresh error.
    } finally {
      scoreboardSyncRef.current.inFlight = false;
    }
  }, [matchCode]);

  const statusNormalized = String(match?.status || "").toLowerCase();
  const isFinished = statusNormalized === "completed" || statusNormalized === "abandoned";
  const wsEnabled = Boolean(
    !loading &&
      !notFound &&
      !error &&
      scoreboard &&
      wsInitialSince !== null &&
      !isFinished
  );

  const handleWsBall = useCallback(
    (payload) => {
      if (payload?.match_id && payload.match_id !== matchCode) {
        return;
      }
      setBalls((prev) => mergeBallStreamEvent(prev, payload));
      if (Number.isInteger(payload?.innings)) {
        setSelectedInningsNo((prev) => (prev ? prev : payload.innings));
      }
      refreshScoreboardCoalesced();
    },
    [matchCode, refreshScoreboardCoalesced]
  );

  const handleWsPredictionSettled = useCallback(
    (payload) => {
      if (!payload || (payload.match_id && payload.match_id !== matchCode)) {
        return;
      }
      const key = `${payload.innings}:${payload.over}`;
      if (settledKeysRef.current.has(key)) {
        return;
      }
      settledKeysRef.current.add(key);

      setLastSettlement({
        innings: payload.innings,
        over: payload.over,
        actual_runs: payload.actual_runs,
        actual_bucket: payload.actual_bucket,
        settled_count: payload.settled_count,
      });

      if (user?.id && Array.isArray(payload.results)) {
        const myResult = payload.results.find((r) => r.user_id === user.id);
        if (myResult) {
          setPredictionsByKey((prev) => ({
            ...prev,
            [key]: {
              innings: payload.innings,
              over: payload.over,
              bucket: myResult.bucket,
              actual_bucket: myResult.actual_bucket || payload.actual_bucket,
              points: myResult.points,
              status: myResult.status || "scored",
            },
          }));
        }
      }
    },
    [matchCode, user?.id]
  );

  const handleWsLeaderboardUpdate = useCallback(
    (payload) => {
      if (!payload || (payload.match_id && payload.match_id !== matchCode)) {
        return;
      }
      const eventKey = `${payload.innings}:${payload.over}:${JSON.stringify(payload.entries || [])}`;
      if (leaderboardEventKeyRef.current === eventKey) {
        return;
      }
      leaderboardEventKeyRef.current = eventKey;

      if (Array.isArray(payload.entries)) {
        setLeaderboardEntries(payload.entries);
        setLeaderboardError(null);
        setLeaderboardLoading(false);
        if (payload.innings && payload.over) {
          setLeaderboardNote(`Updated after Innings ${payload.innings}, Over ${payload.over}`);
        }
      } else {
        loadLeaderboard({ silent: true });
      }
    },
    [matchCode, loadLeaderboard]
  );

  const handleWsChatMessage = useCallback(
    (payload) => {
      if (!payload || (payload.match_id && payload.match_id !== matchCode)) {
        return;
      }
      if (payload.message) {
        setChatMessages((prev) => mergeChatMessages(prev, payload.message));
      }
    },
    [matchCode]
  );

  const handleWsCommentary = useCallback(
    (payload) => {
      if (!payload || (payload.match_id && payload.match_id !== matchCode)) {
        return;
      }
      setCommentaryItems((prev) => mergeCommentaryEvents(prev, payload));
      setBalls((prev) => attachCommentaryToBalls(prev, payload));
    },
    [matchCode]
  );

  const handleWsInningsSummary = useCallback(
    (payload) => {
      if (!payload || (payload.match_id && payload.match_id !== matchCode)) {
        return;
      }
      setInningsSummaries((prev) => mergeInningsSummaries(prev, payload));
    },
    [matchCode]
  );

  const wsState = useMatchWebSocket({
    matchCode,
    initialSince: wsInitialSince ?? 0,
    enabled: wsEnabled,
    WebSocketImpl: wsImpl,
    apiBaseUrl: wsApiBaseUrl,
    onBall: handleWsBall,
    onChatMessage: handleWsChatMessage,
    onCommentary: handleWsCommentary,
    onInningsSummary: handleWsInningsSummary,
    onPredictionSettled: handleWsPredictionSettled,
    onLeaderboardUpdate: handleWsLeaderboardUpdate,
  });

  const handleChatMessageSent = useCallback((savedMessage) => {
    if (savedMessage) {
      setChatMessages((prev) => mergeChatMessages(prev, savedMessage));
    }
  }, []);

  const handlePredictionSaved = useCallback((saved) => {
    if (!saved || typeof saved.innings !== "number" || typeof saved.over !== "number") {
      return;
    }
    const key = `${saved.innings}:${saved.over}`;
    setPredictionsByKey((prev) => ({
      ...prev,
      [key]: saved,
    }));
  }, []);

  const handleManualRefresh = useCallback(() => {
    loadMatchCentre({ silent: true });
    loadLeaderboard({ silent: true });
  }, [loadMatchCentre, loadLeaderboard]);

  const activeInnings = useMemo(() => {
    const inningsList = Array.isArray(scoreboard?.innings) ? scoreboard.innings : [];
    return inningsList.find((inn) => inn.innings === selectedInningsNo) || inningsList[0] || null;
  }, [scoreboard, selectedInningsNo]);

  const playerNames = useMemo(() => buildPlayerNameMap(scoreboard), [scoreboard]);
  const teamNames = useMemo(() => buildTeamNameMap(match), [match]);
  const seo = buildMatchSeo(match, matchCode);

  const formattedStart = formatMatchStartTime(match?.start_at);
  const tossSummary =
    match?.toss_winner?.name && match?.toss_decision
      ? `${match.toss_winner.name} won the toss and elected to ${match.toss_decision}`
      : null;

  const headerTitle = match
    ? `${match.team_a?.name || "Team A"} vs ${match.team_b?.name || "Team B"}`
    : `Match: ${matchCode}`;

  const headerSubtitle = match
    ? [
        match.format,
        typeof match.overs_limit === "number" ? `${match.overs_limit} overs` : null,
        match.team_a?.short_name && match.team_b?.short_name
          ? `${match.team_a.short_name} vs ${match.team_b.short_name}`
          : null,
      ]
        .filter(Boolean)
        .join(" · ")
    : "Cricket Match Centre";

  return (
    <>
      <SeoHead
        title={seo.title}
        description={seo.description}
        canonicalPath={seo.canonicalPath}
      />

      <PageHeader
        title={headerTitle}
        subtitle={headerSubtitle}
        badge={
          <div className="d-inline-flex flex-wrap align-items-center gap-2">
            {match ? <StatusBadge status={match.status} /> : null}
            <LiveStatusIndicator
              status={wsState.status}
              errorMessage={wsState.error?.message}
              enabled={wsEnabled}
            />
          </div>
        }
        actions={
          <>
            {!notFound && (
              <button
                type="button"
                className="btn btn-kb-secondary btn-sm d-inline-flex align-items-center gap-1"
                onClick={handleManualRefresh}
                disabled={loading || refreshing}
                aria-label="Refresh match scoreboard and deliveries"
              >
                <RefreshCw size={14} aria-hidden="true" />
                <span>{refreshing ? "Refreshing..." : "Refresh"}</span>
              </button>
            )}
            <Link to="/matches" className="btn btn-kb-secondary btn-sm">
              Back to Matches
            </Link>
          </>
        }
      />

      {loading && (
        <div className="py-4">
          <LoadingSpinner label="Loading match centre..." size="md" />
        </div>
      )}

      {!loading && notFound && (
        <EmptyState
          title="Match not found"
          description={`No active match exists for code "${matchCode}".`}
          action={
            <Link to="/matches" className="btn btn-kb-primary btn-sm">
              Browse Matches
            </Link>
          }
        />
      )}

      {!loading && !notFound && error && (
        <ErrorMessage
          title="Could not load match"
          message={error}
          onRetry={() => loadMatchCentre({ silent: false })}
        />
      )}

      {!loading && !notFound && !error && scoreboard && (
        <>
          <section aria-label="Match information" className="kb-card p-3 mb-4">
            <div className="d-flex flex-column gap-2">
              {match && (
                <div className="d-flex flex-wrap align-items-center gap-3 text-muted small">
                  {match.venue && (
                    <span className="d-inline-flex align-items-center gap-1">
                      <MapPin size={14} aria-hidden="true" />
                      <span>{match.venue}</span>
                    </span>
                  )}
                  {formattedStart && (
                    <span className="d-inline-flex align-items-center gap-1 kb-tabular">
                      <Calendar size={14} aria-hidden="true" />
                      <span>{formattedStart}</span>
                    </span>
                  )}
                  <span className="kb-tabular">Code: {match.id}</span>
                </div>
              )}

              {tossSummary && (
                <p className="small text-muted mb-0">{tossSummary}.</p>
              )}

              {statusNormalized === "completed" && (
                <div className="alert alert-success small mb-0 d-flex align-items-center gap-2">
                  <Trophy size={16} className="flex-shrink-0" aria-hidden="true" />
                  <span>
                    {match?.result_summary ||
                      (match?.winner?.name
                        ? `Match completed — Winner: ${match.winner.name}`
                        : "Match completed.")}
                  </span>
                </div>
              )}

              {statusNormalized === "abandoned" && (
                <div className="alert alert-warning small mb-0" role="status">
                  {match?.result_summary || "This match was abandoned."}
                </div>
              )}

              {statusNormalized === "scheduled" && (
                <div className="alert alert-info small mb-0" role="status">
                  Match is scheduled
                  {formattedStart ? ` for ${formattedStart}` : ""}. Live scoring will begin once play starts.
                </div>
              )}
            </div>
          </section>

          <ScoreboardSection
            scoreboard={scoreboard}
            selectedInningsNo={selectedInningsNo}
            onSelectInnings={setSelectedInningsNo}
            matchStatus={match?.status}
          />

          <div className="row g-4 align-items-start">
            <div className="col-12 col-lg-7">
              <BallByBallSection
                balls={balls}
                selectedInningsNo={selectedInningsNo}
                playerNames={playerNames}
                teamNames={teamNames}
              />
            </div>

            <div className="col-12 col-lg-5 d-flex flex-column gap-4">
              <PredictionsSection
                matchCode={matchCode}
                match={match}
                activeInnings={activeInnings}
                balls={balls}
                predictionsByKey={predictionsByKey}
                lastSettlement={lastSettlement}
                onPredictionSaved={handlePredictionSaved}
                onMatchStateRefresh={() => {
                  loadMatchCentre({ silent: true });
                  loadMyPredictions();
                }}
              />

              <LeaderboardSection
                entries={leaderboardEntries}
                loading={leaderboardLoading}
                refreshing={leaderboardRefreshing}
                error={leaderboardError}
                onRetry={() => loadLeaderboard({ silent: false })}
                onRefresh={() => loadLeaderboard({ silent: true })}
                lastUpdatedNote={leaderboardNote}
              />
            </div>
          </div>

          <div className="row g-4 mt-1 align-items-start">
            <div className="col-12 col-lg-7">
              <FanChatSection
                matchCode={matchCode}
                matchStatus={match?.status}
                messages={chatMessages}
                loading={chatLoading}
                error={chatError}
                wsReconnecting={wsState.isReconnecting}
                onRetry={loadChat}
                onMessageSent={handleChatMessageSent}
              />
            </div>

            <div className="col-12 col-lg-5 d-flex flex-column gap-4">
              <AICommentarySection
                items={commentaryItems}
                inningsSummaries={inningsSummaries}
              />
              <AskMatchSection matchCode={matchCode} />
            </div>
          </div>
        </>
      )}
    </>
  );
}
