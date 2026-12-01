// Run with Node's built-in test runner. Camera hardware is simulated here.
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

test('review keeps earlier matches after an empty frame and releases the camera', async () => {
  const listeners = {};
  const fields = [];
  const results = [[101], [102], []];
  let tick;
  let stopped = false;
  const row = { querySelector: () => ({}), classList: { add() {} } };
  const elements = {
    '#camera': { dataset: { endpoint: '/frame', class: '1' }, querySelector: () => row },
    '#preview': { videoWidth: 320, videoHeight: 240, play: async () => {} },
    '#review': {
      addEventListener: (name, fn) => { listeners[name] = fn; },
      append: field => fields.push(field.value),
    },
    '#camera-state': {},
    '#start': { addEventListener: (name, fn) => { listeners[name] = fn; } },
  };
  const canvas = {getContext: () => ({drawImage() {}}), toBlob: done => done('jpeg')};
  const scope = {
    document: {
      querySelector: name => elements[name],
      createElement: name => name === 'canvas' ? canvas : {},
    },
    navigator: {mediaDevices: {getUserMedia: async () => ({
      getTracks: () => [{stop() { stopped = true; }}],
    })}},
    window: {addEventListener() {}},
    FormData: class { set() {} },
    fetch: async () => ({ok: true, json: async () => ({matched: results.shift()})}),
    setTimeout: fn => { tick = fn; },
    clearTimeout: () => { tick = null; },
  };
  vm.runInNewContext(readFileSync(join(__dirname, '../static/camera.js'), 'utf8'), scope);
  await listeners.click();
  await new Promise(resolve => setImmediate(resolve));
  await tick();
  await tick();
  assert.match(elements['#camera-state'].textContent, /2 matched/);
  listeners.submit();
  assert.equal(stopped, true);
  assert.equal(tick, null);
  assert.deepEqual(fields, [101, 102]);
});
