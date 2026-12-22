import "./ActivityFeed.css";

export default function ActivityFeed({ items = [], live = false }) {
  if (!live && !items.length) return null;

  const current = items.findLast((item) => item.status === "running");
  const grouped = new Map();
  for (const { label, status } of items) {
    const name = label.replace(/(?:…|\.\.\.)$/, "");
    const counts = grouped.get(name) ?? { total: 0, failed: 0, running: 0 };
    counts.total++;
    if (status === "failed") counts.failed++;
    if (status === "running") counts.running++;
    grouped.set(name, counts);
  }

  return (
    <div className={`research-activity${live ? " is-live" : ""}`}>
      {live && (
        <div className="research-status" role="status">
          <span className="research-pulse" aria-hidden="true" />
          {current?.label ?? "Planning your trip…"}
        </div>
      )}
      {items.length > 0 && (
        <details className="research-details" open={live}>
          <summary>Research activity</summary>
          <ul>
            {[...grouped].map(([label, counts]) => (
              <li key={label}>
                <span>{label}{counts.total > 1 && <span className="research-count"> ×{counts.total}</span>}</span>
                <span className={counts.failed ? "research-failed" : undefined}>
                  {counts.running ? "In progress" : counts.failed ? `${counts.failed} unavailable` : "Done"}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
