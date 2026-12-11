import { useState } from "react";
import { AudioPlayer } from "./components/AudioPlayer";
import { OverviewCards } from "./components/OverviewCards";
import { RecordingFilters } from "./components/RecordingFilters";
import { RecordingTable } from "./components/RecordingTable";
import { useRecordings } from "./hooks/useRecordings";

export default function App() {
  const {
    filters,
    setFilters,
    recordings,
    summary,
    storage,
    loading,
    error,
    notice,
    setNotice,
    setError,
    refresh,
    handleRename,
    handleDelete,
    handleRecover,
    handleBackup,
  } = useRecordings();

  const [activeRecording, setActiveRecording] = useState(null);

  const onDelete = async (recordingId) => {
    try {
      await handleDelete(recordingId);
      if (activeRecording?.id === recordingId) {
        setActiveRecording(null);
      }
    } catch (err) {
      setError(err.message);
    }
  };

  const onRename = async (recordingId, newTitle) => {
    try {
      await handleRename(recordingId, newTitle);
      if (activeRecording?.id === recordingId) {
        setActiveRecording((prev) =>
          prev ? { ...prev, meeting_title: newTitle } : null
        );
      }
    } catch (err) {
      setError(err.message);
    }
  };

  const onRecover = async (recordingId) => {
    try {
      await handleRecover(recordingId);
    } catch (err) {
      setError(err.message);
    }
  };

  const onBackup = async () => {
    try {
      await handleBackup();
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="app-shell">
      <header className="top-bar">
        <div>
          <h1>LocalMeetRecorder</h1>
          <p className="subtitle">
            Private local Windows interview &amp; meeting archive
          </p>
        </div>
        <button className="btn btn-outline" type="button" onClick={refresh}>
          Refresh
        </button>
      </header>

      {error && (
        <div className="banner banner-err" role="alert">
          <span>{error}</span>
          <button className="link-dismiss" type="button" onClick={() => setError("")}>
            Dismiss
          </button>
        </div>
      )}

      {notice && (
        <div className="banner banner-ok">
          <span>{notice}</span>
          <button className="link-dismiss" type="button" onClick={() => setNotice("")}>
            Dismiss
          </button>
        </div>
      )}

      <OverviewCards summary={summary} storage={storage} onBackup={onBackup} />

      <AudioPlayer
        recording={activeRecording}
        onClose={() => setActiveRecording(null)}
      />

      <section className="library-card">
        <div className="library-header">
          <h2>Recording Library</h2>
        </div>

        <RecordingFilters filters={filters} onChange={setFilters} />

        {loading ? (
          <div className="empty-state">Loading recordings...</div>
        ) : (
          <RecordingTable
            recordings={recordings}
            activeRecordingId={activeRecording?.id}
            onPlay={setActiveRecording}
            onRename={onRename}
            onDelete={onDelete}
            onRecover={onRecover}
          />
        )}
      </section>
    </div>
  );
}
