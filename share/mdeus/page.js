'use strict';

const AIM_KEY = 'mdeus:aim';
const CONTENTS_MINIMUM = 3;
const COPIED_MS = 1500;
const DIAGRAM = 'pre > code.language-mermaid:not(.diff *)';
const DOLLARS = '$$';
const EQUATION = '.math';
const EQUATION_DRAWN = '.math-drawn';
const GLIDE_MS_PER_LINE = 30;
const GLIDES = { j: 1, k: -1 };
const HEADINGS = 'h1, h2, h3, h4, h5, h6';
const HIGHLIGHT_KEY = 'h';
const HIGHLIGHT_SKIPPED = `button, svg, .diagram, ${EQUATION_DRAWN}`;
const KEY_GROUPS = [
  [
    'Move',
    [
      ['j/k', 'down or up a line, held to glide'],
      ['d/u', 'down or up half a window'],
      ['f/b', 'down or up a whole window'],
      ['gg/G', 'to the top or the end'],
    ],
  ],
  [
    'Marks',
    [
      ['m a', 'mark this place as a'],
      ["' a", 'back to mark a'],
    ],
  ],
  [
    'Other',
    [
      ['h', 'highlight the selected words'],
      [':vs', 'split the page side by side'],
      [':sp', 'split the page one above the other'],
      ['alt left/right', 'back or forward'],
      ['alt arrow', 'move the keyboard to the other half'],
      ['esc', 'close a menu or the command line'],
    ],
  ],
];
const LINE_PX = 40;
const MARK_KEYS = ["'", '`', 'm'];
const MARK_LETTER = /^[a-z]$/;
const MARK_NOT_SET = 'Mark not set';
const MERMAID = { startOnLoad: false };
const NOT_A_COMMAND = 'Not an editor command';
const PAINT_RGBA = /^rgba\((.*), ([\d.]+)\)$/;
const PLACE_KEY = 'mdeus:place';
const PLACE_SETTLE_MS = 500;
const PNG_SCALE = 2;
const SAVES = [
  { extension: 'svg', label: 'Save as SVG', type: 'image/svg+xml' },
  { extension: 'png', label: 'Save as PNG', type: 'image/png' },
];
const SHORTCUTS = {
  c: 'mdeus:contents',
  e: 'mdeus:edit',
  i: 'mdeus:middle',
  w: 'mdeus:wide',
};
const SPLITS = ['sp', 'vs'];
const SVG_STYLES = [
  'dominant-baseline',
  'fill',
  'fill-opacity',
  'font-family',
  'font-size',
  'font-style',
  'font-weight',
  'opacity',
  'stroke',
  'stroke-dasharray',
  'stroke-opacity',
  'stroke-width',
  'text-anchor',
];
const TASK_BOX = '.task-list-item-checkbox';
const TEXT_LABELS = { flowchart: { htmlLabels: false }, htmlLabels: false };
const THEMES = [
  ['browser', 'Browser default'],
  ['github', 'GitHub'],
  ['wikipedia', 'Wikipedia'],
  ['wikipedia-classic', 'Wikipedia classic'],
  ['report', 'Mono headings'],
];
const TREE = 'file:///tree/';
const VIM_IS_UP = 'Close vim first';
const WHEEL_BUTTON = 1;
const XML_NS = 'http://www.w3.org/XML/1998/namespace';

const controlsNode = document.querySelector('.controls');
const copiedCode = new Set();
const docNode = document.querySelector('.doc');
const foldedAt = new Set();
const framed = window.parent !== window;
const imageSizes = new Map();
const steps = framed && !window.frameElement ? null : parent.history;

let aim = null;
let commandLine = null;
let contentsOpen = false;
let diagrams = new Map();
let diagramsDrawn = 0;
let doc = null;
let editing = false;
let following = Promise.resolve();
let glide = null;
let gWaiting = false;
let headingIds = [];
let landings = 0;
let markKey = null;
let menu = null;
let middle = null;
let mtime = null;
let placeTimer = null;
let sectionLines = new Set();
let settling = false;
let theme = null;
let wide = null;

function anchor() {
  const blocks = docNode.querySelectorAll('.block');
  const barFoot = controlsNode.getBoundingClientRect().bottom;
  let above = null;
  for (const block of blocks) {
    if (block.hidden) {
      continue;
    }
    const top = block.getBoundingClientRect().top;
    if (top >= barFoot) {
      return { start: block.dataset.start, top };
    }
    above = { start: block.dataset.start, top };
  }
  return above;
}

function applyEditing(now) {
  const button = document.getElementById('mdeus:edit');
  if (button) {
    setPressed(button, now);
  }
  if (now === editing) {
    return;
  }
  editing = now;
  document.dispatchEvent(
    new CustomEvent('mdeus:editing', { detail: { editing } })
  );
}

function applyFolds() {
  docNode.querySelectorAll('.block').forEach((block) => {
    if (isSection(block)) {
      foldSection(block, foldedAt.has(Number(block.dataset.start)));
    }
  });
}

function applyHighlights() {
  clearHighlights();
  if (doc.diff) {
    return;
  }
  doc.highlights = doc.highlights.flatMap((highlight) => {
    const found = findHighlight(highlight);
    if (!found) {
      return [];
    }
    wrapText(found.block, found.from, found.from + highlight.text.length);
    return [
      {
        from: found.from,
        start: Number(found.block.dataset.start),
        text: highlight.text,
        to: found.from + highlight.text.length,
      },
    ];
  });
}

function applyMiddle() {
  document.documentElement.classList.toggle('middle', middle);
}

