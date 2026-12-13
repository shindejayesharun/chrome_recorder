/**
 * Multi-track audio capture, Web Audio mixing, MediaRecorder chunking,
 * and IndexedDB-backed upload queue.
 */

const CHUNK_TIMESLICE_MS = 5000;
const MAX_UPLOAD_RETRIES = 6;
const IDB_NAME = "LocalMeetRecorderDB";
const IDB_STORE = "pendingChunks";

class FatalSessionError extends Error {
  constructor(message, statusCode) {
    super(message);
    this.name = "FatalSessionError";
    this.statusCode = statusCode;
  }
}

function selectSupportedMimeType() {
  const candidates = ["audio/webm;codecs=opus", "audio/webm"];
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

async function persistPendingChunk(recordingId, track, sequence, blob) {
  try {
    const db = await openChunkDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, "readwrite");
      tx.objectStore(IDB_STORE).put({
        key: `${recordingId}:${track}:${sequence}`,
        recordingId,
        track,
        sequence,
        blob,
        createdAt: Date.now(),
      });
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    db.close();
  } catch {
    // Non-fatal: in-memory queue holds active session chunks
  }
}

async function removePersistedChunk(recordingId, track, sequence) {
  try {
    const db = await openChunkDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, "readwrite");
      tx.objectStore(IDB_STORE).delete(`${recordingId}:${track}:${sequence}`);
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
    this.trackRecorders = []; // [{ track, mediaRecorder, sequence }]

    this.recordingId = null;
    this.recordingToken = null;
    this.audioMode = "both";
    this.chunksUploaded = 0;
    this.pendingQueue = [];
    this.isUploading = false;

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

  async start({
    streamId,
    meetingTitle,
    platform,
    audioMode = "both",
    transcriptEnabled = true,
    transcriptSource = "interviewer",
    transcriptFormat = "md",
    gdriveSyncEnabled = false,
    publicShareEnabled = false,
  }) {
    if (this.status === "recording" || this.status === "paused") {
      throw new Error("A recording is already active.");
    }

    const needsTab = audioMode !== "me_only";
    const needsMic = audioMode !== "interviewer_only";

    // 1. Capture meeting tab audio when required
    if (needsTab) {
      if (!streamId) {
        throw new Error("Missing tab capture stream ID.");
      }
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
    }

    // 2. Capture user microphone when required
    if (needsMic) {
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
          audio_mode: audioMode,
          transcript_enabled: Boolean(transcriptEnabled),
          transcript_source: transcriptSource,
          transcript_format: transcriptFormat,
          gdrive_sync_enabled: Boolean(gdriveSyncEnabled),
          public_share_enabled: Boolean(publicShareEnabled),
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
    this.audioMode = audioMode;
    this.chunksUploaded = 0;
    this.pendingQueue = [];
    this.trackRecorders = [];

    // 4. Configure Web Audio routing and track MediaRecorders
    this.audioCtx = new AudioContext();
    if (this.audioCtx.state === "suspended") {
      await this.audioCtx.resume();
    }

    const streamsToRecord = [];
    if (this.tabStream) {
      const tabSource = this.audioCtx.createMediaStreamSource(this.tabStream);
      // Keep meeting tab audible in speakers/headphones
      tabSource.connect(this.audioCtx.destination);

      if (audioMode === "interviewer_only") {
        streamsToRecord.push({ track: "interviewer", stream: this.tabStream });
      } else if (audioMode === "both") {
        const tabDest = this.audioCtx.createMediaStreamDestination();
        tabSource.connect(tabDest);
        streamsToRecord.push({ track: "interviewer", stream: tabDest.stream });

        const micSource = this.audioCtx.createMediaStreamSource(this.micStream);
        const micDest = this.audioCtx.createMediaStreamDestination();
        micSource.connect(micDest);
        streamsToRecord.push({ track: "me", stream: micDest.stream });

        const mixDest = this.audioCtx.createMediaStreamDestination();
        tabSource.connect(mixDest);
        micSource.connect(mixDest);
        streamsToRecord.push({ track: "combined", stream: mixDest.stream });
      } else {
        // Legacy 'combined' single-file mode
        const mixDest = this.audioCtx.createMediaStreamDestination();
        tabSource.connect(mixDest);
        if (this.micStream) {
          const micSource = this.audioCtx.createMediaStreamSource(this.micStream);
          micSource.connect(mixDest);
        }
        streamsToRecord.push({ track: "combined", stream: mixDest.stream });
      }
    } else if (this.micStream) {
      // me_only mode
      streamsToRecord.push({ track: "me", stream: this.micStream });
    }

    const mimeType = selectSupportedMimeType();
    const options = mimeType
      ? { mimeType, audioBitsPerSecond: 128000 }
      : { audioBitsPerSecond: 128000 };

    for (const entry of streamsToRecord) {
      const mr = new MediaRecorder(entry.stream, options);
      const tracker = {
        track: entry.track,
        mediaRecorder: mr,
        sequence: 0,
        stopResolve: null,
      };

      mr.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) {
          tracker.sequence += 1;
          const seq = tracker.sequence;
          this.pendingQueue.push({
            track: tracker.track,
            sequence: seq,
            blob: event.data,
          });
          persistPendingChunk(this.recordingId, tracker.track, seq, event.data);
          this._drainUploadQueue();
        }
      };

      mr.onerror = (event) => {
        const msg = event.error ? event.error.message : "MediaRecorder error";
        this.onError(`[${tracker.track}] ${msg}`);
      };

      mr.onstop = () => {
        if (tracker.stopResolve) {
          tracker.stopResolve();
          tracker.stopResolve = null;
        }
      };

      this.trackRecorders.push(tracker);
    }

    this.startedAtMs = Date.now();
    this.accumulatedPauseMs = 0;
    this.pausedAtMs = null;
    this.status = "recording";

    for (const tracker of this.trackRecorders) {
      tracker.mediaRecorder.start(CHUNK_TIMESLICE_MS);
    }

    this._emitState();
    return sessionData;
  }

  async pause() {
    if (this.status !== "recording" || this.trackRecorders.length === 0) return;
    for (const tracker of this.trackRecorders) {
      if (tracker.mediaRecorder.state === "recording") {
        tracker.mediaRecorder.pause();
      }
    }
    this.pausedAtMs = Date.now();
    this.status = "paused";
    await this._postControl("pause");
    this._emitState();
  }

  async resume() {
    if (this.status !== "paused" || this.trackRecorders.length === 0) return;
    if (this.pausedAtMs) {
      this.accumulatedPauseMs += Date.now() - this.pausedAtMs;
      this.pausedAtMs = null;
    }
    for (const tracker of this.trackRecorders) {
      if (tracker.mediaRecorder.state === "paused") {
        tracker.mediaRecorder.resume();
      }
    }
    this.status = "recording";
    await this._postControl("resume");
    this._emitState();
  }

  async stop() {
    if (
      this.trackRecorders.length === 0 ||
      (this.status !== "recording" && this.status !== "paused")
    ) {
      return null;
    }
    const finalDurationSeconds = this.getDurationSeconds();
    this.status = "stopping";
    this._emitState();

    await Promise.all(
      this.trackRecorders.map((tracker) => {
        if (tracker.mediaRecorder.state === "inactive") {
          return Promise.resolve();
        }
        return new Promise((resolve) => {
          tracker.stopResolve = resolve;
          tracker.mediaRecorder.stop();
        });
      })
    );

    this._releaseStreams();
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
      throw new Error(
        errBody.detail || `Failed to finalize recording (HTTP ${stopResp.status})`
      );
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
      // Non-fatal
    }
  }

  async _drainUploadQueue() {
    if (this.isUploading) return;
    this.isUploading = true;

    try {
      while (this.pendingQueue.length > 0) {
        const item = this.pendingQueue[0];
        await this._uploadChunkWithRetry(item.track, item.sequence, item.blob);
        this.pendingQueue.shift();
        await removePersistedChunk(this.recordingId, item.track, item.sequence);
        this.chunksUploaded += 1;
        this._emitState();
      }
    } catch (err) {
      if (err instanceof FatalSessionError) {
        await this._abortSessionOnFatalError(err.message);
      } else {
        this.onError(`Chunk upload error: ${err.message}`);
      }
    } finally {
      this.isUploading = false;
    }
  }

  async _abortSessionOnFatalError(reason) {
    const deadId = this.recordingId;
    const queued = [...this.pendingQueue];
    for (const tracker of this.trackRecorders) {
      try {
        if (tracker.mediaRecorder.state !== "inactive") {
          tracker.stopResolve = null;
          tracker.mediaRecorder.stop();
        }
      } catch {
        // Ignore stop errors
      }
    }
    this._releaseStreams();
    this._resetState();
    this._emitState();
    for (const item of queued) {
      if (deadId) {
        await removePersistedChunk(deadId, item.track, item.sequence);
      }
    }
    this.onError(
      `Recording stopped because session is no longer active on backend (${reason}).`
    );
  }

  async _uploadChunkWithRetry(track, sequence, blob) {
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
              "X-Audio-Track": track,
              "X-Recording-Token": this.recordingToken,
            },
            body: buffer,
          }
        );
        if (!resp.ok) {
          const errBody = await resp.json().catch(() => ({}));
          const detail = errBody.detail || `HTTP ${resp.status}`;
          if ([400, 401, 403, 404].includes(resp.status)) {
            throw new FatalSessionError(detail, resp.status);
          }
          throw new Error(detail);
        }
        return await resp.json();
      } catch (err) {
        if (err instanceof FatalSessionError) {
          throw err;
        }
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
    while ((this.pendingQueue.length > 0 || this.isUploading) && waits < 160) {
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
    this.trackRecorders = [];
  }

  _resetState() {
    this.recordingId = null;
    this.recordingToken = null;
    this.audioMode = "both";
    this.chunksUploaded = 0;
    this.pendingQueue = [];
    this.trackRecorders = [];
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
