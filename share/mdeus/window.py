"""
One editing session: the window both halves of a reading are drawn in.

A reading that is editing is two programs, a browser and gvim, and the desktop
would ordinarily give each of them a window of its own. This makes one window
and puts both inside it, so that the reading is one entry on the panel, is
moved as one, resized as one and closed as one.

An editing session begins in the middle of a reading rather than at the start
of one. The page is usually already open in a window of its own when the Edit
box is ticked, so that window is taken in where it stands, and a session opened
with --edit is the same work in the other order: the container is made first
and the page asked for after it, so nothing of the reading is seen half drawn.
Either way the session ends by putting the container away again, and the page's
window is either handed back to the desktop or asked to close, according to
whether the reading is going back to viewing or ending altogether.

Most of what a session used to cost was gvim starting, so gvim is started
before the session rather than inside it. Once the page says it has drawn the
document, warm() makes a container without putting it up and starts a gvim
straight into it, where nobody can see either. Ticking the box then puts that
container up with vim already in it, and only the page's own window is left to
fetch. A reading with no container to hide a vim in warms none, and opens vim
the long way when it is asked to.

The two windows come in by different roads, because only one of them is the
reading's own. The page's belongs to a browser, and the window manager is
holding it: reparenting a window the manager is still managing loses a race,
since the manager sees its client leave the frame it drew, runs the same tidying
up it runs for a window that has gone, and that tidying up hands the client back
to the root window. So the page's window is withdrawn first, in the way the
ICCCM asks for, and reparented only once the manager has let go of it. Handing
it back at the end is the same journey the other way, and there the map is what
asks the manager to take charge again. vim's window needs none of that: the
reading starts vim itself and asks it, with --echo-wid, to name the window it is
about to put up, so the window is taken in while it is still unmapped and the
manager has never heard of it. That is also what keeps a warmed vim out of
sight, since a window the manager never saw is a window that never flashed over
the page.

Nothing manages the two windows once they are inside, and the work a window
manager would have done falls here. The panes are laid out again whenever the
container is resized, the seam between them is dragged with the pointer, and
the keyboard is handed from one pane to the other on a click, which is how the
desktop is set to hand it between windows, or on alt and an arrow, which is the
way across for a reader who has not reached for the pointer. On the page those
keys go back and forward first, as they do in a browser. The title is the
same sort of work: the desktop can see none of the panes, so the reading takes
the page's own title for its own, and following a link in the browser renames
the window on the panel with it.

Without python3-xlib there is no container to be made, so vim opens as an
ordinary window of its own beside the page. It says so and carries on.
"""

import os
import select
import subprocess
import sys
import threading
import time
import webbrowser

import vimlink
from browser import app_command, browser_path
from server import HOST, NAME, icon_path, reading_name
from state import DEFAULT_SPLIT, MAX_SPLIT, MIN_SPLIT, load_split, save_split

try:
    from PIL import Image
except ImportError:
    Image = None

try:
    from Xlib import X, XK, Xatom, Xutil, display, error, protocol
except ImportError:
    X = XK = Xatom = Xutil = display = error = protocol = None

ASK_AGAIN = 1
BROWSER_STOP = 5
DIVIDER = 6
DIVIDER_CURSOR = 108
DIVIDER_LINE = 0xDCDCDC
DRAIN = 1024
FILLING = ('_NET_WM_STATE_MAXIMIZED_HORZ', '_NET_WM_STATE_MAXIMIZED_VERT')
FROM_PAGER = 2
ICONS = tuple(icon_path(size) for size in (24, 128))
IN_A_TAB = (
    f'{NAME}: the page is in a tab rather than a window of its own, so vim opens\n'
    f'{" " * len(NAME)}  beside it wherever the desktop puts it'
)
MANAGE_WAIT = 5
MOVERESIZE = (1 << 8) | (1 << 9) | (1 << 10) | (1 << 11) | (1 << 12)
NAMED_STATE = '_NET_WM_STATE'
OPENS_FOCUSED = 'browser'
POLL = 0.25
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cursor.vim')
SETTLE_STILL = 0.01
SETTLE_TICK = 0.002
SETTLE_TRIES = 100
SETTLE_WAIT = 0.01
STATE_ADD = 1
STATE_FROM_APP = 1
TELLINGS = 2
UNPLACED = f'{NAME}: vim is in a window of its own, wherever the desktop put it'
WINDOW_WAIT = 15
WITHDRAW_WAIT = 5

browser_share = DEFAULT_SPLIT


class Waiting:
    """A vim already up, in a window nobody can see, waiting for the toggle.

    Pressing Edit used to start gvim and then wait the half second gvim takes to
    put a window together, which was most of what pressing Edit cost. So gvim is
    started earlier instead, once the page has drawn the document and the
    machine is free again, and put straight into a container that is made but
    never shown. Pressing Edit then has only the page's own window left to take
    in, and the container to put up with vim already inside it.

    It holds its own connection to the desktop, because the connection has to
    outlive the moment it was opened in and be the same one the session later
    draws with. A session handed one of these adopts all of it, connection and
    all, and closes the connection when it is done as it always did.
    """

    def __init__(self, d, container, vim, pane):
        self.container = container
        self.d = d
        self.vim = vim
        self.pane = pane

    def gone(self):
        """Say whether the vim that was waiting here has since gone."""
        return self.vim is None or self.vim.poll() is not None


def activate(d, window):
    """Ask the desktop to put a window in front, as its own window list would.

    Asked as the window list asks, because that is the asking a desktop always
    honours: a window minimised comes back, a window buried comes to the top,
    and the keyboard goes to it.
    """
    d.screen().root.send_event(
        protocol.event.ClientMessage(
            window=window,
            client_type=d.intern_atom('_NET_ACTIVE_WINDOW'),
            data=(32, [FROM_PAGER, X.CurrentTime, 0, 0, 0]),
        ),
        event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask,
    )
    d.sync()


def active_window(d):
    """Return the window the desktop has in front, or None where it does not say."""
    active = d.screen().root.get_full_property(
        d.intern_atom('_NET_ACTIVE_WINDOW'), Xatom.WINDOW
    )
    return active.value[0] if active and len(active.value) else None


def adopt(d, container, window, box):
    """Take a window off the window manager and put it in the container.

    This is the way in for a window the reading did not make and cannot ask
    anything of, which is the page's. The window manager is holding it, so it
    has to be prised loose before it can be moved. vim's own window skips the
    prising, since the reading starts vim itself and hears which window it is
    while the manager still knows nothing about it.
    """
    withdraw(d, window)
    put_in(d, container, window, box)


def bring_forward(pid):
    """Bring the reading one process is running to the front of the desktop.

    What comes forward is the window the reading has on the desktop: the
    page's own while it is only the page, and the window it is edited in while
    vim is up. A reading in a tab has no window of its own to find, and
    nothing is brought forward for it.
    """
    d = x_display()
    if d is None:
        return
    try:
        listed = client_list(d)
        found = (
            page_window(d, listed, reading_name(pid))
            or container_of(d, listed, pid)
        )
        if found is not None:
            activate(d, found)
    finally:
        d.close()


def browser_command(browser, url, box, origin):
    """Return the command that asks for the page in the window it is to fill.

    The asking itself is app_command()'s, and what is added here is where the
    window is going to end up. A running browser pays no attention to that and
    puts the window where it likes, since the window is its own; it counts only
    where the reading has to start a browser because none was running, and there
    it saves the window a visible jump on its way into the container.
    """
    command = app_command(browser, url)
    if box is not None:
        x, y, width, height = box
        command.append(f'--window-position={origin[0] + x},{origin[1] + y}')
        command.append(f'--window-size={width},{height}')
    return command


def client_list(d):
    """Return the windows the desktop says it is managing."""
    listed = d.screen().root.get_full_property(
        d.intern_atom('_NET_CLIENT_LIST'), Xatom.WINDOW
    )
    return list(listed.value) if listed else []


