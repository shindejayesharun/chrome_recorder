import { useState } from "react";
import { getDownloadUrl } from "../services/api";
import {
  formatBytes,
  formatDate,
  formatDuration,
  PLATFORM_LABELS,
} from "../utils/formatters";

export function RecordingTable({
  recordings,
  activeRecordingId,
  onPlay,
  onRename,
  onDelete,
  onRecover,
}) {
  const [editingId, setEditingId] = useState(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);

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
            <th>Platform</th>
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
                    <span className="meeting-title">{rec.meeting_title}</span>
                  )}
                </td>
                <td>
                  <span className="pill">
                    {PLATFORM_LABELS[rec.platform] || rec.platform}
                  </span>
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
                          onClick={() => onPlay(rec)}
                        >
                          {isPlaying ? "Playing" : "Play"}
                        </button>
                        <a
                          className="btn btn-outline btn-sm"
                          href={getDownloadUrl(rec.id)}
                          download
                        >
                          Download
                        </a>
                      </>
                    )}

                    {isRecoverable && (
                      <button
                        className="btn btn-warn btn-sm"
                        type="button"
                        onClick={() => onRecover(rec.id)}
                      >
                        Recover ({rec.chunk_count} chunks)
                      </button>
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
