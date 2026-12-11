const statusBox = document.getElementById("permStatus");
const requestBtn = document.getElementById("requestPermBtn");

async function requestMicPermission() {
  statusBox.className = "alert warning";
  statusBox.textContent = "Requesting microphone access from Chrome...";
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    stream.getTracks().forEach((track) => track.stop());
    statusBox.className = "alert success";
    statusBox.textContent =
      "Microphone permission granted! You can close this tab and click START RECORDING in the LocalMeetRecorder popup.";
    requestBtn.disabled = true;
    requestBtn.textContent = "Permission Granted";
  } catch (err) {
    statusBox.className = "alert";
    statusBox.textContent = `Microphone permission denied or unavailable: ${err.message}. Check Chrome site settings for this extension.`;
  }
}

requestBtn.addEventListener("click", requestMicPermission);
requestMicPermission();
