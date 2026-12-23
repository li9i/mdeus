"""
Behaviour tests for window.py. Run with: python3 test_window.py

No window is made and no vim is opened. What is tested here is the part of a
session that needs neither: how it lays its two panes out, and how it hears the
page asking for vim to go.

The panes are stand ins that say how big they are and remember what they were
asked for, since what the layout must never do is ask for something an X server
would refuse. The session itself is run without a desktop behind it, which is
the way it runs where python3-xlib is missing, and it is given a stand in for
vim, a process of its own that ends when the test lets it, and a stand in over
the call that asks vim to quit.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import server
import vimlink
import window
from Xlib import X, XK, error

BROWSER_PID = 4343
ENDS_WITHIN = 3
EVENTS_AT_MOST = 50
READING_PID = 4242
SERVERNAME = 'MDEUSTEST'
WATCH_FOR = 1.5


class Display:
    """A stand in for the desktop, for the one call a layout makes of it."""

    def sync(self):
        """Wait for the requests above to have been made."""


class Dragging(Display):
    """A stand in for the desktop with a drag already waiting in it.

    The events a drag reads are all queued before it starts, which is the state
    a reading is really in a moment into a violent drag: the pointer has said
    where it is many times over while the panes were still being resized to
    answer the first of them.
    """

    def __init__(self, events, edge=0):
        self.edge = edge
        self.events = list(events)

    def next_event(self):
        """Take the event that has waited longest."""
        return self.events.pop(0)

    def pending_events(self):
        """Say how many are still waiting."""
        return len(self.events)

    def screen(self):
        """Answer for the root window, which is asked where the container is."""
        return SimpleNamespace(
            root=SimpleNamespace(
                translate_coords=lambda window, x, y: SimpleNamespace(x=self.edge)
            )
        )

    def ungrab_pointer(self, when):
        """Give the pointer back, as the end of a drag does."""


class Desktop(Display):
    """A stand in for the desktop with one window on it, listed and named.

    Enough of a desktop for the asking a reading makes of it as it ends: the
    list of windows it is managing, the atoms the ask is written in, and the
    connection being closed afterwards. The atoms are numbers, since the ask is
    a real X message and a real one is packed as it is made.
    """

    def __init__(self, page):
        self.atoms = []
        self.closed = False
        self.page = page
        self.sent = []

    def close(self):
        """Give the connection back, as a reading does once it has asked."""
        self.closed = True

    def create_resource_object(self, kind, xid):
        """Answer for the one window on this desktop."""
        return self.page

    def intern_atom(self, name):
        """Return a number for an atom, and remember which name it stands for."""
        if name not in self.atoms:
            self.atoms.append(name)
        return self.atoms.index(name) + 1

    def named(self, atom):
        """Return the name the number above was given for."""
        return self.atoms[atom - 1]

    def screen(self):
        """Answer for the root window, which is asked what the desktop is managing.

        It also takes the messages a reading sends the desktop about one of its
        windows, since those go to the root rather than to the window itself.
        """
        listed = SimpleNamespace(value=[self.page.id])
        return SimpleNamespace(
            root=SimpleNamespace(
                id=1,
                get_full_property=lambda atom, kind: listed,
                send_event=lambda message, event_mask: self.sent.append(message),
            )
        )


class Page:
    """A stand in for the page's window, which is asked to close and then goes.

    It answers the two questions a close asks of it, what it is called and
    whether it is still there, and it remembers the message rather than sending
    one. The window goes as the ask arrives, which is a browser closing a window
    it was asked to close.
    """

    def __init__(self, servername):
        self.asked = []
        self.id = 42
        self.servername = servername

    def __index__(self):
        """Answer as the window's own number, which is how a message names it."""
        return self.id

    def get_geometry(self):
        """Say the window is there until it has been asked to go, then refuse."""
        if self.asked:
            raise error.BadDrawable.__new__(error.BadDrawable)
        return SimpleNamespace(x=0, y=0, width=800, height=600)

    def get_wm_class(self):
        """Say what a browser calls a window it opened for one page."""
        return ('mdeus', f'127.0.0.1__8766_{self.servername}')

    def send_event(self, event):
        """Remember the message rather than making one."""
        self.asked.append(event)


class Handed(Page):
    """A stand in for the page's window on its way back out to the desktop.

    It answers everything the handing back asks of a window, and remembers the
    two things whose order is the whole point: what it was told about itself,
    and when it was put up. A window told after it is up is a window the reader
    watches change twice.

    What it carries is whether the desktop had it filling the screen, which is
    the one thing about the window that the handing back has to put back itself.
    """

    def __init__(self, servername, full=None):
        super().__init__(servername)
        self.full = full
        self.told = []

    def change_attributes(self, **wanted):
        """Take a change to what the window is listening for."""

    def change_property(self, atom, kind, format, value):
        """Take what the window is to say about itself."""
        self.told.append(('property', atom, tuple(value)))

    def configure(self, **wanted):
        """Take a request for where the window is to go."""

    def get_full_property(self, atom, kind):
        """Say what the desktop is holding this window as, filled or ordinary."""
        return SimpleNamespace(value=self.full) if self.full else None

    def map(self):
        """Put the window up."""
        self.told.append(('up',))

    def reparent(self, parent, x, y):
        """Take the window out to the desktop."""

    def ungrab_button(self, button, modifiers):
        """Give back a click the session had taken."""

    def unmap(self):
        """Take the window down."""


class Keyed:
    """A stand in for a pane, which the keyboard can be pointed at.

    It tells the desktop it stands in for that it now holds the keyboard, the
    way an X server moves the focus the moment it is asked to.
    """

    def __init__(self, d, xid):
        self.d = d
        self.id = xid

    def set_input_focus(self, revert, when):
        """Take the keyboard."""
        self.d.focus = self.id


