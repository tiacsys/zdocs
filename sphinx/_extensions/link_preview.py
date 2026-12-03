# Copyright (c) 2026 inovex GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""A preview of the target of a cross-reference, in a popup.

When the pointer stays on a cross-reference in the text of a page, a popup
shows a copy of the target:

- a section (``:ref:``): its heading and its first blocks, without its
  sub-sections;
- a page (``:doc:``): the title of the page and its first blocks;
- a figure, a table or a code block (``:ref:``, ``:numref:``): the element
  with its caption;
- a glossary term (``:term:``): the term and its definition;
- a need (``:need:``, a link in a need card): the need card.

The extension adds ``zdocs-link-preview.js`` and ``zdocs-link-preview.css``
to each HTML page. The script fetches the target page in the browser, once
per page, so the target can be on another page or in another document on the
same server. A page opened as ``file://`` cannot fetch other pages; there only
the targets on the same page get a popup.

**Which links get a popup.** The script takes only the links that have the
class `XREF_CLASS`. The extension gives it, after the references are resolved,
to each link that goes to a page that Sphinx made (`is_preview_link`):

- a link into this document: a resolved role (``:ref:``, ``:doc:``,
  ``:numref:``, ``:term:``, ``:need:``) or a link to a target of the page;
- a link that intersphinx resolved, into another Sphinx document.

A link to a Doxygen page, to a file or to a web site gets no class, so the
script does not fetch that page. The navigation, the breadcrumb, the
"Previous" and "Next" buttons, the toctree and the permalinks of the headings
are not in the doctree that the extension reads; they get no class. The
``need_cards`` extension gives the class also to a link to a need of another
document.

The ``zdocs_link_preview`` value of ``conf.py`` (default ``True``) switches
the previews off when ``False``: no class, no script. A build that is not HTML
gets nothing.
"""

from pathlib import Path

from docutils import nodes

#: The class of a link that gets a popup.
XREF_CLASS = "zd-xref"

#: The ``conf.py`` value that switches the previews on and off.
CONFIG_NAME = "zdocs_link_preview"

JS_NAME = "zdocs-link-preview.js"
CSS_NAME = "zdocs-link-preview.css"
_STATIC = Path(__file__).resolve().parents[1] / "_static"
_JS_SOURCE = _STATIC / JS_NAME
_CSS_SOURCE = _STATIC / CSS_NAME


def is_preview_link(ref):
    """``True`` if the link ``ref`` (a `nodes.reference`) goes to a page that
    Sphinx made: a link into this document, or a link that intersphinx
    resolved into another document."""
    if "toc-backref" in ref["classes"]:
        return False  # a heading that links back to the "contents" list
    if ref.get("refid"):
        return True  # a target on the same page
    uri = ref.get("refuri", "")
    if not uri:
        return False
    if ref.get("internal"):
        return "://" not in uri  # a role resolved in this document
    # intersphinx gives the link the title "(in <project>)".
    return ref.get("internal") is False and bool(ref.get("reftitle"))


def mark(ref):
    """Give the link ``ref`` the class `XREF_CLASS`."""
    if XREF_CLASS not in ref["classes"]:
        ref["classes"].append(XREF_CLASS)


def enabled(app):
    """``True`` if ``app`` makes HTML and the previews are on."""
    return app.builder.format == "html" and bool(getattr(app.config, CONFIG_NAME, True))


def _in_contents(node):
    """``True`` if ``node`` is in the table of contents of a page (``contents``)."""
    parent = node.parent
    while parent is not None:
        if isinstance(parent, nodes.topic) and "contents" in parent["classes"]:
            return True
        parent = parent.parent
    return False


def _mark_links(app, doctree, docname):
    if not enabled(app):
        return
    for ref in doctree.findall(nodes.reference):
        if is_preview_link(ref) and not _in_contents(ref):
            mark(ref)


def _add_files(app):
    if enabled(app):
        app.add_css_file(CSS_NAME)
        app.add_js_file(JS_NAME)


def _write(app, exception):
    if exception is not None or not enabled(app):
        return
    # zdocs_conf has the zdocs _static in html_static_path, so the files are
    # there already; a document without zdocs_conf gets them here.
    static = Path(app.outdir) / "_static"
    static.mkdir(parents=True, exist_ok=True)
    for source in (_JS_SOURCE, _CSS_SOURCE):
        text = source.read_text()
        path = static / source.name
        if not path.exists() or path.read_text() != text:
            path.write_text(text)


def setup(app):
    app.add_config_value(CONFIG_NAME, True, "html", types=[bool])
    app.connect("builder-inited", _add_files)
    # After the references are resolved (sphinx-needs resolves its links at
    # the default priority 500).
    app.connect("doctree-resolved", _mark_links, priority=600)
    # After the HTML builder copied the static files, which it does at the end.
    app.connect("build-finished", _write)
    return {"version": "1.0", "parallel_read_safe": True, "parallel_write_safe": True}
