import { useEffect, useRef, useState } from "react";
import { getAudioStreamUrl, getDownloadUrl } from "../services/api";
import {
  formatDuration,
  PLATFORM_LABELS,
  TRACK_LABELS,
} from "../utils/formatters";

const PLAYBACK_RATES = [0.75, 1, 1.25, 1.5, 2];

export function AudioPlayer({ recording, selectedTrack, onSelectTrack, onClose }) {
  const audioRef = useRef(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(recording?.duration_seconds || 0);
  const [volume, setVolume] = useState(1);
  const [playbackRate, setPlaybackRate] = useState(1);

  const availableTracks =
    recording?.tracks && recording.tracks.length > 0
      ? recording.tracks.map((t) => t.track_type)
      : ["combined"];
  const activeTrack =
    selectedTrack && availableTracks.includes(selectedTrack)
      ? selectedTrack
      : availableTracks[0];

  useEffect(() => {
    setCurrentTime(0);
    setDuration(recording?.duration_seconds || 0);
    setIsPlaying(false);
    const el = audioRef.current;
    if (el && recording) {
      el.load();
      el.playbackRate = playbackRate;
      el.volume = volume;
      el.play()
        .then(() => setIsPlaying(true))
        .catch(() => setIsPlaying(false));
    }
  }, [recording?.id, activeTrack]);

  if (!recording) return null;

  const togglePlay = async () => {
    const el = audioRef.current;
    if (!el) return;
    if (el.paused) {
      await el.play();
      setIsPlaying(true);
    } else {
      el.pause();
      setIsPlaying(false);
    }
  };

  const handleSeek = (e) => {
    const next = Number(e.target.value);
    if (audioRef.current) {
      audioRef.current.currentTime = next;
    }
    setCurrentTime(next);
  };

  const handleVolumeChange = (e) => {
    const next = Number(e.target.value);
    setVolume(next);
    if (audioRef.current) {
      audioRef.current.volume = next;
    }
  };

  const handleRateChange = (e) => {
    const next = Number(e.target.value);
    setPlaybackRate(next);
    if (audioRef.current) {
      audioRef.current.playbackRate = next;
    }
  };

  const maxDuration = Math.max(duration || recording.duration_seconds || 1, 1);

  return (
    <section className="player-card" aria-label="Recording Player">
      <audio
        ref={audioRef}
        src={getAudioStreamUrl(recording.id, activeTrack)}
        onTimeUpdate={() => setCurrentTime(audioRef.current?.currentTime || 0)}
        onLoadedMetadata={() => {
          const metaDur = audioRef.current?.duration;
          if (metaDur && Number.isFinite(metaDur)) {
            setDuration(metaDur);
          }
        }}
        onEnded={() => setIsPlaying(false)}
      />

      <div className="player-header">
        <div>
          <span className="player-tag">
            {PLATFORM_LABELS[recording.platform] || recording.platform} &bull;{" "}
            {TRACK_LABELS[activeTrack] || activeTrack} Track
          </span>
          <h2 className="player-title">{recording.meeting_title}</h2>
        </div>

        <div className="player-top-actions">
          {availableTracks.length > 1 && (
            <div className="track-tabs">
              {availableTracks.map((trk) => (
                <button
                  key={trk}
                  type="button"
                  className={`btn btn-sm ${
                    trk === activeTrack ? "btn-primary" : "btn-outline"
                  }`}
                  onClick={() => onSelectTrack(trk)}
                >
                  {TRACK_LABELS[trk] || trk}
                </button>
              ))}
            </div>
          )}

          <a
            className="btn btn-outline"
            href={getDownloadUrl(recording.id, activeTrack)}
            download
          >
            Download ({TRACK_LABELS[activeTrack] || activeTrack})
          </a>
          <button className="btn btn-outline" type="button" onClick={onClose}>
            Close
          </button>
        </div>
      </div>

      <div className="player-controls">
        <button className="btn btn-primary" type="button" onClick={togglePlay}>
          {isPlaying ? "Pause" : "Play"}
        </button>

        <span className="mono time-readout">
          {formatDuration(currentTime)} / {formatDuration(maxDuration)}
        </span>

        <input
          type="range"
          min={0}
          max={maxDuration}
          step={0.5}
          value={Math.min(currentTime, maxDuration)}
          onChange={handleSeek}
          className="seek-slider"
          aria-label="Audio progress"
        />

        <label className="control-inline">
          <span>Vol</span>
          <input
            type="range"
            min={0}
            max={1}
            step={0.05}
            value={volume}
            onChange={handleVolumeChange}
            className="volume-slider"
            aria-label="Volume control"
          />
        </label>

        <select
          className="input rate-select"
          value={playbackRate}
          onChange={handleRateChange}
          aria-label="Playback speed"
        >
          {PLAYBACK_RATES.map((rate) => (
            <option key={rate} value={rate}>
              {rate}x
            </option>
          ))}
        </select>
      </div>
    </section>
  );
}
