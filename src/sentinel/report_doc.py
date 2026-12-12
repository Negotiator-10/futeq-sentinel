"""The report's document structure, and the writers that turn it into text (#034 item 8).

`sentinel.report` builds one structure for day D: a tuple of blocks. A writer turns it into
text, so whether a result is shown, refused, not run or inconsistent is decided once, in the
report, and no writer can decide it differently. Plumbing, by Claude, 20 Nov 2026.

The blocks map one to one onto the Markdown the report has always written:

    Heading(level, text)       "## text"
    Line(text, mark)           one line of prose; `mark` puts ASSUMED beside it in HTML
    Item(text, depth, anchor)  "- text", indented two spaces per depth; `anchor` is its HTML id
    Table(header, rows, marked)
                               a header line, the "|---|" line and one line per row; the
                               columns in `marked` get ASSUMED beside each cell in HTML
    Blank()                    an empty line
    Rule()                     "---"
    Missing(kind, blocks)      a result that is not there (refused, not run, inconsistent, not
                               priced, ...), or a header line that must not read as fine
                               (stale, unknown): its blocks as they are in Markdown, boxed in
                               HTML under the kind in capitals (#034 item 5 (a) and (d))
    Section(number, title, state, blocks, detail)
                               "## number. title", then the blocks; `state` is the section's
                               state word and `detail` its one line, for the HTML summary and
                               contents (#034 items 3 and 5 (b))

Text in a block is Markdown inline text: `**bold**` and `` `code` `` are the only markup. The
Markdown writer writes it unchanged; the HTML writer escapes it, then turns those two into
<strong> and <code>. A table cell is data and takes no markup in HTML.

The HTML page (`Page`, `html_page()`) is one self-contained file (#034 item 2): inline CSS, system
fonts, no script, no external font, stylesheet or image, black and white, and nothing that
depends on when it was written, so the same blocks always give the same bytes.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from enum import Enum

import jinja2
from markupsafe import Markup

__all__ = [
    "State", "Heading", "Line", "Item", "Table", "Blank", "Rule", "Missing", "Section",
    "Block", "markdown_lines", "markdown", "SummaryRow", "Page", "html_page", "ASSUMED_ANCHOR",
]

ASSUMED_ANCHOR = "assumed"


class State(Enum):
    """A section's state word (#034 items 3 and 5 (b), and the addendum): never a bare count."""

    SHOWN = "shown"
    NOTHING_FOUND = "nothing found"
    NOTHING_HELD = "nothing held"
    REFUSED = "refused"
    NOT_RUN = "not run"
    INCONSISTENT = "inconsistent"


@dataclass(frozen=True)
class Heading:
    level: int
    text: str


@dataclass(frozen=True)
class Line:
    text: str
    mark: bool = False


@dataclass(frozen=True)
class Item:
    text: str
    depth: int = 0
    anchor: str = ""


@dataclass(frozen=True)
class Table:
    """Never empty and never with a blank cell (#015, #034 item 5 (a)): a table with nothing in
    it, or a cell with nothing in it, would read as "nothing to show"."""

    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    marked: tuple[int, ...] = ()

    def __post_init__(self):
        if not self.rows:
            raise ValueError(f"a table with no rows under {self.header}: say why instead")
        for row in self.rows:
            if len(row) != len(self.header):
                raise ValueError(f"a row of {len(row)} cells under {len(self.header)} columns")
            for header, cell in zip(self.header, row):
                if not isinstance(cell, str) or not cell.strip():
                    raise ValueError(f"a blank cell under {header!r} in {row}")
        for i in self.marked:
            if not 0 <= i < len(self.header):
                raise ValueError(f"marked column {i} is not one of {len(self.header)}")


@dataclass(frozen=True)
class Blank:
    pass


@dataclass(frozen=True)
class Rule:
    pass


@dataclass(frozen=True)
class Missing:
    """A result that is not there. `kind` is the word the report uses for it ("refused", "not
    run", "inconsistent", "not priced", ...); the blocks say what and why."""

    kind: str
    blocks: tuple

    def __post_init__(self):
        if not self.blocks:
            raise ValueError(f"a {self.kind} block that says nothing")


@dataclass(frozen=True)
class Section:
    number: int
    title: str
    state: State
    blocks: tuple
    detail: str = ""

    @property
    def heading(self) -> str:
        return f"{self.number}. {self.title}"


Block = Heading | Line | Item | Table | Blank | Rule | Missing | Section


# == Markdown ===============================================================================


def _cell(text: str) -> str:
    """A pipe inside a cell would end it early in Markdown."""
    return text.replace("|", "/")