def close_page(d, window):
    """Ask the browser to take the page's window away, and wait until it has.

    The window is the browser's and not the reading's, since the reading borrowed
    a browser rather than starting one, so it is asked in the way the close
    button on a window asks. Ending the process behind it would take every other
    window in that browser with it, and destroying the window outright would
    take it away from under a browser still holding it.
    """
    window.send_event(protocol.event.ClientMessage(
        window=window, client_type=d.intern_atom('WM_PROTOCOLS'),
        data=(32, [d.intern_atom('WM_DELETE_WINDOW'), X.CurrentTime, 0, 0, 0]),
    ))
    d.sync()
    deadline = time.monotonic() + BROWSER_STOP
    while time.monotonic() < deadline:
        try:
            window.get_geometry()
        except Exception:
            return
        time.sleep(SETTLE_WAIT)


def container_of(d, listed, pid):
    """Return the window a reading is edited in, or nothing while it is not.

    It is the one window on the desktop's list that the reading's own process
    put up, and it carries that process's id from the moment it is made. The
    page's window carries the browser's, and the panes are not on the list.
    """
    for xid in listed:
        window = d.create_resource_object('window', xid)
        owner = window.get_full_property(
            d.intern_atom('_NET_WM_PID'), Xatom.CARDINAL
        )
        if owner and owner.value[0] == pid:
            return window
    return None


def cool(reading, waiting):
    """Put away a vim that was waiting and was never wanted.

    A reading that ends while vim is still waiting has a gvim and a window
    nobody ever saw, and both have to go with it or the command leaves them
    behind. vim is asked to quit in the ordinary way first, since there is
    nothing unwritten in a vim nobody has typed in and it will go; a vim that
    does not go within the moment is ended outright, because there is no reader
    left to tell about it.

    A session that took the waiting vim over calls this with nothing, since what
    it was given is its own to put away and it does that in release().
    """
    if waiting is None:
        return
    reading.waiting = False
    if not waiting.gone():
        vimlink.quit_vim(reading.servername)
        try:
            waiting.vim.wait(timeout=WITHDRAW_WAIT)
        except subprocess.TimeoutExpired:
            waiting.vim.kill()
    waiting.container.destroy()
    waiting.d.sync()
    waiting.d.close()


def divider_at(divider, seam, height):
    """Lay the line down the seam between the two panes, and the strip you drag it by.

    Both are put above the panes every time, since a pane mapped into the
    container after them would otherwise sit over them and hide the line and
    take the clicks meant for the strip.

    The strip is raised over everything and the line is put directly under it,
    rather than each being raised in turn. Asked the second way round they would
    never settle: raising either of them puts it over the other, so every layout
    would be a real change to the stack, every change would be another event
    saying so, and every event asks for the layout again. The reading would go
    round that for as long as it was up. This way says the same thing about
    where they belong and says it once, and a layout that asks for the order they
    are already in changes nothing and is answered by nothing.

    The line stands on the last column of the browser rather than the first of
    vim. The panes meet exactly and leave no column of their own for it, so it
    has to cover one of theirs, and the one it can have for nothing is the
    page's: every theme leaves a margin down that edge, and vim draws the
    document up to its own.
    """
    divider['grab'].configure(
        x=seam - DIVIDER // 2, y=0, width=DIVIDER, height=height,
        stack_mode=X.Above,
    )
    divider['line'].configure(
        x=seam - 1, y=0, width=1, height=height,
        sibling=divider['grab'], stack_mode=X.Below,
    )


def drag(d, container, panes, divider, press, reading):
    """Move the seam with the pointer until the button goes up.

    The pointer is grabbed for as long as the drag lasts, because the strip is
    dragged out from under the pointer on the very first move and would stop
    hearing about it otherwise.

    The panes are laid out again on every move rather than at the end, since a
    seam that arrives where the pointer left it says nothing about where it
    will land: vim settles on whole character columns, so the reading snaps to
    the nearest one and dragging is how you see which. Where it was left is
    stored under the document being read, so the next reading of that document
    opens at the same split.

    Everything already said is read before any of it is acted on, and only the
    last place the pointer named is laid out. A pointer says where it is far
    oftener than two other programs can be resized to answer it, so a reading
    that took them one at a time would spend the drag laying out places the
    pointer had long since left, and the harder the seam was dragged the
    further behind the hand it would fall. Dropping the places already left
    behind costs nothing, since a layout is the same work whether it is the
    only move or the last of a hundred.

    The panes answering with sizes of their own are gathered up the same way.
    One layout is four windows told where to go and four answers saying so, and
    each of those answers would otherwise be another round of putting the panes
    edge to edge. However many arrive together they are answered once, and not
    at all where a newer place has just been laid out, since that layout has
    already asked the panes for sizes they have yet to answer.
    """
    global browser_share
    divider['grab'].grab_pointer(
        False, X.PointerMotionMask | X.ButtonReleaseMask,
        X.GrabModeAsync, X.GrabModeAsync, X.NONE, X.NONE, press.time,
    )
    width = container.get_geometry().width
    edge = d.screen().root.translate_coords(container, 0, 0).x
    going = True
    try:
        while going:
            moved, settled, laid = None, False, False
            batch = [d.next_event()]
            while batch[-1].type != X.ButtonRelease and d.pending_events():
                batch.append(d.next_event())
            for event in batch:
                if event.type == X.ButtonRelease:
                    going = False
                    break
                if event.type == X.ConfigureNotify:
                    settled = True
                elif event.type == X.MotionNotify:
                    moved = event
            if moved is not None:
                here = (moved.root_x - edge) / width
                wanted = min(MAX_SPLIT, max(MIN_SPLIT, here))
                if round(wanted * width) != round(browser_share * width):
                    browser_share = wanted
                    layout(d, container, panes, divider)
                    laid = True
            if settled and not laid:
                meet(d, container, panes, divider)
    finally:
        d.ungrab_pointer(X.CurrentTime)
        d.sync()
    save_split(reading.current, browser_share)


def edit(reading, url, ending, opening=False, app_window=True, waiting=None):
    """Hold one editing session up, and say whether the reading is to end with it.

    The session makes the container, puts the page and gvim inside it, holds
    the reading up for as long as vim is there, and puts the container away
    again afterwards. It returns True where what ended it was somebody asking
    for the whole reading to end, and False where the reading is going back to
    viewing with the page alone.

    Three ways in and one way through. Pressing the Edit toggle usually arrives
    here with a vim already warmed and waiting, made by warm() once the page
    finished drawing, and then there is no vim to start and no container to
    make: the container is put up with vim already inside it, and only the
    page's own window is left to take in. Where nothing was warmed, the toggle
    arrives with the page's window on the desktop and vim yet to start. Asking
    for --edit arrives with no page yet, so the page is asked for as the session
    begins. All three funnel into the same work below.

    gvim is started before the container is made rather than after it. It takes
    half a second to name a window, the container takes a moment to be made and
    to settle, and neither waits on the other, so a session that does the two in
    turn opens more slowly for no gain. Where the panes are going to be is
    worked out from the work area the container is about to fill, which is a
    hint and no more: both windows are placed again for themselves once they are
    inside.

    The split is read here rather than at import, because it belongs to the
    document being read and import time knows of no document, and because a
    session may begin an hour into a reading and another reading of the same
    document may have moved the seam since.

    Where the page's window was standing before the session took it is noted on
    the way in, so that it can be put back exactly there on the way out. The
    container fills the work area, so a page read in a small window grows as it
    goes in, and it should shrink again as it comes out.

    A page asked for by --edit reaches the desktop for the first time as this
    session hands it back, so that is when its name on the panel starts to be
    kept. A page opened the plain way has had its name kept since it opened.
    """
    global browser_share
    browser_share = load_split(reading.current)
    reading.wanted = True
    if not app_window:
        print(IN_A_TAB, flush=True)

    if waiting is not None and waiting.gone():
        cool(reading, waiting)
        waiting = None
    reading.waiting = False
    d = waiting.d if waiting is not None else (x_display() if app_window else None)

    was_at, was_full = None, False
    if d is not None and app_window and not opening:
        standing = page_window(d, client_list(d), reading.servername)
        if standing is not None:
            was_at = where_of(d, standing)
            was_full = maximised(d, standing)

    if d is None:
        boxes, origin = (None, None), (0, 0)
    else:
        area = work_area(d)
        boxes = pane_boxes(area[2], area[3])
        origin = (area[0], area[1])

    if opening:
        open_page(url, reading.servername, app_window, boxes[0], origin)
    vim = waiting.vim if waiting is not None else start_vim(reading, url, boxes[1], origin)
    reading.editing = True

    if waiting is not None:
        container = waiting.container
    else:
        container = make_container(d, str(reading.current)) if d is not None else None
    if app_window and container is None:
        print(UNPLACED, flush=True)
    if container is None:
        boxes, divider = (None, None), None
    else:
        show_container(d, container)
        here = container.get_geometry()
        boxes = pane_boxes(here.width, here.height)
        divider = make_divider(d, container)

    panes = {}
    try:
        if container is not None:
            pane = waiting.pane if waiting is not None else vim_window(
                d, container, vim, boxes[1]
            )
            if pane is not None:
                panes['vim'] = pane
            if app_window:
                panes.update(take_in(d, container, [(
                    'browser',
                    lambda listed: page_window(d, listed, reading.servername),
                    boxes[0],
                )]))
            if 'vim' in panes:
                settle(panes['vim'])
                layout(d, container, panes, divider)
            meet(d, container, panes, divider)
            if 'browser' in panes:
                panes['browser'].change_attributes(event_mask=X.PropertyChangeMask)
                follow_title(d, container, panes['browser'])
            focus_pane(d, panes, OPENS_FOCUSED)
        hold(d, container, panes, divider, vim, reading, ending)
    finally:
        reading.editing = False
        reading.wanted = False
        release(d, container, panes, ending.is_set(), was_at, was_full)
        if d is not None:
            d.close()
    if opening and app_window and not ending.is_set():
        name_page(reading.servername)
    return ending.is_set()


