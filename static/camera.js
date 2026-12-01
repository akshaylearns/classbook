const camera = document.querySelector('#camera');
const preview = document.querySelector('#preview');
const start = document.querySelector('#start');
const state = document.querySelector('#camera-state');
const review = document.querySelector('#review');
const canvas = document.createElement('canvas');
const matched = new Set();
let stream;
let timer;
let generation = 0;

function stopCamera() {
  generation++;
  clearTimeout(timer);
  if (stream) stream.getTracks().forEach(track => track.stop());
  stream = null;
  preview.srcObject = null;
  start.disabled = false;
}

async function scan(run) {
  if (run !== generation || !stream) return;
  try {
    if (!preview.videoWidth) throw new Error('The camera has no picture. Start it again.');
    canvas.width = Math.min(800, preview.videoWidth);
    canvas.height = Math.round(canvas.width * preview.videoHeight / preview.videoWidth);
    canvas.getContext('2d').drawImage(preview, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.85));
    const data = new FormData();
    data.set('frame', blob, 'frame.jpg');
    data.set('class_id', camera.dataset.class);
    const response = await fetch(camera.dataset.endpoint, { method: 'POST', body: data });
    if (run !== generation) return;
    if (response.redirected) throw new Error('Your session ended. Sign in to open the register again.');
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'Unable to read the camera frame.');
    for (const roll of result.matched) {
      if (matched.has(roll)) continue;
      const row = camera.querySelector('[data-roll="' + roll + '"]');
      if (!row) continue;
      matched.add(roll);
      row.querySelector('small').textContent = 'Matched';
      row.classList.add('matched');
    }
    state.textContent = 'Camera on · ' + matched.size + ' matched so far.';
    timer = setTimeout(() => scan(run), 650);
  } catch (error) {
    if (run !== generation) return;
    stopCamera();
    state.textContent = error.message + ' You can still review the register manually.';
  }
}

start.addEventListener('click', async () => {
  const run = ++generation;
  start.disabled = true;
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('Use localhost or HTTPS for camera access.');
    const opened = await navigator.mediaDevices.getUserMedia({video: true, audio: false});
    if (run !== generation) { opened.getTracks().forEach(track => track.stop()); return; }
    stream = opened;
    preview.srcObject = stream;
    await preview.play();
    state.textContent = 'Reading the first frame. The model may take a moment to load.';
    scan(run);
  } catch (error) {
    if (run !== generation) return;
    stopCamera();
    state.textContent = 'Camera unavailable. ' + error.message + ' You can review the register manually.';
  }
});

review.addEventListener('submit', () => {
  stopCamera();
  for (const roll of matched) {
    const field = document.createElement('input');
    field.type = 'hidden';
    field.name = 'recognized';
    field.value = roll;
    review.append(field);
  }
});
window.addEventListener('pagehide', stopCamera);
