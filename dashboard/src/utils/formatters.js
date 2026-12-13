export function formatDuration(totalSeconds) {
  const sec = Math.max(0, Math.floor(Number(totalSeconds || 0)));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) {
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export function formatTotalHours(totalSeconds) {
  const sec = Math.max(0, Number(totalSeconds || 0));
  if (sec < 3600) {
    const mins = Math.round(sec / 60);
    return `${mins} min`;
  }
  return `${(sec / 3600).toFixed(1)} hrs`;
}

export function formatBytes(bytes) {
  const value = Math.max(0, Number(bytes || 0));
  if (value === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const idx = Math.min(Math.floor(Math.log(value) / Math.log(1024)), units.length - 1);
  const scaled = value / Math.pow(1024, idx);
  return `${scaled.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

export function formatDate(isoString) {
  if (!isoString) return "-";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleDateString(undefined, {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

export const PLATFORM_LABELS = {
  google_meet: "Google Meet",
  microsoft_teams: "Microsoft Teams",
  zoom_web: "Zoom Web",
  other: "Web Tab",
};

export const AUDIO_MODE_LABELS = {
  both: "Both (Separate + Combined)",
  combined: "Combined",
  interviewer_only: "Only Interviewer",
  me_only: "Only Me",
};

export const TRACK_LABELS = {
  combined: "Combined",
  interviewer: "Interviewer",
  me: "Me",
};
