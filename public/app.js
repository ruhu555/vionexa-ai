const form = document.querySelector("#generation-form");
const promptInput = document.querySelector("#prompt");
const characterCount = document.querySelector("#character-count");
const generateButton = document.querySelector("#generate-button");
const buttonLabel = document.querySelector("#button-label");
const formMessage = document.querySelector("#form-message");
const previewStatus = document.querySelector("#preview-status");
const emptyState = document.querySelector("#empty-state");
const loadingState = document.querySelector("#loading-state");
const loadingTitle = document.querySelector("#loading-title");
const loadingDetail = document.querySelector("#loading-detail");
const videoPreview = document.querySelector("#video-preview");
const resultFooter = document.querySelector("#result-footer");
const resultCaption = document.querySelector("#result-caption");
const downloadLink = document.querySelector("#download-link");
const setupNotice = document.querySelector("#setup-notice");

let activeRequest = false;

promptInput.addEventListener("input", () => {
  characterCount.textContent = `${promptInput.value.length} / 1000`;
});

function setBusy(busy) {
  activeRequest = busy;
  generateButton.disabled = busy;
  buttonLabel.textContent = busy ? "Generating..." : "Generate video";
}

function showMessage(message, type = "error") {
  formMessage.textContent = message;
  formMessage.dataset.type = type;
}

function setStatus(status) {
  previewStatus.textContent = status;
  previewStatus.dataset.state = status.toLowerCase();
}

function showLoading(title, detail) {
  emptyState.hidden = true;
  videoPreview.hidden = true;
  resultFooter.hidden = true;
  loadingState.hidden = false;
  loadingTitle.textContent = title;
  loadingDetail.textContent = detail;
}

function isHttpsUrl(value) {
  try {
    return new URL(value).protocol === "https:";
  } catch {
    return false;
  }
}

async function requestJson(url, options) {
  const response = await fetch(url, options);
  const body = await response.json();
  if (!response.ok) {
    throw new Error(body.error || "The request could not be completed.");
  }
  return body;
}

async function waitForVideo(taskId) {
  while (activeRequest) {
    await new Promise((resolve) => setTimeout(resolve, 5000));
    const task = await requestJson(`/api/generations/${encodeURIComponent(taskId)}`);

    if (task.status === "SUCCEEDED") {
      const videoUrl = Array.isArray(task.output) ? task.output[0] : "";
      if (!isHttpsUrl(videoUrl)) {
        throw new Error("Runway finished, but did not return a valid video link.");
      }
      videoPreview.src = videoUrl;
      videoPreview.hidden = false;
      emptyState.hidden = true;
      loadingState.hidden = true;
      resultFooter.hidden = false;
      downloadLink.href = videoUrl;
      downloadLink.download = "vionexa-video.mp4";
      resultCaption.textContent = `Video ready - ${task.cost?.credits ?? "credits"} credits used.`;
      setStatus("COMPLETE");
      showMessage("Your video is ready.", "success");
      return;
    }

    if (task.status === "FAILED" || task.status === "CANCELLED") {
      throw new Error(task.failure || "Runway could not finish this video. Please try a different prompt.");
    }

    if (!["PENDING", "THROTTLED", "RUNNING"].includes(task.status)) {
      throw new Error("Runway returned an unrecognized task status.");
    }
    loadingTitle.textContent = task.status === "RUNNING" ? "Rendering your video" : "Your video is in the queue";
    loadingDetail.textContent = "We check for updates every few seconds. Keep this page open.";
    setStatus(task.status);
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (activeRequest) return;

  formMessage.textContent = "";
  setBusy(true);
  setStatus("QUEUED");
  showLoading("Starting your video", "Submitting your prompt to Runway...");

  try {
    const task = await requestJson("/api/generations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt: promptInput.value,
        ratio: document.querySelector("#ratio").value,
        duration: Number(document.querySelector("#duration").value),
      }),
    });
    if (typeof task.id !== "string" || !task.id) {
      throw new Error("Runway did not return a video task ID.");
    }
    await waitForVideo(task.id);
  } catch (error) {
    loadingState.hidden = true;
    emptyState.hidden = false;
    videoPreview.hidden = true;
    resultFooter.hidden = true;
    setStatus("ERROR");
    showMessage(error.message || "Something went wrong. Please try again.");
  } finally {
    setBusy(false);
    if (previewStatus.textContent === "ERROR") {
      buttonLabel.textContent = "Try again";
    }
  }
});

requestJson("/api/health")
  .then(({ configured }) => {
    setupNotice.hidden = configured;
  })
  .catch(() => {
    showMessage("Could not check the server connection. Refresh the page to try again.");
  });
