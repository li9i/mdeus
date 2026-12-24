"""
Behaviour tests for render.py. Run with: python3 test_render.py

Needs markdown_it, which render.py needs anyway. Nothing else, and no test
framework.
"""

import re
import sys

import render


def aim_ranges(html):
    """Return the lines every finer mark in some rendered HTML says it owns."""
    return [
        (int(start), int(end))
        for start, end in re.findall(r'data-start="(\d+)" data-end="(\d+)"', html)
    ]


AIM_FIXTURE = """\
* first item
* parent text
  * child a
  * child b

| Left | Right |
| --- | --- |
| one | two |

> A quote of one paragraph
> on two source lines.

1. a numbered item

   A second paragraph under it.
"""

ALERT_FIXTURE = """\
> [!NOTE]
> Something worth knowing.

> [!warning]
> The marker is read whatever case it is written in.

> [!CAUTION]

> [!NOTHING]
> Not one of the five, so this stays a quote.

> [!NOTE] on the same line as the words.

> An ordinary quote.
"""

COMPARED_AFTER = """\
# Title

A sentence with the new word in the middle of it.

```
  kept as it was
```

* kept
* added
"""

COMPARED_BEFORE = """\
# Title

A sentence with the old word in the middle of it.

```
  kept as it was
```

* kept
"""

AUTOLINK_FIXTURE = """\
Bare https://example.com/a?b=1 and www.example.org and mail@example.com.

A written [link](http://example.com/page) and `https://example.com/code`.

Not addresses: run install.sh, read notes/other.md, on the example.com host.
"""

EQUATION_FIXTURE = r"""# The role of $m_1$

$k$ is 3 and $a_{1}\,b_{2}$ is $\{x\}$, in *one* line.

$$J = \begin{pmatrix} a & b \\ c & d \end{pmatrix}$$

> $$
> x
> + y
> $$

* an item

  $$z$$

Words $$w$$ in a line.
"""

EMOJI_FIXTURE = """\
Shipped :tada: with a :+1: and an unknown :nonesuch: left alone.

In code: `:tada:`, and in a link [:tada:](notes/other.md).

Not an emoji: 10:30:45.
"""

FOOTNOTE_FIXTURE = """\
A paragraph with a note[^one] in it.

Another paragraph with a second[^two].

[^one]: The first note.

[^two]: The second note, which runs
    onto another line.
"""

LINE_FIXTURE = """\
# A heading

A paragraph.

* first item
* second item

| Left | Right |
| --- | --- |
| one | two |

```
fenced text
```

> A quote on two
> source lines.

---

The last paragraph.
"""

MULTI_LINE_FIXTURE = """\
A paragraph that runs
across three source
lines in total.

```
first line of code
second line of code
```
"""

OUTLINE_FIXTURE = """\
# Top level

## A `code` name

### *Deep* heading

Setext level one
================

Setext level two
----------------
"""

TABLE_FIXTURE = """\
| Left | Right |
| --- | --- |
| one | two |

Some ~~struck out~~ text.
"""

TARGET_FIXTURE = """\
A relative image: ![one](images/diagram.png)

An absolute image: ![two](/usr/share/pixmaps/logo.png)

An image over http: ![three](http://example.com/remote.png)

A relative link to [a document](notes/other.md).

A relative link to [a text file](notes/other.txt).

An absolute link to [a file](/usr/share/doc/README).

A link over http to [example](http://example.com/page.md).
"""

HTML_IMAGE_FIXTURE = """\
<p align="center">
  <img src="images/wide.png" alt="wide" width="900">
</p>

A sized image in a line: <img width="50%" src='shots/a b.png'>.

An absolute one: <img src="/usr/share/pixmaps/logo.png" width="40">

An escaped one: <img src="pics/x&amp;y.png" data-src="pics/kept.png">

Not an image, but code: `<img src="pics/code.png">`
"""

TASK_FIXTURE = """\
- [x] a finished thing
- [ ] an unfinished thing
- an ordinary item

1. [ ] numbered and unfinished

A paragraph holding a literal [x] and [ ] that are not a list.
"""

THREE_HEADING_FIXTURE = """\
# One

## Two

## Three
"""

TWO_HEADING_FIXTURE = """\
# One

## Two
"""


def block_lines(rendered):
    """Return the lines every block of a rendered document stands on."""
    return [
        (block['line_start'], block['line_end']) for block in rendered['blocks']
    ]


def deleted_words(html):
    """Return every word a comparison's HTML marks as deleted."""
    return ''.join(re.findall(r'<del>(.*?)</del>', html, re.S)).split()


def table_cells(html):
    """Return what every cell of every row of a table holds, row by row."""
    return [
        [
            cell.strip()
            for cell in re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', row, re.S)
        ]
        for row in re.findall(r'<tr>(.*?)</tr>', html, re.S)
    ]


