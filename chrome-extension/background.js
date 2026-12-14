const DEFAULT_STATE = {
  status: "idle",
  recordingId: null,
  meetingTitle: "",
  platform: "other",
  durationSeconds: 0,
  chunksUploaded: 0,
  pendingChunks: 0,
  gdrivePublicUrl: null,
  publicShareUrl: null,
  lastError: null,
};

let creatingOffscreenPromise = null;

function detectPlatformFromUrl(url, title = "") {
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
  const lowerTitle = (title || "").toLowerCase();
  if (lowerTitle.includes("microsoft teams")) return "microsoft_teams";
  if (lowerTitle.includes("google meet")) return "google_meet";
  return "other";
}

function getTabUrl(tab) {
  return tab?.url || tab?.pendingUrl || "";
}

function isCapturableUrl(url) {
  if (!url) return false;
  return url.startsWith("http://") || url.startsWith("https://");
}

async function getActiveTargetTab() {
  let [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab) {
    [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  }
  if (!tab) {
    const allActive = await chrome.tabs.query({ active: true });
    tab = allActive.find((t) => isCapturableUrl(getTabUrl(t))) || allActive[0];
  }
  return tab || null;
}

async function getSavedState() {
  const stored = await chrome.storage.session.get("recorderState");
  return { ...DEFAULT_STATE, ...(stored.recorderState || {}) };
}

async function saveState(patch) {
  const current = await getSavedState();
  const next = { ...current, ...patch };
  await chrome.storage.session.set({ recorderState: next });
  updateBadge(next.status);
  return next;
}

function updateBadge(status) {
  if (status === "recording") {
    chrome.action.setBadgeText({ text: "REC" });
    chrome.action.setBadgeBackgroundColor({ color: "#dc2626" });
  } else if (status === "paused") {
    chrome.action.setBadgeText({ text: "PAU" });
    chrome.action.setBadgeBackgroundColor({ color: "#d97706" });
  } else {
    chrome.action.setBadgeText({ text: "" });
  }
}

async function ensureOffscreenDocument() {
  const offscreenUrl = chrome.runtime.getURL("offscreen.html");
  if (chrome.runtime.getContexts) {
    const existing = await chrome.runtime.getContexts({
      contextTypes: ["OFFSCREEN_DOCUMENT"],
      documentUrls: [offscreenUrl],
    });
    if (existing.length > 0) return;
  }

  if (creatingOffscreenPromise) {
    await creatingOffscreenPromise;
    return;
  }

  creatingOffscreenPromise = chrome.offscreen.createDocument({
    url: "offscreen.html",
    reasons: ["USER_MEDIA", "AUDIO_PLAYBACK"],
    justification:
      "Capture meeting tab audio and microphone audio, mix them via Web Audio API, and upload WebM chunks locally.",
  });

  try {
    await creatingOffscreenPromise;
  } finally {
    creatingOffscreenPromise = null;
  }
}

async function sendToOffscreen(type, payload = {}) {
  await ensureOffscreenDocument();
  return chrome.runtime.sendMessage({
    target: "offscreen",
    type,
    payload,
  });
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message) return false;

  if (message.target === "background") {
    if (message.type === "RECORDER_STATE") {
      const keepError = message.payload.status === "idle" ? undefined : null;
      const patch =
        keepError === null
          ? { ...message.payload, lastError: null }
          : { ...message.payload };
      saveState(patch);
      return false;
    }
    if (message.type === "RECORDER_ERROR") {
      saveState({ lastError: message.payload.message });
      return false;
    }
  }

  (async () => {
    try {
      switch (message.type) {
        case "GET_POPUP_CONTEXT": {
          const activeTab = await getActiveTargetTab();
          const tabUrl = getTabUrl(activeTab);
          const state = await getSavedState();
          const platform = detectPlatformFromUrl(tabUrl, activeTab?.title);
          sendResponse({
            ok: true,
            state,
            activeTab: activeTab
              ? {
                  id: activeTab.id,
                  title: activeTab.title || "Meeting Recording",
                  url: tabUrl,
                  platform,
                  capturable: isCapturableUrl(tabUrl),
                }
              : null,
          });
          break;
        }

        case "START_RECORDING": {
          const activeTab = await getActiveTargetTab();
          const tabUrl = getTabUrl(activeTab);
          const audioMode = message.payload?.audioMode || "both";
          const needsTab = audioMode !== "me_only";

          if (needsTab && (!activeTab || !isCapturableUrl(tabUrl))) {
            throw new Error(
              "Open a Google Meet, Microsoft Teams Web, or web meeting tab before recording."
            );
          }

          const platform = detectPlatformFromUrl(tabUrl, activeTab?.title);
          const meetingTitle = (
            message.payload?.meetingTitle ||
            activeTab?.title ||
            "Meeting Recording"
          ).trim();

          const streamId = needsTab
            ? await chrome.tabCapture.getMediaStreamId({
                targetTabId: activeTab.id,
              })
            : null;

          const resp = await sendToOffscreen("OFFSCREEN_START", {
            streamId,
            meetingTitle,
            platform,
            audioMode,
            transcriptEnabled: Boolean(message.payload?.transcriptEnabled ?? true),
            transcriptSource: message.payload?.transcriptSource || "interviewer",
            transcriptFormat: message.payload?.transcriptFormat || "md",
            gdriveSyncEnabled: Boolean(message.payload?.gdriveSyncEnabled ?? false),
            publicShareEnabled: Boolean(message.payload?.publicShareEnabled ?? false),
          });

          if (!resp || !resp.ok) {
            throw new Error(resp?.error || "Failed to start recording.");
          }

          const next = await saveState({
            status: "recording",
            recordingId: resp.result.recording_id,
            meetingTitle,
            platform,
            durationSeconds: 0,
            chunksUploaded: 0,
            pendingChunks: 0,
            gdrivePublicUrl: resp.result.gdrive_public_url || null,
            publicShareUrl: resp.result.public_share_url || null,
            lastError: null,
          });
          sendResponse({ ok: true, state: next });
          break;
        }

        case "PAUSE_RECORDING": {
          const resp = await sendToOffscreen("OFFSCREEN_PAUSE");
          if (!resp || !resp.ok) throw new Error(resp?.error || "Pause failed.");
          const next = await saveState({ status: "paused" });
          sendResponse({ ok: true, state: next });
          break;
        }

        case "RESUME_RECORDING": {
          const resp = await sendToOffscreen("OFFSCREEN_RESUME");
          if (!resp || !resp.ok) throw new Error(resp?.error || "Resume failed.");
          const next = await saveState({ status: "recording" });
          sendResponse({ ok: true, state: next });
          break;
        }

        case "STOP_RECORDING": {
          await saveState({ status: "stopping" });
          const resp = await sendToOffscreen("OFFSCREEN_STOP");
          if (!resp || !resp.ok) throw new Error(resp?.error || "Stop failed.");

          const finalState = await saveState({
            ...DEFAULT_STATE,
            gdrivePublicUrl: resp.result.gdrive_public_url || null,
            publicShareUrl: resp.result.public_share_url || null,
          });

          chrome.notifications.create({
            type: "basic",
            iconUrl: "icons/icon128.png",
            title: "LocalMeetRecorder",
            message: `Saved ${resp.result.file_name} (${resp.result.duration_seconds}s) to local storage.`,
          });

          sendResponse({ ok: true, state: finalState, result: resp.result });
          break;
        }

        case "OPEN_PERMISSIONS_PAGE": {
          await chrome.tabs.create({
            url: chrome.runtime.getURL("permissions.html"),
          });
          sendResponse({ ok: true });
          break;
        }

        default:
          sendResponse({ ok: false, error: "Unsupported message type." });
      }
    } catch (err) {
      await saveState({ status: "idle", lastError: err.message });
      sendResponse({ ok: false, error: err.message });
    }
  })();

  return true;
});
