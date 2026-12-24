"""
Write one markdown document as a single self contained HTML file.

The file has to survive being moved, copied to another machine or sent to
somebody, so it carries everything it needs: the images the document points at
are embedded as data: URIs, and the stylesheet and the page script are inlined
whole from the ones a served reading uses.

That last part is the whole design. A printed copy is the reading page with the
document baked into it rather than fetched, so the themes, the contents list and
the names the headings are given are the reading's own and are not written a
second time here. The one request the page draws from is answered from the baked
document by the short script below, and everything else it would ask for is
refused. Changing the theme or opening the contents list therefore affects
that one file and stores nothing.

The one script a reading loads that no copy carries is the one that draws a
mermaid diagram. It is megabytes, so a diagram in a copy reads as the fence it
was written as. KaTeX, which draws the equations, is carried with its fonts by
a copy of a document that has an equation in it, and by no other copy.

Links to other markdown documents are left exactly as they were written. There
is nothing behind the file to render a target, so following one is the
browser's business and not this module's.
"""

import base64
import hashlib
import json
import mimetypes
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

from render import render_document
from server import ASSET_DIR, page_html, resolve_inside
from state import load_copied, load_highlights, load_state

CACHE_DIR = Path.home() / '.cache' / 'mdeus'
EQUATION = 'class="math"'
FONT = re.compile(r'src:url\(([^)]+\.woff2)\)[^}]*')
KATEX_DIR = ASSET_DIR / 'katex'
STUB = """\
window.fetch = (path) => {
  const answers = { '/doc': DOC };
  const body = answers[path];
  return Promise.resolve({
    ok: body !== undefined,
    json: () => Promise.resolve(body),
  });
};

[
  ['auxclick', 'a'],
  ['click', 'a:not([href^="#"])'],
].forEach(([press, link]) =>
  document.querySelector('.doc').addEventListener(
    press,
    (event) => {
      if (event.target.closest(link)) {
        event.stopPropagation();
      }
    },
    true
  )
);
"""


def cache_path(source):
    """Return the file a document is printed to.

    The name carries a digest of the absolute source path, so two documents
    called README.md in two projects never land on each other, and printing the
    same document again overwrites the copy it made last time.
    """
    digest = hashlib.sha1(str(source).encode('utf-8')).hexdigest()[:8]
    return CACHE_DIR / f'{source.stem}-{digest}.html'


@lru_cache(maxsize=None)
def data_uri(path):
    """Return a file as the data: URI that stands in for it.

    Held for as long as one export runs, so a logo used in ten places is read
    and encoded once rather than ten times.
    """
    kind = mimetypes.guess_type(path)[0] or 'application/octet-stream'
    payload = base64.b64encode(path.read_bytes()).decode('ascii')
    return f'data:{kind};base64,{payload}'


def embedded_image(root):
    """Return what writes every image inside the tree as the bytes of the file.

    An image the document reaches for by any other means is left alone. An
    absolute path, an http address or a name resolving outside the tree all
    stay as they are, the same way a link to another document does.
    """

    def embed(target):
        """Return one image as its own bytes, or as the target that was there."""
        path = resolve_inside(root, unquote(target))
        return target if path is None else data_uri(path)

    return embed


def katex_script():
    """Return the script that draws equations, under the licence it asks for."""
    licence = (KATEX_DIR / 'LICENSE').read_text(encoding='utf-8')
    script = (KATEX_DIR / 'katex.min.js').read_text(encoding='utf-8')
    return f'    <script>\n/*\n{licence}*/\n{script}\n    </script>\n'


def katex_styles():
    """Return the stylesheet equations are drawn with, its fonts inside it.

    The stylesheet names each font in three formats. Every browser takes the
    first, so that one is written in as bytes and the other two are dropped.
    """
    styles = (KATEX_DIR / 'katex.min.css').read_text(encoding='utf-8')
    return FONT.sub(
        lambda found: f'src:url({data_uri(KATEX_DIR / found.group(1))})', styles
    )


def printed_page(document):
    """Return the whole file: the reading page, its stylesheet, and the document."""
    styles = (ASSET_DIR / 'themes.css').read_text(encoding='utf-8')
    page = (ASSET_DIR / 'page.js').read_text(encoding='utf-8')
    drawing = ''
    if any(EQUATION in block['html'] for block in document['blocks']):
        styles = f'{katex_styles()}\n{styles}'
        drawing = katex_script()
    return page_html(
        document['name'],
        document['state'],
        f'    <style>\n{styles}\n    </style>',
        f'    <script>\n{stub_script(document)}\n    </script>\n'
        f'{drawing}'
        f'    <script>\n{page}\n    </script>\n',
    )


def stub_script(document):
    """Return the script that answers the reading page from the printed document."""
    baked = json.dumps(document).replace('</', '<\\/')
    return f'const DOC = {baked};\n\n{STUB}'


def write_export(source):
    """Write a document as one self contained file and return where it went."""
    source = source.resolve()
    rendered = render_document(
        source.read_text(encoding='utf-8'), image_src=embedded_image(source.parent)
    )
    document = {
        'blocks': rendered['blocks'],
        'copied': load_copied(source),
        'highlights': load_highlights(source),
        'mtime': 0,
        'name': source.name,
        'outline': rendered['outline'],
        'state': load_state(source),
    }
    path = cache_path(source)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(printed_page(document), encoding='utf-8')
    data_uri.cache_clear()
    return path