def test_a_comparison_keeps_a_removed_column_and_row_on_red():
    """What a table lost stays in its grid, every cell of it deleted.

    A column only the older version has is still drawn, in the place it had,
    so its words are not lost from the comparison. A row only the older
    version has is drawn where it stood.
    """
    older = (
        '| Step | Size | Waits on |\n|---|---|---|\n'
        '| 1 | Small | Nothing |\n| 2 | Large | Step 1 |\n'
    )
    newer = '| Step | Waits on |\n|---|---|\n| 1 | Nothing |\n'
    [table] = render.render_diff(older, newer)['blocks']
    assert table_cells(table['html']) == [
        ['Step', '<del>Size</del>', 'Waits on'],
        ['1', '<del>Small</del>', 'Nothing'],
        ['<del>2</del>', '<del>Large</del>', '<del>Step 1</del>'],
    ], table


def test_a_comparison_keeps_a_word_that_only_gained_or_lost_punctuation():
    """Only the marks around a word are marked when only they changed.

    A full stop, comma or bracket at either end of a word is compared as a
    word of its own. `done` becoming `done.` reads as the full stop inserted,
    rather than as `done.` inserted and `done` deleted, which shows the word
    twice.
    """
    gained = render.render_diff(
        '| Status |\n|---|\n| Draft done |\n',
        '| Status |\n|---|\n| Draft done. Review next. |\n',
    )
    [cell] = gained['blocks']
    assert deleted_words(cell['html']) == [], cell
    assert 'Draft done<ins>. Review next.</ins>' in cell['html'], cell
    lost = render.render_diff('Waits on (step 2).\n', 'Waits on step 2\n')
    [paragraph] = lost['blocks']
    assert 'on <del>(</del>step 2<del>).</del>' in paragraph['html'], paragraph


def test_a_comparison_marks_a_link_by_its_words_alone():
    """A link that came or went is marked by its words and not its address.

    The address is not on the page, so a comparison does not write it there
    either. A link whose address alone changed is left unmarked.
    """
    added = render.render_diff('See step 4.\n', 'See [step 5](#step-5).\n')
    [paragraph] = added['blocks']
    assert 'step-5</a>' not in paragraph['html'], paragraph
    assert 'Link:' not in paragraph['html'], paragraph
    moved = render.render_diff('See [step](#a).\n', 'See [step](#b).\n')
    [paragraph] = moved['blocks']
    assert '<ins>' not in paragraph['html'], paragraph
    assert '<del>' not in paragraph['html'], paragraph


def test_a_comparison_marks_a_table_cell_by_cell():
    """A table that gained a column and a row is compared cell by cell.

    Every word stays in the cell it belongs to. The new column and the new
    row are inserted whole, and a cell whose words changed shows the new and
    the old words in that cell alone. The table stands on the lines the newer
    version has it on.
    """
    older = (
        '| Step | Task | Waits on |\n|---|---|---|\n'
        '| 3 | Write the parser | Steps 1, 2 |\n'
        '| 4 | Collect samples | Nothing |\n'
        '| 5 | Tune the filter | Steps 2, 4 |\n'
    )
    newer = (
        '\n| Step | Task | Status | Waits on |\n|---|---|---|---|\n'
        '| 3 | Write the parser | Code done | Steps 1, 2 |\n'
        '| 4 | Collect samples | Partly done | Lab time |\n'
        '| 4a | Port the driver | Not started | Nothing |\n'
        '| 5 | Tune the filter | Can start | Steps 2, 4 |\n'
    )
    [table] = render.render_diff(older, newer)['blocks']
    assert table_cells(table['html']) == [
        ['Step', 'Task', '<ins>Status</ins>', 'Waits on'],
        ['3', 'Write the parser', '<ins>Code done</ins>', 'Steps 1, 2'],
        [
            '4',
            'Collect samples',
            '<ins>Partly done</ins>',
            '<ins>Lab time</ins> <del>Nothing</del>',
        ],
        [
            '<ins>4a</ins>',
            '<ins>Port the driver</ins>',
            '<ins>Not started</ins>',
            '<ins>Nothing</ins>',
        ],
        ['5', 'Tune the filter', '<ins>Can start</ins>', 'Steps 2, 4'],
    ], table
    [drawn] = render.render_blocks(newer)
    assert (table['line_start'], table['line_end']) == (
        drawn['line_start'], drawn['line_end']
    ), table


