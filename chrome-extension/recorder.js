/**
 * Audio capture, Web Audio mixing, MediaRecorder chunking, and IndexedDB-backed upload queue.
 */

const CHUNK_TIMESLICE_MS = 5000;
const MAX_UPLOAD_RETRIES = 6;
const IDB_NAME = "LocalMeetRecorderDB";
const IDB_STORE = "pendingChunks";

function selectSupportedMimeType() {
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
  ];
  for (const candidate of candidates) {
    if (typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(candidate)) {
      return candidate;
    }
  }
  return "";
}

function openChunkDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(IDB_NAME, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(IDB_STORE)) {
        db.createObjectStore(IDB_STORE, { keyPath: "key" });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function persistPendingChunk(recordingId, sequence, blob) {
  try {
    const db = await openChunkDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, "readwrite");
      tx.objectStore(IDB_STORE).put({
        key: `${recordingId}:${sequence}`,
        recordingId,
        sequence,
        blob,
        createdAt: Date.now(),
      });
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    db.close();
  } catch {
    // Non-fatal: in-memory queue still holds the chunk for active session
  }
}

async function removePersistedChunk(recordingId, sequence) {
  try {
    const db = await openChunkDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, "readwrite");
      tx.objectStore(IDB_STORE).delete(`${recordingId}:${sequence}`);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    db.close();
  } catch {
    // Ignore cleanup errors
  }
}

class LocalMeetAudioRecorder {
  constructor({ backendUrl, onStateChange, onError }) {
    this.backendUrl = backendUrl;
    this.onStateChange = onStateChange;
    this.onError = onError;

    this.tabStream = null;
    this.micStream = null;
    this.audioCtx = null;
    this.mediaRecorder = null;

    this.recordingId = null;
    this.recordingToken = null;
    this.sequenceNumber = 0;
    this.chunksUploaded = 0;
    this.pendingQueue = [];
    this.isUploading = false;
    this.stopPromiseResolve = null;

    this.startedAtMs = null;
    this.accumulatedPauseMs = 0;
    this.pausedAtMs = null;
    this.status = "idle";
  }

  getDurationSeconds() {
    if (!this.startedAtMs) return 0;
    const endRef = this.pausedAtMs || Date.now();
    const elapsedMs = Math.max(0, endRef - this.startedAtMs - this.accumulatedPauseMs);
    return Math.floor(elapsedMs / 1000);
  }

