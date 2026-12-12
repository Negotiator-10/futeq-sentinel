"""The evening report as HTML (#034). Plumbing, by Claude, 20 Nov 2026, written before the HTML
writer. Every day is from the synthetic window and the made-up books in the runner tests.

What the page must do, from #034 and its addendum:
  * item 1   HTML only, with a print stylesheet;
  * item 2   one self-contained file: no script, no external font, stylesheet or image, black
             and white, no render-time timestamp, so the same store gives the same bytes;
  * item 3   the sections in #019's order, under a one-screen summary whose every item has a
             state word, never a bare count;
  * item 5   (a) a missing result in a box, in the Markdown's own words; never an empty table or
             a blank cell; (b) a contents list with each section's state; (c) ASSUMED beside
             every penalty figure, tied to the footer's assumed rules; (d) the stale-circulars
             lines, and "Under review in this run: unknown", boxed at the top, above the summary;
  * item 6   reports/D.html beside reports/D.md;
  * addendum the summary and contents in the HTML only; "nothing held" a sixth state word; an
             NSE line in the summary with the not-compared count beside it.
"""

from __future__ import annotations

import re

import pytest

from sentinel import report, runner
from sentinel.report_doc import (
    Blank, Item, Line, Missing, Section, State, SummaryRow, Table, html_page, Page,
)
from sentinel.store import RunOutcome
from tests.test_circular_log import ONE_LOGGED_CHECK, write_log
from tests.test_runner import COMPLETE, HOLIDAY, NO_LIST, synthetic_paths
from tests.test_runner_circulars import with_tracking
from tests.test_runner_penalty import write_cm
from tests.test_runner_row6 import FLAT_BOTH, HOLD, paths_for
from tests.test_runner_row7 import D12, D13, row7_paths


def page(*blocks, summary=(), title="t"):
    return html_page(Page(title=title, summary=tuple(summary), blocks=tuple(blocks)))


def body(html: str) -> str:
    return html.split("<body>", 1)[1]


def run_ok(paths, day):
    assert runner.run_day(day, paths) is RunOutcome.COMPLETED
    return paths


def summary_rows(html: str) -> dict[str, tuple[str, str]]:
    """{item: (state, detail)} from the summary table, tags stripped."""
    table = html.split('<table class="summary">', 1)[1].split("</table>", 1)[0]
    rows = {}
    for tr in re.findall(r"<tr>(.*?)</tr>", table, re.S)[1:]:
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td>(.*?)</td>", tr, re.S)]
        rows[cells[0]] = (cells[1], cells[2])
    return rows


def contents(html: str) -> dict[str, str]:
    """{section heading: state} from the contents list."""
    nav = html.split('<nav class="contents">', 1)[1].split("</nav>", 1)[0]
    return {h: s for h, s in re.findall(r'<a href="#s\d+">(.*?)</a> <span class="state">(.*?)</span>',
                                        nav)}


# ================================================================ the writer alone

def test_text_is_escaped():
    # Quotes matter only inside attributes, and no text goes into one except the fixed anchors.
    out = page(Line("<b>M&M</b> \"x\" NSE's"))
    assert "&lt;b&gt;M&amp;M&lt;/b&gt; \"x\" NSE's" in out
    assert "<b>M&amp;M" not in out


def test_bold_and_code_become_strong_and_code():
    out = page(Line("**Run** `abc12345` done"))
    assert "<strong>Run</strong> <code>abc12345</code> done" in out


def test_a_cell_is_escaped_keeps_its_pipe_and_takes_no_markup():
    out = page(Table(("a", "b"), (("x|y", "**<z>**"),)))
    assert "<td>x|y</td>" in out
    assert "<td>**&lt;z&gt;**</td>" in out


def test_an_empty_table_is_refused():
    with pytest.raises(ValueError, match="no rows"):
        Table(("a",), ())


@pytest.mark.parametrize("cell", ["", "  "])
def test_a_blank_cell_is_refused(cell):
    with pytest.raises(ValueError, match="blank cell"):
        Table(("a", "b"), (("x", cell),))


