import { useEffect, useState } from "react";
import {
  clearDesktopDriveFolder,
  connectDrive,
  createDriveFolder,
  disconnectDrive,
  fetchDriveStatus,
  listDriveFolders,
  saveDesktopDriveFolder,
  saveDriveCredentials,
  selectDriveFolder,
} from "../services/api";

export function GoogleDriveSetup({ onStatusChange }) {
  const [expanded, setExpanded] = useState(false);
  const [status, setStatus] = useState(null);

  // Desktop synced folder state (No Cloud Console required)
  const [desktopPath, setDesktopPath] = useState("");
  const [sharedFolderUrl, setSharedFolderUrl] = useState("");

  // Optional OAuth state
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [rawJson, setRawJson] = useState("");
  const [folderInput, setFolderInput] = useState("");
  const [newFolderName, setNewFolderName] = useState("LocalMeetRecorder Transcripts");
  const [folders, setFolders] = useState([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = async () => {
    try {
      const s = await fetchDriveStatus();
      setStatus(s);
      if (s.desktop_folder_path) {
        setDesktopPath(s.desktop_folder_path);
      } else if (s.detected_drive_desktop_root) {
        setDesktopPath(`${s.detected_drive_desktop_root}\\LocalMeetRecorder Transcripts`);
      }
      if (s.shared_folder_url) {
        setSharedFolderUrl(s.shared_folder_url);
      }
      if (onStatusChange) onStatusChange(s);
    } catch (e) {
      setErr(e.message);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleSaveDesktopFolder = async (customPath = null) => {
    try {
      setBusy(true);
      setErr("");
      setMsg("");
      const pathToSave = customPath || desktopPath;
      const s = await saveDesktopDriveFolder(pathToSave, sharedFolderUrl);
      setStatus(s);
      setDesktopPath(s.desktop_folder_path || pathToSave);
      setMsg(`Google Drive Desktop folder saved: ${s.desktop_folder_path}`);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleClearDesktopFolder = async () => {
    try {
      setBusy(true);
      setErr("");
      const s = await clearDesktopDriveFolder();
      setStatus(s);
      setMsg("Cleared Google Drive Desktop folder setting.");
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSaveCreds = async () => {
    try {
      setBusy(true);
      setErr("");
      setMsg("");
      const payload = rawJson.trim()
        ? { raw_credentials_json: rawJson.trim() }
        : { client_id: clientId, client_secret: clientSecret };
      const s = await saveDriveCredentials(payload);
      setStatus(s);
      setMsg("Google OAuth credentials saved locally.");
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleConnect = async () => {
    try {
      setBusy(true);
      setErr("");
      setMsg("Opening Google sign-in in your browser...");
      const s = await connectDrive();
      setStatus(s);
      setMsg(`Connected as ${s.user_email || "Google user"}!`);
      const f = await listDriveFolders();
      setFolders(f.folders || []);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleDisconnect = async () => {
    try {
      setBusy(true);
      setErr("");
      const s = await disconnectDrive();
      setStatus(s);
      setFolders([]);
      setMsg("Disconnected Google Drive API.");
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleLoadFolders = async () => {
    try {
      setBusy(true);
      setErr("");
      const f = await listDriveFolders();
      setFolders(f.folders || []);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSelectFolder = async (idOrUrl) => {
    try {
      setBusy(true);
      setErr("");
      const s = await selectDriveFolder(idOrUrl);
      setStatus(s);
      setMsg(`Target folder saved: ${s.folder_name}`);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleCreateFolder = async () => {
    try {
      setBusy(true);
      setErr("");
      const s = await createDriveFolder(newFolderName);
      setStatus(s);
      setMsg(`Created & selected folder: ${s.folder_name}`);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const publicShareOk = Boolean(status?.public_share?.cloudflared_installed);
  const driveSummary = status?.ready_for_sync
    ? `Drive Sync Ready (${status.desktop_folder_path || status.folder_name})`
    : "Drive Folder Optional";

  return (
    <section className="gdrive-panel">
      <div className="gdrive-summary-row">
        <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "center" }}>
          <span>
            <strong>Live Public Transcript URL:</strong>{" "}
            <span className={publicShareOk ? "text-ok" : "text-warn"}>
              {publicShareOk ? "Ready (Zero Setup Needed)" : "cloudflared missing"}
            </span>
          </span>
          <span>&bull;</span>
          <span>
            <strong>Google Drive Sync:</strong>{" "}
            <span className={status?.ready_for_sync ? "text-ok" : "text-warn"}>
              {driveSummary}
            </span>
          </span>
        </div>
        <button
          className="btn btn-outline btn-sm"
          type="button"
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded ? "Hide Sharing Setup" : "Configure Drive & Sharing"}
        </button>
      </div>

      {expanded && (
        <div className="gdrive-body">
          {err && <div className="banner banner-err">{err}</div>}
          {msg && <div className="banner banner-ok">{msg}</div>}

          <div className="gdrive-step">
            <h4>Option A: Google Drive Desktop Folder Sync (No Google Cloud Console Needed)</h4>
            <p className="stat-sub" style={{ whiteSpace: "normal" }}>
              Select a folder inside your mounted Google Drive Desktop (e.g.{" "}
              <code>G:\My Drive\LocalMeetRecorder Transcripts</code>). LocalMeetRecorder
              writes live <code>.md</code>/<code>.txt</code> updates directly there so Google Drive
              Desktop syncs them automatically.
              {status?.detected_drive_desktop_root && (
                <> Detected Drive root: <strong>{status.detected_drive_desktop_root}</strong>.</>
              )}
            </p>
            <div className="gdrive-row">
              <input
                className="input"
                placeholder="e.g. G:\My Drive\LocalMeetRecorder Transcripts"
                value={desktopPath}
                onChange={(e) => setDesktopPath(e.target.value)}
              />
              <input
                className="input"
                placeholder="Optional: Public Shared Folder URL from Google Drive"
                value={sharedFolderUrl}
                onChange={(e) => setSharedFolderUrl(e.target.value)}
              />
              <button
                className="btn btn-primary btn-sm"
                type="button"
                disabled={busy || !desktopPath.trim()}
                onClick={() => handleSaveDesktopFolder()}
              >
                Save Sync Folder
              </button>
              {status?.desktop_folder_path && (
                <button
                  className="btn btn-outline btn-sm"
                  type="button"
                  disabled={busy}
                  onClick={handleClearDesktopFolder}
                >
                  Clear
                </button>
              )}
            </div>
            {status?.detected_drive_desktop_root && (
              <div>
                <button
                  className="chip-btn"
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    handleSaveDesktopFolder(
                      `${status.detected_drive_desktop_root}\\LocalMeetRecorder Transcripts`
                    )
                  }
                >
                  1-Click Use {status.detected_drive_desktop_root}\LocalMeetRecorder Transcripts
                </button>
              </div>
            )}
          </div>

          <details>
            <summary style={{ cursor: "pointer", fontSize: 13, color: "#94a3b8" }}>
              Advanced (Optional): Google Drive OAuth API Setup (Requires Google Cloud Console)
            </summary>
            <div className="gdrive-body" style={{ marginTop: 10 }}>
              <div className="gdrive-step">
                <textarea
                  className="input"
                  rows={2}
                  placeholder="Paste credentials.json content (or enter Client ID & Secret)"
                  value={rawJson}
                  onChange={(e) => setRawJson(e.target.value)}
                />
                <div className="gdrive-row">
                  <input
                    className="input"
                    placeholder="Client ID"
                    value={clientId}
                    onChange={(e) => setClientId(e.target.value)}
                  />
                  <input
                    className="input"
                    type="password"
                    placeholder="Client Secret"
                    value={clientSecret}
                    onChange={(e) => setClientSecret(e.target.value)}
                  />
                  <button
                    className="btn btn-outline btn-sm"
                    type="button"
                    disabled={busy}
                    onClick={handleSaveCreds}
                  >
                    Save OAuth
                  </button>
                  <button
                    className="btn btn-outline btn-sm"
                    type="button"
                    disabled={busy || !status?.credentials_configured}
                    onClick={handleConnect}
                  >
                    {status?.connected ? "Reconnect" : "Connect"}
                  </button>
                  {status?.connected && (
                    <button
                      className="btn btn-outline btn-sm"
                      type="button"
                      disabled={busy}
                      onClick={handleDisconnect}
                    >
                      Disconnect
                    </button>
                  )}
                </div>
              </div>

              {status?.connected && (
                <div className="gdrive-step">
                  <div className="gdrive-row">
                    <input
                      className="input"
                      placeholder="Paste Google Drive Folder URL or ID"
                      value={folderInput}
                      onChange={(e) => setFolderInput(e.target.value)}
                    />
                    <button
                      className="btn btn-outline btn-sm"
                      type="button"
                      disabled={busy || !folderInput.trim()}
                      onClick={() => handleSelectFolder(folderInput)}
                    >
                      Select
                    </button>
                    <button
                      className="btn btn-outline btn-sm"
                      type="button"
                      disabled={busy}
                      onClick={handleLoadFolders}
                    >
                      Browse
                    </button>
                    <input
                      className="input"
                      placeholder="New folder name"
                      value={newFolderName}
                      onChange={(e) => setNewFolderName(e.target.value)}
                    />
                    <button
                      className="btn btn-outline btn-sm"
                      type="button"
                      disabled={busy || !newFolderName.trim()}
                      onClick={handleCreateFolder}
                    >
                      Create
                    </button>
                  </div>
                  {folders.length > 0 && (
                    <div className="folder-list">
                      {folders.map((f) => (
                        <button
                          key={f.id}
                          type="button"
                          className={`chip-btn ${status?.folder_id === f.id ? "chip-active" : ""}`}
                          onClick={() => handleSelectFolder(f.id)}
                        >
                          {f.name}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </details>
        </div>
      )}
    </section>
  );
}