class Listed:
    """A stand in for a window on the desktop, known by its class and process.

    It answers the two questions asked of a window in looking for a reading
    among the desktop's windows: what the window calls itself, and which
    process put it up.
    """

    def __init__(self, classes, pid):
        self.classes = classes
        self.id = 42
        self.pid = pid

    def __index__(self):
        """Answer as the window's own number, which a message names it by."""
        return self.id

    def get_full_property(self, atom, kind):
        """Say which process put the window up."""
        return SimpleNamespace(value=[self.pid])

    def get_wm_class(self):
        """Say what the window calls itself."""
        return self.classes


class Named:
    """A stand in for a window named on its title bar and on the panel.

    It keeps each name under the atom it was written to, as an X window keeps
    its properties, and answers what it is called the way a browser's window
    does. It remembers every name the panel was given, in turn, and which names
    the reading wrote at all, since the browser's own name is not the reading's
    to write. Each write is also kept for the desktop to tell of, which is what
    an X server does with a change to a window somebody is listening to.
    """

    def __init__(self, d, title=None):
        self.d = d
        self.heard = []
        self.id = 42
        self.names = {} if title is None else {'_NET_WM_NAME': title}
        self.panel = []
        self.written = set()

    def change_attributes(self, **wanted):
        """Take what the window is to be listened to for."""

    def change_property(self, atom, kind, format, value):
        """Take one of the window's names, read as the encoding it names."""
        utf8 = kind == self.d.intern_atom('UTF8_STRING')
        name = bytes(value).decode('utf-8' if utf8 else 'latin-1')
        self.write(self.d.named(atom), name)

    def get_full_property(self, atom, kind):
        """Say what the window is called under this atom, or nothing."""
        name = self.names.get(self.d.named(atom))
        if name is None:
            return None
        return SimpleNamespace(value=name.encode('utf-8'))

    def write(self, atom, name):
        """Keep a name the reading wrote, and the change for the desktop."""
        self.names[atom] = name
        self.written.add(atom)
        self.heard.append(atom)
        if atom == '_NET_WM_ICON_NAME':
            self.panel.append(name)


class Renaming(Desktop):
    """A stand in for the desktop while a reader follows links.

    The page's window starts at the first title and each event handed over is
    the browser renaming it to the next, and once the titles run out the window
    goes, which is the browser closing it. What the reading writes on the window
    comes back to it as an event first, as it does from a real X server, so a
    reading that answered its own writing would go round for ever. It is stopped
    and told so instead.
    """

    def __init__(self, titles):
        super().__init__(None)
        self.handed = 0
        self.page = Named(self, titles[0])
        self.titles = list(titles[1:])

    def next_event(self):
        """Tell of the next change to the page's window."""
        self.handed += 1
        assert self.handed <= EVENTS_AT_MOST, (
            'the reading kept answering its own writing')
        if self.page.heard:
            return self.told(self.page.heard.pop(0))
        if not self.titles:
            return SimpleNamespace(type=X.DestroyNotify, window=self.page)
        self.page.names['_NET_WM_NAME'] = self.titles.pop(0)
        return self.told('_NET_WM_NAME')

    def told(self, atom):
        """Return the event that says this name of the window changed."""
        return SimpleNamespace(
            type=X.PropertyNotify, atom=self.intern_atom(atom), window=self.page
        )


class Returning(Desktop):
    """A stand in for the desktop as a reader comes back to a reading.

    The reading's window is the one window on it, in front and holding the
    keyboard, with the two panes inside it and the pointer resting on the page.
    The events are what the desktop sends as the reader, with the keyboard on
    vim, goes to another window with alt and tab and comes back the same way.
    Coming back is two events, recorded off the
    desktop this was written on: the keyboard is put on the reading's window
    while the desktop still holds the keyboard for its alt and tab, and the
    desktop then lets go of it. The first is also where the keyboard moves to
    the reading's window, so it is moved there as that event is handed over.
    """

    def __init__(self):
        holder = SimpleNamespace(
            id=50,
            get_full_property=lambda atom, kind: True,
            query_pointer=lambda: SimpleNamespace(child=self.panes['browser']),
        )
        super().__init__(holder)
        self.events = [
            SimpleNamespace(
                type=X.FocusIn, window=holder,
                mode=X.NotifyWhileGrabbed, detail=X.NotifyNonlinear,
            ),
            SimpleNamespace(
                type=X.FocusIn, window=holder,
                mode=X.NotifyUngrab, detail=X.NotifyAncestor,
            ),
        ]
        self.focus = holder.id
        self.panes = {'browser': Keyed(self, 51), 'vim': Keyed(self, 52)}
        self.quiet, self.loud = os.pipe()

    def fileno(self):
        """Answer as a connection that has nothing more to say."""
        return self.quiet

    def get_input_focus(self):
        """Say which window holds the keyboard."""
        return SimpleNamespace(focus=self.focus)

    def keysym_to_keycode(self, keysym):
        """Say which key sends this symbol, which here is the symbol itself."""
        return keysym

    def next_event(self):
        """Hand over the next event, moving the keyboard where it moved."""
        event = self.events.pop(0)
        if event.type == X.FocusIn and event.mode == X.NotifyWhileGrabbed:
            self.focus = self.page.id
        return event

    def pending_events(self):
        """Say how many events are still waiting."""
        return len(self.events)

    def ungrab_keyboard(self, when):
        """Give the keyboard back, as a reading does once it has read a key."""


