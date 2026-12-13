const BACKEND_URL = "http://127.0.0.1:8000";

const recorder = new LocalMeetAudioRecorder({
  backendUrl: BACKEND_URL,
  onStateChange: (state) => {
    if (state.status === "idle") {
      stopHeartbeat();
    }
    chrome.runtime.sendMessage({
      target: "background",
      type: "RECORDER_STATE",
      payload: state,
    }).catch(() => {});
  },
  onError: (message) => {
    chrome.runtime.sendMessage({
      target: "background",
      type: "RECORDER_ERROR",
      payload: { message },
    }).catch(() => {});
  },
});

let heartbeatTimer = null;

function startHeartbeat() {
  stopHeartbeat();
  heartbeatTimer = setInterval(() => {
    if (recorder.status === "recording" || recorder.status === "paused") {
      recorder._emitState();
    }
  }, 1000);
}

function stopHeartbeat() {
  if (heartbeatTimer) {
    clearInterval(heartbeatTimer);
    heartbeatTimer = null;
  }
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || message.target !== "offscreen") {
    return false;
  }

  (async () => {
    try {
      switch (message.type) {
        case "OFFSCREEN_START": {
          const result = await recorder.start(message.payload);
          startHeartbeat();
          sendResponse({ ok: true, result });
          break;
        }
        case "OFFSCREEN_PAUSE": {
          await recorder.pause();
          sendResponse({ ok: true });
          break;
        }
        case "OFFSCREEN_RESUME": {
          await recorder.resume();
          sendResponse({ ok: true });
          break;
        }
        case "OFFSCREEN_STOP": {
          stopHeartbeat();
          const result = await recorder.stop();
          sendResponse({ ok: true, result });
          break;
        }
        case "OFFSCREEN_GET_STATE": {
          sendResponse({
            ok: true,
            state: {
              status: recorder.status,
              recordingId: recorder.recordingId,
              durationSeconds: recorder.getDurationSeconds(),
              chunksUploaded: recorder.chunksUploaded,
              pendingChunks: recorder.pendingQueue.length,
            },
          });
          break;
        }
        default:
          sendResponse({ ok: false, error: `Unknown offscreen message: ${message.type}` });
      }
    } catch (err) {
      stopHeartbeat();
      sendResponse({ ok: false, error: err.message });
    }
  })();

  return true;
});
