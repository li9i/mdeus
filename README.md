# mdeus

> {Chrome, Chromium, Brave, Vivaldi, Edge} on the left / gvim on the right. Same document on both sides

<p align="center">
  <img src="docs/screenshot.png" alt="A reading with vim beside it, the page on the left and vim on the right in one window" width="900">
</p>

`mdeus notes.md` opens the document in a browser window that carries the page and nothing else: no address bar, no tabs, no bookmarks, and it fills the screen. The page redraws the moment the file changes, whoever changed it, and a document opens where you left it, the way vim opens a file at the line you left it on. Open a document that is already open and the window showing it comes to the front, rather than a second one opening.

Press `Edit` at the top of the page and vim opens beside it in the same window. Double click anything in the page, a paragraph, an item of a list, a row of a table, and vim goes to the line it came from. Double click a line in vim, or press `enter` on it, and the page comes the other way. `alt` and the left arrow in vim moves the keyboard to the page. In the page, `alt` and the left or right arrow goes back or forward, as in Chrome, through the documents and the places its links took you to. With nothing to go forward to, `alt` and the right arrow moves the keyboard to vim. Press `Edit` again and vim goes, and the page is handed back to the desktop exactly where it was. Leave vim on `:wq` or `:x` instead and the whole reading ends with it, page and all.

Type `:vs` in the page and it splits in two side by side, or `:sp` and it splits in two one above the other, the way vim splits a window. Each half follows its own links, `alt` and an arrow moves the keyboard between them, except that left and right go back and forward first in the first half, and either command typed again closes the second half. Click a link to another document, or to a heading, with the scroll wheel and it opens in the other half. If the page is in one piece, the click splits it side by side first. `Edit` waits while the page is split, so vim only ever comes in beside a page in one piece. `ma` marks the place the page is at and `'a` comes back to it, as in vim.

## Install

```bash
git clone https://github.com/li9i/mdeus.git ~/mdeus
~/mdeus/install.sh
```

- Installable in Ubuntu, or anything close enough to it.
- The installer links five files into `~/.local` pointing back at the checkout. Nothing is copied anywhere, so `git pull` is the whole of updating it. It also adds one entry to your git settings, so that `git difftool -t mdeus` works. The tool git opens by default is left as it is.
- `~/mdeus/uninstall.sh` takes the five links, that git entry, the settings a reading stored and the history of documents read back out again. It leaves the checkout and the packages where they are.
- `~/.local/bin` has to be on your `PATH`. Ubuntu's stock `~/.profile` puts it there at login once the directory exists, so a fresh machine wants one log out and back in.

## Use

```
mdeus                       list the documents you read lately, to open one
mdeus notes.md              read it in a window of its own
mdeus notes.md#plans        the same, opened at the heading "Plans"
mdeus --edit notes.md       the same, with vim beside it from the start
mdeus --tab notes.md        read it in a tab of your default browser
mdeus --wait notes.md       read it, and keep the terminal until it ends
mdeus --print notes.md      write one self contained HTML file, print its path
mdeus --diff old.md new.md  show what changed from old.md to new.md on one page
mdeus --history             print the documents you read lately, newest first
```

`mdeus notes.md` gives the prompt back as soon as the page is open, the way `gvim` does. The reading carries on in the background and ends when you close its page. `mdeus --wait notes.md` keeps the terminal instead, the way `gvim -f` does, and there ctrl-c ends the reading as well. A `--diff` always keeps the terminal, because `git difftool` waits for each page to close before it opens the next.

`mdeus --history` prints the last fifty documents you read, one full path to a line, the latest at the top. A document you open again moves back to the top rather than being listed twice. A `--print` or a `--diff` is not a reading, so neither is listed. The `Recent` button at the top of a page lists the same documents, and a click on one opens it in a window of its own.

`mdeus` with no document opens a page that lists the same documents, each as its file name with its folder beside it. Click a name and the document opens in a window of its own, and the list closes. `mdeus --tab` does the same in a tab of your default browser. The list has only the `Theme` picker at the top, and it keeps the theme you pick for the next time. Opening `mdeus` from the applications menu, with no file, lands on this list as well.

