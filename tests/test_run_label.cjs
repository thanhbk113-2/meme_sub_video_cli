const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');

test('run button describes the output and dry-run takes priority', () => {
  const elements = new Map();
  const $ = id => {
    if (!elements.has(id)) elements.set(id, {
      value: '', checked: false, textContent: '',
      classList: { toggle() {}, add() {} },
    });
    return elements.get(id);
  };
  const context = vm.createContext({
    $, getMode: () => 'full',
    videoMeta: { width: 960, height: 720, duration: 0 },
    document: { querySelector: () => ({}) },
    collectPayload: () => ({}), buildCliString: () => '', syncBoxOverlay() {},
  });
  const source = fs.readFileSync('meme_sub/web_ui/app.js', 'utf8');
  vm.runInContext(source.slice(source.indexOf('function syncUi()'), source.indexOf('\nfunction activeBoxTarget()')), context);
  for (const [dryRun, preview, expected] of [
    [false, false, 'Xuất video'],
    [true, false, 'Kiểm tra phụ đề'],
    [false, true, 'Xuất ảnh xem trước'],
    [true, true, 'Kiểm tra phụ đề'],
    [false, false, 'Xuất video'],
  ]) {
    $('dry_run').checked = dryRun;
    $('preview_only').checked = preview;
    context.syncUi();
    assert.equal($('btn-run').textContent, expected);
  }
});
