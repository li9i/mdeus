"""
Serve one markdown document to a browser on this machine.

The page is an empty shell. Everything in it is drawn from what this server
sends: the document as blocks carrying their source lines, the heading outline
the contents list is built from, the stored theme, and where the document was
last left. This server watches the source file and tells the page the moment it
is written, so a write from any editor is on the screen as soon as it lands on
the disk.

The window does not open on that page itself but on one that holds it in a
pane, so a second pane can be put beside it without loading it again.

A reading is either viewing, which is the page alone, or editing, which is the
page with vim beside it. The page asks to move between the two through
/api/edit, and this server does no more than record the asking and say what the
state is: the window and vim are the session's business, not this file's. The
routes that speak to vim answer only while editing, and so do the two vim
speaks back on: where its cursor is, and whether the vim now leaving is taking
the whole reading with it or handing the page back. So does the one the page
asks for the keyboard to go to vim on.

The page holds the reading open by one request that is never answered, and the
reading ends a moment after that request's connection drops. That connection is
also how the page is told anything: down it goes a line whenever the document is
written, vim comes or goes, or the reading is aimed at a heading. Nothing is
asked of the page's clock, because a browser is free to slow the timers of a
window that is not in front of you and to stop them outright while the machine
sleeps, and a reading resting on one of those ticks is a reading that dies
behind its own window, or one that shows a file as it was a minute ago. A connection survives both, and a window closed or a
browser killed drops it there and then.

Images and links to other documents are served only from inside the directory
tree the reading started in. Anything resolving outside it is not found.

One thing in the page writes to the document: a task list box pressed there is
that box's own line of the source rewritten, and nothing else in the file is
touched. While vim is up the press is sent to vim instead, so a document
somebody is editing is never written round the back of them.

A reading can be opened on two versions of a document instead, which is how
git hands a viewer a change. The page then draws the older version compared
with the newer, and draws it again whenever either is written. Such a reading
is read only: no box in it can be pressed, whatever document a link takes it
to, and the place the comparison is scrolled to is not kept, since its blocks
are not the blocks the document is read in.

A reading can be opened on the history as well, which is the page mdeus shows
when it is given no document. The page is then sent the history as a list
rather than the file drawn as a document, and drawn again whenever a reading
anywhere writes the history.
"""

import json
import mimetypes
import os
import re
import select
import string
import subprocess
import sys
import threading
import time
from functools import partial
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

import vimlink
from render import render_diff, render_document
from state import (
    THEMES, as_copied, as_highlight, as_place, load_copied, load_highlights,
    load_history, load_place, load_state, save_copied, save_highlights,
    save_place, save_state,
)

ASSET_DIR = Path(__file__).resolve().parent
DEFAULT_PORT = 8766
DEFAULT_SHARE = 0.25
FILE_ROUTE = '/file/'
GONE_GRACE = 0.5
HOST = '127.0.0.1'
ICON_ROUTE = '/icon.png'
ICON_SIZE = 128
MARKS = tuple(string.ascii_lowercase)
MAX_BODY = 256 * 1024
NAME = 'mdeus'
READ_COMMAND = (sys.executable, str(ASSET_DIR.parents[1] / 'bin' / NAME))
RETURN_GRACE = 1
TASK_ITEM = re.compile(r'([ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+\[)([ xX])\]')
TELL_TICK = 0.05
WATCH_TICK = 0.25


def build_server(reading, port=DEFAULT_PORT):
    """Bind a server for one reading, taking any free port if the preferred one is busy."""
    handler = partial(ReadingHandler, reading=reading)
    try:
        return ReadingServer((HOST, port), handler)
    except OSError:
        return ReadingServer((HOST, 0), handler)


def icon_path(size):
    """Return the file the reading's image of one size lives in.

    The images sit one directory above this file, so the path is found from the
    checkout however the command was reached. Both the panel and the page ask
    for them, so the tree is named here rather than again in each file that
    wants it.
    """
    return ASSET_DIR.parent / 'icons' / 'hicolor' / f'{size}x{size}' / 'apps' / f'{NAME}.png'