Every heading in the page carries a small `#` button that shows when the pointer is over the heading. Press it and the full path of the document goes on the clipboard with `#` and the heading's slug after it, such as `/home/you/notes.md#2-hierarchy-of-new-tickets`. The slug is made the way GitHub makes it, so the same link works on GitHub: the heading in lower case, with dots and other symbols dropped and each space made a `-`. The heading `1.1 Child issues` gives `#11-child-issues`. Give that to `mdeus` and the page opens at the heading. If the document is already open, its window comes to the front and goes to the heading. A slug that names no heading opens the page where it would have opened anyway.

Only a document named `.md` or `.markdown` opens. Anything else is refused in one line: `mdeus: not a markdown document: run.py`.

`mdeus --diff old.md new.md` shows what changed from one document to the other as one page: the new words on a green ground, the old ones in dark red on a pale red ground, and everything else as a reading draws it. `git difftool -t mdeus` does the same for a change git knows about. `git difftool -t mdeus HEAD~3 -- notes.md` compares `notes.md` three commits back with how it reads now. git opens the documents one at a time, the next when you close the page, and mdeus turns away any file that is not markdown. The page is read only and redraws when the file is written, so `git difftool -t mdeus` on its own follows your edits as you save them.

Either side of `--diff` can be a pull request on GitHub instead of a file. `mdeus --diff notes.md https://github.com/org/repo/pull/12` compares `notes.md` with the description of pull request 12, and the page goes under the link. A link copied from a tab or a comment of the pull request, such as `.../pull/12/files`, works as well. `gh` fetches the description once, as the page opens, so a private repository is read as whoever `gh` is logged in as, and an edit made on GitHub shows only when you run the command again. `notes.md` still redraws each time you save it. A link to anything but a pull request is refused: `mdeus: not a markdown document: https://github.com/org/repo/issues/12`.

## What it needs

Python 3, one of Chrome, Chromium, Brave, Vivaldi or Edge for the window with nothing in it but the page, and a vim built with `+clientserver` and a GUI for the `Edit` toggle. Without one of them a reading opens in an ordinary tab instead. Comparing with a pull request needs `gh`, logged in to GitHub with `gh auth login`. Without it the comparison stops with `mdeus: comparing with a pull request needs gh`. On Ubuntu the installer fetches all of it:

```
python3-markdown-it  python3-mdit-py-plugins  python3-linkify-it
python3-emoji  python3-lxml  python3-xlib  python3-pil  vim-gtk3  gh
```

Everything else is the standard library. Nothing is fetched at runtime except the description of a pull request named to `--diff`, no page loads an external font, script or stylesheet, and the server listens on `127.0.0.1` and nowhere else.

## More

[How it works](docs/how-it-works.md) covers the `Edit` toggle, the sync between the two halves, the themes and the page, and what each file in the repository does.

[Checks](docs/checks.md) is the test command, and the manual list to walk after touching anything to do with the browser, the windows or vim.

## Licence

[MIT](LICENSE), with one exception. The application icon under `share/icons` was cut from Buuf by Paul Davey, which is Creative Commons Attribution-NonCommercial-ShareAlike, so those two PNG files carry that licence instead and may not be used commercially. Nothing depends on them: delete them, or put your own image there, and everything left is MIT.

The stylesheet embeds seven of GitHub's Octicons, which are MIT too. `share/mdeus/mermaid.min.js` is mermaid's own script, MIT as well, and carries DOMPurify inside it, which is Apache 2.0 or MPL 2.0 at your choice. `share/mdeus/katex` holds KaTeX, which is MIT, and its fonts, which are under the SIL Open Font License 1.1. [NOTICE](NOTICE) carries their notices and the full detail on all four.

## Disclaimer

`mdeus` was created by li9i and coded by Claude. What a time to be alive.
