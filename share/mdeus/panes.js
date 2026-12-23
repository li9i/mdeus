'use strict';

const MOVES = { sp: ['ArrowUp', 'ArrowDown'], vs: ['ArrowLeft', 'ArrowRight'] };
const PAGE = '/';
const PANE_SHARE = 0.5;

const panes = [];
const root = document.documentElement;
const titles = [document.title];

let active = 0;
let printed = [];
let seam = null;

function addPane(address) {
  const pane = document.createElement('iframe');
  pane.className = 'pane';
  pane.src = address;
  panes.push(pane);
  document.body.append(pane);
  focusPane(pane);
}

function closeSecond() {
  panes.pop().remove();
  seam.remove();
  seam = null;
  delete root.dataset.panes;
  active = 0;
  tellSplit(false);
  focusPane(panes[0]);
  nameWindow();
}

function focusPane(pane) {
  pane.blur();
  pane.focus();
}

function nameWindow() {
  document.title = titles[active];
}

function onAfterPrint() {
  printed.forEach((node) => node.remove());
  printed = [];
  root.className = '';
}

function onBeforePrint() {
  const page = panes[0].contentDocument;
  printed = [...document.importNode(page.body, true).childNodes];
  root.className = page.documentElement.className;
  document.body.append(...printed);
}

function onMessage(event) {
  const from = panes.findIndex((pane) => pane.contentWindow === event.source);
  if (from < 0) {
    return;
  }
  const said = event.data;
  if (said.move) {
    const to = MOVES[root.dataset.panes].indexOf(said.move);
    if (from === 0 && said.move === 'ArrowLeft') {
      history.back();
    } else if (
      from === 0 &&
      said.move === 'ArrowRight' &&
      window.navigation?.canGoForward
    ) {
      history.forward();
    } else if (to >= 0) {
      focusPane(panes[to]);
    }
  } else if (said.open) {
    if (panes.length === 1) {
      openSecond('vs', said.open);
      return;
    }
    const other = panes[1 - from];
    other.contentWindow.postMessage(said, '*');
    focusPane(other);
  } else if (said.split) {
    if (panes.length === 1) {
      openSecond(said.split);
    } else {
      closeSecond();
    }
  } else {
    titles[from] = said.title;
    if (said.focused) {
      active = from;
    }
    nameWindow();
  }
}

function onPop() {
  panes[0].contentWindow.postMessage({ step: true }, '*');
}

function onSeamDown(event) {
  seam.setPointerCapture(event.pointerId);
}

function onSeamMove(event) {
  if (!seam.hasPointerCapture(event.pointerId)) {
    return;
  }
  sharePanes(
    root.dataset.panes === 'vs'
      ? event.clientX / window.innerWidth
      : event.clientY / window.innerHeight
  );
}

async function openSecond(way, target) {
  const response = await fetch('/api/pane', {
    body: JSON.stringify(target),
    headers: { 'Content-Type': 'application/json' },
    method: 'POST',
  });
  if (!response.ok) {
    return;
  }
  const { url } = await response.json();
  root.dataset.panes = way;
  sharePanes(PANE_SHARE);
  tellSplit(true);
  active = 1;
  titles[1] = titles[0];
  addPane(url);
  seam = document.createElement('div');
  seam.className = 'seam';
  seam.addEventListener('pointerdown', onSeamDown);
  seam.addEventListener('pointermove', onSeamMove);
  seam.addEventListener('lostpointercapture', () => focusPane(panes[active]));
  document.body.append(seam);
}

function sharePanes(share) {
  root.style.setProperty('--pane-share', `${share * 100}%`);
}

function tellSplit(split) {
  panes[0].contentWindow.postMessage({ split }, '*');
}

window.addEventListener('afterprint', onAfterPrint);
window.addEventListener('beforeprint', onBeforePrint);
window.addEventListener('message', onMessage);
window.addEventListener('popstate', onPop);
addPane(PAGE);