def open_pane(reading, link=None):
    """Serve a second pane of a reading, and return the address it landed on.

    The pane is a reading of its own, so a link followed in it moves it and
    nothing else, and it watches its own document. It is served on a port of
    its own and ends the way any reading does, a moment after its page lets go.
    A link is the document and the heading the pane opens on.
    """
    pane = reading.pane(*link) if link else reading.pane()
    bound = build_server(pane, port=0)
    threading.Thread(target=serve, args=(bound, pane), daemon=True).start()
    return f'http://{HOST}:{bound.server_port}/'


def page_html(title, state, head, body_tail=''):
    """Return the empty page. The controls and the document are filled in by page.js.

    The one skeleton behind both a served reading and a printed copy. What
    differs between them is how the stylesheet and the script arrive, which is
    the caller's to hand in: linked from this server, or inlined whole.
    """
    classes = (
        f"{state['theme']} reader"
        + (' middle' if state['middle'] else '')
        + (' wide' if state['wide'] else '')
    )
    return f"""<!doctype html>
<html lang="en" class="{classes}">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{escape(title)}</title>
{head}
  </head>
  <body>
    <div class="controls"></div>
    <main class="doc"></main>
{body_tail}  </body>
</html>
"""


def panes_html(title):
    """Return the page a reading's window opens on, which panes.js fills.

    It holds the panes and nothing of the document. The themes are there for
    printing, since what is printed is the document and not the window.
    """
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{escape(title)}</title>
    <link rel="icon" href="{ICON_ROUTE}" />
    <link rel="stylesheet" href="/assets/themes.css" />
    <link rel="stylesheet" href="/assets/sync.css" />
    <link rel="stylesheet" href="/assets/panes.css" />
    <script src="/assets/panes.js" defer></script>
  </head>
  <body></body>
