const assert = require('node:assert/strict');
const { test } = require('node:test');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

// Optional browser check: install Playwright separately; point UI_URL at a running server.
test('UI controls stay within the viewport with tools closed or open', async () => {
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
  });
  try {
    const page = await browser.newPage();
    await page.goto(process.env.UI_URL || 'http://127.0.0.1:8765/');
    for (const width of [320, 390, 768, 1000, 1440]) {
      await page.setViewportSize({ width, height: 850 });
      for (const open of [false, true]) {
        await page.locator('details').evaluateAll((panels, value) => {
          for (const panel of panels) panel.open = value;
        }, open);
        const layout = await page.evaluate(() => ({
          width: innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          outside: [...document.querySelectorAll('input,select,button,textarea,summary')]
            .filter(el => el.getClientRects().length && el.getBoundingClientRect().width > 0)
            .filter(el => el.getBoundingClientRect().right > innerWidth + 1 || el.getBoundingClientRect().left < -1)
            .map(el => el.id || el.textContent.trim()),
        }));
        assert.ok(layout.scrollWidth <= width, `${width}px, open=${open}: page width ${layout.scrollWidth}`);
        assert.deepEqual(layout.outside, [], `${width}px, open=${open}: controls outside viewport`);
      }
    }
  } finally {
    await browser.close();
  }
});