  async start({ streamId, meetingTitle, platform }) {
    if (this.status === "recording" || this.status === "paused") {
      throw new Error("A recording is already active.");
    }

    // 1. Capture meeting tab audio
    try {
      this.tabStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          mandatory: {
            chromeMediaSource: "tab",
            chromeMediaSourceId: streamId,
          },
        },
        video: false,
      });
    } catch (err) {
      throw new Error(`Unable to capture tab audio: ${err.message}`);
    }

    // 2. Capture user microphone
    try {
      this.micStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
        video: false,
      });
    } catch (err) {
      this._releaseStreams();
      throw new Error(
        `Microphone access error (${err.name || "PermissionError"}): ${err.message}. Click Grant next to Microphone in the popup.`
      );
    }

    // 3. Start backend session
    let sessionData;
    try {
      const startResp = await fetch(`${this.backendUrl}/api/recordings/start`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          meeting_title: meetingTitle || "Meeting Recording",
          platform: platform || "other",
          audio_format: "webm",
          audio_mode: "combined",
        }),
      });
      if (!startResp.ok) {
        const errBody = await startResp.json().catch(() => ({}));
        throw new Error(errBody.detail || `Backend returned HTTP ${startResp.status}`);
      }
      sessionData = await startResp.json();
    } catch (err) {
      this._releaseStreams();
      throw new Error(`Cannot start backend session: ${err.message}`);
    }

    this.recordingId = sessionData.recording_id;
    this.recordingToken = sessionData.recording_token;
    this.sequenceNumber = 0;
    this.chunksUploaded = 0;
    this.pendingQueue = [];

    // 4. Web Audio API mixing
    // Route meeting tab audio BOTH to speakers (audioCtx.destination) and to the recording mixer,
    // while routing microphone ONLY to the recording mixer so the user hears no self-echo.
    this.audioCtx = new AudioContext();
    if (this.audioCtx.state === "suspended") {
      await this.audioCtx.resume();
    }

    const tabSource = this.audioCtx.createMediaStreamSource(this.tabStream);
    const micSource = this.audioCtx.createMediaStreamSource(this.micStream);
    const mixDestination = this.audioCtx.createMediaStreamDestination();

    tabSource.connect(this.audioCtx.destination);
    tabSource.connect(mixDestination);
    micSource.connect(mixDestination);

    const mimeType = selectSupportedMimeType();
    const options = mimeType
      ? { mimeType, audioBitsPerSecond: 128000 }
      : { audioBitsPerSecond: 128000 };

    this.mediaRecorder = new MediaRecorder(mixDestination.stream, options);
    this.mediaRecorder.ondataavailable = (event) => {
      if (event.data && event.data.size > 0) {
        this.sequenceNumber += 1;
        const seq = this.sequenceNumber;
        this.pendingQueue.push({ sequence: seq, blob: event.data });
        persistPendingChunk(this.recordingId, seq, event.data);
        this._drainUploadQueue();
      }
    };

    this.mediaRecorder.onerror = (event) => {
      const msg = event.error ? event.error.message : "MediaRecorder error";
      this.onError(msg);
    };

    this.mediaRecorder.onstop = () => {
      if (this.stopPromiseResolve) {
        this.stopPromiseResolve();
        this.stopPromiseResolve = null;
      }
    };

    this.startedAtMs = Date.now();
    this.accumulatedPauseMs = 0;
    this.pausedAtMs = null;
    this.status = "recording";
    this.mediaRecorder.start(CHUNK_TIMESLICE_MS);
    this._emitState();
    return sessionData;
  }

  async pause() {
    if (this.status !== "recording" || !this.mediaRecorder) return;
    if (this.mediaRecorder.state === "recording") {
      this.mediaRecorder.pause();
    }
    this.pausedAtMs = Date.now();
    this.status = "paused";
    await this._postControl("pause");
    this._emitState();
  }

  async resume() {
    if (this.status !== "paused" || !this.mediaRecorder) return;
    if (this.pausedAtMs) {
      this.accumulatedPauseMs += Date.now() - this.pausedAtMs;
      this.pausedAtMs = null;
    }
    if (this.mediaRecorder.state === "paused") {
      this.mediaRecorder.resume();
    }
    this.status = "recording";
    await this._postControl("resume");
    this._emitState();
  }

  async stop() {
    if (!this.mediaRecorder || (this.status !== "recording" && this.status !== "paused")) {
      return null;
    }
    const finalDurationSeconds = this.getDurationSeconds();
    this.status = "stopping";
    this._emitState();

    if (this.mediaRecorder.state !== "inactive") {
      await new Promise((resolve) => {
        this.stopPromiseResolve = resolve;
        this.mediaRecorder.stop();
      });
    }

    this._releaseStreams();

    // Wait for all pending chunks to flush
    await this._waitForQueueDrain();

    const stopResp = await fetch(
      `${this.backendUrl}/api/recordings/${encodeURIComponent(this.recordingId)}/stop`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Recording-Token": this.recordingToken,
        },
        body: JSON.stringify({ duration_seconds: finalDurationSeconds }),
      }
    );
    if (!stopResp.ok) {
      const errBody = await stopResp.json().catch(() => ({}));
      throw new Error(errBody.detail || `Failed to finalize recording (HTTP ${stopResp.status})`);
    }
    const result = await stopResp.json();
    this._resetState();
    this._emitState();
    return result;
  }

  async _postControl(action) {
    try {
      await fetch(
        `${this.backendUrl}/api/recordings/${encodeURIComponent(this.recordingId)}/${action}`,
        {
          method: "POST",
          headers: { "X-Recording-Token": this.recordingToken },
        }
      );
    } catch {
      // Allow local pause/resume even if backend is temporarily unreachable
    }
  }

  async _drainUploadQueue() {
    if (this.isUploading) return;
    this.isUploading = true;

    try {
      while (this.pendingQueue.length > 0) {
        const item = this.pendingQueue[0];
        await this._uploadChunkWithRetry(item.sequence, item.blob);
        this.pendingQueue.shift();
        await removePersistedChunk(this.recordingId, item.sequence);
        this.chunksUploaded += 1;
        this._emitState();
      }
    } catch (err) {
      this.onError(`Chunk upload error: ${err.message}`);
    } finally {
      this.isUploading = false;
    }
  }

  async _uploadChunkWithRetry(sequence, blob) {
    let attempt = 0;
    while (attempt < MAX_UPLOAD_RETRIES) {
      try {
        const buffer = await blob.arrayBuffer();
        const resp = await fetch(
          `${this.backendUrl}/api/recordings/${encodeURIComponent(this.recordingId)}/chunks`,
          {
            method: "POST",
            headers: {
              "Content-Type": "application/octet-stream",
              "X-Chunk-Sequence": String(sequence),
              "X-Recording-Token": this.recordingToken,
            },
            body: buffer,
          }
        );
        if (!resp.ok) {
          const errBody = await resp.json().catch(() => ({}));
          throw new Error(errBody.detail || `HTTP ${resp.status}`);
        }
        return await resp.json();
      } catch (err) {
        attempt += 1;
        if (attempt >= MAX_UPLOAD_RETRIES) {
          throw err;
        }
        const delayMs = Math.min(1000 * Math.pow(2, attempt - 1), 16000);
        await new Promise((r) => setTimeout(r, delayMs));
      }
    }
  }

  async _waitForQueueDrain() {
    let waits = 0;
    while ((this.pendingQueue.length > 0 || this.isUploading) && waits < 120) {
      if (!this.isUploading && this.pendingQueue.length > 0) {
        await this._drainUploadQueue();
      }
      await new Promise((r) => setTimeout(r, 250));
      waits += 1;
    }
    if (this.pendingQueue.length > 0) {
      throw new Error("Timed out waiting for pending audio chunks to upload.");
    }
  }

  _releaseStreams() {
    if (this.tabStream) {
      this.tabStream.getTracks().forEach((t) => t.stop());
      this.tabStream = null;
    }
    if (this.micStream) {
      this.micStream.getTracks().forEach((t) => t.stop());
      this.micStream = null;
    }
    if (this.audioCtx) {
      this.audioCtx.close().catch(() => {});
      this.audioCtx = null;
    }
    this.mediaRecorder = null;
  }

  _resetState() {
    this.recordingId = null;
    this.recordingToken = null;
    this.sequenceNumber = 0;
    this.chunksUploaded = 0;
    this.pendingQueue = [];
    this.startedAtMs = null;
    this.accumulatedPauseMs = 0;
    this.pausedAtMs = null;
    this.status = "idle";
  }

  _emitState() {
    this.onStateChange({
      status: this.status,
      recordingId: this.recordingId,
      durationSeconds: this.getDurationSeconds(),
      chunksUploaded: this.chunksUploaded,
      pendingChunks: this.pendingQueue.length,
    });
  }
}