function applyTheme() {
  const root = document.documentElement;
  THEMES.forEach(([key]) => root.classList.toggle(key, key === theme));
}

function applyWide() {
  document.documentElement.classList.toggle('wide', wide);
}

async function arrive(relative, push) {
  savePlace();
  const response = await fetch(`/doc?path=${encodeURIComponent(relative)}`);
  if (!response.ok) {
    return;
  }
  doc = await response.json();
  await renderDiagrams();
  foldedAt.clear();
  mtime = doc.mtime;
  if (push) {
    steps?.pushState({ path: doc.name }, '');
  }
  drawDocument();
  drawContents();
  window.scrollTo(0, 0);
  landOn(landing(steps?.state.place ?? doc.place));
}

async function askPanes(said) {
  if (!framed) {
    return;
  }
  if (editing) {
    say(VIM_IS_UP);
    return;
  }
  await savePlace();
  parent.postMessage(said, '*');
}

function blockHtml(block) {
  return (
    `<div class="block" data-start="${block.line_start}" data-end="${block.line_end}">` +
    `<div class="prose">${block.html}</div>` +
    '</div>'
  );
}

function buildControls() {
  const label = document.createElement('label');
  label.htmlFor = 'mdeus:theme';
  label.textContent = 'Theme';
  const select = document.createElement('select');
  select.id = 'mdeus:theme';
  THEMES.forEach(([key, name]) => {
    const option = document.createElement('option');
    option.textContent = name;
    option.value = key;
    select.append(option);
  });
  select.value = theme;
  select.addEventListener('change', onTheme);
  if (doc.recent) {
    controlsNode.append(label, select);
    return;
  }
  controlsNode.append(
    label,
    select,
    toggleButton('mdeus:wide', 'Full width', wide, onWide),
    toggleButton('mdeus:middle', 'Middle', middle, onMiddle)
  );
  if (doc.editable) {
    controlsNode.append(toggleButton('mdeus:edit', 'Edit', editing, onEdit));
  }
  const rightEnd = document.createElement('span');
  rightEnd.className = 'right-end';
  if (doc.path) {
    const copyPath = document.createElement('button');
    copyPath.textContent = 'Copy path';
    copyPath.title = 'Copy the path of this file';
    copyPath.type = 'button';
    copyPath.addEventListener('click', () =>
      copyText(doc.path, copyPath, 'Copy path')
    );
    rightEnd.append(copyPath);
    const recent = document.createElement('span');
    recent.className = 'recent';
    const recentButton = document.createElement('button');
    recentButton.id = 'mdeus:recent';
    recentButton.textContent = 'Recent';
    recentButton.title = 'Show the documents read lately';
    recentButton.type = 'button';
    recentButton.addEventListener('click', onRecent);
    recent.append(recentButton);
    rightEnd.append(recent);
  }
  const keys = document.createElement('span');
  keys.className = 'keys';
  const keysButton = document.createElement('button');
  keysButton.id = 'mdeus:keys';
  keysButton.textContent = 'Keys';
  keysButton.title = 'Show the keys of this page';
  keysButton.type = 'button';
  keysButton.addEventListener('click', onKeys);
  keys.append(keysButton);
  rightEnd.append(keys);
  controlsNode.append(rightEnd);
}

function blockText(block) {
  return textNodes(block)
    .map((node) => node.data)
    .join('');
}

function clearHighlights() {
  docNode.querySelectorAll('mark.highlight').forEach((mark) => {
    const parent = mark.parentNode;
    mark.replaceWith(...mark.childNodes);
    parent.normalize();
  });
}

function closeCommand() {
  const line = commandLine;
  commandLine = null;
  if (line) {
    line.remove();
  }
}

function closeMenu() {
  if (menu) {
    menu.remove();
    menu = null;
  }
}

function contentsHtml() {
  const out = [];
  const levels = [];
  doc.outline.forEach((entry, index) => {
    if (!levels.length || entry.level > levels[levels.length - 1]) {
      out.push('<ul>');
      levels.push(entry.level);
    } else {
      out.push('</li>');
      while (levels.length > 1 && entry.level < levels[levels.length - 1]) {
        out.push('</ul></li>');
        levels.pop();
      }
      levels[levels.length - 1] = entry.level;
    }
    out.push(`<li><a href="#${headingIds[index]}">${esc(entry.text)}</a>`);
  });
  while (levels.length) {
    out.push('</li></ul>');
    levels.pop();
  }
  return (
    '<nav class="toc"><p class="toc-title">Contents</p>' + out.join('') + '</nav>'
  );
}

function copyText(text, button, label) {
  const sayCopied = () => {
    button.classList.add('copied');
    button.textContent = 'Copied';
    window.setTimeout(() => {
      button.classList.remove('copied');
      button.textContent = label;
    }, COPIED_MS);
  };
  const bySelection = () => {
    const holder = document.createElement('textarea');
    holder.value = text;
    holder.style.opacity = '0';
    holder.style.position = 'fixed';
    document.body.append(holder);
    holder.select();
    document.execCommand('copy');
    holder.remove();
    sayCopied();
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(sayCopied, bySelection);
  } else {
    bySelection();
  }
}

function documentPath(href) {
  if (!href || href.startsWith('#') || href.startsWith('/') || /^[a-z][a-z0-9+.-]*:/i.test(href)) {
    return null;
  }
  const root = new URL(TREE);
  const target = new URL(href, new URL(doc.name, TREE));
  if (!target.href.startsWith(TREE) || !target.pathname.endsWith('.md')) {
    return null;
  }
  return decodeURIComponent(target.pathname.slice(root.pathname.length));
}

