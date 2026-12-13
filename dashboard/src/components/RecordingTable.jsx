import { useState } from "react";
import { getDownloadUrl } from "../services/api";
import {
  AUDIO_MODE_LABELS,
  formatBytes,
  formatDate,
  formatDuration,
  PLATFORM_LABELS,
  TRACK_LABELS,
} from "../utils/formatters";

export function RecordingTable({
  recordings,
  activeRecordingId,
  onPlay,
  onOpenTranscript,
  onRename,
  onDelete,
  onRecover,
}) {
  const [editingId, setEditingId] = useState(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);
  const [confirmRecoverId, setConfirmRecoverId] = useState(null);
  const [copiedId, setCopiedId] = useState(null);

  const copyDriveUrl = async (recId, url) => {
    await navigator.clipboard.writeText(url);
    setCopiedId(recId);
    setTimeout(() => setCopiedId(null), 1500);
  };

  const startRename = (rec) => {
    setEditingId(rec.id);
    setDraftTitle(rec.meeting_title);
  };

  const submitRename = async (recId) => {
    const trimmed = draftTitle.trim();
    if (!trimmed) return;
    await onRename(recId, trimmed);
    setEditingId(null);
  };

  if (recordings.length === 0) {
    return (
      <div className="empty-state">
        <h3>No recordings found</h3>
        <p>
          Start recording a Google Meet or Microsoft Teams tab from the
          LocalMeetRecorder Chrome extension.
        </p>
      </div>
    );
  }

  return (
    <div className="table-wrap">
      <table className="recordings-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>Meeting</th>
            <th>Mode &amp; Tracks</th>
            <th>Duration</th>
            <th>Size</th>
            <th>Status</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {recordings.map((rec) => {
            const isEditing = editingId === rec.id;
            const isCompleted = rec.status === "completed";
            const isRecoverable = !isCompleted && rec.chunk_count > 0;
            const isPlaying = activeRecordingId === rec.id;
            const tracks =
              rec.tracks && rec.tracks.length > 0
                ? rec.tracks
                : isCompleted && rec.file_name
                  ? [{ track_type: "combined", file_name: rec.file_name }]
                  : [];

            return (
              <tr key={rec.id} className={isPlaying ? "row-active" : ""}>
                <td>{formatDate(rec.created_at)}</td>
                <td>
                  {isEditing ? (
                    <div className="rename-inline">
                      <input
                        className="input"
                        value={draftTitle}
                        onChange={(e) => setDraftTitle(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") submitRename(rec.id);
                          if (e.key === "Escape") setEditingId(null);
                        }}
                        autoFocus
                      />
                      <button
                        className="btn btn-primary btn-sm"
                        type="button"
                        onClick={() => submitRename(rec.id)}
                      >
                        Save
                      </button>
                      <button
                        className="btn btn-outline btn-sm"
                        type="button"
                        onClick={() => setEditingId(null)}
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <div>
                      <div className="meeting-title">{rec.meeting_title}</div>
                      <span className="pill" style={{ marginTop: 4 }}>
                        {PLATFORM_LABELS[rec.platform] || rec.platform}
                      </span>
                    </div>
                  )}
                </td>
                <td>
                  <div className="mode-cell">
                    <span className="stat-sub">
                      {AUDIO_MODE_LABELS[rec.audio_mode] || rec.audio_mode}
                    </span>
                    {tracks.length > 0 && (
                      <div className="track-chips">
                        {tracks.map((t) => (
                          <button
                            key={t.track_type}
                            type="button"
                            className="chip-btn"
                            title={`Play ${TRACK_LABELS[t.track_type] || t.track_type} track`}
                            onClick={() => onPlay(rec, t.track_type)}
                          >
                            {TRACK_LABELS[t.track_type] || t.track_type}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </td>
                <td className="mono">{formatDuration(rec.duration_seconds)}</td>
                <td>{formatBytes(rec.file_size_bytes)}</td>
                <td>
                  <span className={`status-pill status-${rec.status}`}>
                    {rec.status}
                  </span>
                </td>
                <td>
                  <div className="row-actions">
                    {isCompleted && (
                      <>
                        <button
                          className="btn btn-primary btn-sm"
                          type="button"
                          onClick={() => onPlay(rec, tracks[0]?.track_type || null)}
                        >
                          {isPlaying ? "Playing" : "Play"}
                        </button>
                        <a
                          className="btn btn-outline btn-sm"
                          href={getDownloadUrl(rec.id, tracks[0]?.track_type || null)}
                          download
                        >
                          Download
                        </a>
                      </>
                    )}

                    {(isCompleted || rec.transcript_available || rec.transcript_enabled) && (
                      <button
                        className="btn btn-outline btn-sm"
                        type="button"
                        onClick={() => onOpenTranscript(rec)}
                      >
                        Transcript{rec.transcript_available ? ` (.${rec.transcript_format})` : ""}
                      </button>
                    )}

                    {rec.public_share_url && (
                      <>
                        <button
                          className="btn btn-primary btn-sm"
                          type="button"
                          onClick={() => copyDriveUrl(`pub_${rec.id}`, rec.public_share_url)}
                        >
                          {copiedId === `pub_${rec.id}` ? "Copied Live URL!" : "Copy Live URL"}
                        </button>
                        <a
                          className="btn btn-outline btn-sm"
                          href={rec.public_share_url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          Open Live
                        </a>
                      </>
                    )}

                    {rec.gdrive_public_url && (
                      <>
                        <button
                          className="btn btn-outline btn-sm"
                          type="button"
                          onClick={() => copyDriveUrl(rec.id, rec.gdrive_public_url)}
                        >
                          {copiedId === rec.id ? "Copied Link!" : "Copy Drive URL"}
                        </button>
                        <a
                          className="btn btn-outline btn-sm"
                          href={rec.gdrive_public_url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          Open Drive
                        </a>
                      </>
                    )}

                    {isRecoverable && (
                      confirmRecoverId === rec.id ? (
                        <>
                          <button
                            className="btn btn-warn btn-sm"
                            type="button"
                            title="Only finalize if Chrome closed unexpectedly"
                            onClick={async () => {
                              await onRecover(rec.id);
                              setConfirmRecoverId(null);
                            }}
                          >
                            Confirm Recover
                          </button>
                          <button
                            className="btn btn-outline btn-sm"
                            type="button"
                            onClick={() => setConfirmRecoverId(null)}
                          >
                            Cancel
                          </button>
                        </>
                      ) : (
                        <button
                          className="btn btn-warn btn-sm"
                          type="button"
                          title="Finalize interrupted session if extension crashed"
                          onClick={() => setConfirmRecoverId(rec.id)}
                        >
                          Recover ({rec.chunk_count} chunks)
                        </button>
                      )
                    )}

                    <button
                      className="btn btn-outline btn-sm"
                      type="button"
                      onClick={() => startRename(rec)}
                    >
                      Rename
                    </button>

                    {confirmDeleteId === rec.id ? (
                      <>
                        <button
                          className="btn btn-danger btn-sm"
                          type="button"
                          onClick={async () => {
                            await onDelete(rec.id);
                            setConfirmDeleteId(null);
                          }}
                        >
                          Confirm
                        </button>
                        <button
                          className="btn btn-outline btn-sm"
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button
                        className="btn btn-danger btn-sm"
                        type="button"
                        onClick={() => setConfirmDeleteId(rec.id)}
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
