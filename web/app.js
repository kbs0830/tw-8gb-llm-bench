// @ts-check
// 只做切換、排序、選取與逐題比較；數字與圖都由 bench/site.py 產生。
// 不用 innerHTML（CSP 開了 Trusted Types），文字全部走 textContent。

/**
 * @typedef {{ noise: number, ids: string[], models: Record<string, string>, front: Record<string, string[]>,
 *   categories: Record<string, string>, prompts: Record<string, string>, text: Record<string, string> }} Data
 */

/**
 * @param {string} template
 * @param {Record<string, string | number>} values
 */
const fill = (template, values) => template.replace(/\{(\w+)\}/g, (_, k) => String(values[k]));

/**
 * @param {string} tag
 * @param {string} [text]
 * @param {string} [cls]
 */
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

/** @param {HTMLElement} board */
function init(board) {
  /**
   * @template {Element} T
   * @param {string} selector
   * @returns {T}
   */
  const $ = (selector) => {
    const found = board.querySelector(selector);
    if (!found) throw new Error(`missing ${selector}`);
    return /** @type {T} */ (found);
  };
  /** @type {Data} */
  const data = JSON.parse($('script.data').textContent ?? '');
  const metric = /** @type {HTMLSelectElement} */ ($('select.metric'));
  const sort = /** @type {HTMLSelectElement} */ ($('select.sort'));
  const dir = /** @type {HTMLSelectElement} */ ($('select.dir'));
  const fit = /** @type {HTMLInputElement} */ ($('input.fit'));
  const list = /** @type {HTMLOListElement} */ ($('ol.models'));
  const rows = /** @type {HTMLLIElement[]} */ ([...list.children]);
  const points = /** @type {SVGGElement[]} */ ([...board.querySelectorAll('g.pt[data-model]')]);
  const status = /** @type {HTMLElement} */ ($('.status-line'));
  const matrix = /** @type {HTMLElement} */ ($('.matrix'));
  /** @type {string[]} */
  let selected = [];

  function view() {
    const state = `${metric.value}${fit.checked ? 1 : 0}`;
    for (const box of board.querySelectorAll('.chartbox')) {
      const b = /** @type {HTMLElement} */ (box);
      b.hidden = `${b.dataset.metric}${b.dataset.fit}` !== state;
    }
    for (const row of rows) {
      row.hidden = fit.checked && row.dataset.fit === '0';
      const label = row.querySelector('.status');
      if (label && row.dataset.energy) {
        const on = data.front[state]?.includes(row.dataset.model ?? '');
        label.textContent = data.text[on ? 'front' : 'dom'] ?? '';
      }
    }
    const key = sort.value;
    const sign = dir.value === 'asc' ? 1 : -1;
    const ordered = [...rows].sort((a, b) => {
      const x = a.dataset[key] ?? '';
      const y = b.dataset[key] ?? '';
      if (key === 'model') return sign * x.localeCompare(y);
      // 沒量到的永遠排最後
      if (x === '' || y === '') return Number(x === '') - Number(y === '');
      return sign * (Number(x) - Number(y)) || (a.dataset.model ?? '').localeCompare(b.dataset.model ?? '');
    });
    list.append(...ordered);
  }

  function compare() {
    matrix.replaceChildren();
    const [a, b] = selected;
    if (!a || !b) {
      status.textContent = `${a ? `${data.text.selected}: ${a}. ` : ''}${data.text.compare_hint}`;
      return;
    }
    const pa = data.models[a] ?? '';
    const pb = data.models[b] ?? '';
    const count = { '=': 0, A: 0, B: 0, '×': 0 };
    const marks = data.ids.map((_, i) => {
      const mark = pa[i] === '1' ? (pb[i] === '1' ? '=' : 'A') : pb[i] === '1' ? 'B' : '×';
      count[mark] += 1;
      return mark;
    });
    const gap = Math.abs(count.A - count.B);
    const verdict = fill(data.text[gap <= data.noise ? 'within' : 'over'] ?? '', { d: gap, noise: data.noise });
    status.textContent = fill(data.text.pair ?? '', { a, b }) + verdict;

    const totals = el('ul', undefined, 'totals');
    totals.append(
      el('li', `= ${data.text.both}: ${count['=']}`),
      el('li', `A ${fill(data.text.only ?? '', { m: a })}: ${count.A}`),
      el('li', `B ${fill(data.text.only ?? '', { m: b })}: ${count.B}`),
      el('li', `× ${data.text.neither}: ${count['×']}`),
    );

    const grid = el('div', undefined, 'grid');
    grid.setAttribute('role', 'group');
    grid.setAttribute('aria-label', data.text.grid_label ?? '');
    for (const [category, name] of Object.entries(data.categories)) {
      const line = el('div', undefined, 'cat');
      const cells = el('p', undefined, 'cells');
      data.ids.forEach((id, i) => {
        if (!id.startsWith(`${category}-`)) return;
        const cell = el('span', marks[i], `cell ${marks[i] === '=' ? 'both' : marks[i] === '×' ? 'none' : 'one'}`);
        cell.title = id;
        cells.append(cell);
      });
      line.append(el('p', name, 'catname'), cells);
      grid.append(line);
    }

    const differing = data.ids.map((id, i) => ({ id, mark: marks[i] })).filter((d) => d.mark === 'A' || d.mark === 'B');
    const details = el('details');
    const items = el('ul');
    for (const d of differing) {
      items.append(el('li', `${d.mark} · ${d.id}${data.prompts[d.id] ? ` · ${data.prompts[d.id]}` : ''}`));
    }
    details.append(el('summary', fill(data.text.differs ?? '', { n: differing.length })), items);
    matrix.append(totals, grid, details);
  }

  /** @param {string} model */
  function toggle(model) {
    selected = selected.includes(model) ? selected.filter((m) => m !== model) : [...selected, model].slice(-2);
    for (const row of rows) {
      const on = selected.includes(row.dataset.model ?? '');
      row.classList.toggle('selected', on);
      row.querySelector('.pick')?.setAttribute('aria-pressed', String(on));
    }
    for (const point of points) point.setAttribute('aria-pressed', String(selected.includes(point.dataset.model ?? '')));
    compare();
  }

  for (const point of points) {
    point.addEventListener('click', () => toggle(point.dataset.model ?? ''));
    point.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      event.preventDefault();
      toggle(point.dataset.model ?? '');
    });
  }
  for (const row of rows) {
    row.querySelector('.pick')?.addEventListener('click', () => toggle(row.dataset.model ?? ''));
  }
  for (const control of [metric, sort, dir, fit]) control.addEventListener('change', view);
  /** @type {HTMLElement} */ ($('.controls')).hidden = false;
  view();
}

for (const board of document.querySelectorAll('section.board')) init(/** @type {HTMLElement} */ (board));