def filling(d):
    """Return the two states a window carries when it fills the screen.

    Named in one place because three roads read or write the pair: the ask that
    fills a window the desktop is holding, the question of whether it is filled
    already, and the writing of it on a window the desktop is not holding yet. A
    name misspelt in any of them interns as cleanly as a real one and answers
    no, so the page would quietly come back the wrong size and nothing would
    say why.
    """
    return [d.intern_atom(name) for name in FILLING]


def focus(d, window):
    """Point the keyboard at one of the panes."""
    if window is None:
        return
    window.set_input_focus(X.RevertToParent, X.CurrentTime)
    d.sync()


def focus_pane(d, panes, focused):
    """Point the keyboard at the pane last clicked in, or at vim where that has gone."""
    focus(d, panes.get(focused) or panes.get('vim'))


def follow_name(d, page):
    """Keep the page's own window named on the panel by its file, until it goes.

    The browser names the window after the page's title, which carries the full
    path of the document and follows a link to another document, and writes
    that one name for the title bar and the panel both. So the panel's name is
    written again from the title each time the title changes, and the browser
    is left to write the title bar's.

    The window is listened to before its title is first read, so a title that
    changes in between is heard rather than missed. Only a change to the title
    is answered: writing the panel's name is a change to the window as well,
    and answering that would write the same name for ever.
    """
    named = d.intern_atom('_NET_WM_NAME')
    page.change_attributes(
        event_mask=X.PropertyChangeMask | X.StructureNotifyMask
    )
    while True:
        title = page_title(d, page)
        if title:
            set_panel_name(d, page, title)
        event = d.next_event()
        while event.type != X.PropertyNotify or event.atom != named:
            if event.type == X.DestroyNotify:
                return
            event = d.next_event()


def follow_title(d, container, page):
    """Put what the page calls itself on the reading's title bar and panel entry.

    The page's own title carries the full path of the document being read and
    follows a link to another document, so the reading is named from the page
    rather than from the document it started at. A title that names no document
    yet is left where it is and the window keeps the name it already has.
    """
    title = page_title(d, page)
    if title:
        set_title(d, container, title)


def grab_switch(d, container):
    """Ask for the two keys that hand the keyboard from one pane to the other.

    Alt and an arrow, left for the page and right for vim, which is the order
    the two panes stand in. On the page the two go back and forward instead, and
    the page asks for the keyboard to go to vim where it has nothing to go
    forward to. The panes are one window as far as the desktop is
    concerned, so nothing outside the reading can hand the keyboard between
    them, and a click was the only way across until now.

    Asked for on the container rather than on either pane. A key asked for this
    way is heard wherever the keyboard is inside the window it was asked for on,
    so one asking on the container covers both panes, covers a pane that keeps
    the keyboard on a window of its own inside itself, which browsers commonly
    do, and covers the moment either pane is missing.

    Taking the key is also what keeps it from vim, where it would move the
    cursor. The keyboard is held still from the moment the key is taken until
    the reading answers, so that a key pressed on the page can be let through to
    it as though it had never been taken.

    Each lock key makes a different set of modifiers, exactly as it does for the
    clicks a pane is handed the keyboard by, so the pair is asked for under each
    of them.
    """
    for keycode in switch_keys(d):
        for modifiers in locked():
            container.grab_key(
                keycode, X.Mod1Mask | modifiers, True,
                X.GrabModeAsync, X.GrabModeSync,
            )


def hand_back(d, container, page, box, full):
    """Give the page's window back to the desktop, at the size and place it had.

    The window is the browser's and was only borrowed, so when vim goes it is
    handed back rather than closed. This is the journey adopt() made, in
    reverse: the grabs taken on it are let go, the session stops listening to
    it, and it is unmapped, reparented to the root and mapped there. The map is
    what asks the window manager to take charge of it again, and it comes back
    framed and titled like any other window.

    Letting the grabs go matters more than it looks. They were taken
    synchronously, so that a click could be looked at and then let through, and
    a window left grabbed by a session that is no longer watching for clicks is
    a window nothing can be clicked in.

    Where it goes is where it stood before the session took it. The container
    fills the work area, so a page read in a small window grew as it went in,
    and leaving it at that size would mean the reader had to put it back by hand
    every time. A page that never had a place of its own, which is a session
    opened with --edit, is given the container's.

    Putting it back is asked for twice, because a request made before the
    window manager has taken charge is a request to nobody. The first is the
    configure below, which is what the manager reads as it frames the window,
    and the second is place(), once the manager has answered, which corrects
    whatever it decided to do instead. Waiting for the manager to answer is
    worth the wait only where there is a second request to make afterwards.

    A window the desktop had filling the screen is told so before it is put up,
    rather than asked afterwards, and that cannot be done by pixels either: the
    desktop forgot the window was maximised when the session took it, and a page
    put back at the same size looks right and is not. Its maximise button no
    longer reads as pressed, so the next press of it shrinks the window rather
    than restoring it.

    Told beforehand, the desktop reads it as it frames the window and the page
    arrives filling the screen in one movement. Asked afterwards, the page would
    arrive at the size it was and be maximised a moment later, which is a window
    the reader watches come back, stand there and then jump. Nothing is asked
    about where such a window goes, since a window filling the screen goes where
    the desktop puts it and asking would be the reading arguing with it, and so
    such a window is not waited for either: what the wait is for is the second
    request, and that one has nothing to ask.
    """
    for button in (1, 2, 3):
        for modifiers in locked():
            page.ungrab_button(button, modifiers)
    page.change_attributes(event_mask=0)
    page.unmap()
    page.reparent(d.screen().root, box[0], box[1])
    page.configure(x=box[0], y=box[1], width=box[2], height=box[3])
    if full:
        set_maximised(d, page)
    page.map()
    d.sync()
    if full:
        return
    deadline = time.monotonic() + MANAGE_WAIT
    while time.monotonic() < deadline and page.id not in client_list(d):
        time.sleep(SETTLE_WAIT)
    place(d, page, box)


