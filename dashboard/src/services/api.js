const API_BASE =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

async function requestJson(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    },
  });

  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `Request failed with status ${response.status}`);
  }
  return response.json();
}

export function fetchHealth() {
  return requestJson("/health");
}

export function fetchRecordings(filters = {}) {
  const params = new URLSearchParams();
  if (filters.search) params.set("search", filters.search);
  if (filters.platform && filters.platform !== "all") {
    params.set("platform", filters.platform);
  }
  if (filters.dateFrom) params.set("date_from", filters.dateFrom);
  if (filters.dateTo) params.set("date_to", filters.dateTo);
  if (filters.sort) params.set("sort", filters.sort);

  const query = params.toString();
  return requestJson(`/api/recordings${query ? `?${query}` : ""}`);
}

export function fetchStorageUsage() {
  return requestJson("/api/storage/usage");
}

export function renameRecording(recordingId, meetingTitle) {
  return requestJson(`/api/recordings/${encodeURIComponent(recordingId)}`, {
    method: "PATCH",
    body: JSON.stringify({ meeting_title: meetingTitle }),
  });
}

export function deleteRecording(recordingId) {
  return requestJson(`/api/recordings/${encodeURIComponent(recordingId)}`, {
    method: "DELETE",
  });
}

export function recoverRecording(recordingId) {
  return requestJson(
    `/api/recordings/${encodeURIComponent(recordingId)}/recover`,
    { method: "POST" }
  );
}

export function fetchTranscript(recordingId) {
  return requestJson(
    `/api/recordings/${encodeURIComponent(recordingId)}/transcript`
  );
}

export function generateTranscript(recordingId, source, format) {
  return requestJson(
    `/api/recordings/${encodeURIComponent(recordingId)}/transcript`,
    {
      method: "POST",
      body: JSON.stringify({ source, format }),
    }
  );
}

export function createDatabaseBackup() {
  return requestJson("/api/storage/backup", { method: "POST" });
}

export function getAudioStreamUrl(recordingId, track = null) {
  const q = track ? `?track=${encodeURIComponent(track)}` : "";
  return `${API_BASE}/api/recordings/${encodeURIComponent(recordingId)}/audio${q}`;
}

export function getDownloadUrl(recordingId, track = null) {
  const q = track ? `?track=${encodeURIComponent(track)}` : "";
  return `${API_BASE}/api/recordings/${encodeURIComponent(recordingId)}/download${q}`;
}

export function getTranscriptDownloadUrl(recordingId) {
  return `${API_BASE}/api/recordings/${encodeURIComponent(recordingId)}/transcript/download`;
}

export function fetchDriveStatus() {
  return requestJson("/api/gdrive/status");
}

export function saveDriveCredentials(payload) {
  return requestJson("/api/gdrive/credentials", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function connectDrive() {
  return requestJson("/api/gdrive/connect", { method: "POST" });
}

export function disconnectDrive() {
  return requestJson("/api/gdrive/disconnect", { method: "POST" });
}

export function listDriveFolders() {
  return requestJson("/api/gdrive/folders");
}

export function selectDriveFolder(folderIdOrUrl) {
  return requestJson("/api/gdrive/folder", {
    method: "POST",
    body: JSON.stringify({ folder_id_or_url: folderIdOrUrl }),
  });
}

export function createDriveFolder(folderName) {
  return requestJson("/api/gdrive/folder/create", {
    method: "POST",
    body: JSON.stringify({ folder_name: folderName }),
  });
}

export function saveDesktopDriveFolder(folderPath, sharedFolderUrl = "") {
  return requestJson("/api/gdrive/desktop-folder", {
    method: "POST",
    body: JSON.stringify({
      folder_path: folderPath,
      shared_folder_url: sharedFolderUrl || null,
    }),
  });
}

export function clearDesktopDriveFolder() {
  return requestJson("/api/gdrive/desktop-folder", { method: "DELETE" });
}

export function enablePublicShare(recordingId) {
  return requestJson(
    `/api/recordings/${encodeURIComponent(recordingId)}/share/enable`,
    { method: "POST" }
  );
}

export function revokePublicShare(recordingId) {
  return requestJson(
    `/api/recordings/${encodeURIComponent(recordingId)}/share/revoke`,
    { method: "POST" }
  );
}