function drawContents() {
  const enough = headingIds.length >= CONTENTS_MINIMUM;
  const existing = document.querySelector('.toc');
  if (existing) {
    existing.remove();
  }
  if (contentsOpen && enough) {
    docNode.insertAdjacentHTML('beforebegin', contentsHtml());
  }
  let button = document.getElementById('mdeus:contents');
  if (!enough) {
    if (button) {
      button.remove();
    }
    return;
  }
  if (!button) {
    button = toggleButton(
      'mdeus:contents',
      'Contents',
      contentsOpen,
      onContents
    );
    controlsNode.insertBefore(button, document.getElementById('mdeus:wide'));
  }
  setPressed(button, contentsOpen);
}

function drawCopyButtons() {
  docNode.querySelectorAll('pre').forEach((pre) => {
    const wrapper = document.createElement('div');
    wrapper.className = 'code-block';
    pre.parentNode.insertBefore(wrapper, pre);
    wrapper.append(pre);
    const key = JSON.stringify([doc.name, pre.textContent]);
    const shown = doc;
    wrapper.classList.toggle('was-copied', copiedCode.has(key));
    fingerprint(pre.textContent).then((print) => {
      if (shown.copied.includes(print)) {
        wrapper.classList.add('was-copied');
      }
    });
    const button = document.createElement('button');
    button.className = 'copy';
    button.textContent = 'Copy';
    button.type = 'button';
    button.addEventListener('click', () => {
      copiedCode.add(key);
      wrapper.classList.add('was-copied');
      copyText(pre.textContent, button, 'Copy');
      if (!shown.diff) {
        fingerprint(pre.textContent).then((print) => {
          if (!shown.copied.includes(print)) {
            shown.copied.push(print);
            saveCopied(shown);
          }
        });
      }
    });
    wrapper.append(button);
  });
}

function drawDiagrams() {
  docNode.querySelectorAll(DIAGRAM).forEach((code) => {
    const svg = diagrams.get(code.textContent);
    if (svg) {
      const figure = document.createElement('div');
      figure.className = 'diagram';
      figure.dataset.source = code.textContent;
      figure.innerHTML = svg;
      code.parentNode.replaceWith(figure);
    }
  });
}

function drawDocument() {
  nameWindow();
  keepImageSizes();
  if (doc.gone) {
    docNode.innerHTML = `<p class="gone">${esc(doc.name || 'The file')} is gone.</p>`;
    headingIds = [];
    sectionLines = new Set();
    return;
  }
  sectionLines = new Set(
    doc.outline.filter((entry) => entry.level === 1).map((entry) => entry.line)
  );
  const meta = `<p class="meta">${esc(doc.name)}</p>`;
  docNode.innerHTML = meta + doc.blocks.map(blockHtml).join('');
  sizeImages();
  const headings = docNode.querySelectorAll(HEADINGS);
  const used = [];
  headingIds = doc.outline.map((entry, index) => {
    const id = slug(entry.text, used);
    if (headings[index]) {
      headings[index].id = id;
    }
    return id;
  });
  drawDiagrams();
  drawEquations();
  drawCopyButtons();
  drawHeadingLinks(headings);
  drawTableBlocks();
  applyFolds();
  applyHighlights();
}

function drawEquations() {
  if (!window.katex) {
    return;
  }
  docNode.querySelectorAll(EQUATION).forEach((equation) => {
    const written = equation.textContent.trim();
    const holder = equation.querySelector('ins, del') || equation;
    if (holder.textContent.trim() !== written) {
      return;
    }
    const displayMode = written.startsWith(DOLLARS);
    const dollars = displayMode ? DOLLARS.length : 1;
    const source = document.createElement('span');
    source.hidden = true;
    source.append(...holder.childNodes);
    const drawn = document.createElement('span');
    drawn.className = 'math-drawn';
    katex.render(written.slice(dollars, -dollars), drawn, {
      displayMode,
      throwOnError: false,
    });
    holder.append(source, drawn);
  });
}

function drawHeadingLinks(headings) {
  if (!doc.path || doc.diff) {
    return;
  }
  headings.forEach((heading) => {
    const button = document.createElement('button');
    button.className = 'heading-link';
    button.title = 'Copy a link to this section';
    button.type = 'button';
    button.setAttribute('aria-label', button.title);
    button.addEventListener('click', () =>
      copyText(`${doc.path}#${heading.id}`, button, '')
    );
    heading.append(button);
  });
}

function drawRecent() {
  nameWindow();
  const prose = document.createElement('div');
  prose.className = 'prose recent-list';
  const heading = document.createElement('h1');
  heading.textContent = 'Recent';
  const table = recentTable(doc.recent, async (path) => {
    if ((await openRecent(path)).ok) {
      window.close();
    }
  });
  prose.append(heading, table.rows.length ? table : 'Nothing read lately');
  docNode.replaceChildren(prose);
}

function drawTableBlocks() {
  docNode.querySelectorAll('table').forEach((table) => {
    const wrapper = document.createElement('div');
    wrapper.className = 'table-block';
    table.parentNode.insertBefore(wrapper, table);
    wrapper.append(table);
  });
}

function drawn() {
  fetch('/api/drawn', { method: 'POST' }).catch(() => {});
}

function esc(text) {
  const replacements = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };
  return String(text).replace(/[&<>"]/g, (character) => replacements[character]);
}

async function fingerprint(text) {
  const bytes = new TextEncoder().encode(text);
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, '0')
  ).join('');
}