def hold(d, container, panes, divider, vim, reading, ending):
    """Hold the session up until vim goes.

    It ends when vim quits, or when vim is killed outright, which comes to the
    same thing here. Four things ask vim to quit, and vim refuses while
    anything in it is unwritten, so a session is never taken away from under
    unsaved work: the Edit toggle being pressed again, the browser window being
    the container's close button, and an interrupt in the terminal the command
    was typed into. The last three mean the whole reading is to end, and say so
    by setting the flag they share with whoever called this. The first means
    only that vim is to go.

    A reader leaving vim on a write and quit means the same as those three, and
    says so before it goes rather than after: vim holds itself up on the way out
    until the reading has heard, since a session that heard it afterwards would
    have handed the page back to the desktop already. Leaving vim any other way
    is the toggle's meaning, and the reading goes back to the page alone.

    vim is told to go and asked about afterwards, in that order, because telling
    vim something costs a moment and asking vim anything costs half a second.
    The press somebody is waiting on buys the telling only, and in the ordinary
    case vim has gone before there is anything to ask.

    An ask to quit does not always reach vim. A vim waiting to be answered hears
    nothing until it has been, and what puts a question up is the document
    having changed underneath the reading, so a press meant to end the reading
    can land in the middle of one and go nowhere. Such a press is not thrown
    away. A second later, if vim is still there, it is asked what it has
    unwritten, which is the one thing that tells a word vim refused from a word
    vim never had: a vim with nothing unwritten goes the moment it hears, so one
    still standing with nothing unwritten did not hear, and the telling is made
    again, and so on until vim has it. That is the only road the half second is
    ever spent on, and nobody is waiting at the end of it, since a reader whose
    vim is asking them something is answering vim rather than watching for the
    page.

    A vim that says it has something unwritten is another matter, and is left
    alone: it heard and is refusing on the work, and asking again on every turn
    would be four asks a second for as long as the reader takes to save, each of
    them pulling them out of whatever they were typing. It is the next press of
    the box that asks again, which is why the presses are counted rather than
    only read. Two of them say the same thing about what is wanted and are still
    two separate askings, and a reader who writes their work and presses again
    means it exactly as they did the first time.

    A reading that is ending is asked again for as long as it takes, since the
    press that would ask for it belonged to a page whose window has closed. A
    vim refusing over unwritten work is asked what it has unwritten once a
    second until it has none, and the word is said again the moment that is the
    answer. The question is what repeats and not the telling, because telling a
    refusing vim again puts vim's own message up under the hands of somebody
    saving their work.

    Such a reading is not left waiting on a vim that will not go and has nothing
    to lose either. A vim told twice over that still has nothing unwritten
    either cannot hear the word or will not act on it, and nothing of the
    reader's goes with it, so it is ended outright and the reading ends with it.
    Twice rather than once, because the first word is the one that goes astray
    and a vim that has since heard it is already leaving. A vim that answers
    nothing at all is left exactly where it stands, since what it has unwritten
    cannot be seen from here and none of it is the reading's to throw away.

    The count is also the whole of how the asking is let go of. Every press
    passes through it, including the one that says the reading is to go on
    editing after all, so nothing else has to notice that what was wanted has
    changed back.

    The page's window belongs to a browser the reading borrowed, so its closing
    is heard as the window being destroyed rather than as a process ending.
    Where there is no container there is nothing watching it, and such a
    session ends when vim quits and not before.

    The keyboard reaches a pane by two roads, because the desktop only lends
    the click on the first of them. A window that has just been clicked into
    from elsewhere is one the desktop takes the click for, and it says only
    that the container was clicked, so where the pointer is says which pane was
    meant. Once the reading has the keyboard the desktop stops taking the
    clicks, and from then on they arrive here and name their own pane.

    Alt and an arrow is the third road, and the one that needs no pointer at
    all. In vim the left arrow goes to the page. It arrives as a key rather than
    as a click because it was asked for on the container, so vim never sees it,
    and the keyboard is handed straight back so that whatever else is typed
    while alt is still down goes where it was always going. On the page both
    arrows are let through, since there they go back and forward, and the page
    asks to cross to vim when the right arrow has nothing to go forward to.

    Coming back to the reading by alt and tab names no pane at all, and the
    pointer says nothing about which one was meant, since it rests wherever it
    was left. The desktop puts the keyboard on the window while it is still
    holding the keyboard for its alt and tab, which is how that road is told
    from a click, and the keyboard goes back to the pane it was last on.
    Without that, the keyboard stayed on the window as a whole, and every key
    went to whichever pane the pointer was over.

    The pane a session opens on is the page, so the letter that opened vim
    closes it again without the pointer being reached for. Handing the keyboard
    to vim instead would leave that letter meaning what it means in vim, which
    is a word of the document, and the reader with no way back but a click.
    """
    focused = OPENS_FOCUSED
    named = d.intern_atom('_NET_WM_NAME') if d is not None else None
    switching = switch_keys(d) if d is not None else {}
    heard = False
    sent = False
    again = 0.0
    presses = reading.asks
    tellings = 0
    while vim.poll() is None:
        going = ending.is_set() or not reading.wanted
        if presses != reading.asks:
            presses = reading.asks
            heard = sent = False
            tellings = 0
        if going and time.monotonic() >= again and (ending.is_set() or not heard):
            if sent:
                work = vimlink.unwritten(reading.servername)
                heard = sent = work is True
                if work is False and ending.is_set() and tellings >= TELLINGS:
                    vim.kill()
            else:
                sent = vimlink.quit_vim(reading.servername)
                tellings += 1
            again = time.monotonic() + ASK_AGAIN
        if container is None:
            if going:
                try:
                    vim.wait(timeout=POLL)
                except subprocess.TimeoutExpired:
                    pass
            else:
                wait([reading.heard], POLL)
            continue
        keep_focus(d, container, panes, focused)
        wait([d, reading.heard, vim.stdout], POLL)
        if reading.crossing:
            reading.crossing = False
            focused = 'vim'
            focus_pane(d, panes, focused)
        while d.pending_events():
            event = d.next_event()
            if event.type == X.ButtonPress:
                if event.window.id == divider['grab'].id:
                    drag(d, container, panes, divider, event, reading)
                    continue
                for name, window in panes.items():
                    if window.id == event.window.id:
                        focused = name
                        focus(d, window)
                d.allow_events(X.ReplayPointer, event.time)
            elif event.type == X.ConfigureNotify:
                if event.window.id == container.id:
                    layout(d, container, panes, divider)
                else:
                    meet(d, container, panes, divider)
            elif event.type == X.DestroyNotify:
                page = panes.get('browser')
                if page is not None and event.window.id == page.id:
                    panes.pop('browser')
                    ending.set()
            elif event.type == X.FocusIn and event.window.id == container.id:
                if event.mode == X.NotifyNormal:
                    focused = under_pointer(container, panes) or focused
                    focus_pane(d, panes, focused)
                elif event.mode == X.NotifyWhileGrabbed:
                    focus_pane(d, panes, focused)
            elif event.type == X.KeyPress and event.detail in switching:
                if focused == 'browser':
                    d.allow_events(X.ReplayKeyboard, event.time)
                    continue
                d.ungrab_keyboard(event.time)
                focused = switching[event.detail]
                focus_pane(d, panes, focused)
            elif event.type == X.PropertyNotify and event.atom == named:
                page = panes.get('browser')
                if page is not None and event.window.id == page.id:
                    follow_title(d, container, page)
            elif event.type == X.ClientMessage:
                if event.data[1][0] == d.intern_atom('WM_DELETE_WINDOW'):
                    ending.set()
    if reading.ends:
        ending.set()


def ignore_gone(problem, request):
    """Say nothing when a window a request named has gone in the meantime.

    Everything here is asked of windows belonging to two other programs, either
    of which may close at any moment, and half of what is asked is asked as a
    reading is ending. The X server answers late, so the answer arrives here
    rather than where the request was made and cannot be caught there. Anything
    that is not a window having gone is still worth hearing about.
    """
    if not isinstance(problem, (error.BadWindow, error.BadDrawable, error.BadMatch)):
        sys.stderr.write(f'{NAME}: {problem}\n')