</html>
"""


def reading_name(pid):
    """Return the name the reading run by one process serves its page under."""
    return f'{NAME.upper()}{pid}'


def resolve_inside(root, relative):
    """Return the file a request names, or None if it is not a file inside the tree.

    The path is resolved before it is compared, so a symlink pointing out of
    the tree is caught rather than followed. An absolute path lands outside
    the root and is caught by the same comparison.
    """
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None
    return path


def serve(server, reading):
    """Serve until interrupted, or until no page is holding the reading."""
    threading.Thread(target=watch_pages, args=(server, reading), daemon=True).start()
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    reading.over.set()
    reading.asked.set()


def start(document, servername, editable=False, versions=None, title=None,
          recent=False, unheld=None, heading=None):
    """Bind a reading and return it, its server, and the address it landed on."""
    reading = Reading(
        document, servername, editable=editable, versions=versions,
        title=title, recent=recent, unheld=unheld,
    )
    if heading:
        reading.aim_at(heading)
    bound = build_server(reading)
    return bound, reading, f'http://{HOST}:{bound.server_port}'


def tick_line(path, line, done):
    """Write one task list item as ticked or unticked, and say whether it was.

    Only the mark between the brackets is written. The line keeps its
    indentation, its list marker, its words and its ending, so a document
    ticked in the page reads afterwards as the same document with one character
    changed, and a document under version control shows exactly that.

    A line that is not a task list item is refused rather than rewritten, which
    is what answers a page drawn from a version of the document that has since
    been written by somebody else: the lines have moved under it, and the tick
    lands nowhere rather than on whatever is at that line now. The refusal is
    the page's to act on.

    The whole document is read to change one line of it and the whole of it is
    written back, so one press must have the document to itself. Whose turn it
    is is settled a level up, where the claim that goes to vim is made and given
    back, since those belong to the same turn as the write they are about.
    """
    try:
        lines = path.read_text(encoding='utf-8').splitlines(keepends=True)
    except (OSError, UnicodeDecodeError):
        return False
    if not 1 <= line <= len(lines):
        return False
    found = TASK_ITEM.match(lines[line - 1])
    if found is None:
        return False
    rest = lines[line - 1][found.end(2):]
    lines[line - 1] = f"{found.group(1)}{'x' if done else ' '}{rest}"
    try:
        path.write_text(''.join(lines), encoding='utf-8')
    except OSError:
        return False
    return True


def wanted_block(body):
    """Return the block and the word a jump names, or raise ValueError.

    The page knows which lines every block was built from, so a jump carries
    both ends of them and vim marks the whole of the block without this having
    to read the document again to find where it ends.

    The word is the one the double click landed on, with how many copies of it
    stand before it in the block, so vim can find that same copy in the lines
    and mark it more strongly than the block around it.
    """
    try:
        return (
            int(body['line']), int(body['last']),
            str(body['word']), int(body['nth']),
        )
    except (KeyError, TypeError) as error:
        raise ValueError('no block') from error


def wanted_copied(root, body):
    """Return the document copied fences are for, and their fingerprints, or raise ValueError.

    The page names the document along with the fences, for the reason it does
    with a place. One entry that is not a fingerprint refuses them all, since
    the page only ever sends back fingerprints it made.
    """
    document = resolve_inside(root, str(body.get('name', '')))
    sent = body.get('copied')
    if document is None or not isinstance(sent, list):
        raise ValueError('no copied')
    copied = [as_copied(raw) for raw in sent]
    if not all(copied):
        raise ValueError('no fingerprint')
    return document, copied


def wanted_highlights(root, body):
    """Return the document highlights are for, and the highlights, or raise ValueError.

    The page names the document along with its highlights, for the reason it
    does with a place. One highlight that could not be drawn refuses them all,
    since the page only ever sends back what it drew.
    """
    document = resolve_inside(root, str(body.get('name', '')))
    sent = body.get('highlights')
    if document is None or not isinstance(sent, list):
        raise ValueError('no highlights')
    highlights = [as_highlight(raw) for raw in sent]
    if not all(highlights):
        raise ValueError('no highlight')
    return document, highlights


def wanted_letter(body):
    """Return the letter a mark is set under, or raise ValueError.

    Marks are the letters a to z, as vim's marks within one file are.
    """
    letter = body.get('letter')
    if letter not in MARKS:
        raise ValueError('no such mark')
    return letter


def wanted_line(body):
    """Return the source line a request names, or raise ValueError."""
    try:
        return int(body['line'])
    except (KeyError, TypeError) as error:
        raise ValueError('no line') from error


def wanted_link(root, body):
    """Return the document and heading a pane opens on, or raise ValueError.

    A request that names no document asks for a pane on the one the page is
    on, and gives None.
    """
    if 'name' not in body:
        return None
    document = resolve_inside(root, str(body['name']))
    if document is None:
        raise ValueError('no such document')
    return document, body.get('slug')


def wanted_place(root, body):
    """Return the document a place is for, and the place, or raise ValueError.

    The page names the document along with the place, since the place of a
    document being left is sent as a link out of it is followed, and the
    reading may be on the next document by the time it arrives.
    """
    document = resolve_inside(root, str(body.get('name', '')))
    place = as_place(body)
    if document is None or place is None:
        raise ValueError('no place')
    return document, place


def wanted_recent(body):
    """Return the document a request asks to open, or raise ValueError.

    Only a document the history holds is opened, so nothing else on the
    machine can have a reading started on a file of its choosing.
    """
    path = body.get('path')
    if path not in load_history():
        raise ValueError('not read lately')
    return path


def wanted_share(body):
    """Return how far down its window vim says the cursor sits, as a share of it.

    A body naming no share, or naming one no window could put a cursor at,
    reads as the quarter down the page a reading went to before vim said
    anything about it. Nothing here is worth refusing a cursor report over: the
    line is what the report is for, and a page that cannot know the height can
    still mark the block.
    """
    try:
        share = float(body['share'])
    except (KeyError, TypeError, ValueError):
        return DEFAULT_SHARE
    return share if 0 <= share <= 1 else DEFAULT_SHARE


def wanted_state(body):
    """Return the state a request asks to store, or raise ValueError.

    A body naming no full width setting or no centring setting reads as that
    setting being off, which is the same reading the stored state gets when its
    file has no field for it.
    """
    theme = body.get('theme')
    if theme not in THEMES:
        raise ValueError('unknown theme')
    return {
        'contents': bool(body.get('contents')),
        'middle': bool(body.get('middle')),
        'theme': theme,
        'wide': bool(body.get('wide')),
    }


def wanted_tick(body):
    """Return the line a tick names and whether it is now ticked, or raise ValueError."""
    try:
        return int(body['line']), bool(body['done'])
    except (KeyError, TypeError) as error:
        raise ValueError('no tick') from error


def wanted_word(body):
    """Return a click's word and where its earlier copies stand, or ValueError.

    The lines are where every copy of the word before the clicked one stands.
    The page counts those inside the block it comes to, and that count is
    which copy in the block to mark.
    """
    try:
        return str(body['word']), [int(line) for line in body['earlier']]
    except (KeyError, TypeError) as error:
        raise ValueError('no word') from error


def watch_pages(server, reading):
    """Stop the server once no page is holding the reading open any longer.

    A reading opened from the file manager has no terminal to interrupt, so the
    page going is what ends it. Every page holds the reading by a request that is
    never answered, so a window closed, a tab closed and a browser killed all
    look the same from here: the connection drops and nothing holds the reading
    any more.

    The letting go is waited on rather than acted on at once, because a reload
    lets go on its way out exactly as a close does. The page that comes back
    takes hold well inside the wait.

    Nothing is timed against the page's own clock, so a window left in the
    background for an hour, or a machine asleep for a night, keeps its reading.
    A reading no page has ever held keeps serving as well, so one whose browser
    never opened stays reachable by hand. A reading given a wait for its first
    hold is the exception. Nothing but a signal could end it, so once that many
    seconds have gone with neither a page nor vim holding it, it ends.

    A reading that is editing is held up by vim instead, and the page is not
    asked to hold it. Otherwise closing the page of a reading whose vim has
    unsaved work would stop the server from under work vim is quite right to be
    refusing to let go of.
    """
    began = time.monotonic()
    kept = False
    while True:
        time.sleep(WATCH_TICK)
        alone = reading.alone
        kept = (kept or reading.editing or reading.holding > 0
                or alone is not None)
        if reading.editing:
            continue
        if alone is not None and time.monotonic() - alone > RETURN_GRACE:
            server.shutdown()
            return
        if (not kept and reading.unheld is not None
                and time.monotonic() - began > reading.unheld):
            server.shutdown()
            return


class Reading:
    """One document being read, and the tree it may serve files from.

    A reading opened on a comparison keeps its two versions under the document
    they are versions of, so that only that document is drawn as a comparison
    and a link out of it reads the next document as it stands. A document
    fetched from somewhere else keeps the address it came from in the same
    way, and goes under that address rather than under its path.

    A reading marked recent is on the history file, and its page lists the
    documents read lately rather than drawing the file.

    A reading given unheld ends once that many seconds have gone with nothing
    ever holding it. Without it, such a reading serves on.

    A reading can be aimed at a heading of the document it opened, by the
    heading's slug. Each aim is counted, so the page goes to the heading once
    for every time it was asked, and not again on a reload.
    """

    def __init__(self, document, servername, editable=False, versions=None,
                 title=None, recent=False, unheld=None):
        self.aim = None
        self.alone = None
        self.asked = threading.Event()
        self.asks = 0
        self.clicks = 0
        self.crossing = False
        self.current = document.resolve()
        self.cursor = None
        self.drawn = threading.Event()
        self.earlier = []
        self.editable = editable
        self.editing = False
        self.ends = False
        self.holding = 0
        self.holds = threading.Lock()
        self.heard, self.said = os.pipe()
        os.set_blocking(self.said, False)
        self.marks = {}
        self.opened = self.current.name
        self.over = threading.Event()
        self.recent = recent
        self.root = self.current.parent
        self.servername = servername
        self.share = DEFAULT_SHARE
        self.ticks = threading.Lock()
        self.titles = {self.current: title} if title else {}
        self.unheld = unheld
        self.versions = (
            {self.current: tuple(path.resolve() for path in versions)}
            if versions else {}
        )
        self.waiting = False
        self.wanted = False
        self.word = ''

    def aim_at(self, heading):
        """Aim the page at a heading of the document this reading opened."""
        turn = self.aim['turn'] + 1 if self.aim else 1
        self.aim = {'name': self.opened, 'slug': heading, 'turn': turn}

    def ask(self, editing):
        """Record what the page asked for and wake whoever acts on it.

        A reading with no desktop behind it has nowhere to open vim into, so a
        request to edit is not recorded rather than acted on and then found
        impossible. Its page carries no Edit toggle, so nothing belonging to the
        reading is asking. A request to stop is always taken, since it can
        always be honoured.

        Said twice, because a reading waits in two quite different ways
        depending on which of its states it is in. Between sessions it waits on
        the event, and inside one it waits on its X connection, where only
        something with a file of its own can reach it.

        Every asking is counted as well as recorded, because two of them in a
        row can ask for the same thing and still be two. A press that asks vim
        to go while vim is refusing to go, made again once the reader has
        written their work, says nothing new about what is wanted and everything
        about its being wanted again.
        """
        if editing and not self.editable:
            return
        self.asks += 1
        self.wanted = editing
        self.asked.set()
        self.wake()

    def cross(self):
        """Record that the page wants the keyboard to go to vim, and say so."""
        self.crossing = True
        self.wake()

    def hold(self):
        """Take the reading into a page's keeping."""
        with self.holds:
            self.holding += 1
            self.alone = None

    def let_go(self):
        """Give the reading back, and note the moment where the last page did.

        The moment is what the reading is ended on, a grace later, so a reload is
        not read as the window having been closed.
        """
        with self.holds:
            self.holding -= 1
            if not self.holding:
                self.alone = time.monotonic()

    def pane(self, document=None, heading=None):
        """Return a reading for a second pane, on this document or another.

        A heading is given by its slug, and the pane's page is aimed at it.

        It reads the same tree and draws the same comparisons, so a link lands
        in either pane where it would in the other, and it shares the marks,
        as two vim windows on one file do. It can never open vim,
        which belongs to the first pane alone. It answers to the same name,
        so a box pressed in it is claimed with the vim warmed behind the page
        exactly as one pressed in the first pane is.
        """
        pane = Reading(document or self.current, self.servername)
        pane.marks = self.marks
        pane.root = self.root
        pane.opened = str(pane.current.relative_to(pane.root))
        pane.titles = self.titles
        pane.versions = self.versions
        if heading:
            pane.aim_at(heading)
        return pane

    def wake(self):
        """Wake a session waiting on its X connection."""
        try:
            os.write(self.said, b'.')
        except OSError:
            pass


