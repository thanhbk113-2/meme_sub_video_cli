const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');

function ui() {
  const elements = new Map();
  const $ = id => {
    if (!elements.has(id)) elements.set(id, {
      value: '', textContent: '', dataset: {}, disabled: false,
      classList: { add() {}, remove() {} },
      addEventListener() {},
    });
    return elements.get(id);
  };
  const c = vm.createContext({
    $, document: { createElement: () => ({ textContent: '' }) },
    srtHasChanges: () => false, collectPayload: () => ({ mode: 'full' }),
    fetch: async () => ({ ok: true, json: async () => ({ ok: false, errors: { video: 'Missing video' }, inputs: {}, steps: [] }) }),
    setBadge() {}, pollStatus() {}, setInterval() {},
    logCursor: 10, lastOutputPath: 'old.mp4',
  });
  const source = fs.readFileSync('meme_sub/web_ui/app.js', 'utf8');
  vm.runInContext(source.slice(source.indexOf('async function runCli('), source.indexOf('\ndocument.querySelectorAll(".preset-btn")')), c);
  $('log-box').textContent = 'old log';
  return { c, $ };
}

test('invalid inputs preserve old log and show field error', async () => {
  const { c, $ } = ui();
  await c.runCli();
  assert.equal($('log-box').textContent, 'old log');
  assert.equal($('error-video').textContent, 'Missing video');
  assert.equal($('btn-run').disabled, false);
});

test('unsaved SRT blocks run without clearing results', async () => {
  const { c, $ } = ui();
  c.srtHasChanges = () => true;
  c.fetch = () => { throw new Error('must not send request'); };
  await c.runCli();
  assert.equal($('log-box').textContent, 'old log');
  assert.match($('preflight-summary').textContent, /lưu/i);
});

test('network failure preserves results and releases run button', async () => {
  const { c, $ } = ui();
  c.fetch = async () => { throw new Error('offline'); };
  await c.runCli();
  assert.equal($('log-box').textContent, 'old log');
  assert.match($('preflight-summary').textContent, /offline/);
  assert.equal($('btn-run').disabled, false);
});

test('check-only shows resolved inputs and does not start a job', async () => {
  const { c, $ } = ui();
  let requests = 0;
  c.fetch = async () => {
    requests++;
    return { ok: true, json: async () => ({
      ok: true, errors: {}, inputs: { video: '/work/video.mp4', dich: '/work/dich.srt' },
      out_dir: '/work/results', steps: ['Chèn thoại và nhãn tên'],
    }) };
  };
  await c.runCli(true);
  assert.equal(requests, 1);
  assert.match($('preflight-summary').textContent, /\/work\/video.mp4/);
  assert.match($('preflight-summary').textContent, /\/work\/results/);
  assert.equal($('log-box').textContent, 'old log');
});