def markdown_lines(blocks) -> list[str]:
    """The Markdown lines for a sequence of blocks, without line ends."""
    out: list[str] = []
    for b in blocks:
        if isinstance(b, Section):
            out.append(f"## {b.heading}")
            out += markdown_lines(b.blocks)
        elif isinstance(b, Missing):
            out += markdown_lines(b.blocks)
        elif isinstance(b, Heading):
            out.append(f"{'#' * b.level} {b.text}")
        elif isinstance(b, Line):
            out.append(b.text)
        elif isinstance(b, Item):
            out.append(f"{'  ' * b.depth}- {b.text}")
        elif isinstance(b, Table):
            out.append("| " + " | ".join(b.header) + " |")
            out.append("|" + "---|" * len(b.header))
            out += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in b.rows]
        elif isinstance(b, Blank):
            out.append("")
        elif isinstance(b, Rule):
            out.append("---")
        else:
            raise TypeError(f"not a report block: {type(b).__name__}")
    return out


def markdown(blocks) -> str:
    """The whole report as Markdown: its lines, each ended by a newline."""
    return "\n".join(markdown_lines(blocks)) + "\n"


# == HTML ===================================================================================


@dataclass(frozen=True)
class SummaryRow:
    """One line of the one-screen summary (#034 item 3): an item, its state word, its detail.
    The state is never left out, so a count can never stand for a state."""

    item: str
    state: str
    detail: str
    mark: bool = False

    def __post_init__(self):
        for name in ("item", "state", "detail"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"a summary row with no {name}: {self!r}")
        if self.state[0].isdigit():
            raise ValueError(f"a state word, not a count: {self.state!r}")


@dataclass(frozen=True)
class Page:
    """The HTML page: the head blocks (title, run and the circulars lines), then the summary and
    the contents, then the blocks (the sections and the footer). `note` is a boxed line above
    everything, used only by the synthetic samples."""

    title: str
    summary: tuple[SummaryRow, ...]
    blocks: tuple
    head: tuple = ()
    note: str = ""


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


_INLINE = re.compile(r"(\*\*.+?\*\*|`[^`]+`)")


def _inline(text: str) -> str:
    """Escaped text with `**bold**` and `` `code` `` turned into <strong> and <code>."""
    out = []
    for part in _INLINE.split(text):
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append(f"<strong>{_esc(part[2:-2])}</strong>")
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            out.append(f"<code>{_esc(part[1:-1])}</code>")
        else:
            out.append(_esc(part))
    return "".join(out)


MARK = f' <a class="mark" href="#{ASSUMED_ANCHOR}">ASSUMED</a>'


def _items(items: list[Item]) -> str:
    """A list of items, depth 0 and 1, as nested <ul>."""
    if items[0].depth != 0:
        raise ValueError(f"a list cannot start at depth {items[0].depth}")
    tops: list[tuple[Item, list[Item]]] = []
    for item in items:
        if item.depth == 0:
            tops.append((item, []))
        elif item.depth == 1:
            tops[-1][1].append(item)
        else:
            raise ValueError(f"depth {item.depth} is not supported")
    lines = []
    for top, children in tops:
        anchor = f' id="{top.anchor}"' if top.anchor else ""
        li = f"<li{anchor}>{_inline(top.text)}"
        if children:
            li += "\n<ul>\n" + "\n".join(f"<li>{_inline(c.text)}</li>" for c in children) + "\n</ul>"
        lines.append(li + "</li>")
    return "<ul>\n" + "\n".join(lines) + "\n</ul>"


def _table(t: Table, cls: str = "") -> str:
    head = "".join(f"<th>{_esc(h)}</th>" for h in t.header)
    rows = []
    for row in t.rows:
        cells = "".join(f"<td>{_esc(c)}{MARK if i in t.marked else ''}</td>"
                        for i, c in enumerate(row))
        rows.append(f"<tr>{cells}</tr>")
    attr = f' class="{cls}"' if cls else ""
    return (f"<table{attr}>\n<thead><tr>{head}</tr></thead>\n<tbody>\n" + "\n".join(rows)
            + "\n</tbody>\n</table>")


