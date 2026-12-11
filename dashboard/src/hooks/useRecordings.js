import { useCallback, useEffect, useState } from "react";
import {
  createDatabaseBackup,
  deleteRecording,
  fetchRecordings,
  fetchStorageUsage,
  recoverRecording,
  renameRecording,
} from "../services/api";

export function useRecordings() {
  const [filters, setFilters] = useState({
    search: "",
    platform: "all",
    dateFrom: "",
    dateTo: "",
    sort: "newest",
  });

  const [recordings, setRecordings] = useState([]);
  const [summary, setSummary] = useState({
    total_recordings: 0,
    total_duration_seconds: 0,
    total_size_bytes: 0,
  });
  const [storage, setStorage] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const refresh = useCallback(async () => {
    try {
      setError("");
      const [recData, storageData] = await Promise.all([
        fetchRecordings(filters),
        fetchStorageUsage(),
      ]);
      setRecordings(recData.recordings || []);
      setSummary(
        recData.summary || {
          total_recordings: 0,
          total_duration_seconds: 0,
          total_size_bytes: 0,
        }
      );
      setStorage(storageData);
    } catch (err) {
      setError(
        err.message ||
          "Unable to reach local backend at http://127.0.0.1:8000."
      );
    } finally {
      setLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const handleRename = async (recordingId, newTitle) => {
    await renameRecording(recordingId, newTitle);
    setNotice("Recording renamed.");
    await refresh();
  };

  const handleDelete = async (recordingId) => {
    await deleteRecording(recordingId);
    setNotice("Recording deleted permanently from local disk.");
    await refresh();
  };

  const handleRecover = async (recordingId) => {
    await recoverRecording(recordingId);
    setNotice("Interrupted recording recovered and finalized.");
    await refresh();
  };

  const handleBackup = async () => {
    const res = await createDatabaseBackup();
    setNotice(`Database backup created: ${res.backup_file}`);
    await refresh();
  };

  return {
    filters,
    setFilters,
    recordings,
    summary,
    storage,
    loading,
    error,
    notice,
    setNotice,
    setError,
    refresh,
    handleRename,
    handleDelete,
    handleRecover,
    handleBackup,
  };
}
