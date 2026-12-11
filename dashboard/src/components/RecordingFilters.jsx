export function RecordingFilters({ filters, onChange }) {
  const update = (key, value) => {
    onChange((prev) => ({ ...prev, [key]: value }));
  };

  return (
    <section className="filters-bar">
      <input
        type="search"
        className="input search-input"
        placeholder="Search by meeting title..."
        value={filters.search}
        onChange={(e) => update("search", e.target.value)}
      />

      <select
        className="input"
        value={filters.platform}
        onChange={(e) => update("platform", e.target.value)}
        aria-label="Filter by platform"
      >
        <option value="all">All Platforms</option>
        <option value="google_meet">Google Meet</option>
        <option value="microsoft_teams">Microsoft Teams</option>
        <option value="zoom_web">Zoom Web</option>
        <option value="other">Web Tab</option>
      </select>

      <input
        type="date"
        className="input"
        value={filters.dateFrom}
        onChange={(e) => update("dateFrom", e.target.value)}
        aria-label="From date"
        title="From date"
      />

      <input
        type="date"
        className="input"
        value={filters.dateTo}
        onChange={(e) => update("dateTo", e.target.value)}
        aria-label="To date"
        title="To date"
      />

      <select
        className="input"
        value={filters.sort}
        onChange={(e) => update("sort", e.target.value)}
        aria-label="Sort recordings"
      >
        <option value="newest">Newest First</option>
        <option value="oldest">Oldest First</option>
      </select>
    </section>
  );
}