class ReadingHandler(BaseHTTPRequestHandler):
    """Serve the reading page and the small JSON API behind it.

    Every answer goes out the moment it is written. An answer is two small
    writes, the headers and then the body, and TCP ordinarily holds the second
    of them back until the first has been answered for, while the other end,
    having nothing to say, takes its own time about saying it. That is a fixed
    twentieth of a second on every request a page makes: on the document it
    draws from, on every box pressed, and on every line vim sends about where
    its cursor is. None of it is spent by this program doing anything, and none
    of it is bought back by a faster machine, since it is a clock rather than a
    cost. A reading serves one page on this machine and nowhere else, so there
    is nothing on the far side worth waiting for.
    """

    disable_nagle_algorithm = True
    protocol_version = 'HTTP/1.1'

    def __init__(self, *args, reading, **kwargs):
        self.reading = reading
        super().__init__(*args, **kwargs)

    def do_GET(self):
        """Answer a read. Even a refusal is JSON, so the page can decode every reply."""
        parts = urlsplit(self.path)
        path = parts.path
        if path == '/':
            self.send_page()
        elif path[1:] == self.reading.servername:
            self.send_page() if self.reading.recent else self.send_panes()
        elif path == '/api/cursor' and self.reading.editing:
            self.send_json({
                'clicks': self.reading.clicks,
                'earlier': self.reading.earlier,
                'line': self.reading.cursor,
                'share': self.reading.share,
                'word': self.reading.word,
            })
        elif path == '/api/mark':
            self.send_mark(parse_qs(parts.query))
        elif path == '/api/recent':
            self.send_json({'documents': load_history()})
        elif path.startswith('/assets/'):
            self.send_from(ASSET_DIR, unquote(path[len('/assets/') :]))
        elif path == '/doc':
            self.send_doc(parse_qs(parts.query).get('path', [''])[0])
        elif path.startswith(FILE_ROUTE):
            self.send_from(self.reading.root, unquote(path[len(FILE_ROUTE) :]))
        elif path == '/hold':
            self.hold_open()
        elif path == ICON_ROUTE:
            self.send_icon()
        else:
            self.send_json({'error': 'not found'}, code=404)

    def do_POST(self):
        """Answer a write. Every refusal is caught here rather than dropped."""
        try:
            body = self.read_json()
            if self.path == '/api/cursor' and self.reading.editing:
                self.reading.cursor = wanted_line(body)
                self.reading.share = wanted_share(body)
                if body.get('clicked'):
                    self.reading.clicks += 1
                    self.reading.word, self.reading.earlier = wanted_word(body)
                self.send_json({'ok': True})
            elif self.path == '/api/copied':
                document, copied = wanted_copied(self.reading.root, body)
                save_copied(document, copied)
                self.send_json(copied)
            elif self.path == '/api/cross' and self.reading.editing:
                self.reading.cross()
                self.send_json({'ok': True})
            elif self.path == '/api/drawn':
                self.reading.drawn.set()
                self.send_json({'ok': True})
            elif self.path == '/api/edit':
                self.reading.ask(bool(body.get('editing')))
                self.send_json({'editing': self.reading.editing})
            elif self.path == '/api/ending' and self.reading.editing:
                self.reading.ends = True
                self.send_json({'ok': True})
            elif self.path == '/api/highlights':
                document, highlights = wanted_highlights(
                    self.reading.root, body)
                save_highlights(document, highlights)
                self.send_json(highlights)
            elif self.path == '/api/jump' and self.reading.editing:
                vimlink.jump(self.reading.servername, *wanted_block(body))
                self.send_json({'ok': True})
            elif self.path == '/api/mark':
                document, place = wanted_place(self.reading.root, body)
                self.reading.marks[document, wanted_letter(body)] = place
                self.send_json(place)
            elif self.path == '/api/open':
                subprocess.Popen(
                    [*READ_COMMAND, wanted_recent(body)],
                    start_new_session=True, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                self.send_json({'ok': True})
            elif self.path == '/api/pane':
                link = wanted_link(self.reading.root, body)
                self.send_json({'url': open_pane(self.reading, link)})
            elif self.path == '/api/place':
                document, place = wanted_place(self.reading.root, body)
                save_place(document, place)
                self.send_json(place)
            elif self.path == '/api/state':
                state = wanted_state(body)
                save_state(self.full_path(), state)
                self.send_json(state)
            elif self.path == '/api/tick':
                self.send_json({'ticked': self.tick(*wanted_tick(body))})
            else:
                self.send_json({'error': 'not found'}, code=404)
        except ValueError as error:
            self.send_json({'error': str(error)}, code=400)

    def full_path(self):
        """Return the current document's full path, for the window title.

        It is also what the document's look is kept under, so a document
        fetched from a link keeps its look under the link rather than under
        a file that goes when the reading does.
        """
        current = self.reading.current
        return self.reading.titles.get(current, str(current))

    def hold_open(self):
        """Answer the page's headers, then hold its connection and say what moves down it.

        This is how a reading knows its page is still there, and how the page
        knows anything at all. The reply is opened and never finished, so the
        connection stays up for as long as the page does, and the page is asked
        for nothing: it holds the reading by being there rather than by
        remembering to speak, which is what carries a reading through a window
        left in the background and a machine put to sleep.

        Down that connection goes one line for each of the three things the
        page cannot see for itself: when the document was last written, whether
        vim is up, and the heading the reading was last aimed at. All are sent
        as they stand the moment the page takes hold, and again whenever one
        moves. A write is therefore on the screen as soon as it is noticed,
        rather than whenever a page that had to ask happened to ask next, and a
        browser slowing the timers of a window it is not showing cannot leave a
        reading behind the file it is reading.

        A name that has nothing at it is not reported as such at once. Saving a
        file is commonly the old one moved aside and a new one written in its
        place, and for the moment between those two the document is not there to
        be found. Said straight out, that moment reaches the page as the document
        having been taken away: the page throws away what it is showing, draws
        the line that says so, and comes back a moment later at the top of a
        document the reader was some way down. A grace covers the moment and
        costs a document truly deleted nothing but the same grace before its page
        hears about it.

        The socket becoming readable is the page going. Nothing is ever sent up
        this connection, so there is nothing else it could be, and a browser
        closing a window drops it in the same movement. A page that goes while a
        line is being written to it is the same news arriving the other way
        round.

        The wait is broken into turns so that the reading ending also lets go.
        Otherwise the last page of a reading stopped by ctrl-c would sit here
        holding a connection nobody is on the other end of.
        """
        self.send_response(200)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Connection', 'close')
        self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.reading.hold()
        missing = None
        told = None
        try:
            while not self.reading.over.is_set():
                stamp = self.mtime()
                if stamp is not None:
                    missing = None
                elif told is not None:
                    missing = time.monotonic() if missing is None else missing
                    if time.monotonic() - missing < GONE_GRACE:
                        stamp = told['mtime']
                said = {
                    'aim': self.reading.aim,
                    'editing': self.reading.editing,
                    'mtime': stamp,
                }
                if said != told:
                    told = said
                    self.wfile.write(json.dumps(said).encode('utf-8') + b'\n')
                if select.select([self.connection], [], [], TELL_TICK)[0]:
                    return
        except OSError:
            pass
        finally:
            self.reading.let_go()

    def image_src(self, target):
        """Return where this server answers for an image beside the current document.

        The page is served at the root, so a document's own relative target
        would be read against that and name nothing. The address is built from
        the root of the tree rather than from the document holding the image,
        since a document reached by following a link sits further down. An
        image resolving outside the tree is left as it was written, and the
        reading serves nothing for it.
        """
        path = (self.reading.current.parent / unquote(target)).resolve()
        try:
            relative = path.relative_to(self.reading.root)
        except ValueError:
            return target
        return FILE_ROUTE + quote(relative.as_posix())

    def log_message(self, fmt, *args):
        """Stay quiet, the terminal is the user's."""

    def mtime(self):
        """Return when the current document was last written, or nothing once it is gone.

        A comparison is written whenever either of its versions is, so it is
        given the sum of the two times, which moves on a write to either.
        """
        current = self.reading.current
        try:
            return sum(
                path.stat().st_mtime_ns
                for path in self.reading.versions.get(current, (current,))
            )
        except OSError:
            return None

    def name(self):
        """Return the current document's name, as far down the tree as it sits."""
        return str(self.reading.current.relative_to(self.reading.root))

    def read_json(self):
        """Return the object a request carries, refusing anything the page could not send.

        A length below nothing is refused rather than read. Read as it stands it
        says to go on reading until the sender stops, which is to say for as
        long as it likes and as much as it likes, and the turn spent on that
        request never comes back.

        What comes out has to be an object, since every route reads its request
        by name, and it has to be shallow enough for JSON itself to have read
        without running out of stack. Neither is anything the page would send,
        and both arrive from whatever else on the machine cares to send them.
        """
        length = int(self.headers.get('Content-Length', 0))
        if length < 0:
            raise ValueError('no such body')
        if length > MAX_BODY:
            raise ValueError('request too large')
        try:
            body = json.loads(self.rfile.read(length) or b'{}')
        except (json.JSONDecodeError, RecursionError) as error:
            raise ValueError('malformed JSON') from error
        if not isinstance(body, dict):
            raise ValueError('malformed JSON')
        return body

    def send_bytes(self, payload, content_type, code=200):
        """Send one complete response."""
        self.send_response(code)
        self.send_header('Content-Type', f'{content_type}; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def send_doc(self, relative):
        """Send the current document, moving the reading to a linked one first if asked."""
        if relative:
            target = resolve_inside(self.reading.root, relative)
            if target is None:
                self.send_json({'error': 'not found'}, code=404)
                return
            self.reading.current = target
            if self.reading.editing or self.reading.waiting:
                vimlink.edit(self.reading.servername, target)
        self.send_json(self.snapshot())

    def send_from(self, root, relative):
        """Send a file from inside one tree, or refuse to look outside it.

        Both the page's own stylesheet and script and the images a document
        points at come this way, since the only difference between them is
        which tree they must stay inside.
        """
        path = resolve_inside(root, relative)
        if path is None:
            self.send_json({'error': 'not found'}, code=404)
            return
        self.send_bytes(path.read_bytes(), mimetypes.guess_type(path)[0] or 'text/plain')

    def send_icon(self):
        """Send the image the reading wears, or say there is none where the file is gone.

        A page that is served an error here is no worse off than one that named
        no icon at all, so a missing file ends as a refusal rather than as a
        reading that will not open.
        """
        path = icon_path(ICON_SIZE)
        if not path.is_file():
            self.send_json({'error': 'not found'}, code=404)
            return
        self.send_bytes(path.read_bytes(), 'image/png')

    def send_json(self, payload, code=200):
        """Send a JSON response."""
        self.send_bytes(json.dumps(payload).encode('utf-8'), 'application/json', code)

    def send_mark(self, query):
        """Send the place a mark was set at, or say there is no such mark."""
        name = query.get('name', [''])[0]
        letter = query.get('letter', [''])[0]
        document = resolve_inside(self.reading.root, name)
        place = self.reading.marks.get((document, letter))
        if place is None:
            self.send_json({'error': 'no mark'}, code=404)
        else:
            self.send_json(place)

    def send_page(self):
        """Send the empty page, linking the stylesheets and the scripts it draws with."""
        head = [
            f'    <link rel="icon" href="{ICON_ROUTE}" />',
            '    <link rel="stylesheet" href="/assets/katex/katex.min.css" />',
            '    <link rel="stylesheet" href="/assets/themes.css" />',
            '    <link rel="stylesheet" href="/assets/sync.css" />',
            '    <script src="/assets/katex/katex.min.js" defer></script>',
            '    <script src="/assets/mermaid.min.js" defer></script>',
            '    <script src="/assets/page.js" defer></script>',
            '    <script src="/assets/sync.js" defer></script>',
        ]
        page = page_html(self.full_path(), load_state(self.full_path()), '\n'.join(head))
        self.send_bytes(page.encode('utf-8'), 'text/html')

    def send_panes(self):
        """Send the page that holds the panes, the first of them this reading's."""
        page = panes_html(self.full_path())
        self.send_bytes(page.encode('utf-8'), 'text/html')

    def snapshot(self):
        """Return what the page draws, or the reply that says the file is gone."""
        common = {
            'editable': self.reading.editable,
            'editing': self.reading.editing,
            'mtime': self.mtime(),
            'name': self.name(),
            'path': self.full_path(),
            'state': load_state(self.full_path()),
        }
        if self.reading.recent:
            return dict(common, recent=load_history())
        versions = self.reading.versions.get(self.reading.current)
        try:
            sources = [
                path.read_text(encoding='utf-8')
                for path in versions or (self.reading.current,)
            ]
        except (OSError, UnicodeDecodeError):
            return dict(common, gone=True)
        if versions:
            rendered = render_diff(*sources, image_src=self.image_src)
            return dict(
                common, blocks=rendered['blocks'], copied=[], diff=True,
                highlights=[], outline=rendered['outline'],
            )
        rendered = render_document(
            sources[0], aimed=True, image_src=self.image_src,
            tickable=not self.reading.versions,
        )
        return dict(
            common,
            blocks=rendered['blocks'],
            copied=load_copied(self.reading.current),
            highlights=load_highlights(self.reading.current),
            outline=rendered['outline'],
            place=load_place(self.reading.current),
        )

    def tick(self, line, done):
        """Write a tick into the document, and say whether it landed.

        While vim is up the document is vim's, so the tick is sent there and
        left unwritten for whoever is editing to save with the rest of their
        work. Writing the file under vim instead would put a question up in the
        pane, and a vim with a question up hears nothing else until it has been
        answered.

        While the page is alone there is nobody holding the document but the
        reading, and the line is rewritten in the file. A vim warmed out of
        sight behind the page holds the document too, and asks whether to load a
        file written under it, so vim is told first that this one is the
        reading's own and takes it without asking. What another program writes
        is asked about as it should be, which is the point of telling the two
        apart.

        One press has all three to itself. The claim, the write and the giving
        back are one act about one change, and the page sends the next press
        without waiting for the last to land, so a press served in the middle of
        another would spend that one's claim on its own write, or hand back a
        claim the other still needed. Either leaves the question standing in a
        pane nobody is looking at that the claim exists to prevent, and two
        writes of a whole document at once lose one of the ticks besides.
        """
        if self.reading.editing:
            return vimlink.tick(
                self.reading.servername, line, done, self.reading.current
            )
        with self.reading.ticks:
            vimlink.mine(self.reading.servername, True)
            ticked = tick_line(self.reading.current, line, done)
            if not ticked:
                vimlink.mine(self.reading.servername, False)
            return ticked


class ReadingServer(ThreadingHTTPServer):
    """The server one reading is answered from.

    It differs in one thing from the server it is built on: a page that goes
    while it is being answered is not something the reader has to hear about.
    Closing a browser window drops whatever that page had in flight, and the
    reading finds out by the write it was in the middle of failing. A stack
    printed for that says something has gone wrong where nothing has, over a
    terminal that belongs to whoever started the reading.

    Everything else is still said. A fault the reading swallows is a fault
    nobody can act on.
    """

    def handle_error(self, request, client_address):
        """Say nothing where the page has gone, and speak up for anything else."""
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)