def keep_focus(d, container, panes, focused):
    """Take the keyboard back when it has been left on a window that has gone.

    Either program may put a window of its own up for a moment, and the desktop
    gives that window the keyboard and then has nowhere to hand it back to when
    the window goes, since the panes are not the desktop's to know about. A
    window the desktop is managing is another application, and one the desktop
    itself holds is the desktop's business, so both are left alone.

    Only ever while the reading is the window the desktop has in front, and
    never while another application holds the keyboard. Neither test is enough
    on its own. The desktop puts a window in front and hands it the keyboard as
    two steps, so a reading looking only at which window is in front can look
    between them and take back a keyboard it has already given up. And an
    application commonly keeps the keyboard on a window inside its own, which
    the desktop's list of windows does not name, so a reading looking only at
    that list reads a window it should not touch as one that has gone.
    """
    if active_window(d) != container.id:
        return
    where = d.get_input_focus().focus
    here = where if isinstance(where, int) else where.id
    if here in (X.NONE, X.PointerRoot, d.screen().root.id):
        return
    if any(window.id == here for window in panes.values()):
        return
    if top_level(d, here) in client_list(d):
        return
    focus_pane(d, panes, focused)


def layout(d, container, panes, divider):
    """Give each pane its share of the container.

    The browser takes the left of the window and vim the rest, in the
    proportion the divider was last dragged to. What vim rounds off its width
    is given back to the browser once vim has answered, which is meet()'s work
    rather than this one's.
    """
    here = container.get_geometry()
    boxes = pane_boxes(here.width, here.height)
    for name, box in zip(('browser', 'vim'), boxes):
        window = panes.get(name)
        if window is not None:
            window.configure(x=box[0], y=box[1], width=box[2], height=box[3])
    divider_at(divider, boxes[1][0], here.height)
    d.sync()


def locked():
    """Return the plain click and the same click under each lock key.

    A grab names one set of modifiers, and caps lock or num lock being down
    makes a different set, so a click has to be asked for under each of them or
    it is missed while a lock is on. Asking for every modifier at once is the
    shorter way to say this and cannot be used: it fails outright if any other
    program holds any button on the window, and on this desktop one does.
    """
    return (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)


def make_container(d, document):
    """Make the window the reading is to live in, without putting it up yet.

    It asks for the work area, so that nothing in the reading is put under a
    panel, and the window manager takes what its own border needs out of that.
    It is named here, since the container is the only window the desktop can
    see and there is nothing left to borrow a name from. It carries the
    document from the start, and the page's own title takes over once the page
    is up, so the panel never shows an address on its way to a name.

    It is white because it is seen before either pane is in it, and again
    afterwards in the band vim rounds off its height. A browser takes a moment
    to start, and a container of any other colour would open as a rectangle of
    that colour and then become a reading.

    Making it and putting it up are two steps rather than one, because a
    container is also what a vim started ahead of the toggle is kept in. Such a
    window is made, filled and left where nobody can see it, and show_container()
    is what puts it up when the toggle is finally pressed.
    """
    root = d.screen().root
    x, y, width, height = work_area(d)
    container = root.create_window(
        x, y, width, height, 0, X.CopyFromParent, X.InputOutput, X.CopyFromParent,
        background_pixel=d.screen().white_pixel,
        event_mask=(
            X.StructureNotifyMask | X.SubstructureNotifyMask | X.FocusChangeMask
        ),
    )
    container.set_wm_class(NAME, NAME.capitalize())
    set_icon(d, container)
    set_title(d, container, document)
    container.change_property(
        d.intern_atom('_NET_WM_PID'), Xatom.CARDINAL, 32, [os.getpid()]
    )
    container.set_wm_hints(flags=Xutil.InputHint, input=1)
    container.set_wm_protocols([d.intern_atom('WM_DELETE_WINDOW')])
    grab_switch(d, container)
    return container


def make_divider(d, container):
    """Put a line down the seam between the two panes, and a strip to drag it by.

    Two windows, because the one that is seen is not the one that is dragged.
    The two panes meet exactly and leave no gap between them for either, so both
    are windows of their own laid over the join.

    The line is a single pixel of grey, which is what says there is a join there
    at all: one pixel, so that it reads as the two halves meeting rather than as
    a border drawn round either of them. It draws nothing but its own colour and
    hears nothing.

    The strip is six pixels wide and draws nothing whatever. It is there for the
    pointer, which changes shape over it, and for the press that starts a drag.
    Six pixels because one is not something a pointer can be asked to land on,
    and the strip is what makes the join as easy to take hold of as it would be
    if it were six pixels wide to look at.
    """
    font = d.open_font('cursor')
    line = container.create_window(
        0, 0, 1, 1, 0, X.CopyFromParent, X.InputOutput, X.CopyFromParent,
        background_pixel=DIVIDER_LINE,
    )
    line.map()
    grab = container.create_window(
        0, 0, DIVIDER, 1, 0, 0, X.InputOnly, X.CopyFromParent,
        cursor=font.create_glyph_cursor(
            font, DIVIDER_CURSOR, DIVIDER_CURSOR + 1,
            (0, 0, 0), (65535, 65535, 65535),
        ),
        event_mask=X.ButtonPressMask,
    )
    grab.map()
    return {'grab': grab, 'line': line}


def maximise(d, window):
    """Ask the window manager to fill the screen with a window it is managing.

    A state and not a size, so the window is maximised the way the manager's own
    button maximises it: it keeps clear of the panels, it remembers the size to
    come back to when it is unmaximised, and it fills whichever screen it is
    later moved to rather than the one it started on.

    It is a request. A manager that ignores it leaves the window at whatever size
    the browser gave it, which is what a reading had before.
    """
    root = d.screen().root
    root.send_event(
        protocol.event.ClientMessage(
            window=window,
            client_type=d.intern_atom(NAMED_STATE),
            data=(32, [STATE_ADD, *filling(d), STATE_FROM_APP, 0]),
        ),
        event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask,
    )
    d.sync()


def maximise_page(servername):
    """Fill the screen with the reading's window as soon as the browser has put it up.

    A reading opens maximised, and the window it opens in is the browser's rather
    than the reading's, so it cannot simply be asked for at that size: a browser
    already running pays no attention to a size named on the command line, and the
    window arrives a moment after the asking rather than with it. So the desktop
    is watched for the window, the way a session watches for it, and the manager
    is asked the moment it is there.

    The watching is done on a thread of its own, because the thread that opened
    the page has a reading to get on with and the window may be seconds away
    where no browser was running yet.

    Nothing is lost where any of it fails. A machine with nothing to talk to the
    desktop with, a window that never arrives and a manager that ignores the
    asking all leave the reading open at the size the browser chose.
    """

    def when_it_is_up():
        """Watch the desktop for the page's window, and maximise it once it is there."""
        d = x_display()
        if d is None:
            return
        try:
            window = wait_for_page(d, servername)
            if window is not None:
                maximise(d, window)
        finally:
            d.close()

    threading.Thread(target=when_it_is_up, daemon=True).start()


def maximised(d, window):
    """Say whether the desktop is holding a window filled to the screen.

    Asked of the page's window before a session takes it off the desktop, since
    the desktop forgets everything it was holding about a window the moment the
    window stops being its. A window that says nothing about itself, and one the
    desktop has gone quiet about, are both read as ordinary.
    """
    try:
        state = window.get_full_property(d.intern_atom(NAMED_STATE), Xatom.ATOM)
    except Exception:
        return False
    if not state:
        return False
    return set(filling(d)) <= set(state.value)


def meet(d, container, panes, divider):
    """Put the two panes edge to edge, whatever vim rounded off its width.

    vim settles on a whole number of character columns however wide it is asked
    to be. So it is asked for its share, told where to sit once it has
    answered, and the browser beside it is given what was rounded off, and the
    two meet exactly however the reading is resized or dragged.

    The rows rounded off in the other direction leave a band of the container
    showing below vim, and nothing here can close it: vim settles on whole rows
    as it settles on whole columns, and there is no third pane to hand the
    remainder to.

    Nothing is laid out on a turn where vim is as wide as the container or
    wider. It happens for a moment while a session is opening, since vim
    answers a size of its own after the fact and the container is given its own
    size by the window manager, so the two are briefly of the reading's two
    different ideas of how wide the reading is. What is left of the container
    beside vim is nothing at all then, and no window can be that wide: the
    request cannot even be put together, and a reading that tried would end
    there and leave its page standing on the desktop with nothing behind it.
    The container settling on its size asks for the layout again a moment
    later, which is where the two panes actually meet.

    Both panes are asked how big they are before either is told anything, since
    both belong to other programs and either may go between one question and
    the next. A pane that has gone is answered for here rather than by the
    handler the rest of this file leans on: that one hears the errors the X
    server sends back late, and a question waited on for an answer is refused
    where it was asked instead. Unanswered, it would end the whole reading over
    a vim that quit half a moment before the layout it left behind was acted
    on, which is exactly what quitting vim does.
    """
    browser, vim = panes.get('browser'), panes.get('vim')
    if vim is None:
        return
    here = container.get_geometry()
    try:
        there = vim.get_geometry()
        beside = browser.get_geometry().width if browser is not None else None
    except (error.BadDrawable, error.BadMatch, error.BadWindow):
        return
    left = here.width - there.width
    if left < 1:
        return
    if there.x != left:
        vim.configure(x=left)
    if browser is not None and beside != left:
        browser.configure(width=left)
    divider_at(divider, left, here.height)
    d.sync()


