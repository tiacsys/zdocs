# Copyright (c) 2026 inovex GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""link_preview: which links get a popup, and the files of the popup."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from docutils import nodes
from link_preview import (
    _CSS_SOURCE,
    _JS_SOURCE,
    CONFIG_NAME,
    CSS_NAME,
    JS_NAME,
    XREF_CLASS,
    enabled,
    is_preview_link,
)

_ROOT = str(Path(__file__).parent / "roots" / "test-linkpreview")


@pytest.mark.parametrize(
    "attributes, expected",
    [
        ({"refid": "intro"}, True),  # a target on the same page
        ({"refuri": "other.html#intro", "internal": True}, True),  # a resolved role
        ({"refuri": "other.html", "internal": True}, True),  # :doc:
        # intersphinx: another Sphinx document
        ({"refuri": "../a/x.html#y", "internal": False, "reftitle": "(in A v1)"}, True),
        # doxylink: a Doxygen page
        ({"refuri": "../dox/group__x.html#a1", "internal": False}, False),
        ({"refuri": "src/main_8c_source.html#l00042"}, False),  # a plain link
        ({"refuri": "https://example.org/"}, False),
        ({"refuri": "https://example.org/", "internal": True}, False),
        ({"refid": "id1", "classes": ["toc-backref"]}, False),  # a heading of "contents"
        ({}, False),
    ],
)
def test_which_link_gets_a_popup(attributes, expected):
    classes = attributes.pop("classes", [])
    ref = nodes.reference("", "x", classes=classes, **attributes)
    assert is_preview_link(ref) is expected


@pytest.mark.parametrize(
    "fmt, value, expected",
    [("html", True, True), ("html", False, False), ("latex", True, False), ("", True, False)],
)
def test_only_html_with_the_switch_on_gets_previews(fmt, value, expected):
    app = SimpleNamespace(
        builder=SimpleNamespace(format=fmt), config=SimpleNamespace(**{CONFIG_NAME: value})
    )
    assert enabled(app) is expected


def test_the_script_takes_the_links_of_the_class():
    assert f'"a.{XREF_CLASS}"' in _JS_SOURCE.read_text()


def _links(html):
    """``{href: class}`` of each <a> in the text of the page."""
    body = html[html.index('itemprop="articleBody"') : html.index("<footer")]
    return {href: cls for cls, href in re.findall(r'<a class="([^"]*)" href="([^"]*)"', body)}


@pytest.mark.sphinx("html", srcdir=_ROOT)
def test_each_cross_reference_gets_the_class(app, warning):
    # The root has no sphinx-needs: the previews work without it.
    app.build()
    assert not warning.getvalue()
    links = _links((Path(app.outdir) / "index.html").read_text())
    for href in (
        "#intro",  # :ref: to a section
        "other.html",  # :doc:
        "other.html#fig-box",  # :numref:
        "other.html#tab-values",  # :ref: to a table
        "other.html#code-hello",  # :ref: to a code block
        "other.html#term-widget",  # :term:
        "other.html#para",  # :ref: to a paragraph
    ):
        assert XREF_CLASS in links[href].split(), href


@pytest.mark.sphinx("html", srcdir=_ROOT)
def test_other_links_get_no_class(app):
    app.build()
    html = (Path(app.outdir) / "index.html").read_text()
    links = _links(html)
    assert XREF_CLASS not in links["https://example.org/page.html"]
    assert XREF_CLASS not in links["src/main_8c_source.html#l00042"]
    # The "contents" list, the headings that link back to it, the toctree and
    # the permalinks.
    contents = html[html.index('class="contents') :]
    contents = contents[: contents.index("</nav>")]
    assert XREF_CLASS not in contents
    assert not re.search(rf'class="[^"]*{XREF_CLASS}[^"]*toc-backref', html)
    assert not re.search(rf'class="[^"]*toc-backref[^"]*{XREF_CLASS}', html)
    toctree = html[html.index('class="toctree-wrapper') :]
    assert XREF_CLASS not in toctree[: toctree.index("</div>")]
    assert not re.search(rf'<a class="headerlink[^"]*{XREF_CLASS}', html)
    # The navigation and the buttons are not in the doctree.
    assert html.count(XREF_CLASS) == 8


@pytest.mark.sphinx("html", srcdir=_ROOT)
def test_the_page_loads_the_files_and_the_build_writes_them(app):
    app.build()
    html = (Path(app.outdir) / "index.html").read_text()
    for name, source in ((JS_NAME, _JS_SOURCE), (CSS_NAME, _CSS_SOURCE)):
        assert f"_static/{name}" in html
        assert (Path(app.outdir) / "_static" / name).read_text() == source.read_text()


@pytest.mark.sphinx("html", srcdir=_ROOT, confoverrides={CONFIG_NAME: False})
def test_the_switch_turns_the_previews_off(app):
    app.build()
    html = (Path(app.outdir) / "index.html").read_text()
    assert XREF_CLASS not in html
    assert JS_NAME not in html and CSS_NAME not in html
    assert not (Path(app.outdir) / "_static" / JS_NAME).exists()