function findHighlight(highlight) {
  const blocks = [...docNode.querySelectorAll('.block')];
  const own = blocks.filter(
    (block) => Number(block.dataset.start) === highlight.start
  );
  for (const block of own.concat(blocks)) {
    const text = blockText(block);
    const from = text.startsWith(highlight.text, highlight.from)
      ? highlight.from
      : text.indexOf(highlight.text);
    if (from >= 0) {
      return { block, from };
    }
  }
  return null;
}

function foldSection(heading, folded) {
  heading.classList.toggle('folded', folded);
  for (let next = heading.nextElementSibling; next; next = next.nextElementSibling) {
    if (!next.classList.contains('block')) {
      continue;
    }
    if (isSection(next)) {
      return;
    }
    next.hidden = folded;
  }
}

function follow(relative, push) {
  const arriving = arrive(relative, push);
  following = arriving.catch(() => {});
  return arriving;
}

function glideFrame(now) {
  if (!glide.held && glide.moved >= LINE_PX) {
    glide = null;
    return;
  }
  const elapsed = now - (glide.last ?? now);
  const step = Math.min(
    (LINE_PX * elapsed) / GLIDE_MS_PER_LINE,
    glide.held ? Infinity : LINE_PX - glide.moved
  );
  window.scrollBy(0, GLIDES[glide.key] * step);
  glide.frame = requestAnimationFrame(glideFrame);
  glide.last = now;
  glide.moved += step;
}

function glideStart(key) {
  if (glide) {
    cancelAnimationFrame(glide.frame);
  }
  glide = {
    frame: requestAnimationFrame(glideFrame),
    held: true,
    key,
    last: null,
    moved: 0,
  };
}

async function goTo({ name, slug }) {
  if (doc.name !== name) {
    await follow(name, true);
  }
  const target =
    doc.name === name && docNode.querySelector(`[id="${CSS.escape(slug)}"]`);
  if (!target) {
    return;
  }
  landOn({
    start: target.closest('.block').dataset.start,
    top: controlsNode.getBoundingClientRect().bottom,
  });
}