def test_a_comparison_marks_the_words_that_changed_where_they_stand():
    """Changed words are marked in their own block, and the rest is untouched.

    A block the two versions share is drawn exactly as a reading draws it, so a
    fence keeps the spaces at the head of its first line. A block that changed
    marks its new words inserted and its old ones deleted, inside the
    paragraph or the item they belong to, and stands on the lines the newer
    version has it on.
    """
    rendered = render.render_diff(COMPARED_BEFORE, COMPARED_AFTER)
    plain = render.render_blocks(COMPARED_AFTER)
    heading, paragraph, fence, items = rendered['blocks']
    assert heading == plain[0], heading
    assert '<ins>new</ins>' in paragraph['html'], paragraph
    assert deleted_words(paragraph['html']) == ['old'], paragraph
    assert fence == plain[2], fence
    assert '<li><ins>added</ins></li>' in items['html'], items
    assert deleted_words(items['html']) == [], items
    for changed, drawn in ((paragraph, plain[1]), (items, plain[3])):
        assert changed['type'] == 'diff', changed
        assert changed['html'].startswith('<div class="diff">'), changed
        assert (changed['line_start'], changed['line_end']) == (
            drawn['line_start'], drawn['line_end']
        ), changed
    assert rendered['outline'] == [], rendered['outline']


def test_a_comparison_marks_an_equation_in_a_line_whole():
    """An equation in a line of text is marked whole, never cut inside.

    The words on either side of it stay outside it, and an equation the two
    versions share carries no mark. One on lines of its own is marked by its
    words, since nothing stands beside it to be drawn in.
    """
    old = 'So now the $a + 2$ goes on, with $m_k$.\n\n$$J = b + c$$\n'
    new = 'So now the $a + 3$ went on, with $m_k$.\n\n$$J = b + d$$\n'
    html = render.joined_html(render.render_diff(old, new)['blocks'])
    assert '<ins><span class="math">$a + 3$</span> went</ins>' in html, html
    assert '<del><span class="math">$a + 2$</span> goes</del>' in html, html
    assert 'with <span class="math">$m_k$</span>.' in html, html
    assert '$$J = b + <ins>d$$</ins> <del>c$$</del>' in html, html


def test_a_comparison_puts_a_deleted_block_after_the_one_it_followed():
    """A block only the older version has stands after its neighbour.

    It has no lines in the newer version to stand on, and the page places every
    block by the line it starts on, so it takes the first line after the block
    it followed, or the first line of all where it led the document.
    """
    middle = render.render_diff('one\n\ntwo\n\nthree\n', 'one\n\nthree\n')
    assert block_lines(middle) == [(1, 1), (2, 2), (3, 3)], middle
    assert deleted_words(middle['blocks'][1]['html']) == ['two'], middle
    leading = render.render_diff('zero\n\none\n', 'one\n')
    assert block_lines(leading) == [(1, 1), (1, 1)], leading


def test_a_document_compared_with_nothing_is_all_inserted_or_all_deleted():
    """A new document is all inserted, and a removed one all deleted.

    git names an empty file for the side a document is missing from, so a
    comparison with nothing on one side is how both of those arrive.
    """
    [added] = render.render_diff('', COMPARED_AFTER)['blocks']
    assert deleted_words(added['html']) == [], added
    assert '<li><ins>added</ins></li>' in added['html'], added
    [removed] = render.render_diff(COMPARED_BEFORE, '')['blocks']
    inserted = re.sub(r'<ins>\s*</ins>', '', removed['html'])
    assert '<ins>' not in inserted, removed
    assert 'old' in deleted_words(removed['html']), removed
    assert (removed['line_start'], removed['line_end']) == (1, 1), removed


def test_aimed_parts_carry_the_lines_they_own():
    """Every part of a block holding fewer lines than the block says which they are.

    A list, a table and a quote are each one block however far they run, and
    without this a click anywhere in one answers with the whole of it. An item,
    a row and a paragraph carry lines of their own, so each is marked with them
    and a click lands where it was made.
    """
    html = ''.join(
        block['html'] for block in render.render_document(AIM_FIXTURE, aimed=True)['blocks']
    )
    assert aim_ranges(html) == [
        (1, 1), (2, 2), (3, 3), (4, 4), (6, 6), (8, 8), (13, 13), (15, 15)
    ], aim_ranges(html)


def test_aimed_tight_item_marks_its_own_text():
    """An item in a tight list is marked through its text and not through the item.

    Such an item has no paragraph of its own in the markup GitHub renders, so
    its text is wrapped to carry the mark. An item with a list under it is
    therefore marked over its own line alone, and the items beneath it keep
    theirs.
    """
    bullets = render.render_document(AIM_FIXTURE, aimed=True)['blocks'][0]['html']
    assert '<span class="aim" data-start="2" data-end="2">parent text</span>' in bullets, bullets
    assert '<span class="aim" data-start="3" data-end="3">child a</span>' in bullets, bullets
    assert '<li class="aim"' not in bullets, bullets


