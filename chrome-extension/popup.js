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

  const isIdle = status === "idle";
  const isRecording = status === "recording";
  const isPaused = status === "paused";
  const isStopping = status === "stopping";

  els.meetingTitleInput.disabled = !isIdle;
  els.startBtn.disabled = !isIdle || !backendConnected || !currentCapturable;
  els.pauseBtn.disabled = !(isRecording || isPaused) || isStopping;
  els.pauseBtn.textContent = isPaused ? "RESUME" : "PAUSE";
  els.stopBtn.disabled = !(isRecording || isPaused) || isStopping;

  if (state.lastError) {
    showAlert(state.lastError, "error");
  } else if (!backendConnected) {
    showAlert(
      "Local FastAPI backend is not reachable at http://127.0.0.1:8000. Run scripts/start.ps1 first.",
      "warning"
    );
  } else if (isIdle && !currentCapturable) {
    showAlert(
      "Switch to a Google Meet, Microsoft Teams Web, or web meeting tab to record.",
      "warning"
    );
  } else {
    showAlert("");
  }
}

async function refreshContext() {
  const resp = await chrome.runtime.sendMessage({ type: "GET_POPUP_CONTEXT" });
  if (resp && resp.ok) {
    renderState(resp.state, resp.activeTab);
  }
}

els.grantMicBtn.addEventListener("click", async () => {
  await chrome.runtime.sendMessage({ type: "OPEN_PERMISSIONS_PAGE" });
});

els.startBtn.addEventListener("click", async () => {
  if (micState !== "granted") {
    showAlert(
      "Microphone permission is required. Opening permission setup tab...",
      "warning"
    );
    await chrome.runtime.sendMessage({ type: "OPEN_PERMISSIONS_PAGE" });
    return;
  }
  els.startBtn.disabled = true;
  const resp = await chrome.runtime.sendMessage({
    type: "START_RECORDING",
    payload: { meetingTitle: els.meetingTitleInput.value },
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
    showAlert(
      `Saved ${resp.result.file_name} (${formatDuration(resp.result.duration_seconds)}).`,
      "success"
    );
    renderState(resp.state);
  } else {
    showAlert(resp?.error || "Failed to stop recording.");
    await refreshContext();
  }
});

els.dashboardBtn.addEventListener("click", async () => {
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 350);
    await fetch(DEV_DASHBOARD_URL, { mode: "no-cors", signal: controller.signal });
    clearTimeout(timer);
    chrome.tabs.create({ url: DEV_DASHBOARD_URL });
  } catch {
    chrome.tabs.create({ url: APP_DASHBOARD_URL });
  }
});

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (areaName === "session" && changes.recorderState?.newValue) {
    renderState(changes.recorderState.newValue);
  }
});

(async () => {
  await Promise.all([checkBackendHealth(), checkMicrophonePermission()]);
  await refreshContext();
  setInterval(refreshContext, 1000);
})();
