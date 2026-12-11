import { formatBytes, formatTotalHours } from "../utils/formatters";

export function OverviewCards({ summary, storage, onBackup }) {
  return (
    <section className="overview-section">
      <div className="stats-grid">
        <article className="stat-card">
          <span className="stat-label">Total Recordings</span>
          <strong className="stat-value">{summary.total_recordings}</strong>
        </article>
        <article className="stat-card">
          <span className="stat-label">Total Duration</span>
          <strong className="stat-value">
            {formatTotalHours(summary.total_duration_seconds)}
          </strong>
        </article>
        <article className="stat-card">
          <span className="stat-label">Storage Used</span>
          <strong className="stat-value">
            {formatBytes(storage ? storage.recordings_bytes : summary.total_size_bytes)}
          </strong>
        </article>
        <article className={`stat-card ${storage?.low_disk_warning ? "stat-warn" : ""}`}>
          <span className="stat-label">Available Disk Space</span>
          <strong className="stat-value">
            {storage ? formatBytes(storage.disk_free_bytes) : "--"}
          </strong>
          {storage?.storage_dir && (
            <span className="stat-sub" title={storage.storage_dir}>
              {storage.storage_dir}
            </span>
          )}
        </article>
      </div>

      {storage?.low_disk_warning && (
        <div className="banner banner-warn">
          Low disk space warning: free space is below{" "}
          {formatBytes(storage.low_disk_warning_bytes)}. Free up space before long interviews.
        </div>
      )}

      <div className="overview-actions">
        <button className="btn btn-outline" type="button" onClick={onBackup}>
          Backup SQLite Database
        </button>
      </div>
    </section>
  );
}
