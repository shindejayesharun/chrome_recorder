const BACKEND_URL = "http://127.0.0.1:8000";
const DEV_DASHBOARD_URL = "http://127.0.0.1:5173";
const APP_DASHBOARD_URL = "http://127.0.0.1:8000";

const PLATFORM_LABELS = {
  google_meet: "Google Meet",
  microsoft_teams: "Microsoft Teams Web",
  zoom_web: "Zoom Web",
  other: "Web Tab",
};

const els = {
  statusDot: document.getElementById("statusDot"),
  statusBadge: document.getElementById("statusBadge"),
  platformValue: document.getElementById("platformValue"),
  micValue: document.getElementById("micValue"),
  grantMicBtn: document.getElementById("grantMicBtn"),
  backendValue: document.getElementById("backendValue"),
  meetingTitleInput: document.getElementById("meetingTitleInput"),
  audioModeSelect: document.getElementById("audioModeSelect"),
  transcriptEnabledCheck: document.getElementById("transcriptEnabledCheck"),
  transcriptSourceSelect: document.getElementById("transcriptSourceSelect"),
  transcriptFormatSelect: document.getElementById("transcriptFormatSelect"),
  publicShareCheck: document.getElementById("publicShareCheck"),
  gdriveSyncCheck: document.getElementById("gdriveSyncCheck"),
  gdriveStatusHint: document.getElementById("gdriveStatusHint"),
  openDriveSetupBtn: document.getElementById("openDriveSetupBtn"),
  publicLinkBox: document.getElementById("publicLinkBox"),
  publicUrlInput: document.getElementById("publicUrlInput"),
  copyPublicUrlBtn: document.getElementById("copyPublicUrlBtn"),
  gdriveLinkBox: document.getElementById("gdriveLinkBox"),
  gdriveUrlInput: document.getElementById("gdriveUrlInput"),
  copyGdriveUrlBtn: document.getElementById("copyGdriveUrlBtn"),
  alertBox: document.getElementById("alertBox"),
  startBtn: document.getElementById("startBtn"),
  pauseBtn: document.getElementById("pauseBtn"),
  stopBtn: document.getElementById("stopBtn"),
  durationValue: document.getElementById("durationValue"),
  chunkStats: document.getElementById("chunkStats"),
  dashboardBtn: document.getElementById("dashboardBtn"),
};

let backendConnected = false;
let micState = "unknown";
let currentCapturable = false;
let gdriveReady = false;
let publicShareReady = false;

function formatDuration(totalSeconds) {
  const s = Math.max(0, Number(totalSeconds || 0));
  const hrs = String(Math.floor(s / 3600)).padStart(2, "0");
  const mins = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
  const secs = String(s % 60).padStart(2, "0");
  return `${hrs}:${mins}:${secs}`;
}

function showAlert(message, type = "error") {
  if (!message) {
    els.alertBox.className = "alert hidden";
    els.alertBox.textContent = "";
    return;
  }
  els.alertBox.className = type === "error" ? "alert" : `alert ${type}`;
  els.alertBox.textContent = message;
}

function syncTranscriptControls() {
  const mode = els.audioModeSelect.value;
  const enabled = els.transcriptEnabledCheck.checked;
  if (mode === "interviewer_only") {
    els.transcriptSourceSelect.value = "interviewer";
    els.transcriptSourceSelect.disabled = true;
  } else if (mode === "me_only") {
    els.transcriptSourceSelect.value = "me";
    els.transcriptSourceSelect.disabled = true;
  } else {
    els.transcriptSourceSelect.disabled = !enabled;
  }
  els.transcriptFormatSelect.disabled = !enabled;
  els.publicShareCheck.disabled = !enabled || !publicShareReady;
  if (!enabled || !publicShareReady) {
    els.publicShareCheck.checked = false;
  }
  els.gdriveSyncCheck.disabled = !enabled || !gdriveReady;
  if (!enabled || !gdriveReady) {
    els.gdriveSyncCheck.checked = false;
  }
}