async function hold() {
  let response;
  try {
    response = await fetch('/hold');
  } catch (error) {
    return;
  }
  if (!response.ok) {
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let rest = '';
  try {
    for (;;) {
      const arrived = await reader.read();
      if (arrived.done) {
        break;
      }
      rest += decoder.decode(arrived.value, { stream: true });
      const lines = rest.split('\n');
      rest = lines.pop();
      for (const line of lines) {
        await told(JSON.parse(line));
      }
    }
  } catch (error) {
  }
  hold();
}

function inlineStyle(computed) {
  const style = {};
  SVG_STYLES.forEach((name) => {
    style[name] = computed.getPropertyValue(name);
  });
  ['fill', 'stroke'].forEach((paint) => {
    const rgba = style[paint].match(PAINT_RGBA);
    if (rgba) {
      style[paint] = `rgb(${rgba[1]})`;
      style[`${paint}-opacity`] *= Number(rgba[2]);
    }
  });
  return Object.entries(style)
    .map(([name, value]) => `${name}:${value}`)
    .join(';');
}

function isSection(block) {
  return sectionLines.has(Number(block.dataset.start));
}

function jumpTo(hash) {
  keepEntry();
  steps?.pushState({ path: doc.name }, '');
  location.replace(hash);
  steps?.replaceState({ path: doc.name, place: placeNow() }, '');
}

async function jumpToMark(letter) {
  const query = new URLSearchParams({ letter, name: doc.name });
  const response = await fetch(`/api/mark?${query}`);
  if (!response.ok) {
    say(MARK_NOT_SET);
    return;
  }
  landOn(landing(await response.json()));
}

function keepEntry() {
  const place = placeNow();
  if (place && steps?.state?.path === place.name) {
    steps.replaceState({ path: place.name, place }, '');
  }
}

function keepImageSizes() {
  docNode.querySelectorAll('img').forEach((image) => {
    if (image.naturalWidth) {
      imageSizes.set(image.src, [image.naturalWidth, image.naturalHeight]);
    }
  });
}

function keepPlace() {
  const place = placeNow();
  if (!place) {
    sessionStorage.removeItem(PLACE_KEY);
    return;
  }
  sessionStorage.setItem(PLACE_KEY, JSON.stringify(place));
}

function keptPlace() {
  const kept = sessionStorage.getItem(PLACE_KEY);
  sessionStorage.removeItem(PLACE_KEY);
  if (!kept) {
    return null;
  }
  const place = JSON.parse(kept);
  return place.name === doc.name ? place : null;
}

function keysCard() {
  const buttons = Object.entries(SHORTCUTS)
    .map(([letter, id]) => [letter, document.getElementById(id)])
    .filter(([, button]) => button)
    .map(([letter, button]) => [letter, button.textContent]);
  const groups = [['Buttons', buttons], ...KEY_GROUPS];
  const card = document.createElement('div');
  card.className = 'keys-card';
  const rows = groups.map(
    ([title, keys]) =>
      `<tr><th colspan="2">${title}</th></tr>` +
      keys
        .map(
          ([letters, word]) =>
            `<tr><td><kbd>${esc(letters)}</kbd></td><td>${word}</td></tr>`
        )
        .join('')
  );
  card.innerHTML = `<table>${rows.join('')}</table>`;
  return card;
}

async function landOn(mark) {
  const turn = ++landings;
  settling = false;
  const block =
    mark && docNode.querySelector(`.block[data-start="${mark.start}"]`);
  if (!block) {
    return;
  }
  settling = true;
  const above = [...docNode.querySelectorAll('img')].filter(
    (image) =>
      block.compareDocumentPosition(image) & Node.DOCUMENT_POSITION_PRECEDING
  );
  await Promise.all(above.map((image) => image.decode().catch(() => {})));
  if (turn === landings) {
    restore(mark);
    settling = false;
  }
}

function landing(place) {
  if (!place) {
    return null;
  }
  let start = null;
  for (const block of docNode.querySelectorAll('.block')) {
    if (Number(block.dataset.start) > Number(place.start)) {
      break;
    }
    start = block.dataset.start;
  }
  return start === null ? null : { start, top: place.top };
}

function linkTarget(link) {
  const href = link.getAttribute('href');
  const name = href?.startsWith('#') ? doc.name : documentPath(href);
  return name === null
    ? null
    : { name, slug: decodeURIComponent(link.hash.slice(1)) };
}

async function load() {
  const mark = anchor();
  const response = await fetch('/doc');
  doc = await response.json();
  await renderDiagrams();
  mtime = doc.mtime;
  if (theme === null) {
    theme = doc.state.theme;
    contentsOpen = doc.state.contents;
    middle = doc.state.middle;
    wide = doc.state.wide;
    applyMiddle();
    applyTheme();
    applyWide();
    buildControls();
  }
  applyEditing(Boolean(doc.editing));
  if (doc.recent) {
    drawRecent();
    return;
  }
  drawDocument();
  drawContents();
  restore(mark);
}

function lockEdit(locked) {
  const button = document.getElementById('mdeus:edit');
  if (button) {
    button.disabled = locked;
  }
}

function measureBar() {
  document.documentElement.style.setProperty(
    '--bar-height',
    `${controlsNode.offsetHeight}px`
  );
}

function nameWindow() {
  document.title = doc.path ?? doc.name;
  if (framed) {
    parent.postMessage({ focused: document.hasFocus(), title: doc.path }, '*');
  }
}

function onAuxClick(event) {
  const link = event.target.closest('a');
  const target =
    link && event.button === WHEEL_BUTTON ? linkTarget(link) : null;
  if (!target) {
    return;
  }
  event.preventDefault();
  closeCommand();
  askPanes({ open: target });
}

function onClick(event) {
  const link = event.target.closest('a');
  if (!link) {
    return;
  }
  if (linkTarget(link)?.name === doc.name && link.href.includes('#')) {
    event.preventDefault();
    jumpTo(link.hash || '#');
    return;
  }
  if (documentPath(link.getAttribute('href')) === null) {
    if (framed && parent.length === 1 && !linkTarget(link)) {
      link.target = '_top';
    }
    return;
  }
  event.preventDefault();
  goTo(linkTarget(link));
}

function onContents() {
  contentsOpen = !contentsOpen;
  drawContents();
  saveState();
}

function onCopy(event) {
  const selection = window.getSelection();
  if (selection.isCollapsed) {
    return;
  }
  const range = selection.getRangeAt(0);
  const opening = range.startContainer;
  const cut = (opening.closest ? opening : opening.parentElement).closest(
    EQUATION_DRAWN
  );
  if (cut) {
    range.setStartBefore(cut.parentElement);
  }
  const copied = document.createElement('div');
  copied.append(range.cloneContents());
  const equations = copied.querySelectorAll(EQUATION_DRAWN);
  if (!equations.length) {
    return;
  }
  equations.forEach((equation) => {
    equation.previousElementSibling.hidden = false;
    equation.remove();
  });
  copied.querySelectorAll('button').forEach((button) => button.remove());
  const root = document.documentElement;
  root.classList.add('copying');
  const text = selection.toString();
  root.classList.remove('copying');
  event.clipboardData.setData('text/html', copied.innerHTML);
  event.clipboardData.setData('text/plain', text);
  event.preventDefault();
}

function onEdit() {
  fetch('/api/edit', {
    body: JSON.stringify({ editing: !editing }),
    headers: { 'Content-Type': 'application/json' },
    method: 'POST',
  }).catch(() => {});
}

function onHighlight() {
  const selection = window.getSelection();
  if (doc.gone || doc.diff || selection.isCollapsed) {
    return;
  }
  const pieces = selectedPieces(selection.getRangeAt(0));
  const crossed = (kept) =>
    pieces.some(
      (piece) =>
        piece.start === kept.start &&
        piece.from < kept.to &&
        kept.from < piece.to
    );
  doc.highlights = doc.highlights.some(crossed)
    ? doc.highlights.filter((kept) => !crossed(kept))
    : doc.highlights.concat(pieces);
  selection.removeAllRanges();
  applyHighlights();
  saveHighlights();
}

function onKey(event) {
  const split = framed && parent.length > 1;
  if (split && event.altKey && event.key.startsWith('Arrow')) {
    event.preventDefault();
    parent.postMessage({ move: event.key }, '*');
    return;
  }
  if (
    editing &&
    event.altKey &&
    event.key === 'ArrowRight' &&
    !parent.navigation?.canGoForward
  ) {
    event.preventDefault();
    fetch('/api/cross', { method: 'POST' }).catch(() => {});
    return;
  }
  if (event.altKey || event.ctrlKey || event.metaKey) {
    return;
  }
  if (event.key === 'Shift') {
    return;
  }
  if (event.key === 'Escape') {
    closeCommand();
    closeMenu();
    return;
  }
  if (event.target.closest && event.target.closest('input, select, textarea, [contenteditable]')) {
    return;
  }
  const waited = gWaiting;
  gWaiting = false;
  const marking = markKey;
  markKey = null;
  closeCommand();
  if (marking && MARK_LETTER.test(event.key)) {
    event.preventDefault();
    (marking === 'm' ? setMark : jumpToMark)(event.key);
    return;
  }
  if (MARK_KEYS.includes(event.key)) {
    event.preventDefault();
    markKey = event.key;
    return;
  }
  if (event.key === ':') {
    event.preventDefault();
    openCommand();
    return;
  }
  if (event.key === HIGHLIGHT_KEY) {
    event.preventDefault();
    onHighlight();
    return;
  }
  if (event.key in GLIDES) {
    event.preventDefault();
    if (!event.repeat) {
      glideStart(event.key);
    }
    return;
  }
  const step = scrollStep(event.key);
  if (step) {
    event.preventDefault();
    window.scrollBy(0, step);
    return;
  }
  if (event.key === 'G') {
    event.preventDefault();
    window.scrollTo(0, document.documentElement.scrollHeight);
    return;
  }
  if (event.key === 'g') {
    event.preventDefault();
    if (waited) {
      window.scrollTo(0, 0);
    } else {
      gWaiting = true;
    }
    return;
  }
  if (event.shiftKey) {
    return;
  }
  const button = document.getElementById(SHORTCUTS[event.key] || '');
  if (!button) {
    return;
  }
  event.preventDefault();
  button.click();
}

function onKeyUp(event) {
  if (glide && event.key === glide.key) {
    glide.held = false;
  }
}

function onKeys(event) {
  const open = menu && menu.classList.contains('keys-card');
  closeMenu();
  if (!open) {
    menu = keysCard();
    event.currentTarget.after(menu);
  }
}

function onMenu(event) {
  const figure = event.target.closest('.diagram');
  if (!figure) {
    return;
  }
  event.preventDefault();
  menu = document.createElement('div');
  menu.className = 'diagram-menu';
  menu.style.left = `${event.pageX}px`;
  menu.style.top = `${event.pageY}px`;
  SAVES.forEach((save) => {
    const button = document.createElement('button');
    button.textContent = save.label;
    button.type = 'button';
    button.addEventListener('click', () => {
      closeMenu();
      saveDiagram(figure, save);
    });
    menu.append(button);
  });
  document.body.append(menu);
}

function onMiddle(event) {
  middle = !middle;
  applyMiddle();
  setPressed(event.currentTarget, middle);
  saveState();
}

function onParentMessage(event) {
  if (event.source !== parent) {
    return;
  }
  const said = event.data;
  if (said.open) {
    goTo(said.open);
  } else if (said.step) {
    takeStep();
  } else {
    lockEdit(said.split);
  }
}

function onPointerDown(event) {
  if (
    menu &&
    !menu.contains(event.target) &&
    !event.target.closest('[id="mdeus:keys"], [id="mdeus:recent"]')
  ) {
    closeMenu();
  }
}

function onPop(event) {
  if (event.state) {
    takeStep();
  }
}

async function onRecent(event) {
  const button = event.currentTarget;
  const open = menu && menu.classList.contains('recent-card');
  closeMenu();
  if (!open) {
    const response = await fetch('/api/recent');
    menu = recentCard((await response.json()).documents);
    button.after(menu);
    placeRecent(menu);
  }
}

function onScroll() {
  window.clearTimeout(placeTimer);
  placeTimer = window.setTimeout(savePlace, PLACE_SETTLE_MS);
}

function onTheme(event) {
  const mark = anchor();
  theme = event.target.value;
  applyTheme();
  restore(mark);
  saveState();
}

async function onTick(event) {
  const box = event.target;
  if (!box.matches(TASK_BOX)) {
    return;
  }
  const wanted = box.checked;
  let landed = false;
  try {
    const response = await fetch('/api/tick', {
      body: JSON.stringify({ done: wanted, line: Number(box.dataset.line) }),
      headers: { 'Content-Type': 'application/json' },
      method: 'POST',
    });
    landed = (await response.json()).ticked;
  } catch (error) {
    landed = false;
  }
  if (!landed) {
    box.checked = !wanted;
  }
}

function onWide(event) {
  const mark = anchor();
  wide = !wide;
  applyWide();
  setPressed(event.currentTarget, wide);
  restore(mark);
  saveState();
}

function openCommand() {
  const input = document.createElement('input');
  commandLine = document.createElement('form');
  commandLine.className = 'command';
  commandLine.append(':', input);
  commandLine.addEventListener('submit', (event) => {
    event.preventDefault();
    closeCommand();
    run(input.value.trim());
  });
  input.addEventListener('blur', closeCommand);
  document.body.append(commandLine);
  input.focus();
}

function placeNow() {
  const mark = doc && !doc.gone && !settling ? anchor() : null;
  return mark ? { name: doc.name, start: mark.start, top: mark.top } : null;
}

function placeRecent(card) {
  const gap = parseFloat(getComputedStyle(controlsNode).columnGap);
  const row = controlsNode.getBoundingClientRect();
  const room = document.documentElement.clientWidth - row.right - 2 * gap;
  const height = card.scrollHeight;
  card.classList.add('aside');
  card.style.left = `${row.width + gap}px`;
  card.style.maxWidth = `${room}px`;
  const { width } = card.getBoundingClientRect();
  if (width > room || card.scrollHeight > height) {
    card.classList.remove('aside');
    card.style.left = '';
    card.style.maxWidth = '';
  }
}

async function pngBlob(svg) {
  const box = svg.getBoundingClientRect();
  const sized = svg.cloneNode(true);
  sized.setAttribute('height', Math.ceil(box.height * PNG_SCALE));
  sized.setAttribute('width', Math.ceil(box.width * PNG_SCALE));
  const image = new Image();
  image.src =
    `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svgText(sized))}`;
  await image.decode();
  const canvas = document.createElement('canvas');
  canvas.height = image.naturalHeight;
  canvas.width = image.naturalWidth;
  canvas.getContext('2d').drawImage(image, 0, 0);
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
}

async function portableSvg(source) {
  mermaid.initialize({ ...MERMAID, ...TEXT_LABELS });
  const holder = document.createElement('div');
  holder.hidden = true;
  holder.innerHTML = await renderDiagram(source);
  mermaid.initialize(MERMAID);
  document.body.append(holder);
  const svg = holder.firstElementChild;
  const nodes = [svg, ...svg.querySelectorAll('*')];
  const styles = nodes.map((node) => inlineStyle(getComputedStyle(node)));
  nodes.forEach((node, index) => node.setAttribute('style', styles[index]));
  holder.remove();
  svg.querySelectorAll('style').forEach((style) => style.remove());
  svg.setAttribute('height', svg.viewBox.baseVal.height);
  svg.setAttribute('width', svg.viewBox.baseVal.width);
  svg.setAttributeNS(XML_NS, 'xml:space', 'preserve');
  return svgText(svg);
}

function openRecent(path) {
  return fetch('/api/open', {
    body: JSON.stringify({ path }),
    headers: { 'Content-Type': 'application/json' },
    method: 'POST',
  });
}

function recentCard(documents) {
  const card = document.createElement('div');
  card.className = 'recent-card';
  const others = documents.filter((path) => path !== doc.path);
  const table = recentTable(others, (path) => {
    closeMenu();
    openRecent(path);
  });
  card.append(table.rows.length ? table : 'Nothing else read lately');
  return card;
}

function recentTable(documents, opened) {
  const table = document.createElement('table');
  documents.forEach((path) => {
    const cut = path.lastIndexOf('/');
    const open = document.createElement('button');
    open.textContent = path.slice(cut + 1);
    open.title = path;
    open.type = 'button';
    open.addEventListener('click', () => opened(path));
    const row = table.insertRow();
    row.insertCell().append(open);
    row.insertCell().textContent = path.slice(0, cut);
  });
  return table;
}

async function renderDiagram(source) {
  if (!(await mermaid.parse(source, { suppressErrors: true }))) {
    return null;
  }
  diagramsDrawn += 1;
  return (await mermaid.render(`Diagram-${diagramsDrawn}`, source)).svg;
}

async function renderDiagrams() {
  if (!window.mermaid || doc.gone || doc.recent) {
    return;
  }
  const holder = document.createElement('template');
  holder.innerHTML = doc.blocks.map((block) => block.html).join('');
  const kept = new Map();
  for (const code of holder.content.querySelectorAll(DIAGRAM)) {
    const source = code.textContent;
    kept.set(
      source,
      diagrams.has(source) ? diagrams.get(source) : await renderDiagram(source)
    );
  }
  diagrams = kept;
}

function restore(mark) {
  if (!mark) {
    return;
  }
  const block = docNode.querySelector(`.block[data-start="${mark.start}"]`);
  if (block) {
    window.scrollBy(0, block.getBoundingClientRect().top - mark.top);
  }
}

function run(said) {
  if (!said) {
    return;
  }
  if (SPLITS.includes(said)) {
    askPanes({ split: said });
  } else {
    say(`${NOT_A_COMMAND}: ${said}`);
  }
}

async function saveDiagram(figure, save) {
  const stem = doc.name.split('/').pop().replace(/\.md$/, '');
  const number = [...docNode.querySelectorAll('.diagram')].indexOf(figure) + 1;
  const handle = await window.showSaveFilePicker({
    suggestedName: `${stem}-diagram-${number}.${save.extension}`,
    types: [{ accept: { [save.type]: [`.${save.extension}`] } }],
  });
  const blob =
    save.extension === 'png'
      ? await pngBlob(figure.querySelector('svg'))
      : new Blob([await portableSvg(figure.dataset.source)], {
          type: save.type,
        });
  const writable = await handle.createWritable();
  await writable.write(blob);
  await writable.close();
}

function saveCopied(shown) {
  fetch('/api/copied', {
    body: JSON.stringify({ copied: shown.copied, name: shown.name }),
    headers: { 'Content-Type': 'application/json' },
    method: 'POST',
  }).catch(() => {});
}

function saveHighlights() {
  return fetch('/api/highlights', {
    body: JSON.stringify({ highlights: doc.highlights, name: doc.name }),
    headers: { 'Content-Type': 'application/json' },
    method: 'POST',
  }).catch(() => {});
}

function savePlace() {
  window.clearTimeout(placeTimer);
  keepEntry();
  const place = placeNow();
  if (!place || doc.diff) {
    return;
  }
  return fetch('/api/place', {
    body: JSON.stringify(place),
    headers: { 'Content-Type': 'application/json' },
    keepalive: true,
    method: 'POST',
  }).catch(() => {});
}

function saveState() {
  fetch('/api/state', {
    body: JSON.stringify({ contents: contentsOpen, middle, theme, wide }),
    headers: { 'Content-Type': 'application/json' },
    method: 'POST',
  }).catch(() => {});
}

function say(text) {
  commandLine = document.createElement('div');
  commandLine.className = 'command';
  commandLine.textContent = text;
  document.body.append(commandLine);
}

function scrollStep(key) {
  const half = window.innerHeight / 2;
  const page = window.innerHeight - controlsNode.offsetHeight - LINE_PX;
  return { b: -page, d: half, f: page, u: -half }[key];
}

function selectedPieces(range) {
  const pieces = [];
  for (const block of docNode.querySelectorAll('.block')) {
    if (block.hidden || !range.intersectsNode(block)) {
      continue;
    }
    let offset = 0;
    let begin = null;
    let end = null;
    for (const node of textNodes(block)) {
      const length = node.data.length;
      if (range.intersectsNode(node)) {
        const lo = node === range.startContainer ? range.startOffset : 0;
        const hi = node === range.endContainer ? range.endOffset : length;
        if (lo < hi) {
          begin = begin === null ? offset + lo : begin;
          end = offset + hi;
        }
      }
      offset += length;
    }
    if (begin === null) {
      continue;
    }
    const text = blockText(block).slice(begin, end);
    const trimmed = text.trim();
    if (trimmed) {
      const from = begin + text.indexOf(trimmed);
      pieces.push({
        from,
        start: Number(block.dataset.start),
        text: trimmed,
        to: from + trimmed.length,
      });
    }
  }
  return pieces;
}

function setMark(letter) {
  fetch('/api/mark', {
    body: JSON.stringify({ ...placeNow(), letter }),
    headers: { 'Content-Type': 'application/json' },
    method: 'POST',
  }).catch(() => {});
}

function setPressed(button, on) {
  button.setAttribute('aria-pressed', on ? 'true' : 'false');
}

function sizeImages() {
  docNode.querySelectorAll('img').forEach((image) => {
    const size = imageSizes.get(image.src);
    if (size && !image.hasAttribute('width') && !image.hasAttribute('height')) {
      image.setAttribute('width', size[0]);
      image.setAttribute('height', size[1]);
    }
  });
}

function slug(text, used) {
  const base =
    text
      .toLowerCase()
      .replace(/[^\p{L}\p{M}\p{N}\p{Pc} -]/gu, '')
      .replace(/ /g, '-') || 'section';
  let name = base;
  for (let n = 1; used.includes(name); n += 1) {
    name = `${base}-${n}`;
  }
  used.push(name);
  return name;
}

async function start() {
  history.scrollRestoration = 'manual';
  if (window.mermaid) {
    mermaid.initialize(MERMAID);
  }
  hold();
  await load();
  if (doc.recent) {
    return;
  }
  landOn(landing(keptPlace() || doc.place));
  takeAim();
  window.addEventListener('pagehide', keepPlace);
  window.addEventListener('pagehide', savePlace);
  window.addEventListener('scroll', onScroll);
  window.addEventListener('focus', nameWindow);
  window.addEventListener('message', onParentMessage);
  if (steps?.state?.path !== doc.name) {
    steps?.replaceState({ path: doc.name }, '');
  }
  docNode.addEventListener('auxclick', onAuxClick);
  docNode.addEventListener('change', onTick);
  docNode.addEventListener('contextmenu', onMenu);
  document.addEventListener('click', onClick);
  document.addEventListener('copy', onCopy);
  document.addEventListener('pointerdown', onPointerDown);
  document.addEventListener('keydown', onKey);
  document.addEventListener('keyup', onKeyUp);
  new ResizeObserver(measureBar).observe(controlsNode, { box: 'border-box' });
  window.addEventListener('popstate', onPop);
  drawn();
}

function svgText(svg) {
  return new XMLSerializer().serializeToString(svg);
}

function takeAim() {
  if (!aim || aim.turn <= Number(sessionStorage.getItem(AIM_KEY))) {
    return;
  }
  sessionStorage.setItem(AIM_KEY, String(aim.turn));
  goTo(aim);
}

async function takeStep() {
  await following;
  const { path, place } = steps.state;
  if (path === doc.name) {
    landOn(landing(place));
  } else {
    follow(path, false);
  }
}

function textNodes(block) {
  const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
  const nodes = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.parentElement.closest(HIGHLIGHT_SKIPPED)) {
      nodes.push(node);
    }
  }
  return nodes;
}