def test_a_missing_result_is_boxed_with_its_kind_in_capitals():
    out = page(Missing("not priced", (Item("H1 QUIETCO: not priced: no close."),)))
    assert '<div class="missing">' in out
    assert '<p class="kind">NOT PRICED</p>' in out
    assert "<li>H1 QUIETCO: not priced: no close.</li>" in out


def test_consecutive_lines_share_a_paragraph_and_a_blank_ends_it():
    out = page(Line("one"), Line("two"), Blank(), Line("three"))
    assert "<p>one<br>\ntwo</p>" in out
    assert "<p>three</p>" in out


def test_items_nest_by_depth():
    out = page(Item("inputs:"), Item("`a` `1`", depth=1), Item("`b` `2`", depth=1), Item("after"))
    assert re.search(r"<li>inputs:\n<ul>\n<li><code>a</code> <code>1</code></li>\n"
                     r"<li><code>b</code> <code>2</code></li>\n</ul></li>\n<li>after</li>", out)


def test_a_section_is_anchored_and_listed_in_the_contents_with_its_state():
    out = page(Section(3, "Row 6 breaches", State.REFUSED,
                       (Missing("refused", (Line("Refused: x."),)),), "x"))
    assert '<section id="s3">' in out and "<h2>3. Row 6 breaches</h2>" in out
    assert contents(out) == {"3. Row 6 breaches": "refused"}


def test_nothing_held_is_a_state_word():
    assert State.NOTHING_HELD.value == "nothing held"
    assert [s.value for s in State] == ["shown", "nothing found", "nothing held", "refused",
                                        "not run", "inconsistent"]


def test_a_marked_line_and_column_say_assumed_and_link_to_the_footer():
    out = page(Table(("p", "q"), (("1", "2"),), marked=(1,)), Line("Totals", mark=True),
               Item("assumed rules: x", anchor="assumed"))
    assert '<td>1</td><td>2 <a class="mark" href="#assumed">ASSUMED</a></td>' in out
    assert 'Totals <a class="mark" href="#assumed">ASSUMED</a>' in out
    assert '<li id="assumed">assumed rules: x</li>' in out


def test_the_summary_is_a_table_of_item_state_and_detail():
    out = page(Line("x"), summary=[SummaryRow("Row 7", State.REFUSED.value, "missing: <a>")])
    assert summary_rows(out) == {"Row 7": ("refused", "missing: <a>".replace("<", "&lt;")
                                            .replace(">", "&gt;"))}


def test_a_summary_row_with_no_state_is_refused():
    with pytest.raises(ValueError, match="state"):
        SummaryRow("Row 7", "", "x")


def test_the_page_is_self_contained():
    out = page(Line("x"), summary=[SummaryRow("a", "shown", "b")])
    for banned in ("<script", "<link", "src=", "@import", "@font-face", "url(", "http://",
                   "https://"):
        assert banned not in out, banned
    assert out.startswith("<!doctype html>\n")
    assert '<meta charset="utf-8">' in out


def test_the_style_is_black_and_white_with_a_print_stylesheet():
    out = page(Line("x"))
    style = out.split("<style>", 1)[1].split("</style>", 1)[0]
    colours = set(re.findall(r"#[0-9a-fA-F]{3,6}\b", style))
    assert colours <= {"#000", "#fff"}, colours
    for word in ("rgb(", "hsl(", "red", "green", "blue", "orange", "yellow", "grey", "gray"):
        assert word not in style, word
    assert "@media print" in style


# ================================================================ the page, on real runs

def test_the_same_store_gives_the_same_bytes(tmp_path):
    paths = run_ok(synthetic_paths(tmp_path), COMPLETE)
    assert report.render_html(COMPLETE, paths) == report.render_html(COMPLETE, paths)