class Pressing(Returning):
    """A stand in for the desktop as a reader presses alt and an arrow.

    The keyboard is on the page to begin with, as it is when a session opens.
    A key let through to the pane it was pressed in is remembered.
    """

    def __init__(self, *arrows):
        super().__init__()
        self.events = [
            SimpleNamespace(type=X.KeyPress, detail=arrow, time=0)
            for arrow in arrows
        ]
        self.focus = self.panes['browser'].id
        self.let_through = []
        self.pressed = None

    def allow_events(self, mode, when):
        """Let the key just handed over through to the pane it was pressed in."""
        assert mode == X.ReplayKeyboard, mode
        self.let_through.append(self.pressed)

    def next_event(self):
        """Hand over the next key."""
        event = super().next_event()
        self.pressed = event.detail
        return event


class Pane:
    """A stand in for a window, which says how big it is and remembers what it was asked.

    It answers geometry in the pixels a real window would, and it is never
    asked for anything else by the layout, which is all that is tested here. A
    pane whose program has closed it refuses to answer at all, the way the X
    server refuses a question about a window that has gone.
    """

    def __init__(self, x, y, width, height, gone=False):
        self.asked = []
        self.gone = gone
        self.here = SimpleNamespace(x=x, y=y, width=width, height=height)

    def configure(self, **wanted):
        """Remember a request rather than making one."""
        self.asked.append(wanted)

    def get_geometry(self):
        """Say where this window is and how big it is, or refuse where it has gone."""
        if self.gone:
            raise error.BadDrawable.__new__(error.BadDrawable)
        return self.here

    def grab_pointer(self, *asked):
        """Take the pointer, as the strip does for as long as a drag lasts."""


class Screened(Display):
    """A stand in for the desktop with a colour to paint a pane's ground with."""

    def screen(self):
        """Answer for the screen, which is asked what its white is."""
        return SimpleNamespace(white_pixel=0xFFFFFF)


class Taken:
    """A stand in for another program's window, on its way into the container.

    It answers what taking a window in asks of it, and remembers what it was
    asked in the order it was asked, since the order is half of what taking a
    window in has to get right.
    """

    def __init__(self):
        self.asked = []
        self.id = 7

    def change_attributes(self, **wanted):
        """Take the ground the pane is painted on until its program draws again."""
        self.asked.append('attributes')

    def change_save_set(self, mode):
        """Take the reading's word that this window is to outlive the reading."""
        self.asked.append(('save set', mode))

    def configure(self, **wanted):
        """Take a request for the size and place of the pane."""
        self.asked.append('configure')

    def get_geometry(self):
        """Say how deep the window draws, which is what its white is worked out from."""
        return SimpleNamespace(x=0, y=0, width=800, height=600, depth=24)

    def grab_button(self, *asked):
        """Take a click the session wants to see before the pane does."""
        self.asked.append('grab')

    def map(self):
        """Put the window up where it now is."""
        self.asked.append('map')

    def reparent(self, container, x, y):
        """Take the window into the container."""
        self.asked.append('reparent')


@contextmanager
def a_split_of(share):
    """Hold the seam at this share of the window for as long as the test runs.

    Where a drag leaves the seam is stored under the document it was dragged on,
    for the next reading of that document to open at, and a test is not a
    reading: it says where the seam started, keeps its own dragging out of the
    stored settings, and puts both back afterwards.
    """
    was, stored = window.browser_share, window.save_split
    window.browser_share = share
    window.save_split = lambda document, left: None
    try:
        yield
    finally:
        window.browser_share = was
        window.save_split = stored


def brought_forward(listed):
    """Bring a reading forward on a one window desktop, and return what moved.

    What comes back is every window the desktop was asked to put in front.
    """
    desktop = Desktop(listed)
    was = window.x_display
    window.x_display = lambda: desktop
    try:
        window.bring_forward(READING_PID)
    finally:
        window.x_display = was
    assert desktop.closed, 'the reading left its connection to the desktop open'
    return [
        message.window for message in desktop.sent
        if desktop.named(message.client_type) == '_NET_ACTIVE_WINDOW'
    ]


def held(reading, vim, ending=None):
    """Run one session's wait on a thread of its own, and return the thread.

    The session is given no desktop and no windows, so all it does is watch the
    wish and vim. It is a daemon, since a test that leaves it stuck must fail
    rather than hang the run.

    The flag saying the whole reading is to end is the test's to hold where the
    test cares what the session left it at, and the session's own otherwise.
    """
    thread = threading.Thread(
        target=window.hold,
        args=(None, None, {}, None, vim, reading, ending or threading.Event()),
        daemon=True,
    )
    thread.start()
    return thread


def opening_session():
    """Return a reading with vim up, a stand in for vim, and a way to put both away.

    The reading is one whose session has just started: vim is up and the page
    has been told so. What the wish says is the test's to set.
    """
    tree = tempfile.mkdtemp(prefix='mdeus-test-window-')
    document = Path(tree) / 'doc.md'
    document.write_text('# A document\n', encoding='utf-8')
    reading = server.Reading(document, SERVERNAME, editable=True)
    reading.editing = True
    vim = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])

    def stop():
        vim.kill()
        vim.wait()
        shutil.rmtree(tree, ignore_errors=True)

    return reading, vim, stop


def seam(at, height):
    """Return stand ins for the two windows the seam is shown and dragged by.

    The line down the join and the strip laid over it, in the places a layout
    would have left them, since a layout that touches either of them is a layout
    that has decided to move the seam.
    """
    return {'grab': Pane(at - 3, 0, 6, height), 'line': Pane(at - 1, 0, 1, height)}


