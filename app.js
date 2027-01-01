const form = document.querySelector('#prompt-form');
const promptInput = document.querySelector('#prompt');
const promptCount = document.querySelector('#prompt-count');
const clearButton = document.querySelector('#clear-prompt');
const formStatus = document.querySelector('#form-status');
const historyStatus = document.querySelector('#history-status');
const canvas = document.querySelector('#canvas');
const canvasContent = document.querySelector('#canvas-content');
const ratioSelect = document.querySelector('#ratio');
const durationSelect = document.querySelector('#duration');
const authButton = document.querySelector('#auth-button');
const authDialog = document.querySelector('#auth-dialog');
const authForm = document.querySelector('#auth-form');
const authStatus = document.querySelector('#auth-status');
const accessPassword = document.querySelector('#access-password');
const submitButton = form.querySelector('button[type="submit"]');

let authenticated = false;
let authReady = false;
let providerReady = false;
let apiOnline = true;
let pendingGeneration = false;
let jobs = [];
let pollTimer;

async function api(path, { method = 'GET', body } = {}) {
  const response = await fetch(path, {
    method,
    credentials: 'same-origin',
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error('The application server returned an invalid response.');
  }
  if (!response.ok) {
    if (response.status === 401 && authenticated && path !== '/api/auth/login') {
      setAuthentication(false);
    }
    throw new Error(payload.error || `Request failed (${response.status}).`);
  }
  return payload;
}

function updatePromptCount() {
  promptCount.textContent = `${promptInput.value.length} / 500`;
}

function updateCanvasRatio() {
  canvas.dataset.ratio = ratioSelect.value;
  document.querySelector('#canvas-ratio').textContent = ratioSelect.value;
}

function setAuthentication(value) {
  authenticated = value;
  authButton.firstChild.textContent = authenticated ? 'Sign out ' : 'Sign in ';
  authButton.setAttribute('aria-label', authenticated ? 'Sign out' : 'Sign in');
  formStatus.textContent = !apiOnline
    ? 'Start the Vionexa application server to enable generation.'
    : !authReady
      ? 'Private-beta sign-in is not configured on the server.'
    : authenticated
    ? providerReady
      ? 'Ready to generate. Generation uses paid Replicate credits.'
      : 'Sign-in is active, but the Replicate model and API token are not configured on the server.'
    : 'Sign in to generate a video. Generation uses paid Replicate credits.';
  if (!authenticated) {
    jobs = [];
    renderJobs();
    clearTimeout(pollTimer);
  }
}

function configureSettings(config) {
  ratioSelect.replaceChildren(
    ...config.aspect_ratios.map((ratio) => new Option(
      `${ratio === '16:9' ? 'Landscape' : ratio === '9:16' ? 'Portrait' : 'Square'} · ${ratio}`,
      ratio,
    )),
  );
  durationSelect.replaceChildren(
    ...config.durations.map((duration) => new Option(`${duration} seconds`, String(duration))),
  );
  updateCanvasRatio();
  authReady = config.auth_ready;
  providerReady = config.provider_ready;
  const badge = document.querySelector('#provider-badge');
  badge.lastChild.textContent = providerReady ? ' REPLICATE READY' : ' SETUP REQUIRED';
  formStatus.textContent = !authReady
    ? 'Set a private-beta access password on the server before signing in.'
    : providerReady
    ? authenticated
      ? 'Ready to generate. Generation uses paid Replicate credits.'
      : 'Sign in to generate a video. Generation uses paid Replicate credits.'
    : 'Set the Replicate model and API token in the server environment to enable generation.';
}

function outputUrl(output) {
  const candidates = Array.isArray(output)
    ? output
    : typeof output === 'string'
      ? [output]
      : output && typeof output === 'object'
        ? [output.video, output.video_url, output.url]
        : [];
  for (const candidate of candidates) {
    if (typeof candidate !== 'string') continue;
    try {
      const url = new URL(candidate);
      if (url.protocol === 'https:') return url.href;
    } catch {
      continue;
    }
  }
  return null;
}

function appendVideo(container, url, className) {
  const video = document.createElement('video');
  video.className = className;
  video.src = url;
  video.controls = true;
  video.playsInline = true;
  video.preload = 'metadata';
  container.append(video);
  return video;
}

function showJobInCanvas(job) {
  canvas.dataset.ratio = job.aspect_ratio;
  ratioSelect.value = job.aspect_ratio;
  document.querySelector('#canvas-ratio').textContent = job.aspect_ratio;
  canvas.dataset.hasPrompt = 'true';
  canvas.dataset.hasVideo = 'false';
  canvas.querySelector('video')?.remove();
  canvasContent.hidden = false;
  canvasContent.textContent = job.prompt;
  const url = job.status === 'succeeded' ? outputUrl(job.output) : null;
  if (url) {
    canvasContent.hidden = true;
    canvas.dataset.hasVideo = 'true';
    appendVideo(canvas, url, 'canvas-video');
  }
}

function renderJobs() {
  const list = document.querySelector('#job-list');
  list.replaceChildren();
  if (!jobs.length) {
    const empty = document.createElement('p');
    empty.className = 'job-empty';
    empty.textContent = authenticated
      ? 'Your generated videos will appear here.'
      : 'Sign in to view your recent generations.';
    list.append(empty);
    return;
  }

  for (const job of jobs) {
    const card = document.createElement('article');
    card.className = 'job-card';
    const top = document.createElement('div');
    top.className = 'job-card-top';
    const status = document.createElement('span');
    status.className = 'job-status';
    status.textContent = job.status;
    const settings = document.createElement('span');
    settings.textContent = `${job.aspect_ratio} · ${job.duration}s`;
    top.append(status, settings);
    const prompt = document.createElement('p');
    prompt.className = 'job-prompt';
    prompt.textContent = job.prompt;
    const meta = document.createElement('div');
    meta.className = 'job-meta';
    meta.textContent = new Date(job.created_at).toLocaleString();
    const showButton = document.createElement('button');
    showButton.className = 'text-button job-select';
    showButton.type = 'button';
    showButton.textContent = 'Show in canvas';
    showButton.addEventListener('click', () => showJobInCanvas(job));
    card.append(top, prompt, meta, showButton);

    const url = job.status === 'succeeded' ? outputUrl(job.output) : null;
    if (url) appendVideo(card, url, 'job-video');
    if (job.error) {
      const error = document.createElement('p');
      error.className = 'job-error';
      error.textContent = job.error;
      card.append(error);
    }
    list.append(card);
  }
}

async function loadJobs() {
  if (!authenticated) return;
  const response = await api('/api/videos');
  jobs = response.jobs;
  renderJobs();
  historyStatus.textContent = jobs.length ? `${jobs.length} recent generation${jobs.length === 1 ? '' : 's'}.` : '';
  schedulePolling();
}

function schedulePolling() {
  clearTimeout(pollTimer);
  if (!authenticated || !jobs.some((job) => ['starting', 'processing', 'queued'].includes(job.status))) return;
  pollTimer = setTimeout(pollActiveJobs, 4000);
}

async function pollActiveJobs() {
  const activeJobs = jobs.filter((job) => ['starting', 'processing', 'queued'].includes(job.status)).slice(0, 5);
  try {
    const updates = await Promise.all(activeJobs.map((job) => api(`/api/videos/${encodeURIComponent(job.id)}`)));
    const latest = new Map(updates.map(({ job }) => [job.id, job]));
    jobs = jobs.map((job) => latest.get(job.id) || job);
    renderJobs();
    const recent = jobs.find((job) => latest.has(job.id));
    if (recent) {
      showJobInCanvas(recent);
      formStatus.textContent = recent.status === 'succeeded'
        ? 'Your video is ready.'
        : recent.status === 'failed' || recent.status === 'canceled'
          ? recent.error || 'Video generation did not complete.'
          : 'Your video is rendering. This can take a few minutes.';
    }
  } catch (error) {
    historyStatus.textContent = error.message;
  }
  schedulePolling();
}

async function submitGeneration() {
  if (!providerReady) {
    formStatus.textContent = 'Generation is unavailable until the server has a Replicate model and API token.';
    return;
  }
  if (!authReady) {
    formStatus.textContent = 'Private-beta sign-in is not configured on the server.';
    return;
  }
  if (!authenticated) {
    pendingGeneration = true;
    authStatus.textContent = '';
    authDialog.showModal();
    accessPassword.focus();
    return;
  }
  const prompt = promptInput.value.trim();
  if (!prompt) {
    formStatus.textContent = 'Add a prompt before generating a video.';
    promptInput.focus();
    return;
  }

  submitButton.disabled = true;
  formStatus.textContent = 'Submitting your video request…';
  try {
    const response = await api('/api/videos', {
      method: 'POST',
      body: {
        prompt,
        aspect_ratio: ratioSelect.value,
        duration: Number(durationSelect.value),
      },
    });
    jobs.unshift(response.job);
    jobs = jobs.slice(0, 50);
    renderJobs();
    showJobInCanvas(response.job);
    formStatus.textContent = 'Your video is rendering. This can take a few minutes.';
    historyStatus.textContent = 'Generation started.';
    schedulePolling();
  } catch (error) {
    formStatus.textContent = error.message;
    try {
      await loadJobs();
    } catch {
      historyStatus.textContent = 'Could not refresh recent generations.';
    }
  } finally {
    submitButton.disabled = false;
  }
}

promptInput.addEventListener('input', updatePromptCount);
ratioSelect.addEventListener('change', updateCanvasRatio);
clearButton.addEventListener('click', () => {
  promptInput.value = '';
  updatePromptCount();
  promptInput.focus();
  formStatus.textContent = 'Prompt cleared. Add a new idea whenever you are ready.';
  canvas.dataset.hasPrompt = 'false';
  canvas.dataset.hasVideo = 'false';
  canvas.querySelector('video')?.remove();
  canvasContent.hidden = false;
  canvasContent.replaceChildren();
  const icon = document.createElement('span');
  icon.className = 'canvas-icon';
  icon.setAttribute('aria-hidden', 'true');
  icon.textContent = '✳';
  const text = document.createElement('span');
  text.append('Your next scene', document.createElement('br'), 'starts with a sentence.');
  canvasContent.append(icon, text);
});

document.querySelectorAll('.idea-chip').forEach((chip) => {
  chip.addEventListener('click', () => {
    promptInput.value = chip.dataset.prompt;
    updatePromptCount();
    promptInput.focus();
    formStatus.textContent = 'Idea added. Edit it and generate when you are ready.';
  });
});

form.addEventListener('submit', (event) => {
  event.preventDefault();
  submitGeneration();
});

authButton.addEventListener('click', async () => {
  if (!authenticated) {
    if (!authReady) {
      formStatus.textContent = 'Private-beta sign-in is not configured on the server.';
      return;
    }
    authStatus.textContent = '';
    authDialog.showModal();
    accessPassword.focus();
    return;
  }
  try {
    await api('/api/auth/logout', { method: 'POST', body: {} });
    setAuthentication(false);
    authStatus.textContent = '';
    formStatus.textContent = 'You are signed out.';
  } catch (error) {
    formStatus.textContent = error.message;
  }
});

document.querySelector('#auth-cancel').addEventListener('click', () => {
  pendingGeneration = false;
  authDialog.close();
});
authDialog.addEventListener('cancel', () => {
  pendingGeneration = false;
});

authForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = authForm.querySelector('button[type="submit"]');
  button.disabled = true;
  authStatus.textContent = 'Signing in…';
  try {
    await api('/api/auth/login', {
      method: 'POST',
      body: { password: accessPassword.value },
    });
    accessPassword.value = '';
    authDialog.close();
    setAuthentication(true);
    await loadJobs();
    if (pendingGeneration) {
      pendingGeneration = false;
      await submitGeneration();
    }
  } catch (error) {
    authStatus.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

document.querySelector('#refresh-jobs').addEventListener('click', async () => {
  try {
    await loadJobs();
    historyStatus.textContent = 'Generations refreshed.';
  } catch (error) {
    historyStatus.textContent = error.message;
  }
});

async function initialize() {
  try {
    const config = await api('/api/config');
    apiOnline = true;
    configureSettings(config);
  } catch (error) {
    apiOnline = false;
    document.querySelector('#provider-badge').lastChild.textContent = ' API OFFLINE';
    formStatus.textContent = `Start the Vionexa application server to enable generation. ${error.message}`;
  }

  try {
    const session = await api('/api/session');
    setAuthentication(session.authenticated);
    if (session.authenticated) await loadJobs();
  } catch (error) {
    historyStatus.textContent = error.message;
  }
}

initialize();
