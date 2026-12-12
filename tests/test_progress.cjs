const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');

test('parses [n/5] log lines into progress', () => {
  const elements = new Map();
  const $ = id => {
    if (!elements.has(id)) {
      elements.set(id, {
        style: {}, textContent: '', attrs: {},
        setAttribute(key, value) { this.attrs[key] = value; },
      });
    }
    return elements.get(id);
  };
  const rootStyle = { props: {}, setProperty(key, value) { this.props[key] = value; } };
  const context = vm.createContext({
    $, lastStep: 0,
    document: { documentElement: { style: rootStyle } },
  });
  const source = fs.readFileSync('meme_sub/web_ui/app.js', 'utf8');
  vm.runInContext(
    source.slice(source.indexOf('function setProgress('), source.indexOf('\nfunction renderResults(')),
    context,
  );

  context.updateProgressFromLog(['[1/5] Tách khung...', '[3/5] Bước C: Kiểm tra...']);
  assert.equal($('progress-fill').style.width, '60%');
  assert.equal($('progress-label').textContent, 'Bước 3/5');
  assert.equal($('progress-wrap').attrs['aria-valuenow'], '3');
  assert.equal(rootStyle.props['--run-progress'], '60%');

  context.updateProgressFromLog(['không có mốc tiến độ']);
  assert.equal($('progress-fill').style.width, '60%');

  context.updateProgressFromLog(['[5/5] Render & nén MP4...']);
  assert.equal($('progress-fill').style.width, '100%');
  assert.equal($('progress-label').textContent, 'Bước 5/5');
});
