const STATUS_STYLES = {
  live: { className: "kb-badge-live", label: "Live" },
  connected: { className: "kb-badge-live", label: "Connected" },
  ready: { className: "kb-badge-live", label: "Ready" },
  scheduled: { className: "kb-badge-scheduled", label: "Scheduled" },
  connecting: { className: "kb-badge-scheduled", label: "Connecting" },
  reconnecting: { className: "kb-badge-warning", label: "Reconnecting" },
  checking: { className: "kb-badge-warning", label: "Checking" },
  completed: { className: "kb-badge-completed", label: "Completed" },
  disconnected: { className: "kb-badge-completed", label: "Disconnected" },
  abandoned: { className: "kb-badge-error", label: "Abandoned" },
  down: { className: "kb-badge-error", label: "Unavailable" },
  error: { className: "kb-badge-error", label: "Error" },
};

export default function StatusBadge({ status, label }) {
  const normalized = String(status || "").toLowerCase();
  const config = STATUS_STYLES[normalized] || {
    className: "kb-badge-completed",
    label: status || "Unknown",
  };
  return (
    <span className={`kb-badge ${config.className}`}>
      {label || config.label}
    </span>
  );
}