def test_a_vim_pane_as_wide_as_the_window_leaves_the_panes_where_they_are():
    """A vim wider than the window it sits in is not answered with an impossible width.

    The two panes are put edge to edge by giving the browser whatever vim
    rounded off its own width, and vim answers a size of its own after the fact,
    so for a moment while a session is opening vim is the size of a pane in a
    window that has not been given its own size yet. What is left of the window
    beside vim is then nothing, or less than nothing, and a window cannot be
    that wide.

    A reading that asks anyway does not draw it wrong, it ends: the request
    cannot even be put together, so the whole reading comes down with a
    traceback and the page is left standing on the desktop with nothing behind
    it. Pressing the toggle twice quickly is enough to reach it. Nothing is laid
    out on such a turn, and the window settling on its own size lays it out
    again a moment later.
    """
    container = Pane(0, 0, 800, 600)
    panes = {'browser': Pane(0, 0, 352, 600), 'vim': Pane(352, 0, 900, 600)}
    divider = seam(352, 600)
    window.meet(Display(), container, panes, divider)
    for name, pane in dict(panes, **divider).items():
        assert pane.asked == [], (name, pane.asked)


def test_a_page_that_filled_the_screen_is_handed_back_filling_it():
    """A page taken in maximised comes back up maximised, in one movement.

    The desktop forgets a window is maximised the moment a session takes that
    window off it, and there is no putting the state back by pixels. A page
    handed back at the size it happened to be looks right and is not: its
    maximise button no longer reads as pressed, so the next press of it shrinks
    the window rather than restoring it, and the reading no longer opens the way
    it did.

    So the window is told what it is before it is put up, rather than asked
    afterwards. The desktop reads that as it takes charge of the window, and the
    page arrives filling the screen. Told afterwards, it would arrive at its old
    size and be maximised a moment later, which the reader watches happen: the
    page comes back, stands there, and jumps.

    A page that was an ordinary window is left as one and put where it stood,
    since asking for that one to fill the screen would be the session growing a
    window nobody grew.
    """
    for full in (True, False):
        page = Handed(SERVERNAME)
        desktop = Desktop(page)
        state = desktop.intern_atom('_NET_WM_STATE')
        filling = (desktop.intern_atom('_NET_WM_STATE_MAXIMIZED_HORZ'),
                   desktop.intern_atom('_NET_WM_STATE_MAXIMIZED_VERT'))
        if full:
            page.full = list(filling)
        assert window.maximised(desktop, page) == full, full
        window.hand_back(desktop, None, page, (10, 20, 800, 600), full)
        assert page.told == ([('property', state, filling)] if full else []) + [('up',)], (
            full, page.told)
        asked = [desktop.named(message.client_type) for message in desktop.sent]
        assert asked == ([] if full else ['_NET_MOVERESIZE_WINDOW']), (full, asked)


def test_a_pane_taken_in_is_handed_back_to_the_desktop_if_the_reading_dies():
    """A window taken into the container is put in the X server's save set.

    Both panes belong to other programs and neither window is the reading's to
    destroy. A window inside another program's window goes when that program
    does, so a reading killed outright, or one that falls over, would take the
    browser's window and the vim beside it with it, and whatever is unwritten in
    that vim with them. That is the one promise a session makes: nothing is
    taken away from under unsaved work.

    A window in the save set is handed back out to the desktop instead, where it
    stands as an ordinary window of its own, which is what the browser and vim
    both survive the reading by.
    """
    taken = Taken()
    window.put_in(Screened(), None, taken, (0, 0, 800, 600))
    assert ('save set', X.SetModeInsert) in taken.asked, taken.asked
    order = [what for what in taken.asked if what in ('reparent', 'map')]
    kept = taken.asked.index(('save set', X.SetModeInsert))
    assert order == ['reparent', 'map'], taken.asked
    assert kept > taken.asked.index('reparent'), taken.asked


def test_a_pane_that_has_gone_does_not_take_the_reading_with_it():
    """A layout asked for a window that has closed since is dropped, not fatal.

    Both panes belong to other programs, and the layout is asked for by an
    event that was already waiting when one of them went. Quitting vim does
    exactly that: vim's window goes, and the last thing it did on its way out
    was ask the reading to lay the panes out again.

    A question the X server refuses is refused where it was asked, so nothing
    catches it on the reading's behalf. Left alone it ends the whole reading,
    and the page is left standing on the desktop with nothing behind it: no
    vim, no toggle that does anything, and no way back but opening the document
    again.
    """
    container = Pane(0, 0, 1280, 800)
    for closed in ('browser', 'vim'):
        panes = {'browser': Pane(0, 0, 563, 800), 'vim': Pane(563, 0, 717, 800)}
        panes[closed].gone = True
        divider = seam(563, 800)
        window.meet(Display(), container, panes, divider)
        for name, pane in dict(panes, **divider).items():
            assert pane.asked == [], (closed, name, pane.asked)


def test_a_drag_lays_the_panes_out_where_the_pointer_ended_and_nowhere_else():
    """A drag answers where the pointer is now, not every place it has been.

    A pointer says where it is far oftener than a browser and a vim can be
    resized to answer it, so the moves pile up while the panes are still
    answering the first of them. A reading that takes them one at a time lays
    the panes out for every place the pointer passed through, each layout being
    two other programs asked to redraw a whole window, and the seam falls
    further behind the hand the harder it is dragged. The reader drags a little
    and waits for the reading to catch up.

    Only the last of them says anything about where the seam is wanted, so the
    rest are read and dropped, and the panes are laid out once.
    """
    container = Pane(0, 0, 1000, 600)
    panes = {'browser': Pane(0, 0, 500, 600), 'vim': Pane(500, 0, 500, 600)}
    divider = seam(500, 600)
    moves = [SimpleNamespace(type=X.MotionNotify, root_x=x) for x in range(501, 701)]
    d = Dragging(moves + [SimpleNamespace(type=X.ButtonRelease)])
    reading = SimpleNamespace(current='doc.md')
    with a_split_of(0.5):
        window.drag(d, container, panes, divider, SimpleNamespace(time=0), reading)
    assert panes['vim'].asked == [{'x': 700, 'y': 0, 'width': 300, 'height': 600}], (
        panes['vim'].asked
    )
    assert panes['browser'].asked == [{'x': 0, 'y': 0, 'width': 700, 'height': 600}], (
        panes['browser'].asked
    )


