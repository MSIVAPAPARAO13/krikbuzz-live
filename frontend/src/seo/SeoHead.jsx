import { Helmet } from "react-helmet-async";

import { getSiteUrl } from "../config/env.js";

const SITE_NAME = "Krikbuzz Live";
const DEFAULT_DESCRIPTION =
  "Real-time cricket match centre with live ball-by-ball scores, AI commentary, over predictions, and fan leaderboards.";

/**
 * Build public match-specific SEO metadata without exposing any private data.
 */
export function buildMatchSeo(match, matchCode) {
  if (!match) {
    const code = matchCode ? String(matchCode).trim() : "Match";
    return {
      title: `${code} Live Cricket Score & Ball-by-Ball`,
      description: `Follow live ball-by-ball updates, scoreboard, AI commentary, and predictions for match ${code} on Krikbuzz Live.`,
      canonicalPath: `/matches/${encodeURIComponent(code)}`,
    };
  }
  const teamA = match.team_a?.short_name || match.team_a?.name || "Team A";
  const teamB = match.team_b?.short_name || match.team_b?.name || "Team B";
  const statusLabel = match.status ? match.status.toUpperCase() : "MATCH";
  return {
    title: `${teamA} vs ${teamB} (${match.format}) — ${statusLabel}`,
    description: `${teamA} vs ${teamB} ${match.format} cricket match${
      match.venue ? ` at ${match.venue}` : ""
    }. Live scoreboard, ball-by-ball updates, fan predictions, and AI commentary.`,
    canonicalPath: `/matches/${encodeURIComponent(match.id)}`,
  };
}

/**
 * Reusable SEO metadata manager backed by react-helmet-async.
 * Sets unique titles, descriptions, canonical URLs, Open Graph, Twitter cards,
 * and `noindex,nofollow` for auth and admin routes.
 */
export default function SeoHead({
  title,
  description = DEFAULT_DESCRIPTION,
  canonicalPath,
  noindex = false,
  ogType = "website",
}) {
  const fullTitle = title ? `${title} | ${SITE_NAME}` : SITE_NAME;
  const siteUrl = getSiteUrl();
  const canonicalUrl = canonicalPath
    ? `${siteUrl}${canonicalPath.startsWith("/") ? canonicalPath : `/${canonicalPath}`}`
    : null;

  return (
    <Helmet>
      <title>{fullTitle}</title>
      <meta name="description" content={description} />
      {noindex ? (
        <meta name="robots" content="noindex,nofollow" />
      ) : (
        <meta name="robots" content="index,follow" />
      )}
      {canonicalUrl && !noindex && <link rel="canonical" href={canonicalUrl} />}

      <meta property="og:site_name" content={SITE_NAME} />
      <meta property="og:type" content={ogType} />
      <meta property="og:title" content={fullTitle} />
      <meta property="og:description" content={description} />
      {canonicalUrl && !noindex && (
        <meta property="og:url" content={canonicalUrl} />
      )}

      <meta name="twitter:card" content="summary" />
      <meta name="twitter:title" content={fullTitle} />
      <meta name="twitter:description" content={description} />
    </Helmet>
  );
}