def test_the_page_carries_no_time_but_the_runs_own(tmp_path):
    paths = run_ok(synthetic_paths(tmp_path), COMPLETE)
    html = report.render_html(COMPLETE, paths)
    times = set(re.findall(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[.\d]*\+00:00", html))
    md_times = set(re.findall(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[.\d]*\+00:00",
                              report.render(COMPLETE, paths)))
    assert times == md_times


def test_the_sections_come_in_019s_order_after_the_summary(tmp_path):
    html = report.render_html(COMPLETE, run_ok(synthetic_paths(tmp_path), COMPLETE))
    marks = ['<table class="summary">', '<nav class="contents">'] + [
        f'<section id="s{n}">' for n in range(1, 10)] + ["<h3>Audit</h3>"]
    positions = [html.index(m) for m in marks]
    assert positions == sorted(positions)


def test_every_section_is_in_the_contents_with_its_own_state(tmp_path):
    html = report.render_html(NO_LIST, run_ok(synthetic_paths(tmp_path), NO_LIST))
    got = contents(html)
    assert got["1. Refusals"] == "shown"
    assert got["3. Row 6 breaches"] == "refused"
    assert got["4. Row 7: entity limits"] == "refused"
    assert got["8. FutEq OI from public data"] == "refused"
    assert len(got) == 9


def test_row_6_none_and_row_7_refused_never_read_as_zero(tmp_path):
    """Chintamani's case: row 7 refused and row 6 checked with no breach."""
    paths = paths_for(tmp_path, book={D12: [("TMA", "C1", HOLD, 5)],
                                      D13: [("TMA", "C1", HOLD, 5)]})
    paths.holders().unlink()
    html = report.render_html(D13, run_ok(paths, D13))
    rows = summary_rows(html)
    state6, detail6 = rows["Row 6 breaches"]
    state7, detail7 = rows["Row 7 breaches"]
    assert state6 == "nothing found" and detail6.startswith("None: 1 account-scrip check(s)")
    assert state7 == "refused" and "missing: holders.csv" in detail7
    assert rows["Penalties"][0] == "refused"
    summary = html.split('<table class="summary">', 1)[1].split("</table>", 1)[0]
    assert not re.search(r"\b0 breach", summary)
    assert contents(html)["3. Row 6 breaches"] == "nothing found"
    assert contents(html)["4. Row 7: entity limits"] == "refused"


def test_every_summary_item_has_a_state_word(tmp_path):
    html = report.render_html(COMPLETE, run_ok(synthetic_paths(tmp_path), COMPLETE))
    rows = summary_rows(html)
    assert list(rows) == ["Run", "Circulars", "NSE's ban list", "Tomorrow's ban",
                          "Row 6 breaches", "Row 7 breaches", "Penalties", "Refusals",
                          "Data-quality monitors"]
    for item, (state, _detail) in rows.items():
        assert state and not state[0].isdigit(), item


def test_the_nse_line_says_agreed_with_the_not_compared_count_beside_it(tmp_path):
    html = report.render_html(NO_LIST, run_ok(synthetic_paths(tmp_path), NO_LIST))
    state, detail = summary_rows(html)["NSE's ban list"]
    assert state == "nothing found"
    assert detail == "agreed: 2; not compared: 5"


def test_the_nse_line_counts_disagreements(tmp_path, monkeypatch):
    from sentinel.report import Disagreement, FlagComparison
    paths = run_ok(synthetic_paths(tmp_path), COMPLETE)
    monkeypatch.setattr(report, "flag_disagreements", lambda rows, f: FlagComparison(
        (Disagreement("INE000E01011", "ENTRYCO", False, True),), (), 6))
    state, detail = summary_rows(report.render_html(COMPLETE, paths))["NSE's ban list"]
    assert state == "shown" and detail == "1 disagreement(s); agreed: 6; not compared: 0"


def test_a_flat_book_is_nothing_held(tmp_path):
    html = report.render_html(D13, run_ok(paths_for(tmp_path, book=FLAT_BOTH), D13))
    assert contents(html)["3. Row 6 breaches"] == "nothing held"
    assert contents(html)["4. Row 7: entity limits"] == "nothing held"
    assert summary_rows(html)["Row 7 breaches"][0] == "nothing held"


def test_a_breach_and_its_penalty_reach_the_summary_marked_assumed(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13)
    html = report.render_html(D13, run_ok(paths, D13))
    rows = summary_rows(html)
    assert rows["Row 7 breaches"] == ("shown", "1 of 3 check(s) breached")
    assert rows["Penalties"][0] == "shown"
    assert rows["Penalties"][1].startswith("active Rs 20,000.00; passive Rs 0.00; unknown Rs 0.00")
    assert rows["Penalties"][1].endswith("ASSUMED")
    s4 = html.split('<section id="s4">', 1)[1].split("</section>", 1)[0]
    assert '<td>Rs 20,000.00 <a class="mark" href="#assumed">ASSUMED</a></td>' in s4
    assert s4.count('class="mark"') == 2                 # the one penalty cell and the totals
    assert '<li id="assumed">assumed rules, used without a citation: ' in html


def test_an_unpriced_breach_is_boxed(tmp_path):
    paths = row7_paths(tmp_path)
    write_cm(paths, D13, closes={"OTHERCO": ("50.00", "INE000O01010")})
    html = report.render_html(D13, run_ok(paths, D13))
    assert '<p class="kind">NOT PRICED</p>' in html
    assert "not priced: 1" in summary_rows(html)["Penalties"][1]


def test_a_refused_run_says_not_run_for_every_item_it_did_not_reach(tmp_path):
    paths = synthetic_paths(tmp_path)
    assert runner.run_day(HOLIDAY, paths) is RunOutcome.REFUSED
    html = report.render_html(HOLIDAY, paths)
    rows = summary_rows(html)
    assert rows["Run"][0] == "refused" and "trading holiday" in rows["Run"][1]
    for item in ("NSE's ban list", "Tomorrow's ban", "Row 6 breaches", "Row 7 breaches",
                 "Penalties", "Refusals", "Data-quality monitors"):
        assert rows[item] == ("not run", "the run was refused"), item
    assert '<p class="kind">REFUSED</p>' in html


def test_an_unreadable_log_and_unknown_review_are_boxed_above_the_summary(tmp_path):
    paths = with_tracking(synthetic_paths(tmp_path), tmp_path, D12)
    write_log(paths.circulars, ONE_LOGGED_CHECK, [])                # says 1 logged, has none
    html = report.render_html(COMPLETE, run_ok(paths, COMPLETE))
    top = html.split('<table class="summary">', 1)[0]
    assert top.count('<p class="kind">STALE</p>') == 1
    assert top.count('<p class="kind">UNKNOWN</p>') == 1
    assert "<strong>Circular check log unreadable:</strong>" in top
    assert "<strong>Under review in this run: unknown</strong>" in top
    assert summary_rows(html)["Circulars"][0] == "stale"


def test_a_stale_source_is_boxed_and_not_tracked_is_not(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    stale = with_tracking(synthetic_paths(tmp_path / "a"), tmp_path / "a", D12)
    html = report.render_html(COMPLETE, run_ok(stale, COMPLETE))
    top = html.split('<table class="summary">', 1)[0]
    assert top.count('<p class="kind">STALE</p>') == 3          # NSE, NSE Clearing, SEBI
    quiet = run_ok(synthetic_paths(tmp_path / "b"), COMPLETE)
    top = report.render_html(COMPLETE, quiet).split('<table class="summary">', 1)[0]
    assert 'class="missing"' not in top
    assert summary_rows(report.render_html(COMPLETE, quiet))["Circulars"][0] == "not tracked"


def test_the_markdown_has_no_summary_or_contents(tmp_path):
    paths = run_ok(synthetic_paths(tmp_path), COMPLETE)
    md = report.render(COMPLETE, paths)
    assert "ASSUMED" not in md and "Contents" not in md and "Summary" not in md


def test_the_command_writes_both_files_side_by_side(tmp_path, monkeypatch):
    paths = run_ok(synthetic_paths(tmp_path), COMPLETE)
    monkeypatch.setattr(runner.RunPaths, "default", classmethod(lambda cls: paths))
    monkeypatch.setattr(report, "REPO_ROOT", tmp_path)
    assert report.main(["report", COMPLETE.isoformat()]) == 0
    md = tmp_path / "reports" / "2026-10-13.md"
    html = tmp_path / "reports" / "2026-10-13.html"
    assert md.read_text(encoding="utf-8") == report.render(COMPLETE, paths)
    assert html.read_bytes() == report.render_html(COMPLETE, paths).encode("utf-8")
    assert b"\r\n" not in html.read_bytes()