def test_a_drag_puts_the_panes_edge_to_edge_once_however_often_they_answer():
    """The panes saying how big they settled on are answered together, not each in turn.

    One layout tells four windows where to go and hears back from every one of
    them, and each of those answers arriving on its own would be another round
    of asking both panes their size and moving them to meet. That is the same
    work done four times over for one move of the seam.
    """
    container = Pane(0, 0, 1000, 600)
    panes = {'browser': Pane(0, 0, 500, 600), 'vim': Pane(500, 0, 495, 600)}
    divider = seam(500, 600)
    settled = [SimpleNamespace(type=X.ConfigureNotify) for _ in range(4)]
    d = Dragging(settled + [SimpleNamespace(type=X.ButtonRelease)])
    reading = SimpleNamespace(current='doc.md')
    with a_split_of(0.5):
        window.drag(d, container, panes, divider, SimpleNamespace(time=0), reading)
    assert panes['vim'].asked == [{'x': 505}], panes['vim'].asked
    assert panes['browser'].asked == [{'width': 505}], panes['browser'].asked


def test_a_second_press_asks_a_vim_that_refused_the_first():
    """A vim that refused one press is asked again by the next.

    vim refuses to go while anything in it is unwritten, and it has heard the
    asking when it refuses, which is what tells a session to stop asking. The
    reader then writes their work and presses the box again, meaning exactly
    what they meant the first time.

    A session that took the first press as the whole of the asking leaves them
    with a box that does nothing at all from then on, and a reading that will
    only close by quitting vim by hand.
    """
    reading, vim, stop = opening_session()
    asked = []
    was = vimlink.quit_vim

    def refuses(name):
        """Stand in for a vim that hears both asks and goes on the second."""
        asked.append(name)
        if len(asked) > 1:
            vim.terminate()
        return True

    vimlink.quit_vim = refuses
    try:
        reading.wanted = False
        session = held(reading, vim)
        time.sleep(WATCH_FOR)
        assert asked == [SERVERNAME], asked
        assert session.is_alive(), 'the session let go of a vim that refused'
        reading.ask(False)
        session.join(ENDS_WITHIN)
        assert asked == [SERVERNAME, SERVERNAME], asked
        assert not session.is_alive(), 'the second press was thrown away'
    finally:
        vimlink.quit_vim = was
        stop()


def test_a_vim_that_goes_when_asked_is_asked_and_nothing_more():
    """The press that closes vim tells vim to go and waits for nothing.

    Telling vim something and asking vim something cost quite different
    amounts. A word sent to a vim costs the moment it takes to start the client
    that carries it. A question waits for vim to answer, and the client that
    carries it looks for the answer twice a second, so it nearly always sleeps
    through a whole turn of its own clock before noticing: half a second, on any
    machine, for a question whose answer took no time at all to arrive.

    So the press that ends a session says its piece and stops there. Whether vim
    heard is worth a question, but only where the answer changes what happens
    next, and it does not when vim has gone. That is the press the reader is
    waiting on, and it now costs what one word costs.
    """
    reading, vim, stop = opening_session()
    said, questions = [], []
    was_quit, was_unwritten = vimlink.quit_vim, vimlink.unwritten

    def goes(name):
        """Stand in for a vim that hears the word and goes."""
        said.append(name)
        vim.terminate()
        return True

    vimlink.quit_vim = goes
    vimlink.unwritten = lambda name: questions.append(name) or True
    try:
        reading.wanted = False
        session = held(reading, vim)
        session.join(ENDS_WITHIN)
        assert not session.is_alive(), 'the session outlived the vim holding it'
        assert said == [SERVERNAME], said
        assert questions == [], questions
    finally:
        vimlink.quit_vim, vimlink.unwritten = was_quit, was_unwritten
        stop()


def test_a_stop_asked_for_while_the_session_opens_is_still_honoured():
    """A press that lands before the session is holding still takes vim away.

    A session takes a moment to open, and the page is told vim is up as soon as
    vim is started rather than once the window is drawn, so a reader pressing
    the toggle again straight away asks for vim to go while the session is still
    opening. That asking has to survive the moment it lands in.

    A session that reads the wish as it stands and then waits for it to move
    misses this one, since it moved before the session ever looked. What that
    costs is not one press but every press after it: the page asks for the
    opposite of what the reading says it is doing, the reading goes on saying it
    is editing, so every press asks for the same thing again and nothing moves.
    The reader is left with a vim the toggle cannot close.
    """
    reading, vim, stop = opening_session()
    asked = []
    was = vimlink.quit_vim
    vimlink.quit_vim = lambda name: (asked.append(name), vim.terminate())
    try:
        reading.wanted = False
        session = held(reading, vim)
        session.join(ENDS_WITHIN)
        assert asked == [SERVERNAME], asked
        assert not session.is_alive(), 'the session went on holding a vim nobody wants'
    finally:
        vimlink.quit_vim = was
        stop()


