import ResponsiveTable from "../common/ResponsiveTable.jsx";
import {
  computeEconomyRate,
  computeStrikeRate,
  formatOversFromBalls,
} from "../../features/matches/matchCenterUtils.js";

export default function ScoreboardSection({
  scoreboard,
  selectedInningsNo,
  onSelectInnings,
  matchStatus,
}) {
  const inningsList = Array.isArray(scoreboard?.innings) ? scoreboard.innings : [];

  if (inningsList.length === 0) {
    return (
      <section aria-labelledby="scoreboard-heading" className="kb-card p-4 mb-4">
        <h2 id="scoreboard-heading" className="kb-section-title mb-2">
          Scoreboard
        </h2>
        <p className="text-muted small mb-0">
          No innings data is available yet for this match.
        </p>
      </section>
    );
  }

  const activeInnings =
    inningsList.find((inn) => inn.innings === selectedInningsNo) || inningsList[0];

  const batters = Array.isArray(activeInnings?.batters) ? activeInnings.batters : [];
  const bowlers = Array.isArray(activeInnings?.bowlers) ? activeInnings.bowlers : [];
  const extras = activeInnings?.extras || {
    wides: 0,
    noballs: 0,
    byes: 0,
    leg_byes: 0,
    penalties: 0,
  };
  const totalExtras =
    (extras.wides || 0) +
    (extras.noballs || 0) +
    (extras.byes || 0) +
    (extras.leg_byes || 0) +
    (extras.penalties || 0);

  const hasFours = batters.some((b) => typeof b.fours === "number");
  const hasSixes = batters.some((b) => typeof b.sixes === "number");
  const hasDismissalText = batters.some((b) => Boolean(b.dismissal_text));

  const batterColumns = [
    {
      key: "name",
      header: "Batter",
      render: (b) => (
        <div className="d-flex flex-column">
          <span className="fw-semibold text-body">
            {b.name || `Player #${b.player_id}`}
            {b.is_striker ? " *" : ""}
          </span>
          {hasDismissalText && b.dismissal_text ? (
            <span className="text-muted small">{b.dismissal_text}</span>
          ) : (
            <span className="text-muted small">
              {b.is_out ? "Out" : "Not out"}
            </span>
          )}
        </div>
      ),
    },
    { key: "runs", header: "R", align: "end", numeric: true },
    { key: "balls_faced", header: "B", align: "end", numeric: true },
    ...(hasFours
      ? [{ key: "fours", header: "4s", align: "end", numeric: true, render: (b) => b.fours ?? "-" }]
      : []),
    ...(hasSixes
      ? [{ key: "sixes", header: "6s", align: "end", numeric: true, render: (b) => b.sixes ?? "-" }]
      : []),
    {
      key: "strike_rate",
      header: "SR",
      align: "end",
      numeric: true,
      render: (b) => computeStrikeRate(b.runs, b.balls_faced),
    },
  ];

  const hasMaidens = bowlers.some((b) => typeof b.maidens === "number");
  const hasWickets = bowlers.some((b) => typeof b.wickets === "number");
  const hasBowlerExtras = bowlers.some(
    (b) => typeof b.wides === "number" || typeof b.noballs === "number"
  );

  const bowlerColumns = [
    {
      key: "name",
      header: "Bowler",
      render: (b) => (
        <span className="fw-semibold text-body">
          {b.name || `Player #${b.player_id}`}
        </span>
      ),
    },
    {
      key: "overs",
      header: "O",
      align: "end",
      numeric: true,
      render: (b) => formatOversFromBalls(b.balls),
    },
    ...(hasMaidens
      ? [{ key: "maidens", header: "M", align: "end", numeric: true, render: (b) => b.maidens ?? 0 }]
      : []),
    { key: "runs_conceded", header: "R", align: "end", numeric: true },
    ...(hasWickets
      ? [{ key: "wickets", header: "W", align: "end", numeric: true, render: (b) => b.wickets ?? 0 }]
      : []),
    {
      key: "economy",
      header: "Econ",
      align: "end",
      numeric: true,
      render: (b) => computeEconomyRate(b.runs_conceded, b.balls),
    },
    ...(hasBowlerExtras
      ? [
          {
            key: "wd_nb",
            header: "Wd/Nb",
            align: "end",
            numeric: true,
            render: (b) => `${b.wides ?? 0}/${b.noballs ?? 0}`,
          },
        ]
      : []),
  ];

  const showScheduledHint =
    String(matchStatus || "").toLowerCase() === "scheduled" &&
    activeInnings.legal_balls === 0 &&
    activeInnings.runs === 0 &&
    batters.length === 0;

  return (
    <section aria-labelledby="scoreboard-heading" className="mb-4">
      <div className="kb-card p-3 p-md-4 mb-4">
        <div className="d-flex flex-column flex-md-row align-items-md-center justify-content-between gap-3 pb-3 mb-3 border-bottom">
          <div>
            <h2 id="scoreboard-heading" className="kb-section-title mb-1">
              Scoreboard
            </h2>
            <p className="text-muted small mb-0">
              Innings {activeInnings.innings} totals from official match scoring logs.
            </p>
          </div>

          <div
            className="d-flex flex-wrap gap-2"
            role="tablist"
            aria-label="Select innings"
          >
            {inningsList.map((inn) => {
              const isSelected = inn.innings === activeInnings.innings;
              return (
                <button
                  key={inn.innings}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  className={`btn btn-sm kb-innings-tab kb-tabular ${
                    isSelected ? "active" : ""
                  }`.trim()}
                  onClick={() => onSelectInnings(inn.innings)}
                >
                  Innings {inn.innings} ({inn.runs}/{inn.wickets})
                </button>
              );
            })}
          </div>
        </div>

        {showScheduledHint ? (
          <div className="alert alert-light border mb-0 small text-muted" role="status">
            Scorecard statistics will populate automatically once the first delivery is bowled.
          </div>
        ) : (
          <div className="row g-3 align-items-center">
            <div className="col-12 col-md-6">
              <div className="small text-muted fw-semibold text-uppercase mb-1">
                Innings {activeInnings.innings}
              </div>
              <div className="d-flex flex-wrap align-items-baseline gap-2">
                <span className="display-6 fw-bold kb-tabular text-body">
                  {activeInnings.runs}/{activeInnings.wickets}
                </span>
                <span className="fs-5 text-muted kb-tabular">
                  ({activeInnings.overs} ov)
                </span>
              </div>
              <div className="text-muted small mt-1 kb-tabular">
                Run Rate: <strong className="text-body">{Number(activeInnings.run_rate ?? 0).toFixed(2)}</strong>
                {" · "}
                Legal Balls: <strong className="text-body">{activeInnings.legal_balls}</strong>
              </div>
            </div>

            <div className="col-12 col-md-6">
              <div className="border rounded p-3 bg-light">
                <div className="d-flex align-items-center justify-content-between mb-1">
                  <span className="small fw-semibold text-body">Extras Breakdown</span>
                  <span className="small fw-bold kb-tabular">{totalExtras} total</span>
                </div>
                <div className="small text-muted kb-tabular">
                  Wides: {extras.wides ?? 0} · No-balls: {extras.noballs ?? 0} · Byes:{" "}
                  {extras.byes ?? 0} · Leg-byes: {extras.leg_byes ?? 0} · Penalties:{" "}
                  {extras.penalties ?? 0}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Batting & Bowling Tables */}
      {!showScheduledHint && (
        <div className="row g-4">
          <div className="col-12 col-lg-6">
            <div className="kb-card p-3 p-md-4 h-100">
              <h3 className="kb-section-title mb-3">
                Batting Scorecard (Innings {activeInnings.innings})
              </h3>
              <ResponsiveTable
                caption={`Innings ${activeInnings.innings} batting scorecard`}
                columns={batterColumns}
                rows={batters}
                rowKey={(b) => b.player_id}
                emptyMessage="No batting entries recorded in this innings yet."
              />
            </div>
          </div>

          <div className="col-12 col-lg-6">
            <div className="kb-card p-3 p-md-4 h-100">
              <h3 className="kb-section-title mb-3">
                Bowling Figures (Innings {activeInnings.innings})
              </h3>
              <ResponsiveTable
                caption={`Innings ${activeInnings.innings} bowling figures`}
                columns={bowlerColumns}
                rows={bowlers}
                rowKey={(b) => b.player_id}
                emptyMessage="No bowling entries recorded in this innings yet."
              />
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