async function loadSavedPreferences() {
  const stored = await chrome.storage.local.get([
    "audioMode",
    "transcriptEnabled",
    "transcriptSource",
    "transcriptFormat",
    "gdriveSyncEnabled",
    "publicShareEnabled",
  ]);
  if (stored.audioMode) els.audioModeSelect.value = stored.audioMode;
  if (typeof stored.transcriptEnabled === "boolean") {
    els.transcriptEnabledCheck.checked = stored.transcriptEnabled;
  }
  if (stored.transcriptSource) {
    els.transcriptSourceSelect.value = stored.transcriptSource;
  }
  if (stored.transcriptFormat) {
    els.transcriptFormatSelect.value = stored.transcriptFormat;
  }
  if (typeof stored.gdriveSyncEnabled === "boolean") {
    els.gdriveSyncCheck.checked = stored.gdriveSyncEnabled;
  }
  if (typeof stored.publicShareEnabled === "boolean") {
    els.publicShareCheck.checked = stored.publicShareEnabled;
  }
  syncTranscriptControls();
}

function savePreferences() {
  chrome.storage.local.set({
    audioMode: els.audioModeSelect.value,
    transcriptEnabled: els.transcriptEnabledCheck.checked,
    transcriptSource: els.transcriptSourceSelect.value,
    transcriptFormat: els.transcriptFormatSelect.value,
    gdriveSyncEnabled: els.gdriveSyncCheck.checked,
    publicShareEnabled: els.publicShareCheck.checked,
  });
}

async function checkDriveStatus() {
  try {
    const resp = await fetch(`${BACKEND_URL}/api/gdrive/status`, {
      cache: "no-store",
    });
    if (!resp.ok) throw new Error();
    const data = await resp.json();
    gdriveReady = Boolean(data.ready_for_sync);
    publicShareReady = Boolean(data.public_share?.cloudflared_installed);
    if (gdriveReady) {
      els.gdriveStatusHint.textContent = `Drive Folder: ${data.folder_name || data.folder_id}`;
      els.openDriveSetupBtn.classList.add("hidden");
    } else {
      els.gdriveStatusHint.textContent = "Drive Folder not selected (Optional)";
      els.openDriveSetupBtn.classList.remove("hidden");
    }
  } catch {
    gdriveReady = false;
    publicShareReady = false;
    els.gdriveStatusHint.textContent = "Sharing status unavailable";
    els.openDriveSetupBtn.classList.add("hidden");
  }
  syncTranscriptControls();
}

