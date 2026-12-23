import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  Bot,
  MessageSquare,
  Radio,
  ShieldCheck,
  Sparkles,
  Trophy,
} from "lucide-react";

import MatchCard from "../components/cricket/MatchCard.jsx";
import EmptyState from "../components/feedback/EmptyState.jsx";
import ErrorMessage from "../components/feedback/ErrorMessage.jsx";
import LoadingSpinner from "../components/feedback/LoadingSpinner.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { sortMatchesForDisplay } from "../features/matches/matchUtils.js";
import SeoHead from "../seo/SeoHead.jsx";
import { listMatches } from "../services/api/matchesService.js";

const PLATFORM_FEATURES = [
  {
    icon: Activity,
    title: "Live Scores & Ball-by-Ball",
    description:
      "Follow every delivery in order with sequence-safe WebSocket updates and automatic PostgreSQL replay.",
  },
  {
    icon: Trophy,
    title: "Over Predictions & Leaderboard",
    description:
      "Pick run buckets (0–5, 6–10, 11+) before each over starts, earn points automatically, and track fan rankings.",
  },
  {
    icon: MessageSquare,
    title: "Real-Time Fan Chat",
    description:
      "Discuss every over live with fellow supporters inside AI-moderated match chat rooms.",
  },
  {
    icon: Sparkles,
    title: "AI Ball-by-Ball Commentary",
    description:
      "Read concise automated commentary generated asynchronously for committed deliveries without delaying live scores.",
  },
  {
    icon: Bot,
    title: "Ask Match AI Assistant",
    description:
      "Ask natural-language questions about live innings totals, batters, bowlers, and match status backed by real stats.",
  },
  {
    icon: ShieldCheck,
    title: "Admin Match & Scoring",
    description:
      "Manage fixtures, squad lineups, innings setup, and live ball simulation from a role-protected operator dashboard.",
  },
];