def name_page(servername):
    """Keep the page's own window named on the panel by its file while it is up.

    The window is the browser's, which names it by the full path for the panel
    as well as for the title bar, so the reading watches for it the way it
    watches to maximise it, and from then on writes the panel's name itself.

    The watching is done on a thread and a connection of its own, because it
    lasts as long as the window does, and editing sessions come and go in the
    meantime with connections of their own. Nothing is lost where any of it
    fails: the panel shows the full path, as it would without this.
    """

    def while_it_is_up():
        """Watch the desktop for the page's window, then keep its panel name."""
        d = x_display()
        if d is None:
            return
        try:
            page = wait_for_page(d, servername)
            if page is not None:
                follow_name(d, page)
        finally:
            d.close()

    threading.Thread(target=while_it_is_up, daemon=True).start()


def open_page(url, servername, app_window=True, box=None, origin=(0, 0)):
    """Open the reading's page, in a window of its own where a browser can give one.

    The page is opened at the reading's own name rather than at the root,
    because the browser names the window it puts up after the address it was
    given, and that name is the whole of how a session picks the page's window
    out of the desktop when it comes to take it in. Every reading opens this
    way, whether or not it ever edits, since the name has to be settled before
    the window exists.

    Where the page is going to end up is worth saying only to a browser the
    reading has to start, because a browser already running puts its own window
    where it likes. It saves that one case a visible jump on the way in.
    """
    page = f'{url}/{servername}'
    browser = browser_path() if app_window else None
    if browser:
        subprocess.Popen(
            browser_command(browser, page, box, origin),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return
    threading.Thread(target=webbrowser.open, args=(page, 2), daemon=True).start()


def page_title(d, page):
    """Return the title of the document the page is showing, or nothing yet.

    What the page's window calls itself before the page has arrived is the
    address it is loading, which names no document, so a title beginning at
    the host a reading is served from is read as no title at all.
    """
    title = window_name(d, page)
    if title and not title.startswith(HOST):
        return title
    return None


def page_window(d, listed, servername):
    """Return the window the browser has put up for the page, or nothing while it has not.

    The window belongs to the browser and to no process of the reading's, so it
    is known by its name instead. A browser names a window opened with --app
    after the address the page came from, and the reading serves its page under
    a name of its own for exactly this, so the name is in that address and in
    nobody else's. The host is not enough on its own: every reading on the
    machine serves on the same one, and the port never reaches the name.

    The address ends at the name, so the name is looked for at the end and not
    anywhere inside, and one reading whose name begins another's is not read as
    that other one.
    """
    for xid in listed:
        window = d.create_resource_object('window', xid)
        try:
            classes = window.get_wm_class()
        except Exception:
            continue
        if classes and any(name.endswith(servername) for name in classes):
            return window
    return None


def pane_boxes(width, height):
    """Return where each pane goes inside a container of this size."""
    left = round(width * browser_share)
    return ((0, 0, left, height), (left, 0, width - left, height))


def place(d, window, box):
    """Ask the desktop to put a window exactly where it is wanted, frame and all.

    A plain configure request is read against the window's gravity, and under
    the ordinary one the numbers name where the frame goes rather than where
    the window does, so a window put back that way walks down and to the right
    by the depth of its own title bar every time it makes the journey. This
    says static gravity outright, which means the numbers are the window's own
    and the manager works out where its frame has to go for them to be true.

    It is a request and not an instruction. A manager that ignores it leaves
    the window wherever the configure before it landed, which is close.
    """
    x, y, width, height = box
    root = d.screen().root
    root.send_event(
        protocol.event.ClientMessage(
            window=window,
            client_type=d.intern_atom('_NET_MOVERESIZE_WINDOW'),
            data=(32, [X.StaticGravity | MOVERESIZE, x, y, width, height]),
        ),
        event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask,
    )
    d.sync()


def put_in(d, container, window, box):
    """Put a window in the container, at the size and in the place a pane takes.

    The click that would ordinarily give a window the keyboard is asked for
    here as well, since the two panes are one window as far as the desktop is
    concerned and nothing else is left to hand the keyboard between them.

    White is put under the pane on the way in, for the moment between the
    window arriving and the program drawing in it again. A window that has been
    unmapped and mapped somewhere else holds nothing, and until its program
    catches up what shows is whatever the X server was left with, which is
    black. A browser takes seconds to draw its first page, and those are seconds
    of a black rectangle where the reading is. The container is white for the
    same reason, so a pane arriving over it looks like no arrival at all.

    The window is put in the save set on its way in, which is the X server being
    told that this one is to outlive the reading. Neither pane is the reading's
    to destroy: a window inside another program's window goes when that program
    goes, so a reading killed outright, or one that falls over, would take the
    browser's window and the vim beside it with it, and whatever is unwritten in
    that vim with them. A window in the save set is handed back out to the
    desktop instead, and stands there as the ordinary window it was before.
    """
    x, y, width, height = box
    window.change_attributes(background_pixel=white(d, window))
    window.reparent(container, x, y)
    window.change_save_set(X.SetModeInsert)
    window.configure(x=x, y=y, width=width, height=height)
    window.map()
    for button in (1, 2, 3):
        for modifiers in locked():
            window.grab_button(
                button, modifiers, False, X.ButtonPressMask,
                X.GrabModeSync, X.GrabModeAsync, X.NONE, X.NONE,
            )
    d.sync()


def release(d, container, panes, ending, was_at, was_full):
    """Put the session's window away, and settle what becomes of the page's own.

    A reading going back to viewing gets its page handed back to the desktop,
    at the size and in the place it had before the session took it, and filling
    the screen again where it was filling it before. A reading that is ending
    has nowhere to hand it to, so the window is asked to close in the way its
    close button asks, and asked before the container it sits in is taken away,
    so that the browser closes the window rather than losing it.

    The page's window is missing from the panes where it was closed by whoever
    is reading, which is one of the ways a reading ends, and there is nothing
    left to do about it either way.
    """
    page = panes.get('browser')
    if page is not None:
        if ending:
            close_page(d, page)
        else:
            hand_back(d, container, page, was_at or where_of(d, container), was_full)
    if container is not None:
        container.destroy()
        d.sync()


def set_icon(d, container):
    """Give the reading its own image on the panel and on its title bar.

    The desktop asks for the icon as pixels rather than as a file, so the files
    are decoded here, and Pillow is what decodes them. Without Pillow the window
    goes without, and the desktop draws it with whatever it gives a window that
    carries no icon of its own. Every size the reading ships is handed over at
    once, and the desktop takes whichever fits where it is drawing.
    """
    if Image is None:
        return
    data = []
    for path in ICONS:
        with Image.open(path) as image:
            pixels = image.convert('RGBA')
        data += [pixels.width, pixels.height]
        data += [a << 24 | r << 16 | g << 8 | b for r, g, b, a in pixels.getdata()]
    container.change_property(d.intern_atom('_NET_WM_ICON'), Xatom.CARDINAL, 32, data)


def set_maximised(d, window):
    """Say a window is to fill the screen, before the desktop has taken it back.

    Written on the window rather than asked of the desktop, because at this
    moment the window is nobody's: the session took it off the desktop when it
    began, and a message about a window the desktop is not holding lands
    nowhere. What is written here is read by the desktop as it frames the
    window, so the window arrives filled rather than arriving and then growing.
    """
    window.change_property(d.intern_atom(NAMED_STATE), Xatom.ATOM, 32, filling(d))


def set_panel_name(d, window, title):
    """Name a window on the panel by the file at the end of its title alone.

    The title is a full path, and a window list has room for a file name and
    little more. The panel reads a window's icon name where it has one, so the
    title bar keeps the full path and only the panel is shortened.

    A title that is a web address, which is what a page fetched from a pull
    request goes under, keeps its last two parts, `pull/12`, since its last
    part alone is a bare number.

    The modern name and the old one both, since which of the two a desktop
    reads is the desktop's business and the two are meant to agree.
    """
    name = (
        '/'.join(title.split('/')[-2:]) if '://' in title
        else os.path.basename(title)
    )
    write_names(d, window, ('WM_ICON_NAME', '_NET_WM_ICON_NAME'), name)


def set_title(d, container, title):
    """Say what the reading is called, on its title bar and on the panel.

    The modern name and the old one both, since which of the two a desktop
    reads is the desktop's business and the two are meant to agree.
    """
    write_names(d, container, ('WM_NAME', '_NET_WM_NAME'), title)
    set_panel_name(d, container, title)


def settle(window):
    """Wait for a window to stop changing size, since a request is only a request.

    Settled means a window that has been the same size for a moment, and the
    moment is the same one it always was. What is shorter is the wait to notice
    it: the size is read often enough that the moment is seen when it passes
    rather than at the end of whichever slow turn it happened to fall in. A
    reading is opening while this runs and somebody is watching it open, so the
    difference is theirs.

    Reading a window's size is a question to the desktop and back, which is
    quick enough to ask at this rate and nothing like as dear as a turn spent
    asleep.
    """
    was = None
    since = deadline = time.monotonic()
    deadline += SETTLE_TRIES * SETTLE_WAIT
    while time.monotonic() < deadline:
        here = window.get_geometry()
        now = (here.width, here.height)
        if now != was:
            was, since = now, time.monotonic()
        elif time.monotonic() - since >= SETTLE_STILL:
            return
        time.sleep(SETTLE_TICK)


def show_container(d, container):
    """Put the reading's window up, and wait for it to stop settling.

    Whatever is already inside comes up with it, which is how a vim started
    ahead of the toggle arrives whole rather than being watched on its way in.
    The window is asked for the work area again here, since a container made
    when the reading began may have been waiting a while and the panels may
    have moved in the meantime.
    """
    x, y, width, height = work_area(d)
    container.configure(x=x, y=y, width=width, height=height)
    container.map()
    settle(container)


def start_vim(reading, url, box, origin):
    """Start the gvim a reading is read with, and return it without waiting.

    Nothing is waited on here, so that whoever calls this can get on with making
    the container while gvim spends its half second putting a window together.
    vim_window() is the other half, and it is what waits.

    The pipe carries one line and is left open afterwards. gvim says which
    window it made and then says nothing for the rest of its life, so there is
    nothing further to read and nothing that can fill it.
    """
    return subprocess.Popen(
        vim_command(reading.servername, reading.current, box, origin),
        env=dict(
            os.environ,
            MDEUS_LINK=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vimlink.py'),
            MDEUS_URL=url,
        ),
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )


def stop_page(servername):
    """Take the reading's page away with the reading, where the page is a window.

    A reading ended in the terminal has its page still up, since the window is
    the browser's rather than the reading's and nothing of the reading's going
    asks it to close. What that leaves standing is a window with nothing behind
    it: the document as it was last drawn, no redraw and no Edit.

    So it is asked, in the way the close button on it asks, which is the way a
    session ending asks as well. Nothing is asked where the window is not there
    to ask, which is a reading ended by its own page closing, and nothing is
    asked of a page in a tab, since a tab is one of a browser's own windows and
    carries more than the reading.
    """
    d = x_display()
    if d is None:
        return
    try:
        page = page_window(d, client_list(d), servername)
        if page is not None:
            close_page(d, page)
    finally:
        d.close()


def switch_keys(d):
    """Return which pane each of the two switching keys asks for.

    The left arrow asks for the page and the right for vim, which is where the
    two of them stand in the window. Read off the keyboard rather than written
    down here, since what a key sends is a number and which number carries an
    arrow is the keyboard's own business.
    """
    return {
        d.keysym_to_keycode(XK.XK_Left): 'browser',
        d.keysym_to_keycode(XK.XK_Right): 'vim',
    }


def take_in(d, container, wanted):
    """Take each pane into the container as its window appears in the desktop's list.

    This is the road for a window the reading did not make, which is the page's:
    the reading cannot ask a browser which window it is about to put up, so it
    watches the desktop until one answering to the reading's own name is there.
    vim comes in by vim_window() instead, where the window is named down a pipe
    before the desktop ever hears of it.

    Each pane says how its own window is to be picked out of the list, and each
    is taken in the moment it arrives rather than after the last of them, so
    nothing stands on the desktop waiting for anything else.
    """
    panes = {}
    left = list(wanted)
    deadline = time.monotonic() + WINDOW_WAIT
    while left and time.monotonic() < deadline:
        listed = client_list(d)
        for pane in list(left):
            name, find, box = pane
            window = find(listed)
            if window is not None:
                adopt(d, container, window, box)
                panes[name] = window
                left.remove(pane)
        if left:
            time.sleep(SETTLE_WAIT)
    return panes


def top_level(d, window_id):
    """Return the window the desktop lists for the one holding the keyboard.

    An application commonly puts the keyboard on a window inside its own, and
    the desktop's list of windows names only the outer one. The outer one is
    the window carrying WM_STATE, which is what the desktop writes on a window
    it has taken charge of, so the tree is climbed until that is found.

    Nothing is found for a window that has gone in the meantime, which is the
    same answer as for a window the desktop never took charge of, and both mean
    the same thing to the one caller: nobody else's keyboard is being taken.
    """
    state = d.intern_atom('WM_STATE')
    window = d.create_resource_object('window', window_id)
    root = d.screen().root.id
    try:
        while window.id != root:
            if window.get_full_property(state, X.AnyPropertyType):
                return window.id
            window = window.query_tree().parent
            if window is None:
                return None
    except Exception:
        return None
    return None


def under_pointer(container, panes):
    """Return the name of the pane the pointer is over, or None if it is over neither.

    This is how the keyboard is handed from one pane to the other, and it is
    read at the moment the desktop points the keyboard at the container. The
    desktop is set to give a window the keyboard when it is clicked, and since
    the two panes are inside one window every click in either of them is a click
    on that window, so the desktop asks this question for us and the answer is
    simply where the pointer was when it asked.

    A click on the title bar or on the entry on the panel is over neither pane
    and says nothing about which one is wanted, so it leaves the keyboard where
    it was.
    """
    child = container.query_pointer().child
    inside = child if isinstance(child, int) else child.id
    for name, window in panes.items():
        if window.id == inside:
            return name
    return None


def vim_command(servername, document, box, origin):
    """Return the command that opens the vim the reading is read with.

    gvim rather than vim in a terminal of the reading's own. A terminal is a
    third program standing between the reading and vim, and what it does to the
    pane it draws in has to be undone again: it holds on to the rows vim named
    when it started, whatever the pane is resized to afterwards, and it passes
    the title vim writes on to the window the reading has already named.

    In the foreground, since gvim otherwise forks and leaves nothing to hold.
    The process started here is the whole of how the reading knows vim is still
    up, and its ending is how the reading ends.

    It is asked to say which window it is about to put up, because it says so
    while that window is still nothing on the screen. The reading takes the
    window in at that moment, before the window manager has drawn a frame round
    it or listed it among the desktop's windows, so vim is never seen standing
    anywhere but where the reading puts it. That matters most for a vim started
    ahead of the toggle, which would otherwise flash over the page somebody is
    in the middle of reading.

    The headroom gvim keeps goes before the vimrc, since it is read once as the
    window is made and not again. It is fifty pixels by default, kept clear so
    that a window and the border a window manager draws round it both fit the
    screen, and it costs the pane two rows it could have filled: the pane is
    inside the reading's window and nothing is drawn round it.

    Questions vim asks are asked on the last line of the pane rather than in a
    window of its own. A window of its own belongs to the pane, and the pane is a
    window the desktop stopped managing when the reading took it in, so the
    desktop has no parent to put the question beside and does not give it the
    keyboard either. What the reader gets is a box standing over the reading that
    the keyboard is not pointed at, a vim behind it that has stopped answering
    anybody at all, and a reading that no longer closes. On the last line the
    question is part of the pane they are already looking at, it takes the
    keyboard that pane already has, and vim goes on hearing the reading while it
    waits to be answered.

    It is asked for twice, before the vimrc and again after it, because the two
    questions that matter come at different moments. A swap file left by a vim
    that was killed is found while the document is being read, which is before
    anything after the vimrc has run, so the first is what puts that one in the
    pane. The document being written by another program is asked about later, at
    any point in a reading, and the second is what keeps a vimrc from having
    taken the setting away again by then.

    The menu bar and the scrollbar go after the vimrc rather than before it, so
    that a vimrc asking for either does not win. The reading's own window
    carries a title bar and a close button for the pair of panes, and neither
    pane carries anything of the kind itself. Keeping the window is asked for
    first and the two are dropped after it, because gvim otherwise takes the
    room they were using out of its own window rather than giving it to the
    document. That resize lands after the reading has placed the pane as often
    as it lands before, and the reading gives the page whatever width vim
    settles on, so without this the seam sits somewhere else every second or
    third reading.
    """
    command = ['gvim', '-f', '--echo-wid', '--servername', servername]
    if box is not None:
        command += ['-geometry', f'+{origin[0] + box[0]}+{origin[1] + box[1]}']
    return command + [
        '--cmd', 'set guiheadroom=0 guioptions+=c',
        '-c', 'set guioptions+=c guioptions+=k guioptions-=m guioptions-=r',
        '-S', SCRIPT, '--', str(document),
    ]


def vim_window(d, container, vim, box):
    """Wait for gvim to name its window, and put that window in the container.

    gvim says which window it is about to put up while the window is still
    nothing on the screen: unmapped, unframed, and unknown to the window
    manager. Taking it in at that moment is the whole of why it is never seen
    standing on the desktop, whether the reading is opening or vim is being
    started quietly behind a page somebody is reading.

    Nothing is found for a gvim that failed to start, which says the same thing
    as a gvim that started and then went: there is no vim, and the caller has a
    session or a reading to carry on without one.
    """
    for line in vim.stdout:
        if line.startswith('WID:'):
            window = d.create_resource_object('window', int(line[len('WID:'):]))
            put_in(d, container, window, box)
            return window
    return None


def wait(files, timeout):
    """Wait until one of these has something to say, or until the time is up.

    The X connection, the pipe a wish arrives down and vim's own pipe, waited on
    together. A session is held up by the first, told what the page wants by the
    second and told that vim has gone by the third, and waiting on any of them
    alone left the reading a quarter of a second behind whichever of the three
    spoke.

    Only the wish pipe is emptied as it is read, since all it says is that
    something has changed and the change itself is read where it is written. The
    connection is left alone, because its events are the caller's to take, and
    so is vim's pipe, because what it says is that it has closed and reading it
    would say no more than that.
    """
    ready, _, _ = select.select(files, [], [], timeout)
    for file in ready:
        if isinstance(file, int):
            os.read(file, DRAIN)


def wait_for_page(d, servername):
    """Return the page's window once the desktop lists it, or nothing."""
    deadline = time.monotonic() + WINDOW_WAIT
    while time.monotonic() < deadline:
        window = page_window(d, client_list(d), servername)
        if window is not None:
            return window
        time.sleep(SETTLE_WAIT)
    return None


def warm(reading, url):
    """Start vim behind the page, so that pressing Edit has nothing left to wait for.

    Called once the page says it has drawn the document, and not before. gvim
    and a browser drawing a page at the same time are two programs wanting the
    same machine, and the one the reader is waiting on is the page, so the page
    is left to finish first.

    What comes back is a gvim already up and already inside a container that has
    never been shown. Nothing of it is on the desktop: no window, no entry on
    the panel, and nothing the pointer can reach. The reader sees the page they
    were reading and nothing else, and the half second gvim costs is spent while
    they are reading rather than while they are waiting.

    Nothing comes back where there is no desktop to draw in or gvim never named
    a window, and a reading whose warming failed simply opens vim the long way
    when the toggle is pressed.
    """
    d = x_display()
    if d is None:
        return None
    area = work_area(d)
    boxes = pane_boxes(area[2], area[3])
    vim = start_vim(reading, url, boxes[1], (area[0], area[1]))
    container = make_container(d, str(reading.current))
    pane = vim_window(d, container, vim, boxes[1])
    if pane is None:
        container.destroy()
        d.close()
        return None
    reading.waiting = True
    return Waiting(d, container, vim, pane)


def where_of(d, window):
    """Return where a window stands on the screen and how big it is.

    Read in root coordinates rather than in its parent's, since a window the
    desktop is managing sits inside a frame the manager drew and its own
    geometry is measured from the corner of that frame.
    """
    here = window.get_geometry()
    where = d.screen().root.translate_coords(window, 0, 0)
    return (where.x, where.y, here.width, here.height)


def white(d, window):
    """Return opaque white for a window, whatever depth it draws at.

    A browser and gvim both ask for a visual with an alpha channel where the
    screen itself has none, and the screen's white on such a visual is white
    with nothing of it left, which is to say nothing at all.
    """
    if window.get_geometry().depth == 32:
        return 0xFFFFFFFF
    return d.screen().white_pixel


def window_name(d, window):
    """Return what a window calls itself, or nothing where it says nothing.

    The modern name only, which is the one a browser writes and the one that
    says it is UTF-8, so a document name with anything but ASCII in it arrives
    as itself. The old name is bytes with no encoding named, and the browser
    leaves it empty anyway.
    """
    try:
        said = window.get_full_property(d.intern_atom('_NET_WM_NAME'), X.AnyPropertyType)
    except Exception:
        return None
    return said.value.decode('utf-8', 'replace') if said else None


def withdraw(d, window):
    """Ask the window manager to let go of a window without letting go of the window.

    A window reparented while the manager is still managing it is handed
    straight back to the root, because the manager reads the reparent as the
    window having gone and its own tidying up is what puts it there. Unmapping
    the window and telling the root about it is the way the ICCCM gives to say
    that a window is no longer the manager's, and it is waited on rather than
    assumed, since everything after it depends on the manager having finished.
    """
    root = d.screen().root
    window.unmap()
    root.send_event(
        protocol.event.UnmapNotify(window=window, event=root, from_configure=False),
        event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask,
    )
    d.sync()
    deadline = time.monotonic() + WITHDRAW_WAIT
    while time.monotonic() < deadline and window.id in client_list(d):
        time.sleep(SETTLE_WAIT)


def work_area(d):
    """Return the part of the screen a window may have, with the panels left out.

    What the container asks for, and asked for a second time before the container
    exists, since the panes are started against it and the container is made
    while they start. A desktop that says nothing about its panels is read as
    giving the whole screen.
    """
    root = d.screen().root
    area = root.get_full_property(d.intern_atom('_NET_WORKAREA'), Xatom.CARDINAL)
    if area:
        return tuple(area.value[:4])
    return (0, 0, d.screen().width_in_pixels, d.screen().height_in_pixels)


def write_names(d, window, atoms, name):
    """Write one name on a window under each of these atoms, as UTF-8.

    The old names as well as the modern ones, which is how the browser writes
    its own. The old names were Latin-1 once, and Latin-1 has no Greek letters
    and refuses them outright, so a document named in Greek named nothing.
    """
    utf8 = d.intern_atom('UTF8_STRING')
    for atom in atoms:
        window.change_property(
            d.intern_atom(atom), utf8, 8, name.encode('utf-8')
        )


def x_display():
    """Return the X display, or None where there is nothing to talk to it with."""
    if display is None:
        return None
    try:
        d = display.Display()
        d.set_error_handler(ignore_gone)
        return d
    except Exception:
        return None