def test_a_vim_that_heard_nothing_is_asked_again():
    """An ask that never reached vim is made again, so a press is not lost.

    A vim waiting to be answered hears nothing until it has been, and what puts a
    question up is the document being written by another program: vim asks whether
    to load it and takes the next key as the answer. A press meant to end the
    reading lands in the middle of that and goes nowhere. Such a vim answers
    nothing either, so what it has unwritten cannot be seen while the question
    stands.

    A session that asks once has thrown that press away, and what the reader is
    left with is a reading that will not close however often they press, with no
    reason given for it.
    """
    reading, vim, stop = opening_session()
    told, asked = [], []
    was_quit, was_unwritten = vimlink.quit_vim, vimlink.unwritten

    def deaf(name):
        """Stand in for a vim that takes the word once it has stopped asking."""
        told.append(name)
        if len(told) > 1:
            vim.terminate()
        return True

    def answering(name):
        """Stand in for the question, which says nothing while it stands."""
        asked.append(name)
        return None

    vimlink.quit_vim = deaf
    vimlink.unwritten = answering
    try:
        reading.wanted = False
        session = held(reading, vim)
        session.join(ENDS_WITHIN * 2)
        assert told == [SERVERNAME, SERVERNAME], told
        assert not session.is_alive(), 'the session held a vim that heard nothing'
    finally:
        vimlink.quit_vim, vimlink.unwritten = was_quit, was_unwritten
        stop()


def test_a_vim_that_kept_the_word_and_stayed_is_told_again():
    """A vim still standing with nothing unwritten never had the word.

    vim goes when it is told to and has nothing unwritten, so one that is told
    and stays with nothing unwritten was never told: the word was dropped
    somewhere between the two. That is why what vim has unwritten is the one
    question asked. Reading how vim looks instead cannot tell a word that was
    refused from a word that never arrived, and a session that takes the second
    for the first waits for a vim nobody is asking any more. The reader is left
    with a session that will not close and a page that cannot end the reading
    either, since a reading it believes vim is holding is one the page has no
    say over.
    """
    reading, vim, stop = opening_session()
    told = []
    was_quit, was_unwritten = vimlink.quit_vim, vimlink.unwritten

    def dropped(name):
        """Stand in for a vim the first word never reached."""
        told.append(name)
        if len(told) > 1:
            vim.terminate()
        return True

    vimlink.quit_vim = dropped
    vimlink.unwritten = lambda name: False
    try:
        reading.wanted = False
        session = held(reading, vim)
        session.join(ENDS_WITHIN * 2)
        assert told == [SERVERNAME, SERVERNAME], told
        assert not session.is_alive(), 'the session held a vim that never had the word'
    finally:
        vimlink.quit_vim, vimlink.unwritten = was_quit, was_unwritten
        stop()


def test_a_reading_ending_takes_away_a_vim_with_nothing_to_lose():
    """A reading being ended is not held up by a vim that has nothing unwritten.

    A reading ends by ctrl-c, by the window's close button or by its page being
    closed, and by then there is no page left to press the box in again. A vim
    that has been told twice and has nothing unwritten either cannot hear or
    will not answer, and nothing of the reader's is lost by taking it away, so
    it is ended outright and the reading ends with it.

    Twice rather than once, because the first word is the one that can be
    dropped on the way, and a vim that has since heard it is already going.
    """
    reading, vim, stop = opening_session()
    told = []
    ending = threading.Event()
    was_quit, was_unwritten = vimlink.quit_vim, vimlink.unwritten
    vimlink.quit_vim = lambda name: told.append(name) or True
    vimlink.unwritten = lambda name: False
    try:
        ending.set()
        session = held(reading, vim, ending)
        session.join(ENDS_WITHIN * 2)
        assert not session.is_alive(), 'the session held a vim nothing was lost by'
        assert vim.poll() is not None, 'the vim was left running behind the reading'
        assert told == [SERVERNAME, SERVERNAME], told
    finally:
        vimlink.quit_vim, vimlink.unwritten = was_quit, was_unwritten
        stop()


def test_a_reading_ending_asks_again_until_the_work_is_written():
    """A vim that refuses a reading's ending over its work is asked again after.

    The page's window is gone by the time vim is asked, so the press that would
    ask again cannot come from it. A reading that asked once would sit there for
    as long as vim did, ended in all but name, with nothing the reader could do
    about it from the reading's side. So a reading that is ending goes on asking
    what vim has unwritten, and says the word again the moment the answer is
    nothing.

    Only the question is repeated. Telling a vim that is refusing would put its
    own message up once a second under the hands of somebody saving their work.
    """
    reading, vim, stop = opening_session()
    told, asked = [], []
    ending = threading.Event()
    was_quit, was_unwritten = vimlink.quit_vim, vimlink.unwritten
    vimlink.quit_vim = lambda name: told.append(name) or True

    def saving(name):
        """Stand in for a vim holding work until the reader writes it."""
        asked.append(name)
        return len(asked) < 3

    vimlink.unwritten = saving
    try:
        ending.set()
        session = held(reading, vim, ending)
        session.join(ENDS_WITHIN * 3)
        assert not session.is_alive(), 'the session waited on a press that cannot come'
        assert told == [SERVERNAME, SERVERNAME], told
    finally:
        vimlink.quit_vim, vimlink.unwritten = was_quit, was_unwritten
        stop()


def test_a_vim_that_says_nothing_of_its_work_is_left_where_it_stands():
    """A vim whose unwritten work cannot be seen is never taken away.

    A vim answers nothing where it has a question up, where it is held up in
    something long, and where it has gone. What it has unwritten cannot be read
    off any of those, and a reading that guessed would be a reading that throws
    away work on the guess. So it is told again and left standing, however long
    the reading has been ending.
    """
    reading, vim, stop = opening_session()
    told = []
    ending = threading.Event()
    was_quit, was_unwritten = vimlink.quit_vim, vimlink.unwritten
    vimlink.quit_vim = lambda name: told.append(name) or True
    vimlink.unwritten = lambda name: None
    try:
        ending.set()
        session = held(reading, vim, ending)
        time.sleep(ENDS_WITHIN * 2)
        assert session.is_alive(), 'a vim of unknown work was taken away'
        assert vim.poll() is None, 'a vim of unknown work was ended'
        assert len(told) > 1, told
    finally:
        vimlink.quit_vim, vimlink.unwritten = was_quit, was_unwritten
        stop()