export default function Home() {
  const { isAuthenticated, isAdmin } = useAuth();
  const [matches, setMatches] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadMatches = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listMatches({ limit: 20, offset: 0 });
      setMatches(Array.isArray(data?.matches) ? data.matches : []);
    } catch (err) {
      setError(err?.message || "Unable to load matches.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadMatches();
  }, [loadMatches]);

  const sortedMatches = useMemo(() => sortMatchesForDisplay(matches), [matches]);
  const liveMatches = useMemo(
    () => sortedMatches.filter((m) => String(m?.status || "").toLowerCase() === "live"),
    [sortedMatches]
  );
  const nonLiveMatches = useMemo(
    () => sortedMatches.filter((m) => String(m?.status || "").toLowerCase() !== "live"),
    [sortedMatches]
  );
  const exploreMatches = useMemo(
    () => (nonLiveMatches.length > 0 ? nonLiveMatches : sortedMatches).slice(0, 4),
    [nonLiveMatches, sortedMatches]
  );

  return (
    <>
      <SeoHead
        title="Live Cricket Scores, Ball-by-Ball Updates & Predictions"
        description="Follow live cricket matches ball by ball on Krikbuzz Live with real-time scoreboards, over predictions, AI commentary, Ask Match, and fan chat."
        canonicalPath="/"
      />

      {/* Hero Section */}
      <section aria-labelledby="home-hero-title" className="kb-hero p-4 p-md-5 mb-4 mb-md-5">
        <div className="d-flex flex-column gap-3">
          <div className="d-flex flex-wrap align-items-center gap-2">
            <span className="badge text-bg-light text-dark fw-semibold d-inline-flex align-items-center gap-1">
              <Radio size={13} className="text-success" aria-hidden="true" />
              <span>Real-Time Cricket Match Centre</span>
            </span>
            {!loading && !error && liveMatches.length > 0 && (
              <span className="badge bg-success text-white fw-semibold kb-tabular">
                {liveMatches.length} Live {liveMatches.length === 1 ? "Match" : "Matches"}
              </span>
            )}
          </div>

          <h1 id="home-hero-title" className="display-6 fw-bold mb-0">
            Every delivery, prediction, and match insight in one place.
          </h1>

          <p className="kb-hero-subtitle mb-0">
            Follow live cricket scores and ball-by-ball updates, compete in over-by-over
            predictions, and join match discussions on Krikbuzz Live.
          </p>

          <div className="d-flex flex-wrap align-items-center gap-2 pt-1">
            <Link to="/matches" className="btn kb-hero-btn-primary px-4 d-inline-flex align-items-center">
              Explore Matches
            </Link>

            {isAuthenticated ? (
              isAdmin ? (
                <Link
                  to="/admin"
                  className="btn btn-outline-light kb-hero-btn-secondary px-4 d-inline-flex align-items-center"
                >
                  Admin Dashboard
                </Link>
              ) : (
                <Link
                  to="/matches"
                  className="btn btn-outline-light kb-hero-btn-secondary px-4 d-inline-flex align-items-center"
                >
                  Browse Live Directory
                </Link>
              )
            ) : (
              <>
                <Link
                  to="/signup"
                  className="btn btn-outline-light kb-hero-btn-secondary px-4 d-inline-flex align-items-center"
                >
                  Sign Up
                </Link>
                <Link
                  to="/login"
                  className="btn btn-link text-white text-decoration-underline px-2"
                >
                  Log In
                </Link>
              </>
            )}
          </div>
        </div>
      </section>

      {/* Featured / Live Matches Section */}
      <section aria-labelledby="featured-live-heading" className="mb-5">
        <div className="mb-3">
          <h2 id="featured-live-heading" className="h4 fw-bold mb-1">
            Featured &amp; Live Matches
          </h2>
          <p className="text-muted small mb-0">
            Active fixtures verified directly from the Krikbuzz Live match schedule.
          </p>
        </div>

        {loading && (
          <div className="kb-card p-4">
            <LoadingSpinner label="Loading live matches..." size="md" />
          </div>
        )}

        {!loading && error && (
          <ErrorMessage
            title="Could not load matches"
            message={error}
            onRetry={loadMatches}
          />
        )}

        {!loading && !error && matches.length === 0 && (
          <EmptyState
            title="No matches available yet"
            description="Scheduled and live cricket matches created in Krikbuzz Live will appear here."
            action={
              <Link to="/matches" className="btn btn-kb-secondary btn-sm">
                Go to Matches Directory
              </Link>
            }
          />
        )}

        {!loading && !error && matches.length > 0 && liveMatches.length > 0 && (
          <div className="row g-3">
            {liveMatches.map((match) => (
              <div key={match.id} className="col-12 col-md-6">
                <MatchCard match={match} featured />
              </div>
            ))}
          </div>
        )}

        {!loading && !error && matches.length > 0 && liveMatches.length === 0 && (
          <div className="kb-card p-4 d-flex flex-column flex-sm-row align-items-sm-center justify-content-between gap-3">
            <div>
              <h3 className="kb-section-title mb-1">No matches are live right now</h3>
              <p className="text-muted small mb-0">
                Explore scheduled and completed fixtures below or open the full match directory.
              </p>
            </div>
            <Link to="/matches" className="btn btn-kb-secondary btn-sm flex-shrink-0">
              Browse Directory
            </Link>
          </div>
        )}
      </section>

      {/* Platform Features Section */}
      <section aria-labelledby="platform-features-heading" className="mb-5">
        <div className="mb-3">
          <h2 id="platform-features-heading" className="h4 fw-bold mb-1">
            Built for Live Cricket Fans
          </h2>
          <p className="text-muted small mb-0">
            Platform capabilities powering Krikbuzz Live match centres.
          </p>
        </div>

        <div className="row g-3">
          {PLATFORM_FEATURES.map((feature) => {
            const IconComponent = feature.icon;
            return (
              <div key={feature.title} className="col-12 col-md-6 col-lg-4">
                <div className="kb-card p-4 h-100">
                  <div className="d-flex align-items-center gap-3 mb-2">
                    <span className="kb-feature-icon" aria-hidden="true">
                      <IconComponent size={18} />
                    </span>
                    <h3 className="kb-section-title mb-0">{feature.title}</h3>
                  </div>
                  <p className="text-muted small mb-0">{feature.description}</p>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Explore Matches Section */}
      {!loading && !error && exploreMatches.length > 0 && (
        <section aria-labelledby="explore-matches-heading">
          <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
            <div>
              <h2 id="explore-matches-heading" className="h4 fw-bold mb-1">
                Explore Matches
              </h2>
              <p className="text-muted small mb-0">
                Jump straight into a match centre by external match code.
              </p>
            </div>
            <Link to="/matches" className="btn btn-kb-primary btn-sm">
              View All Matches
            </Link>
          </div>

          <div className="row g-3">
            {exploreMatches.map((match) => (
              <div key={match.id} className="col-12 col-md-6">
                <MatchCard match={match} />
              </div>
            ))}
          </div>
        </section>
      )}
    </>
  );
}