def test_aimed_whole_block_parts_are_left_unmarked():
    """A part holding exactly the block's own lines is not marked a second time."""
    quote = render.render_document(AIM_FIXTURE, aimed=True)['blocks'][2]['html']
    assert '<blockquote>' in quote, quote
    assert 'aim' not in quote, quote


def test_aims_are_only_drawn_where_a_click_can_be_answered():
    """A reading carries the finer marks and a printed copy carries none of them."""
    copied = ''.join(block['html'] for block in render.render_blocks(AIM_FIXTURE))
    assert 'aim' not in copied, copied
    assert 'data-start' not in copied, copied


def test_aims_leave_a_task_list_box_where_a_press_can_find_it():
    """An item marked for aiming still carries the box and the line to tick."""
    bullets = render.render_document(TASK_FIXTURE, aimed=True, tickable=True)['blocks'][0]['html']
    assert 'data-start="1" data-end="1"' in bullets, bullets
    assert f'class="{render.CHECKBOX}" data-line="1"' in bullets, bullets


def test_only_images_beside_the_document_are_retargeted():
    """An image beside the document is written as the caller says. Nothing else moves."""
    document = render.render_document(
        TARGET_FIXTURE, image_src=lambda target: f'served/{target}'
    )
    html = ''.join(block['html'] for block in document['blocks'])
    sources = re.findall(r'src="([^"]*)"', html)
    assert sources == [
        'served/images/diagram.png',
        '/usr/share/pixmaps/logo.png',
        'http://example.com/remote.png',
    ], sources
    assert 'href="notes/other.md"' in html, html


def test_images_written_as_html_beside_the_document_are_retargeted():
    """An <img> tag gets the same target as an image written in markdown."""
    document = render.render_document(
        HTML_IMAGE_FIXTURE, image_src=lambda target: f'served/{target}'
    )
    html = ''.join(block['html'] for block in document['blocks'])
    sources = re.findall(r'(?<![\w-])src="([^"]*)"', html)
    assert sources == [
        'served/images/wide.png',
        'served/shots/a b.png',
        '/usr/share/pixmaps/logo.png',
        'served/pics/x&amp;y.png',
    ], sources
    assert 'width="900"' in html and 'width="50%"' in html, html
    assert 'data-src="pics/kept.png"' in html, html
    assert '&lt;img src=&quot;pics/code.png&quot;&gt;' in html, html


def test_an_svg_carried_in_the_document_is_drawn_only_as_an_image():
    """An SVG written into the document shows as a picture, never as a link."""
    svg = 'data:image/svg+xml;base64,PHN2Zy8+'
    html = render.joined_html(
        render.render_blocks(f'![drawing]({svg})\n\n[open]({svg})\n')
    )
    assert f'<img src="{svg}" alt="drawing" />' in html, html
    assert 'href=' not in html, html


def test_alert_markers_become_callouts():
    """A quote opening on one of GitHub's five markers is drawn as a callout."""
    blocks = render.render_blocks(ALERT_FIXTURE)
    note, warning, caution, unknown, inline, plain = blocks
    assert 'class="markdown-alert markdown-alert-note"' in note['html'], note
    assert '<p class="markdown-alert-title">Note</p>' in note['html'], note
    assert '[!NOTE]' not in note['html'], note
    assert '<p>Something worth knowing.</p>' in note['html'], note
    assert 'markdown-alert-warning' in warning['html'], warning
    assert '<p class="markdown-alert-title">Warning</p>' in warning['html'], warning
    assert 'markdown-alert-caution' in caution['html'], caution
    assert '<p class="markdown-alert-title">Caution</p>' in caution['html'], caution
    for block in (unknown, inline, plain):
        assert '<blockquote>' in block['html'], block
        assert 'markdown-alert' not in block['html'], block
    assert '[!NOTHING]' in unknown['html'], unknown
    assert '[!NOTE] on the same line' in inline['html'], inline


def test_bare_addresses_become_links():
    """A bare web or mail address is a link, as it is on GitHub."""
    html = ''.join(
        block['html'] for block in render.render_blocks(AUTOLINK_FIXTURE)
    )
    assert '<a href="https://example.com/a?b=1">https://example.com/a?b=1</a>' in html, html
    assert '<a href="http://www.example.org">www.example.org</a>' in html, html
    assert '<a href="mailto:mail@example.com">mail@example.com</a>' in html, html
    assert '<code>https://example.com/code</code>' in html, html
    assert 'href="http://install.sh"' not in html, html
    assert 'run install.sh' in html, html
    assert '<a href="http://example.com">' not in html, html
    assert 'the example.com host' in html, html