def test_a_reading_ended_in_the_terminal_takes_its_page_with_it():
    """Ctrl-c on a reading that is only the page closes the page's window too.

    The window is the browser's and not the reading's, so nothing about the
    command ending asks it to go, and a reading that does not ask leaves a
    window standing on the desktop with nothing behind it: the document as it
    was last drawn, no redraw and no Edit, and no way to tell it apart from a
    reading still running.

    The asking is the one a close button makes, since the window belongs to a
    browser that may have other windows open and ending the process behind it
    would take those with it.
    """
    page = Page(SERVERNAME)
    desktop = Desktop(page)
    was = window.x_display
    window.x_display = lambda: desktop
    try:
        window.stop_page(SERVERNAME)
    finally:
        window.x_display = was
    assert len(page.asked) == 1, page.asked
    message = page.asked[0]
    assert desktop.named(message.client_type) == 'WM_PROTOCOLS', message.client_type
    wanted = desktop.named(message.data[1][0])
    assert wanted == 'WM_DELETE_WINDOW', wanted
    assert desktop.closed, 'the reading left its connection to the desktop open'


def test_a_page_opened_again_is_brought_to_the_front():
    """A document opened again brings the page already showing it forward.

    The page's window is the browser's, so it is known by the reading's name
    in it rather than by the process that put it up. It is asked in front of
    everything, minimised or buried as it may be, and no second window opens.
    """
    page = Listed(
        ('mdeus', f'127.0.0.1__8766_{server.reading_name(READING_PID)}'),
        BROWSER_PID,
    )
    assert brought_forward(page) == [page]


def test_a_reading_being_edited_opened_again_is_brought_to_the_front():
    """A document opened again while vim is up brings its window forward.

    The page is inside the reading's own window then, and off the desktop's
    list, so the window found is the one the reading made, known by the
    process that made it.
    """
    container = Listed(('mdeus', 'Mdeus'), READING_PID)
    assert brought_forward(container) == [container]


def test_a_reading_in_a_tab_opened_again_moves_no_window():
    """A document open in a tab brings nothing forward, owning no window.

    The window the tab is in is named after the browser and was put up by it,
    so nothing on the desktop answers to the reading, and a window that is not
    the reading's is never pulled in front by it.
    """
    browser = Listed(('google-chrome', 'Google-chrome'), BROWSER_PID)
    assert brought_forward(browser) == []


def test_vim_is_told_to_go_once_however_long_it_refuses():
    """A vim with unsaved work is told once, asked once, and then left alone.

    vim refuses to quit while anything in it is unwritten, and the session goes
    on holding until it agrees. A vim that says it has unwritten work has heard
    and is refusing on that, which is what tells the session to leave it alone:
    telling it again on every turn would be four vim client commands a second
    for as long as the reader takes to save.

    What it has unwritten is the one question the session asks, and it asks it
    once. Asking costs half a second every time, so a session that went on
    asking would spend the reader's machine on finding out the same thing over
    and over while they saved their work.
    """
    reading, vim, stop = opening_session()
    told, asked = [], []
    was_quit, was_unwritten = vimlink.quit_vim, vimlink.unwritten
    vimlink.quit_vim = lambda name: told.append(name) or True
    vimlink.unwritten = lambda name: asked.append(name) or True
    try:
        reading.wanted = False
        session = held(reading, vim)
        time.sleep(WATCH_FOR * 2)
        assert told == [SERVERNAME], told
        assert asked == [SERVERNAME], asked
        assert session.is_alive(), 'the session let go of a vim that never agreed to go'
        vim.terminate()
        session.join(ENDS_WITHIN)
        assert not session.is_alive(), 'the session outlived the vim holding it'
        assert told == [SERVERNAME] and asked == [SERVERNAME], (told, asked)
    finally:
        vimlink.quit_vim, vimlink.unwritten = was_quit, was_unwritten
        stop()


def test_vim_leaving_on_a_write_and_quit_takes_the_reading_with_it():
    """A vim that said goodbye on its way out ends the reading, and one that did not does not.

    Both look the same from here: a process that has stopped. The reader means
    quite different things by them, though, and the reading has one page's
    window to close or to hand back on the strength of which it was. So vim says
    which before it goes, and the session reads that once vim has gone.

    A session that never looked would send every reader who typed a write and
    quit back to a page they had finished with, and one that read it the other
    way round would take the whole reading away from a reader who only wanted
    vim gone.
    """
    for said, wanted in ((False, False), (True, True)):
        reading, vim, stop = opening_session()
        ending = threading.Event()
        try:
            reading.ends = said
            session = held(reading, vim, ending)
            vim.terminate()
            session.join(ENDS_WITHIN)
            assert not session.is_alive(), 'the session outlived the vim holding it'
            assert ending.is_set() == wanted, (said, ending.is_set())
        finally:
            stop()


def test_the_panel_names_a_page_by_its_file_and_follows_it_from_link_to_link():
    """The page's own window is on the panel by its file name alone.

    The browser names the window after the page's title, which is the full path
    of the document, and a window list wide enough for a full path is wider
    than a panel has room for. The panel reads a window's icon name first, and
    a browser writes none, so the reading writes the file name there itself and
    leaves the title bar to the browser.

    It writes it again each time the page follows a link to another document,
    and writes nothing while the page is still loading and is named after its
    address, which names no document. What the reading writes comes back to it
    as a change to the window, and it is not answered, or the reading would
    write the same name for ever.
    """
    start = '/home/reader/docs/start.md'
    other = '/home/reader/docs/notes/other.md'
    desktop = Renaming([f'{server.HOST}:8766/{SERVERNAME}', start, other])
    page = desktop.page
    window.follow_name(desktop, page)
    assert page.panel == ['start.md', 'other.md'], page.panel
    assert page.names['WM_ICON_NAME'] == 'other.md', page.names
    assert page.names['_NET_WM_NAME'] == other, page.names
    assert not page.written & {'WM_NAME', '_NET_WM_NAME'}, page.written