async function checkBackendHealth() {
  try {
    const resp = await fetch(`${BACKEND_URL}/health`, { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    backendConnected = data.status === "healthy";
    if (data.low_disk_warning) {
      els.backendValue.textContent = "Connected (Low Disk)";
      els.backendValue.className = "value warn";
    } else {
      els.backendValue.textContent = "Connected";
      els.backendValue.className = "value ok";
    }
  } catch {
    backendConnected = false;
    els.backendValue.textContent = "Disconnected";
    els.backendValue.className = "value err";
  }
}

async function checkMicrophonePermission() {
  try {
    const status = await navigator.permissions.query({ name: "microphone" });
    micState = status.state;
  } catch {
    micState = "prompt";
  }

  if (micState === "granted") {
    els.micValue.textContent = "Connected";
    els.micValue.className = "value ok";
    els.grantMicBtn.classList.add("hidden");
  } else if (micState === "denied") {
    els.micValue.textContent = "Denied";
    els.micValue.className = "value err";
    els.grantMicBtn.classList.remove("hidden");
  } else {
    els.micValue.textContent = "Permission Needed";
    els.micValue.className = "value warn";
    els.grantMicBtn.classList.remove("hidden");
  }
}

function renderState(state, activeTab) {
  const status = state.status || "idle";
  const labelMap = {
    idle: "Ready",
    recording: "Recording",
    paused: "Paused",
    stopping: "Finalizing...",
  };

  els.statusBadge.textContent = labelMap[status] || "Ready";
  els.statusDot.className = `brand-dot ${status === "idle" ? "ready" : status}`;

  const platformKey =
    status === "idle" && activeTab ? activeTab.platform : state.platform;
  els.platformValue.textContent = PLATFORM_LABELS[platformKey] || "Web Tab";

  if (activeTab) {
    currentCapturable = activeTab.capturable;
    if (status === "idle" && !els.meetingTitleInput.value) {
      els.meetingTitleInput.value = activeTab.title || "Meeting Recording";
    }
  }

  els.durationValue.textContent = formatDuration(state.durationSeconds);
  const pendingLabel =
    state.pendingChunks > 0 ? ` (${state.pendingChunks} queued)` : "";
  els.chunkStats.textContent = `Chunks uploaded: ${state.chunksUploaded || 0}${pendingLabel}`;

  if (state.publicShareUrl) {
    els.publicUrlInput.value = state.publicShareUrl;
    els.publicLinkBox.classList.remove("hidden");
  } else {
    els.publicLinkBox.classList.add("hidden");
  }

  if (state.gdrivePublicUrl) {
    els.gdriveUrlInput.value = state.gdrivePublicUrl;
    els.gdriveLinkBox.classList.remove("hidden");
  } else {
    els.gdriveLinkBox.classList.add("hidden");
  }

  const isIdle = status === "idle";
  const isRecording = status === "recording";
  const isPaused = status === "paused";
  const isStopping = status === "stopping";
  const audioMode = els.audioModeSelect.value;
  const needsTab = audioMode !== "me_only";

  els.meetingTitleInput.disabled = !isIdle;
  els.audioModeSelect.disabled = !isIdle;
  els.transcriptEnabledCheck.disabled = !isIdle;
  if (!isIdle) {
    els.transcriptSourceSelect.disabled = true;
    els.transcriptFormatSelect.disabled = true;
    els.publicShareCheck.disabled = true;
    els.gdriveSyncCheck.disabled = true;
  } else {
    syncTranscriptControls();
  }

  els.startBtn.disabled = !isIdle || !backendConnected || (needsTab && !currentCapturable);
  els.pauseBtn.disabled = !(isRecording || isPaused) || isStopping;
  els.pauseBtn.textContent = isPaused ? "RESUME" : "PAUSE";
  els.stopBtn.disabled = !(isRecording || isPaused) || isStopping;

  if (state.lastError) {
    showAlert(state.lastError, "error");
  } else if (!backendConnected) {
    showAlert(
      "Local backend is not reachable at http://127.0.0.1:8000. Launch LocalMeetRecorder first.",
      "warning"
    );
  } else if (isIdle && needsTab && !currentCapturable) {
    showAlert(
      "Switch to a Google Meet or Teams tab (or select 'Only Me' mode).",
      "warning"
    );
  } else {
    showAlert("");
  }
}

async function openDashboard() {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 350);
    await fetch(DEV_DASHBOARD_URL, { mode: "no-cors", signal: controller.signal });
    clearTimeout(timer);
    chrome.tabs.create({ url: DEV_DASHBOARD_URL });
  } catch {
    chrome.tabs.create({ url: APP_DASHBOARD_URL });
  }
}

function detectPlatformFallback(url, title = "") {
  if (url) {
    try {
      const host = new URL(url).hostname.toLowerCase();
      if (host.includes("meet.google.com")) return "google_meet";
      if (
        host.includes("teams.microsoft.com") ||
        host.includes("teams.live.com") ||
        host.includes("teams.cloud.microsoft") ||
        host.includes("teams.microsoft.us") ||
        host.endsWith(".teams.microsoft")
      ) {
        return "microsoft_teams";
      }
      if (host.includes("zoom.us")) return "zoom_web";
    } catch {
      // Fall through to title check
    }
  }
  const lower = (title || "").toLowerCase();
  if (lower.includes("microsoft teams")) return "microsoft_teams";
  if (lower.includes("google meet")) return "google_meet";
  return "other";
}

