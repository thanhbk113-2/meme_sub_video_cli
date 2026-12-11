const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');

// Run the real editor handlers without starting unrelated players or polling.
function editor() {
  const elements = new Map();
  const $ = id => {
    if (!elements.has(id)) elements.set(id, {
      value: '', textContent: '', handlers: {},
      addEventListener(type, handler) { this.handlers[type] = handler; },
    });
    return elements.get(id);
  };
  const events = {};
  const context = vm.createContext({
    $, absPathOrEmpty: value => value, encodeURIComponent,
    setMsg: (id, text) => { $(id).textContent = text; },
    confirm: () => false,
    window: { addEventListener: (type, handler) => { events[type] = handler; } },
    fetch: async () => ({ ok: true, json: async () => ({
      path: '/dich.srt', text: 'original', encoding: 'utf-8', size: 8,
    }) }),
    postJson: async () => ({ size: 8 }),
  });
  const source = fs.readFileSync('meme_sub/web_ui/app.js', 'utf8');
  vm.runInContext(source.slice(source.indexOf('let srtPath ='), source.indexOf('\nscanDir();')), context);
  return { $, events, context, open: which => context.openSrt(which),
    edit(text) { $('srt-text').value = text; $('srt-text').handlers.input?.(); } };
}

test('unsaved edits show status and cancelled open/reload keep the text', async () => {
  const e = editor();
  await e.open('dich');
  e.edit('edited');
  assert.match(e.$('srt-dirty').textContent, /Chưa lưu/);
  await e.open('loinhac');
  assert.equal(e.$('srt-text').value, 'edited');
  await e.$('btn-srt-reload').handlers.click();
  assert.equal(e.$('srt-text').value, 'edited');
  e.context.confirm = () => true;
  await e.$('btn-srt-reload').handlers.click();
  assert.equal(e.$('srt-text').value, 'original');
  assert.equal(e.$('srt-dirty').textContent, '');
});

test('closing warns only while text differs from the saved version', async () => {
  const e = editor();
  await e.open('dich');
  let prevented = false;
  const event = { preventDefault() { prevented = true; } };
  e.events.beforeunload?.(event);
  assert.equal(prevented, false);
  e.edit('edited');
  e.events.beforeunload?.(event);
  assert.equal(prevented, true);
  e.edit('original');
  assert.equal(e.$('srt-dirty').textContent, '');
});

test('failed save keeps dirty state; successful save clears it', async () => {
  const e = editor();
  await e.open('dich');
  e.edit('edited');
  e.context.postJson = async () => { throw new Error('write failed'); };
  await e.$('btn-srt-save').handlers.click();
  assert.match(e.$('srt-dirty').textContent, /Chưa lưu/);
  e.context.postJson = async () => ({ size: 6 });
  await e.$('btn-srt-save').handlers.click();
  assert.equal(e.$('srt-dirty').textContent, '');
});

test('failed reload keeps edits and reports the error', async () => {
  const e = editor();
  await e.open('dich');
  e.edit('edited');
  e.context.confirm = () => true;
  e.context.fetch = async () => { throw new Error('network failed'); };
  await e.$('btn-srt-reload').handlers.click();
  assert.equal(e.$('srt-text').value, 'edited');
  assert.match(e.$('srt-dirty').textContent, /Chưa lưu/);
  assert.equal(e.$('srt-msg').textContent, 'network failed');
});

test('typing while opening a file requires confirmation again', async () => {
  const e = editor();
  await e.open('dich');
  let finish;
  e.context.fetch = () => new Promise(resolve => { finish = resolve; });
  const opening = e.open('loinhac');
  e.edit('new edits');
  finish({ ok: true, json: async () => ({ path: '/loinhac.srt', text: 'lyrics', encoding: 'utf-8', size: 6 }) });
  await opening;
  assert.equal(e.$('srt-text').value, 'new edits');
  assert.match(e.$('srt-dirty').textContent, /Chưa lưu/);
});

test('typing during a save remains unsaved after the request completes', async () => {
  const e = editor();
  await e.open('dich');
  e.edit('first edit');
  let finish;
  e.context.postJson = () => new Promise(resolve => { finish = resolve; });
  const saving = e.$('btn-srt-save').handlers.click();
  e.edit('second edit');
  finish({ size: 10 });
  await saving;
  assert.equal(e.$('srt-text').value, 'second edit');
  assert.match(e.$('srt-dirty').textContent, /Chưa lưu/);
});
