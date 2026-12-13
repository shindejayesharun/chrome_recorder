import { useEffect, useState } from "react";
import {
  connectDrive,
  createDriveFolder,
  disconnectDrive,
  fetchDriveStatus,
  listDriveFolders,
  saveDriveCredentials,
  selectDriveFolder,
} from "../services/api";

export function GoogleDriveSetup({ onStatusChange }) {
  const [expanded, setExpanded] = useState(false);
  const [status, setStatus] = useState(null);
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
      if (onStatusChange) onStatusChange(s);
    } catch (e) {
      setErr(e.message);
    }
  };

  useEffect(() => {
    load();
  }, []);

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
      setMsg("Disconnected Google Drive.");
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

  const badgeText = status?.ready_for_sync
    ? `Ready (${status.user_email || "Connected"} • Folder: ${status.folder_name || status.folder_id})`
    : status?.connected
      ? `Connected as ${status.user_email || "user"} — Select Folder`
      : "Not Configured (One-Time Setup)";

  return (
    <section className="gdrive-panel">
      <div className="gdrive-summary-row">
        <div>
          <strong>Google Drive Live Transcript Sync:</strong>{" "}
          <span className={status?.ready_for_sync ? "text-ok" : "text-warn"}>
            {badgeText}
          </span>
        </div>
        <button
          className="btn btn-outline btn-sm"
          type="button"
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded ? "Hide Setup" : "Configure Google Drive"}
        </button>
      </div>

      {expanded && (
        <div className="gdrive-body">
          {err && <div className="banner banner-err">{err}</div>}
          {msg && <div className="banner banner-ok">{msg}</div>}

          <div className="gdrive-step">
            <h4>1. One-Time Google OAuth App Credentials</h4>
            <p className="stat-sub" style={{ whiteSpace: "normal" }}>
              In Google Cloud Console → APIs &amp; Services → Enable <strong>Google Drive API</strong> →
              Create <strong>OAuth Client ID (Desktop App)</strong> and paste its JSON (or Client ID + Secret):
            </p>
            <textarea
              className="input"
              rows={3}
              placeholder='Paste downloaded credentials.json content here (or fill Client ID & Secret below)'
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
                className="btn btn-primary btn-sm"
                type="button"
                disabled={busy}
                onClick={handleSaveCreds}
              >
                Save Credentials
              </button>
            </div>
          </div>

          <div className="gdrive-step">
            <h4>2. Connect Google Account (One-Time Sign-In)</h4>
            <div className="gdrive-row">
              <button
                className="btn btn-primary btn-sm"
                type="button"
                disabled={busy || !status?.credentials_configured}
                onClick={handleConnect}
              >
                {status?.connected ? "Reconnect Google Drive" : "Connect Google Drive"}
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
              <h4>3. Select Target Google Drive Folder (One-Time)</h4>
              <div className="gdrive-row">
                <input
                  className="input"
                  placeholder="Paste Google Drive Folder URL or Folder ID"
                  value={folderInput}
                  onChange={(e) => setFolderInput(e.target.value)}
                />
                <button
                  className="btn btn-primary btn-sm"
                  type="button"
                  disabled={busy || !folderInput.trim()}
                  onClick={() => handleSelectFolder(folderInput)}
                >
                  Save Folder
                </button>
                <button
                  className="btn btn-outline btn-sm"
                  type="button"
                  disabled={busy}
                  onClick={handleLoadFolders}
                >
                  Browse My Folders
                </button>
              </div>

              <div className="gdrive-row">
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
                  Create &amp; Select Folder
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
      )}
    </section>
  );
}