def test_block_lines_name_their_source():
    """Every block reports the source lines it was built from."""
    blocks = [(block['type'], block['line_start'], block['line_end'])
              for block in render.render_blocks(LINE_FIXTURE)]
    assert blocks == [
        ('heading', 1, 1),
        ('paragraph', 3, 3),
        ('bullet_list', 5, 7),
        ('table', 8, 10),
        ('fence', 12, 14),
        ('blockquote', 16, 17),
        ('hr', 19, 19),
        ('paragraph', 21, 21),
    ], blocks


def test_frozen_fixture_renders_byte_for_byte():
    """The fixture renders exactly as the blocks frozen at the file's end.

    Those blocks are what the renderer that drew these documents beforehand
    produced. Any difference at all, in a tag, an attribute or a line range,
    means a document now reads differently than it used to.
    """
    blocks = render.render_blocks(FROZEN_SOURCE)
    assert len(blocks) == len(FROZEN_BLOCKS), (len(blocks), len(FROZEN_BLOCKS))
    for got, expected in zip(blocks, FROZEN_BLOCKS):
        assert got == expected, (got, expected)


def test_emoji_shortcodes_become_characters():
    """A shortcode GitHub knows is drawn as the character. Everything else stands."""
    blocks = render.render_blocks(EMOJI_FIXTURE)
    prose, code_and_link, clock = blocks
    assert 'Shipped \N{PARTY POPPER} with a \N{THUMBS UP SIGN}' in prose['html'], prose
    assert ':nonesuch:' in prose['html'], prose
    assert '<code>:tada:</code>' in code_and_link['html'], code_and_link
    assert '>\N{PARTY POPPER}</a>' in code_and_link['html'], code_and_link
    assert '10:30:45' in clock['html'], clock


def test_equations_are_kept_as_they_were_written():
    """The text between dollars reaches the page with nothing in it read."""
    blocks = render.render_blocks(EQUATION_FIXTURE)
    heading, prose, matrix, quote, item, line = [
        block['html'] for block in blocks
    ]
    assert '<span class="math">$m_1$</span>' in heading, heading
    assert '<span class="math">$k$</span> is 3' in prose, prose
    assert r'<span class="math">$a_{1}\,b_{2}$</span>' in prose, prose
    assert r'<span class="math">$\{x\}$</span>' in prose, prose
    assert '<em>one</em>' in prose, prose
    assert matrix == (
        r'<p class="math">$$J = \begin{pmatrix} a &amp; b \\ c &amp; d '
        '\\end{pmatrix}$$</p>\n'
    ), matrix
    assert '<p class="math">$$\nx\n+ y\n$$</p>' in quote, quote
    assert '<p class="math">$$z$$</p>' in item, item
    assert 'Words <span class="math">$$w$$</span> in' in line, line
    assert blocks[3]['line_start'] == 7, blocks[3]
    assert blocks[3]['line_end'] == 10, blocks[3]


def test_equations_carry_the_lines_they_own():
    """An equation on its own lines inside an item answers for those lines."""
    blocks = render.render_document(EQUATION_FIXTURE, aimed=True)['blocks']
    assert aim_ranges(blocks[4]['html']) == [(12, 12), (14, 14)], blocks[4]


def test_equations_stand_in_the_outline_as_they_were_written():
    """A heading's equation is part of the text the outline gives for it."""
    outline = render.render_document(EQUATION_FIXTURE)['outline']
    assert outline[0]['text'] == 'The role of $m_1$', outline


def test_dollars_that_hold_no_equation_stay_as_they_are():
    """Prices, shell variables, code and escaped dollars stay plain text.

    The first four were put to GitHub, which draws none of them as equations.
    """
    for text in (
        'It costs $5 and then $10 more.',
        'from $5-$10 today',
        'Set $HOME/bin:$PATH first.',
        'a $ x $ b',
        '`$x$`',
        r'\$x\$',
        '$$ opened and never closed',
    ):
        html = render.render_blocks(text)[0]['html']
        assert 'math' not in html, (text, html)


def test_footnotes_are_collected_and_name_their_source():
    """The notes are gathered into a last block carrying the lines they were defined on."""
    blocks = render.render_blocks(FOOTNOTE_FIXTURE)
    assert len(blocks) == 3, blocks
    first, second, notes = blocks
    assert 'footnote-ref' in first['html'], first
    assert 'footnote-ref' in second['html'], second
    assert 'class="footnotes"' in notes['html'], notes
    assert 'The first note.' in notes['html'], notes
    assert 'onto another line.' in notes['html'], notes
    assert (notes['line_start'], notes['line_end']) == (5, 8), notes


def test_heading_html_carries_no_id():
    """A rendered heading carries no id, whatever level or spelling it has."""
    headings = [block['html']
                for block in render.render_blocks(OUTLINE_FIXTURE)
                if block['type'] == 'heading']
    assert len(headings) == 5, headings
    for html in headings:
        assert 'id=' not in html, html