function toggleButton(id, text, pressed, handler) {
  const button = document.createElement('button');
  const letter = Object.keys(SHORTCUTS).find((key) => SHORTCUTS[key] === id);
  const at = text.toLowerCase().indexOf(letter);
  button.addEventListener('click', handler);
  button.id = id;
  button.innerHTML =
    `${text.slice(0, at)}<u>${text[at]}</u>${text.slice(at + 1)}`;
  button.title = `${text} (${letter})`;
  button.type = 'button';
  setPressed(button, pressed);
  return button;
}

async function told(said) {
  aim = said.aim;
  if (doc === null) {
    return;
  }
  applyEditing(Boolean(said.editing));
  await following;
  if (said.mtime !== mtime) {
    mtime = said.mtime;
    await load();
  }
  takeAim();
}

function wrapText(block, from, to) {
  let offset = 0;
  const spans = [];
  for (const node of textNodes(block)) {
    const length = node.data.length;
    const lo = Math.max(from - offset, 0);
    const hi = Math.min(to - offset, length);
    if (lo < hi && node.data.slice(lo, hi).trim()) {
      spans.push([node, lo, hi]);
    }
    offset += length;
  }
  spans.forEach(([node, lo, hi]) => {
    const inside = node.splitText(lo);
    inside.splitText(hi - lo);
    const mark = document.createElement('mark');
    mark.className = 'highlight';
    inside.replaceWith(mark);
    mark.append(inside);
  });
}

start();
