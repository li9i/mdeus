"""
The little a reading remembers between one opening and the next.

Settings belong to the document they were set on. One file holds them for every
document that has any, each under its own path: the theme, whether the contents
list was open, whether a theme that will run its lines the full width of the
pane is left to, whether a theme that will stand its lines in the middle of the
pane is left to, where the divider between the browser and vim was left, and
where the page was last scrolled to, and the words picked out in yellow. A document nothing was ever set on opens
the way the very first reading did, so what one document is left in never
reaches another.

Each thing that stores into the file writes only its own fields of its own
document, since a reading in a browser and a reading with vim beside it know
nothing of each other's settings.

Apart from the settings, a second file keeps the documents read lately, newest
first, each once, so that they can be listed and opened again.

This is kept apart from the server that serves a reading and from the window
that holds one, because both of them read it and neither is the other's
business.
"""

import json
import math
import re
import uuid
from pathlib import Path

DEFAULT_SPLIT = 0.44
FINGERPRINT = re.compile('[0-9a-f]{64}')
HISTORY_LENGTH = 50
MAX_SPLIT = 0.85
MIN_SPLIT = 0.15
STATE_PATH = Path.home() / '.config' / 'mdeus' / 'state.json'
HISTORY_PATH = STATE_PATH.with_name('history.json')
THEMES = ('browser', 'report', 'github', 'wikipedia', 'wikipedia-classic')


def as_place(raw):
    """Return a place as the page keeps one, or nothing where raw is not one.

    A place is the first source line of the block the page was anchored on and
    how far down the window that block stood, in pixels. Both have to be
    numbers JSON can carry back to the page.
    """
    try:
        start, top = int(raw['start']), float(raw['top'])
    except (KeyError, OverflowError, TypeError, ValueError):
        return None
    return {'start': start, 'top': top} if math.isfinite(top) else None


def as_highlight(raw):
    """Return a highlight as the page keeps one, or nothing where raw is not one.

    A highlight is the words picked out, the first source line of the block
    they stand in, and where in that block's text they begin and end. The
    words have to be there, and the end has to come after the start.
    """
    try:
        start, begin, end = int(raw['start']), int(raw['from']), int(raw['to'])
        text = raw['text']
    except (KeyError, OverflowError, TypeError, ValueError):
        return None
    if not isinstance(text, str) or not text or not 0 <= begin < end:
        return None
    return {'from': begin, 'start': start, 'text': text, 'to': end}


def as_copied(raw):
    """Return a copied fence as the page keeps one, or nothing where raw is not one.

    A copied fence is kept as the SHA-256 of its text, written as 64 lower
    case hex digits, so the text itself never reaches the file.
    """
    return raw if isinstance(raw, str) and FINGERPRINT.fullmatch(raw) else None


def document_state(document):
    """Return what the file holds for one document, or nothing usable.

    A file written before settings were kept per document has its fields at the
    top rather than under any name, and holds nothing for any document. Those
    fields belong to no document that can be named now, so they are read as
    nothing at all.
    """
    stored = stored_documents().get(str(document))
    return stored if isinstance(stored, dict) else {}


def load_copied(document):
    """Return the fingerprint of every fence copied in a document, leaving out any unusable one.

    Nothing kept, or a field that is not a list, reads as nothing copied, the
    way a first reading opens.
    """
    stored = document_state(document).get('copied')
    if not isinstance(stored, list):
        return []
    return [kept for kept in map(as_copied, stored) if kept]


def load_highlights(document):
    """Return the highlights kept for a document, leaving out any unusable one.

    Nothing kept, or a field that is not a list, reads as no highlights, the
    way a first reading opens.
    """
    stored = document_state(document).get('highlights')
    if not isinstance(stored, list):
        return []
    return [kept for kept in map(as_highlight, stored) if kept]


def load_history():
    """Return the full paths of the documents read lately, newest first.

    A missing or unreadable file, or one holding anything but a list, reads as
    nothing read yet.
    """
    try:
        stored = json.loads(HISTORY_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    if not isinstance(stored, list):
        return []
    return [path for path in stored if isinstance(path, str)]


def load_place(document):
    """Return where a document was last left in the page, or nothing.

    Nothing means the document opens at its top, the way a first reading does.
    """
    return as_place(document_state(document).get('place'))


def load_split(document):
    """Return the share of the window the browser pane takes for one document.

    A share the divider could not have left behind, whether it is missing,
    unreadable or outside what can be dragged to, means the reading opens at
    the split the very first one did.
    """
    try:
        share = float(document_state(document)['split'])
    except (KeyError, TypeError, ValueError):
        return DEFAULT_SPLIT
    return share if MIN_SPLIT <= share <= MAX_SPLIT else DEFAULT_SPLIT


def load_state(document):
    """Return one document's stored page settings, or the ones a first reading gets.

    A missing, unreadable or malformed file is not an error, and neither is a
    theme naming something that does not exist, and neither is a document the
    file holds nothing for. Any of them means the reading opens the way the very
    first one did.

    A document stored before the full width setting or the centring setting
    existed has no field for either, and both read as being off, since that is
    how a first reading opens.
    """
    stored = document_state(document)
    if stored.get('theme') in THEMES:
        return {
            'contents': bool(stored.get('contents')),
            'middle': bool(stored.get('middle')),
            'theme': stored['theme'],
            'wide': bool(stored.get('wide')),
        }
    return {'contents': False, 'middle': False, 'theme': 'browser', 'wide': False}


def save_copied(document, copied):
    """Store the fingerprint of every fence copied in a document, for its next reading to mark."""
    save_state(document, {'copied': copied})


def save_highlights(document, highlights):
    """Store the highlights of a document, for its next reading to draw."""
    save_state(document, {'highlights': highlights})


def save_history(document):
    """Put a document first in the history, keeping it there once.

    The oldest document falls off once there are more than the history holds.
    """
    path = str(document.resolve())
    kept = [path, *(other for other in load_history() if other != path)]
    write_whole(HISTORY_PATH, kept[:HISTORY_LENGTH])


def save_place(document, place):
    """Store where a document was left, for its next reading to open at."""
    save_state(document, {'place': place})


def save_split(document, share):
    """Store where a document's divider was left, for its next reading to open at."""
    save_state(document, {'split': round(share, 4)})


def save_state(document, state):
    """Write the state file atomically, so a reading never reads half a file.

    What is written is merged into what is already there for that document, and
    every other document is left exactly as it was. Two things store into this
    file and neither knows the other's field: the page stores the theme, the
    contents setting, the full width setting, the centring setting and where it
    was scrolled to, and a reading with vim beside it stores where the divider
    was left.
    """
    documents = dict(stored_documents())
    documents[str(document)] = dict(document_state(document), **state)
    write_whole(STATE_PATH, {'documents': documents})


def stored_documents():
    """Return what the state file holds for every document it names."""
    documents = stored_state().get('documents')
    return documents if isinstance(documents, dict) else {}


def stored_state():
    """Return what the state file holds, or nothing where it holds nothing usable."""
    try:
        stored = json.loads(STATE_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return stored if isinstance(stored, dict) else {}


def write_whole(path, stored):
    """Write stored to path as JSON atomically, so it is never read half written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f'{path.name}.{uuid.uuid4().hex}.tmp')
    temp.write_text(json.dumps(stored, indent=2) + '\n', encoding='utf-8')
    temp.replace(path)