def test_heading_outline_lists_every_heading():
    """The outline gives the text, level and source line of every heading."""
    outline = render.render_document(OUTLINE_FIXTURE)['outline']
    assert outline == [
        {'text': 'Top level', 'level': 1, 'line': 1},
        {'text': 'A code name', 'level': 2, 'line': 3},
        {'text': 'Deep heading', 'level': 3, 'line': 5},
        {'text': 'Setext level one', 'level': 1, 'line': 7},
        {'text': 'Setext level two', 'level': 2, 'line': 10},
    ], outline


def test_multi_line_block_reports_its_whole_range():
    """A block built from several lines reports the first one and the last."""
    para, fence = render.render_blocks(MULTI_LINE_FIXTURE)
    assert (para['line_start'], para['line_end']) == (1, 3), para
    assert (fence['line_start'], fence['line_end']) == (5, 8), fence


def test_outline_size_drives_the_contents_threshold():
    """Three headings reach the contents threshold and two fall short of it."""
    three = render.render_document(THREE_HEADING_FIXTURE)['outline']
    two = render.render_document(TWO_HEADING_FIXTURE)['outline']
    assert len(three) == 3, three
    assert len(two) == 2, two


def test_table_and_strikethrough_render():
    """The table and strikethrough rules are on, not plain CommonMark alone."""
    blocks = render.render_blocks(TABLE_FIXTURE)
    assert '<table>' in blocks[0]['html'], blocks[0]
    assert '<th>Left</th>' in blocks[0]['html'], blocks[0]
    assert '<s>struck out</s>' in blocks[1]['html'], blocks[1]


def test_task_list_items_become_checkboxes():
    """An item written with a box is drawn as one, ticked or not as it was written."""
    bullets, numbered, prose = render.render_blocks(TASK_FIXTURE)
    assert 'class="contains-task-list"' in bullets['html'], bullets
    ticked, empty, ordinary = bullets['html'].split('<li')[1:]
    assert 'checked' in ticked, ticked
    assert 'checked' not in empty, empty
    assert 'task-list-item-checkbox' in empty, empty
    assert 'disabled' in ticked and 'disabled' in empty, bullets
    assert 'task-list-item' not in ordinary, ordinary
    assert '[x]' not in bullets['html'] and '[ ]' not in bullets['html'], bullets
    assert 'task-list-item-checkbox' in numbered['html'], numbered
    assert '[x]' in prose['html'] and '[ ]' in prose['html'], prose


def test_task_list_boxes_are_live_only_where_a_press_can_land():
    """A reading's boxes can be pressed and name their own line. A copy's cannot.

    A press is answered by rewriting that line of the source, so the box has to
    carry the line: the page has nothing else to say which item was pressed. A
    printed copy has no document behind it to write into, so its boxes stay as a
    rendered document's are.
    """
    document = render.render_document(TASK_FIXTURE, tickable=True)
    bullets, numbered, prose = document['blocks']
    ticked, empty, ordinary = bullets['html'].split('<li')[1:]
    assert 'data-line="1"' in ticked and 'checked' in ticked, ticked
    assert 'data-line="2"' in empty and 'checked' not in empty, empty
    assert 'disabled' not in bullets['html'], bullets
    assert 'data-line="5"' in numbered['html'], numbered
    assert 'data-line' not in ordinary, ordinary
    assert 'data-line' not in prose['html'], prose
    copied = render.render_blocks(TASK_FIXTURE)[0]['html']
    assert 'disabled' in copied and 'data-line' not in copied, copied


FROZEN_SOURCE = """\
# Heading level one

A first paragraph, on one line.

[ref]: http://example.com/reference "Reference title"

A second paragraph that runs across
three source lines, so that a block
spanning several lines is covered.

## Heading level two

### Heading level three

#### Heading level four

##### Heading level five

###### Heading level six

Setext heading level one
========================

Setext heading level two
------------------------

A tight list:

* first item
* second item
* third item

A loose list:

* first item, with a blank line after it

* second item, whose text carries on
  onto a second source line

* third item

A nested list:

* outer item
  * inner item
    * innermost item
* second outer item

An ordered list:

1. first step
2. second step, which runs onto
   a second line
3. third step

A table with an alignment row:

| Left | Centre | Right |
| :--- | :----: | ----: |
| one | two | three |
| a longer cell | another cell | the last cell |
| four | five | six |

A fenced code block with a language:

```python
def add(a, b):
    return a + b
```

A fenced code block without one:

```
plain fenced text
across two lines
```

An indented code block:

    indented code, line one
    indented code, line two

> A blockquote, on two source
> lines.

> An outer blockquote.
>
> > A nested blockquote inside it.

***

Inline styles: `inline code`, ~~strikethrough~~, *emphasis*, **strong**.

A relative image: ![relative](images/diagram.png)

An absolute image path: ![absolute](/usr/share/pixmaps/debian-logo.png)

An image over http: ![remote](http://example.com/remote.png)

A relative link to [another document](notes/other.md).

An absolute link to [a file](/usr/share/doc/README).

A link over http to [example](http://example.com/page).

A reference link to [the reference target][ref], defined near the top.

<div class="raw">
  <p>A raw HTML block.</p>
</div>

The last paragraph.
"""

