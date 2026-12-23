import { AlertCircle, RefreshCw, Wifi, WifiOff } from "lucide-react";

import { WS_STATUS } from "../../services/websocket/matchSocket.js";
import StatusBadge from "../common/StatusBadge.jsx";

export default function LiveStatusIndicator({ status, errorMessage, enabled }) {
  if (!enabled && status === WS_STATUS.IDLE) {
    return null;
  }

  let badgeStatus = "disconnected";
  let label = "Disconnected";
  let Icon = WifiOff;

  if (status === WS_STATUS.CONNECTED) {
    badgeStatus = "connected";
    label = "Connected";
    Icon = Wifi;
  } else if (status === WS_STATUS.RECONNECTING || status === WS_STATUS.CONNECTING) {
    badgeStatus = status === WS_STATUS.CONNECTING ? "connecting" : "reconnecting";
    label = status === WS_STATUS.CONNECTING ? "Connecting" : "Reconnecting";
    Icon = RefreshCw;
  } else if (status === WS_STATUS.ERROR) {
    badgeStatus = "error";
    label = "Stream unavailable";
    Icon = AlertCircle;
  }

  return (
    <div
      className="d-inline-flex align-items-center gap-2"
      role="status"
      aria-live="polite"
      title={errorMessage || `Live WebSocket status: ${label}`}
    >
      <Icon size={14} className="text-muted flex-shrink-0" aria-hidden="true" />
      <StatusBadge status={badgeStatus} label={label} />
    </div>
  );
}