async function getActiveTabFallback() {
  try {
    let [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    if (!tab) {
      [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    }
    if (!tab) return null;
    const url = tab.url || tab.pendingUrl || "";
    return {
      id: tab.id,
      title: tab.title || "Meeting Recording",
      url,
      platform: detectPlatformFallback(url, tab.title),
      capturable: url.startsWith("http://") || url.startsWith("https://"),
    };
  } catch {
    return null;
  }
}

async function refreshContext() {
  try {
    const resp = await chrome.runtime.sendMessage({ type: "GET_POPUP_CONTEXT" });
    if (resp && resp.ok) {
      const activeTab = resp.activeTab || (await getActiveTabFallback());
      renderState(resp.state || {}, activeTab);
      return;
    }
  } catch {
    // Background worker may be restarting; fall back to direct tab query
  }
  const fallbackTab = await getActiveTabFallback();
  const stored = await chrome.storage.session.get("recorderState").catch(() => ({}));
  renderState(stored.recorderState || {}, fallbackTab);
}

els.audioModeSelect.addEventListener("change", () => {
  syncTranscriptControls();
  savePreferences();
  refreshContext();
});

els.transcriptEnabledCheck.addEventListener("change", () => {
  syncTranscriptControls();
  savePreferences();
});

els.transcriptSourceSelect.addEventListener("change", savePreferences);
els.transcriptFormatSelect.addEventListener("change", savePreferences);
els.gdriveSyncCheck.addEventListener("change", savePreferences);
els.publicShareCheck.addEventListener("change", savePreferences);

els.openDriveSetupBtn.addEventListener("click", openDashboard);

els.copyPublicUrlBtn.addEventListener("click", async () => {
  const url = els.publicUrlInput.value;
  if (!url) return;
  await navigator.clipboard.writeText(url);
  els.copyPublicUrlBtn.textContent = "Copied!";
  setTimeout(() => {
    els.copyPublicUrlBtn.textContent = "Copy";
  }, 1500);
});

els.copyGdriveUrlBtn.addEventListener("click", async () => {
  const url = els.gdriveUrlInput.value;
  if (!url) return;
  await navigator.clipboard.writeText(url);
  els.copyGdriveUrlBtn.textContent = "Copied!";
  setTimeout(() => {
    els.copyGdriveUrlBtn.textContent = "Copy";
  }, 1500);
});

els.grantMicBtn.addEventListener("click", async () => {
  await chrome.runtime.sendMessage({ type: "OPEN_PERMISSIONS_PAGE" });
});

els.startBtn.addEventListener("click", async () => {
  const audioMode = els.audioModeSelect.value;
  const needsMic = audioMode !== "interviewer_only";
  if (needsMic && micState !== "granted") {
    showAlert(
      "Microphone permission is required for this mode. Opening permission setup tab...",
      "warning"
    );
    await chrome.runtime.sendMessage({ type: "OPEN_PERMISSIONS_PAGE" });
    return;
  }

  savePreferences();
  els.startBtn.disabled = true;
  const resp = await chrome.runtime.sendMessage({
    type: "START_RECORDING",
    payload: {
      meetingTitle: els.meetingTitleInput.value,
      audioMode,
      transcriptEnabled: els.transcriptEnabledCheck.checked,
      transcriptSource: els.transcriptSourceSelect.value,
      transcriptFormat: els.transcriptFormatSelect.value,
      gdriveSyncEnabled: els.gdriveSyncCheck.checked,
      publicShareEnabled: els.publicShareCheck.checked,
    },
  });
  if (resp && resp.ok) {
    renderState(resp.state);
  } else {
    showAlert(resp?.error || "Failed to start recording.");
    await refreshContext();
  }
});

els.pauseBtn.addEventListener("click", async () => {
  const isResuming = els.pauseBtn.textContent === "RESUME";
  const resp = await chrome.runtime.sendMessage({
    type: isResuming ? "RESUME_RECORDING" : "PAUSE_RECORDING",
  });
  if (resp && resp.ok) {
    renderState(resp.state);
  } else {
    showAlert(resp?.error || "Failed to update recording state.");
  }
});

els.stopBtn.addEventListener("click", async () => {
  els.stopBtn.disabled = true;
  els.pauseBtn.disabled = true;
  const resp = await chrome.runtime.sendMessage({ type: "STOP_RECORDING" });
  if (resp && resp.ok) {
    const trackCount = resp.result.tracks ? resp.result.tracks.length : 1;
    showAlert(
      `Saved ${trackCount} audio file(s) (${formatDuration(resp.result.duration_seconds)}).`,
      "success"
    );
    renderState(resp.state);
  } else {
    showAlert(resp?.error || "Failed to stop recording.");
    await refreshContext();
  }
});

els.dashboardBtn.addEventListener("click", openDashboard);

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (areaName === "session" && changes.recorderState?.newValue) {
    renderState(changes.recorderState.newValue);
  }
});

(async () => {
  await loadSavedPreferences();
  await Promise.all([
    refreshContext(),
    checkBackendHealth(),
    checkMicrophonePermission(),
    checkDriveStatus(),
  ]);
  await refreshContext();
  setInterval(refreshContext, 1000);
})();
