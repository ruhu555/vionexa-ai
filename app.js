const form = document.querySelector('#prompt-form');
const promptInput = document.querySelector('#prompt');
const promptCount = document.querySelector('#prompt-count');
const clearButton = document.querySelector('#clear-prompt');
const formStatus = document.querySelector('#form-status');
const canvas = document.querySelector('#canvas');
const canvasContent = document.querySelector('#canvas-content');
const ratioSelect = document.querySelector('#ratio');
const durationSelect = document.querySelector('#duration');

function updatePromptCount() {
  promptCount.textContent = `${promptInput.value.length} / 500`;
}

function updateCanvasRatio() {
  canvas.dataset.ratio = ratioSelect.value;
  document.querySelector('#canvas-ratio').textContent = ratioSelect.value;
}

promptInput.addEventListener('input', updatePromptCount);
ratioSelect.addEventListener('change', updateCanvasRatio);

clearButton.addEventListener('click', () => {
  promptInput.value = '';
  updatePromptCount();
  promptInput.focus();
  formStatus.textContent = 'Prompt cleared. Add a new idea whenever you are ready.';
  canvas.dataset.hasPrompt = 'false';
  canvasContent.innerHTML = '<span class="canvas-icon" aria-hidden="true">✳</span><span>Your next scene<br />starts with a sentence.</span>';
});

document.querySelectorAll('.idea-chip').forEach((chip) => {
  chip.addEventListener('click', () => {
    promptInput.value = chip.dataset.prompt;
    updatePromptCount();
    promptInput.focus();
    formStatus.textContent = 'Idea added. You can edit it or prepare a preview.';
  });
});

form.addEventListener('submit', (event) => {
  event.preventDefault();
  const prompt = promptInput.value.trim();
  if (!prompt) {
    formStatus.textContent = 'Add a prompt before preparing a preview.';
    promptInput.focus();
    return;
  }

  canvas.dataset.hasPrompt = 'true';
  canvasContent.textContent = prompt;
  formStatus.textContent = `Concept preview updated · ${ratioSelect.value} · ${durationSelect.value}. Video rendering is not connected.`;
});
