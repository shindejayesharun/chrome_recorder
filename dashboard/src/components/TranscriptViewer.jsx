import { useEffect, useState } from "react";
import {
  enablePublicShare,
  fetchTranscript,
  generateTranscript,
  getTranscriptDownloadUrl,
  revokePublicShare,
} from "../services/api";
import { TRACK_LABELS } from "../utils/formatters";

export function TranscriptViewer({ recording, onClose, onGenerated }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState("");
  const [source, setSource] = useState("interviewer");
  const [format, setFormat] = useState("md");

  const availableSources =
    recording?.tracks && recording.tracks.length > 0
      ? recording.tracks.map((t) => t.track_type)
      : ["combined"];

  useEffect(() => {
    if (!recording) return;
    const defaultSource =
      recording.transcript_source &&
      recording.transcript_source !== "none" &&
      availableSources.includes(recording.transcript_source)
        ? recording.transcript_source
        : availableSources.includes("interviewer")
          ? "interviewer"
          : availableSources[0];
    setSource(defaultSource);
    setFormat(recording.transcript_format || "md");
  }, [recording?.id]);

  const loadTranscript = async () => {
    if (!recording) return;
    try {
      setError("");
      const res = await fetchTranscript(recording.id);
      setData(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!recording) return;
    setLoading(true);
    loadTranscript();
    if (recording.status === "recording" || recording.transcript_status === "active") {
      const id = setInterval(loadTranscript, 2500);
      const [copiedUrl, setCopiedUrl] = useState(false);

  const handleEnableShare = async () => {
    try {
      setGenerating(true);
      setError("");
      await enablePublicShare(recording.id);
      if (onGenerated) onGenerated();
    } catch (err) {
      setError(err.message);
    } finally {
      setGenerating(false);
    }
  };

  const handleRevokeShare = async () => {
    try {
      setGenerating(true);
      setError("");
      await revokePublicShare(recording.id);
      if (onGenerated) onGenerated();
    } catch (err) {
      setError(err.message);
    } finally {
      setGenerating(false);
    }
  };

  return () => clearInterval(id);
    }
  }, [recording?.id, recording?.status, recording?.transcript_status]);

  if (!recording) return null;

  const handleGenerate = async () => {
    try {
      setGenerating(true);
      setError("");
      const res = await generateTranscript(recording.id, source, format);
      setData(res);
      if (onGenerated) onGenerated();
    } catch (err) {
      setError(err.message);
    } finally {
      setGenerating(false);
    }
  };

  const [copiedUrl, setCopiedUrl] = useState(false);

  const handleEnableShare = async () => {
    try {
      setGenerating(true);
      setError("");
      await enablePublicShare(recording.id);
      if (onGenerated) onGenerated();
    } catch (err) {
      setError(err.message);
    } finally {
      setGenerating(false);
    }
  };

  const handleRevokeShare = async () => {
    try {
      setGenerating(true);
      setError("");
      await revokePublicShare(recording.id);
      if (onGenerated) onGenerated();
    } catch (err) {
      setError(err.message);
    } finally {
      setGenerating(false);
    }
  };

  return (
    <section className="transcript-card" aria-label="Transcript Viewer">
      <div className="player-header">
        <div>
          <span className="player-tag">
            Transcript ({data?.status || recording.transcript_status})
          </span>
          <h2 className="player-title">{recording.meeting_title}</h2>
          {data?.file_path && (
            <span className="stat-sub" style={{ display: "block", marginTop: 4 }}>
              Saved at: {data.file_path}
            </span>
          )}
        </div>

        <div className="player-top-actions" style={{ flexWrap: "wrap" }}>
          {recording.status === "completed" && (
            <>
              <select
                className="input"
                value={source}
                onChange={(e) => setSource(e.target.value)}
                aria-label="Transcript audio source"
              >
                {availableSources.map((s) => (
                  <option key={s} value={s}>
                    Source: {TRACK_LABELS[s] || s}
                  </option>
                ))}
              </select>

              <select
                className="input"
                value={format}
                onChange={(e) => setFormat(e.target.value)}
                aria-label="Transcript format"
              >
                <option value="md">.md</option>
                <option value="txt">.txt</option>
              </select>

              <button
                className="btn btn-primary"
                type="button"
                disabled={generating}
                onClick={handleGenerate}
              >
                {generating ? "Transcribing..." : "Generate / Update"}
              </button>
            </>
          )}

          {data?.file_name && (
            <a
              className="btn btn-outline"
              href={getTranscriptDownloadUrl(recording.id)}
              download
            >
              Download .{data.format}
            </a>
          )}

          {recording.public_share_url ? (
            <>
              <button
                className="btn btn-primary"
                type="button"
                onClick={() => {
                  navigator.clipboard.writeText(recording.public_share_url);
                  setCopiedUrl(true);
                  setTimeout(() => setCopiedUrl(false), 1500);
                }}
              >
                {copiedUrl ? "Copied Live URL!" : "Copy Live URL"}
              </button>
              <a
                className="btn btn-outline"
                href={recording.public_share_url}
                target="_blank"
                rel="noreferrer"
              >
                Open Live
              </a>
              <button
                className="btn btn-danger"
                type="button"
                disabled={generating}
                onClick={handleRevokeShare}
              >
                Revoke Link
              </button>
            </>
          ) : (
            data?.file_name && (
              <button
                className="btn btn-outline"
                type="button"
                disabled={generating}
                onClick={handleEnableShare}
              >
                Share Public Live URL
              </button>
            )
          )}

          {recording.gdrive_public_url && (
            <>
              <button
                className="btn btn-outline"
                type="button"
                onClick={() => navigator.clipboard.writeText(recording.gdrive_public_url)}
              >
                Copy Drive URL
              </button>
              <a
                className="btn btn-outline"
                href={recording.gdrive_public_url}
                target="_blank"
                rel="noreferrer"
              >
                Open Drive Link
              </a>
            </>
          )}

          <button className="btn btn-outline" type="button" onClick={onClose}>
            Close
          </button>
        </div>
      </div>

      {error && <div className="banner banner-err">{error}</div>}

      <pre className="transcript-pre">
        {loading
          ? "Loading transcript..."
          : data?.content || "No transcript generated yet. Click 'Generate / Update' to transcribe locally."}
      </pre>
    </section>
  );
}
