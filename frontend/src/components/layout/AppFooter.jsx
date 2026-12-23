import { Link } from "react-router-dom";

import useSystemStatus from "../../hooks/useSystemStatus.js";
import StatusBadge from "../common/StatusBadge.jsx";

export default function AppFooter() {
  const { status, message } = useSystemStatus();

  return (
    <footer className="kb-footer py-4 mt-auto">
      <div className="container kb-container d-flex flex-column flex-sm-row align-items-sm-center justify-content-between gap-2 small">
        <div>
          <span className="fw-semibold text-body">Krikbuzz Live</span>
          <span className="ms-2">Real-time cricket match centre</span>
        </div>
        <div className="d-flex flex-wrap align-items-center gap-3">
          <Link to="/matches" className="text-decoration-none">
            Live Matches
          </Link>
          <span className="d-inline-flex align-items-center gap-2">
            <span>API:</span>
            <StatusBadge status={status} label={message} />
          </span>
        </div>
      </div>
    </footer>
  );
}
