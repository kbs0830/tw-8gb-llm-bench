import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

const PAGES = [
  { path: '/', lang: 'zh-TW' },
  { path: '/en/index.html', lang: 'en' },
] as const;

const problems = new WeakMap<Page, string[]>();

test.beforeEach(({ page }) => {
  const seen: string[] = [];
  problems.set(page, seen);
  page.on('pageerror', (e) => seen.push(e.message));
  page.on('console', (m) => void (m.type() === 'error' && seen.push(m.text())));
});

test.afterEach(({ page }) => {
  expect(problems.get(page)).toEqual([]);
});

const names = (page: Page) => page.locator('li.row:visible .name').allTextContents();
const point = (page: Page, model: string) => page.locator(`.chartbox:visible g.pt[data-model="${model}"]`);
const pick = (page: Page, model: string) => page.locator(`li.row[data-model="${model}"] .pick`);

async function openCompare(page: Page) {
  await pick(page, 'phi4-mini').click();
  await pick(page, 'llama3.1:8b').click();
  await page.locator('.matrix summary').click();
}

for (const { path, lang } of PAGES) {
  test.describe(lang, () => {
    test.beforeEach(async ({ page }) => {
      await page.goto(path);
      await expect(page.locator('html')).toHaveAttribute('lang', lang);
    });

    for (const scheme of ['light', 'dark'] as const) {
      test(`axe ${scheme}`, async ({ page }) => {
        await page.emulateMedia({ colorScheme: scheme });
        await openCompare(page);
        const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
        expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(' ')}`)).toEqual([]);
      });
    }

    for (const width of [320, 390, 1280]) {
      test(`no horizontal scroll at ${width}px`, async ({ page }) => {
        await page.setViewportSize({ width, height: 800 });
        await openCompare(page);
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      });
    }

    test('forced colors keeps chart, selection and matrix visible', async ({ page }) => {
      await page.emulateMedia({ forcedColors: 'active' });
      await openCompare(page);
      await expect(point(page, 'phi4-mini').locator('.mark')).toBeVisible();
      const paint = await point(page, 'phi4-mini').evaluate((g) => {
        const style = (s: string) => getComputedStyle(g.querySelector(s)!);
        return { mark: style('.mark').fill, ring: style('.ring').stroke, back: getComputedStyle(document.body).backgroundColor };
      });
      expect(paint.mark).not.toBe(paint.back);
      expect(paint.ring).not.toBe('rgba(0, 0, 0, 0)');
      await expect(page.locator('.cell')).toHaveCount(100);
    });

    test('first screen on a phone shows the conclusion and the whole chart', async ({ page }) => {
      await page.setViewportSize({ width: 390, height: 844 });
      const chart = (await page.locator('.chartbox:visible svg').boundingBox())!;
      expect(chart.y + chart.height).toBeLessThanOrEqual(844);
      expect((await page.locator('.conclusion').boundingBox())!.y).toBeLessThan(chart.y);
    });

    test('touch targets are at least 44px', async ({ page }) => {
      await page.setViewportSize({ width: 390, height: 844 });
      await openCompare(page);
      const targets = page.locator('.lang a, footer a, select, .controls .check, .pick, summary, .chartbox:visible .hit');
      for (const target of await targets.all()) {
        const box = (await target.boundingBox())!;
        expect(Math.min(box.width, box.height), await target.evaluate((e) => e.outerHTML.slice(0, 80))).toBeGreaterThanOrEqual(44);
      }
    });

    test('desktop columns line up at top and bottom', async ({ page }) => {
      await page.setViewportSize({ width: 1280, height: 900 });
      const [left, right] = await page.locator('.col > h3').evaluateAll((h) => h.map((e) => e.getBoundingClientRect().top));
      expect(left).toBe(right);
      const figure = (await page.locator('figure').boundingBox())!;
      const list = (await page.locator('ol.models').boundingBox())!;
      expect(Math.abs(figure.y + figure.height - (list.y + list.height))).toBeLessThanOrEqual(1);
    });

    test('sorting works in both directions', async ({ page }) => {
      expect((await names(page))[0]).toBe('gemma3:12b');
      await page.locator('select.dir').selectOption('asc');
      expect((await names(page))[0]).toBe('gemma3:1b');
      await page.locator('select.sort').selectOption('energy');
      expect((await names(page))[0]).toBe('gemma3:1b');
      await page.locator('select.dir').selectOption('desc');
      expect((await names(page))[0]).toBe('gemma3:12b');
      await page.locator('select.sort').selectOption('speed');
      expect((await names(page))[0]).toBe('gemma3:1b');
    });

    test('filters change both list and chart', async ({ page }) => {
      await expect(point(page, 'gemma3:12b')).toBeVisible();
      await page.locator('input.fit').check();
      await expect(point(page, 'gemma3:12b')).toHaveCount(0);
      expect(await names(page)).not.toContain('gemma3:12b');
      await page.locator('select.metric').selectOption('tool');
      await expect(page.locator('.chartbox:visible')).toHaveAttribute('data-metric', 'tool');
      await expect(page.locator('.chartbox:visible')).toHaveCount(1);
    });

    test('chart and list select each other, by keyboard too', async ({ page }) => {
      await point(page, 'phi4-mini').focus();
      await page.keyboard.press('Enter');
      await expect(pick(page, 'phi4-mini')).toHaveAttribute('aria-pressed', 'true');
      await pick(page, 'gemma3:4b').focus();
      await page.keyboard.press('Space');
      await expect(point(page, 'gemma3:4b')).toHaveAttribute('aria-pressed', 'true');
      await expect(page.locator('.status-line')).toContainText(lang === 'en' ? 'A = phi4-mini, B = gemma3:4b' : 'A 是 phi4-mini，B 是 gemma3:4b');
      await expect(page.locator('.cell')).toHaveCount(100);
      // 第三個選取會擠掉最早的那個
      await point(page, 'gemma3:1b').click();
      await expect(pick(page, 'phi4-mini')).toHaveAttribute('aria-pressed', 'false');
    });
  });
}

test('matrix counts add up to the totals in the CSV', async ({ page, request }) => {
  const [head = '', ...lines] = (await (await request.get('/leaderboard.csv')).text()).trim().split('\n');
  const at = head.split(',').indexOf('correct');
  const correct = (model: string) => Number(lines.map((l) => l.split(',')).find((r) => r[1] === model)?.[at]);
  await page.goto('/');
  await openCompare(page);
  const [both = 0, onlyA = 0, onlyB = 0, neither = 0] = (await page.locator('.totals li').allTextContents()).map((t) =>
    Number(t.split(': ').pop()),
  );
  expect(both + onlyA).toBe(correct('phi4-mini'));
  expect(both + onlyB).toBe(correct('llama3.1:8b'));
  expect(both + onlyA + onlyB + neither).toBe(100);
});