FROZEN_BLOCKS = [
    {
        'type': 'heading',
        'line_start': 1,
        'line_end': 1,
        'html': '<h1>Heading level one</h1>\n',
    },
    {
        'type': 'paragraph',
        'line_start': 3,
        'line_end': 3,
        'html': '<p>A first paragraph, on one line.</p>\n',
    },
    {
        'type': 'paragraph',
        'line_start': 7,
        'line_end': 9,
        'html': (
            '<p>A second paragraph that runs across\n'
            'three source lines, so that a block\n'
            'spanning several lines is covered.</p>\n'
        ),
    },
    {
        'type': 'heading',
        'line_start': 11,
        'line_end': 11,
        'html': '<h2>Heading level two</h2>\n',
    },
    {
        'type': 'heading',
        'line_start': 13,
        'line_end': 13,
        'html': '<h3>Heading level three</h3>\n',
    },
    {
        'type': 'heading',
        'line_start': 15,
        'line_end': 15,
        'html': '<h4>Heading level four</h4>\n',
    },
    {
        'type': 'heading',
        'line_start': 17,
        'line_end': 17,
        'html': '<h5>Heading level five</h5>\n',
    },
    {
        'type': 'heading',
        'line_start': 19,
        'line_end': 19,
        'html': '<h6>Heading level six</h6>\n',
    },
    {
        'type': 'heading',
        'line_start': 21,
        'line_end': 22,
        'html': '<h1>Setext heading level one</h1>\n',
    },
    {
        'type': 'heading',
        'line_start': 24,
        'line_end': 25,
        'html': '<h2>Setext heading level two</h2>\n',
    },
    {
        'type': 'paragraph',
        'line_start': 27,
        'line_end': 27,
        'html': '<p>A tight list:</p>\n',
    },
    {
        'type': 'bullet_list',
        'line_start': 29,
        'line_end': 32,
        'html': (
            '<ul>\n'
            '<li>first item</li>\n'
            '<li>second item</li>\n'
            '<li>third item</li>\n'
            '</ul>\n'
        ),
    },
    {
        'type': 'paragraph',
        'line_start': 33,
        'line_end': 33,
        'html': '<p>A loose list:</p>\n',
    },
    {
        'type': 'bullet_list',
        'line_start': 35,
        'line_end': 41,
        'html': (
            '<ul>\n'
            '<li>\n'
            '<p>first item, with a blank line after it</p>\n'
            '</li>\n'
            '<li>\n'
            '<p>second item, whose text carries on\n'
            'onto a second source line</p>\n'
            '</li>\n'
            '<li>\n'
            '<p>third item</p>\n'
            '</li>\n'
            '</ul>\n'
        ),
    },
    {
        'type': 'paragraph',
        'line_start': 42,
        'line_end': 42,
        'html': '<p>A nested list:</p>\n',
    },
    {
        'type': 'bullet_list',
        'line_start': 44,
        'line_end': 48,
        'html': (
            '<ul>\n'
            '<li>outer item\n'
            '<ul>\n'
            '<li>inner item\n'
            '<ul>\n'
            '<li>innermost item</li>\n'
            '</ul>\n'
            '</li>\n'
            '</ul>\n'
            '</li>\n'
            '<li>second outer item</li>\n'
            '</ul>\n'
        ),
    },
    {
        'type': 'paragraph',
        'line_start': 49,
        'line_end': 49,
        'html': '<p>An ordered list:</p>\n',
    },
    {
        'type': 'ordered_list',
        'line_start': 51,
        'line_end': 55,
        'html': (
            '<ol>\n'
            '<li>first step</li>\n'
            '<li>second step, which runs onto\n'
            'a second line</li>\n'
            '<li>third step</li>\n'
            '</ol>\n'
        ),
    },
    {
        'type': 'paragraph',
        'line_start': 56,
        'line_end': 56,
        'html': '<p>A table with an alignment row:</p>\n',
    },
    {
        'type': 'table',
        'line_start': 58,
        'line_end': 62,
        'html': (
            '<table>\n'
            '<thead>\n'
            '<tr>\n'
            '<th style="text-align:left">Left</th>\n'
            '<th style="text-align:center">Centre</th>\n'
            '<th style="text-align:right">Right</th>\n'
            '</tr>\n'
            '</thead>\n'
            '<tbody>\n'
            '<tr>\n'
            '<td style="text-align:left">one</td>\n'
            '<td style="text-align:center">two</td>\n'
            '<td style="text-align:right">three</td>\n'
            '</tr>\n'
            '<tr>\n'
            '<td style="text-align:left">a longer cell</td>\n'
            '<td style="text-align:center">another cell</td>\n'
            '<td style="text-align:right">the last cell</td>\n'
            '</tr>\n'
            '<tr>\n'
            '<td style="text-align:left">four</td>\n'
            '<td style="text-align:center">five</td>\n'
            '<td style="text-align:right">six</td>\n'
            '</tr>\n'
            '</tbody>\n'
            '</table>\n'
        ),
    },
    {
        'type': 'paragraph',
        'line_start': 64,
        'line_end': 64,
        'html': '<p>A fenced code block with a language:</p>\n',
    },
    {
        'type': 'fence',
        'line_start': 66,
        'line_end': 69,
        'html': (
            '<pre><code class="language-python">def add(a, b):\n'
            '    return a + b\n'
            '</code></pre>\n'
        ),
    },
    {
        'type': 'paragraph',
        'line_start': 71,
        'line_end': 71,
        'html': '<p>A fenced code block without one:</p>\n',
    },
    {
        'type': 'fence',
        'line_start': 73,
        'line_end': 76,
        'html': (
            '<pre><code>plain fenced text\n'
            'across two lines\n'
            '</code></pre>\n'
        ),
    },
    {
        'type': 'paragraph',
        'line_start': 78,
        'line_end': 78,
        'html': '<p>An indented code block:</p>\n',
    },
    {
        'type': 'code_block',
        'line_start': 80,
        'line_end': 81,
        'html': (
            '<pre><code>indented code, line one\n'
            'indented code, line two\n'
            '</code></pre>\n'
        ),
    },
    {
        'type': 'blockquote',
        'line_start': 83,
        'line_end': 84,
        'html': (
            '<blockquote>\n'
            '<p>A blockquote, on two source\n'
            'lines.</p>\n'
            '</blockquote>\n'
        ),
    },
    {
        'type': 'blockquote',
        'line_start': 86,
        'line_end': 88,
        'html': (
            '<blockquote>\n'
            '<p>An outer blockquote.</p>\n'
            '<blockquote>\n'
            '<p>A nested blockquote inside it.</p>\n'
            '</blockquote>\n'
            '</blockquote>\n'
        ),
    },
    {
        'type': 'hr',
        'line_start': 90,
        'line_end': 90,
        'html': '<hr />\n',
    },
    {
        'type': 'paragraph',
        'line_start': 92,
        'line_end': 92,
        'html': '<p>Inline styles: <code>inline code</code>, <s>strikethrough</s>, <em>emphasis</em>, <strong>strong</strong>.</p>\n',
    },
    {
        'type': 'paragraph',
        'line_start': 94,
        'line_end': 94,
        'html': '<p>A relative image: <img src="images/diagram.png" alt="relative" /></p>\n',
    },
    {
        'type': 'paragraph',
        'line_start': 96,
        'line_end': 96,
        'html': '<p>An absolute image path: <img src="/usr/share/pixmaps/debian-logo.png" alt="absolute" /></p>\n',
    },
    {
        'type': 'paragraph',
        'line_start': 98,
        'line_end': 98,
        'html': '<p>An image over http: <img src="http://example.com/remote.png" alt="remote" /></p>\n',
    },
    {
        'type': 'paragraph',
        'line_start': 100,
        'line_end': 100,
        'html': '<p>A relative link to <a href="notes/other.md">another document</a>.</p>\n',
    },
    {
        'type': 'paragraph',
        'line_start': 102,
        'line_end': 102,
        'html': '<p>An absolute link to <a href="/usr/share/doc/README">a file</a>.</p>\n',
    },
    {
        'type': 'paragraph',
        'line_start': 104,
        'line_end': 104,
        'html': '<p>A link over http to <a href="http://example.com/page">example</a>.</p>\n',
    },
    {
        'type': 'paragraph',
        'line_start': 106,
        'line_end': 106,
        'html': '<p>A reference link to <a href="http://example.com/reference" title="Reference title">the reference target</a>, defined near the top.</p>\n',
    },
    {
        'type': 'html_block',
        'line_start': 108,
        'line_end': 110,
        'html': (
            '<div class="raw">\n'
            '  <p>A raw HTML block.</p>\n'
            '</div>\n'
        ),
    },
    {
        'type': 'paragraph',
        'line_start': 112,
        'line_end': 112,
        'html': '<p>The last paragraph.</p>\n',
    },
]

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
    print(f'\n{len(tests)} tests, {failed} failed')
    sys.exit(1 if failed else 0)