def test_the_panel_names_a_page_under_a_link_by_its_last_two_parts():
    """A page that goes under a link is on the panel by its last two parts.

    The last part of a pull request's link is a bare number, which says
    nothing on a panel, so the part before it is kept as well.
    """
    link = 'https://github.com/org/repo/pull/12'
    desktop = Renaming([f'{server.HOST}:8766/{SERVERNAME}', link])
    page = desktop.page
    window.follow_name(desktop, page)
    assert page.panel == ['pull/12'], page.panel


def test_an_editing_reading_is_named_by_its_file_on_the_panel_alone():
    """While vim is up, the title bar carries the full path, the panel the file.

    The window an editing session is drawn in is the reading's own, and it
    takes its names from the page inside it. The title bar has room for the
    full path, and keeps it, so two documents of the same name in different
    folders still read apart there. The panel has room for little more than a
    file name, so it is given that alone, under both the modern name and the
    old one.
    """
    desktop = Desktop(None)
    path = '/home/reader/docs/notes/other.md'
    page = Named(desktop, path)
    container = Named(desktop)
    window.follow_title(desktop, container, page)
    names = container.names
    assert names['_NET_WM_NAME'] == names['WM_NAME'] == path, names
    panel = names['_NET_WM_ICON_NAME'], names['WM_ICON_NAME']
    assert panel == ('other.md', 'other.md'), names


def test_a_document_named_in_greek_names_its_window_like_any_other():
    """A file name outside Latin-1 is on the title bar and the panel as itself.

    The old names were written as Latin-1, which has no Greek letters and
    refuses them outright, so a reading of a document named in Greek could not
    be named at all. They are written as UTF-8 instead, which is what the
    browser writes its own in.
    """
    path = '/home/reader/σημειώσεις/αρχή.md'
    desktop = Desktop(None)
    container = Named(desktop)
    window.follow_title(desktop, container, Named(desktop, path))
    names = container.names
    assert names['_NET_WM_NAME'] == names['WM_NAME'] == path, names
    panel = names['_NET_WM_ICON_NAME'], names['WM_ICON_NAME']
    assert panel == ('αρχή.md', 'αρχή.md'), names
    renaming = Renaming([path])
    window.follow_name(renaming, renaming.page)
    assert renaming.page.panel == ['αρχή.md'], renaming.page.panel


def hold_session(desktop, crossing=False):
    """Run a session for one turn, which takes every event its desktop has.

    Crossing is the page asking for the keyboard to go to vim, before any of
    the events.
    """
    reading = SimpleNamespace(
        asks=0, crossing=crossing, ends=False, heard=desktop.quiet, wanted=True
    )
    turns = iter([None])
    vim = SimpleNamespace(poll=lambda: next(turns, 0), stdout=desktop.quiet)
    try:
        window.hold(
            desktop, desktop.page, desktop.panes, None, vim, reading,
            threading.Event(),
        )
    finally:
        os.close(desktop.quiet)
        os.close(desktop.loud)


def test_a_page_with_nothing_to_go_forward_to_hands_the_keyboard_to_vim():
    """The page asking to cross puts the keyboard on vim."""
    desktop = Pressing()
    hold_session(desktop, crossing=True)
    assert desktop.focus == desktop.panes['vim'].id, desktop.focus


def test_a_reading_come_back_to_by_alt_and_tab_types_where_it_was_left():
    """Alt and tab back to a reading puts the keyboard on the pane it left.

    The desktop puts the keyboard on the reading's window as a whole, and the
    reading hands it to a pane. Only a click used to be answered, and a click
    names its pane by where the pointer is. Alt and tab names none, and the
    reading left the keyboard on the window as a whole, where every key goes
    to whichever pane the pointer happens to rest on. A reader who left vim
    came back typing into the page.
    """
    desktop = Returning()
    hold_session(desktop, crossing=True)
    assert desktop.focus == desktop.panes['vim'].id, desktop.focus


def test_alt_and_an_arrow_on_the_page_is_left_to_the_page():
    """Alt and an arrow pressed on the page goes back or forward there."""
    desktop = Pressing(XK.XK_Left, XK.XK_Right)
    hold_session(desktop)
    assert desktop.let_through == [XK.XK_Left, XK.XK_Right], desktop.let_through
    assert desktop.focus == desktop.panes['browser'].id, desktop.focus


def test_alt_and_the_left_arrow_in_vim_moves_the_keyboard_to_the_page():
    """Alt and the left arrow pressed in vim is the way back to the page."""
    desktop = Pressing(XK.XK_Left)
    hold_session(desktop, crossing=True)
    assert desktop.let_through == [], desktop.let_through
    assert desktop.focus == desktop.panes['browser'].id, desktop.focus


if __name__ == '__main__':
    tests = sorted(k for k in dict(globals()) if k.startswith('test_'))
    failed = 0
    for name in tests:
        try:
            globals()[name]()
            print(f'pass  {name}')
        except AssertionError as e:
            failed += 1
            print(f'FAIL  {name}\n        {e}')
    for _ in range(50):
        if threading.active_count() == 1:
            break
        time.sleep(0.02)
    if threading.active_count() != 1:
        failed += 1
        print(f'FAIL  {threading.active_count() - 1} threads were left running')
    print(f'\n{len(tests)} tests, {failed} failed')
    sys.exit(1 if failed else 0)