def html_blocks(blocks) -> list[str]:
    """The HTML for a sequence of blocks: one string per element. Consecutive lines make one
    paragraph and consecutive items one list; a blank line, or any other block, ends them."""
    out: list[str] = []
    para: list[str] = []
    items: list[Item] = []

    def flush():
        if para:
            out.append("<p>" + "<br>\n".join(para) + "</p>")
            para.clear()
        if items:
            out.append(_items(items))
            items.clear()

    for b in blocks:
        if isinstance(b, Line):
            if items:
                flush()
            para.append(_inline(b.text) + (MARK if b.mark else ""))
            continue
        if isinstance(b, Item):
            if para:
                flush()
            items.append(b)
            continue
        flush()
        if isinstance(b, Blank):
            continue
        if isinstance(b, Section):
            out.append(f'<section id="s{b.number}">\n<h2>{_esc(b.heading)}</h2>')
            out += html_blocks(b.blocks)
            out.append("</section>")
        elif isinstance(b, Missing):
            out.append(f'<div class="missing">\n<p class="kind">{_esc(b.kind.upper())}</p>')
            out += html_blocks(b.blocks)
            out.append("</div>")
        elif isinstance(b, Heading):
            out.append(f"<h{b.level}>{_inline(b.text)}</h{b.level}>")
        elif isinstance(b, Table):
            out.append(_table(b))
        elif isinstance(b, Rule):
            out.append("<hr>")
        else:
            raise TypeError(f"not a report block: {type(b).__name__}")
    flush()
    return out


def _summary(rows: tuple[SummaryRow, ...]) -> list[str]:
    if not rows:
        return []
    body = "\n".join(f"<tr><td>{_esc(r.item)}</td><td>{_esc(r.state)}</td>"
                     f"<td>{_esc(r.detail)}{MARK if r.mark else ''}</td></tr>" for r in rows)
    return ["<h2>Summary</h2>",
            '<table class="summary">\n<thead><tr><th>item</th><th>state</th><th>detail</th>'
            "</tr></thead>\n<tbody>\n" + body + "\n</tbody>\n</table>"]


def _contents(blocks) -> list[str]:
    sections = [b for b in blocks if isinstance(b, Section)]
    if not sections:
        return []
    lines = "\n".join(f'<li><a href="#s{s.number}">{_esc(s.heading)}</a> '
                      f'<span class="state">{_esc(s.state.value)}</span></li>' for s in sections)
    # A plain list: each heading already carries its section's number.
    return ['<nav class="contents">\n<h2>Contents</h2>\n<ul>\n' + lines + "\n</ul>\n</nav>"]


CSS = """\
body { margin: 0; background: #fff; color: #000;
  font: 15px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
main { max-width: 72rem; margin: 0 auto; padding: 1rem; }
h1 { font-size: 1.5rem; margin: 0 0 .5rem; }
h2 { font-size: 1.15rem; margin: 1.6rem 0 .5rem; padding-bottom: .2rem;
  border-bottom: 1px solid #000; }
h3 { font-size: 1rem; margin: 1rem 0 .4rem; }
p, ul, ol { margin: .4rem 0; }
a { color: #000; }
code { font-family: ui-monospace, Consolas, "Courier New", monospace; font-size: .88em;
  overflow-wrap: anywhere; }
table { border-collapse: collapse; margin: .5rem 0; display: block; overflow-x: auto;
  max-width: 100%; }
th, td { border: 1px solid #000; padding: .2rem .45rem; text-align: left; vertical-align: top; }
th { font-weight: bold; }
.summary td:nth-child(2) { font-weight: bold; white-space: nowrap; }
.missing { border: 2px solid #000; padding: .35rem .6rem; margin: .5rem 0; }
.missing .kind { font-weight: bold; letter-spacing: .06em; margin: 0 0 .25rem; }
.note { border: 1px dashed #000; padding: .35rem .6rem; margin: 0 0 1rem; }
.mark { font-size: .72em; font-weight: bold; border: 1px solid #000; padding: 0 .2em;
  text-decoration: none; white-space: nowrap; }
.contents ul { list-style: none; padding-left: 0; }
.state { font-style: italic; }
hr { border: 0; border-top: 1px solid #000; margin: 1.5rem 0 .5rem; }
@media print {
  @page { margin: 14mm; }
  body { font-size: 9.5pt; }
  main { max-width: none; padding: 0; }
  table { display: table; }
  .missing, tr, .summary { break-inside: avoid; }
  h2 { break-after: avoid; }
  a { text-decoration: none; }
}
"""

_FRAME = jinja2.Environment(autoescape=True, keep_trailing_newline=True).from_string("""\
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ title }}</title>
<style>
{{ css }}</style>
</head>
<body>
<main>
{{ body }}
</main>
</body>
</html>
""")


def html_page(page: Page) -> str:
    """The whole page: note, head, summary, contents, then the sections and the footer."""
    parts: list[str] = []
    if page.note:
        parts.append(f'<div class="note"><p>{_inline(page.note)}</p></div>')
    parts += html_blocks(page.head)
    parts += _summary(page.summary)
    parts += _contents(page.blocks)
    parts += html_blocks(page.blocks)
    return _FRAME.render(title=page.title, css=Markup(CSS), body=Markup("\n".join(parts)))
