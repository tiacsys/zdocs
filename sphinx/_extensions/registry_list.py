# Copyright (c) 2026 almedso GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""``registry-list`` directive — the documents of one registry group, as a
table generated from the registry instead of a hand-maintained list.

    .. registry-list:: tool-validation
       :columns: identifier, title

A list kept by hand (e.g. "the Software Development Plan lists the tool
validations of the project") is edited by every branch that adds a document,
and so conflicts on merge. Generated from the registry — documents.yaml plus
the drop-in ``document.yaml`` files of its ``scan: true`` groups — it is
always complete and nobody edits it.

Options:

``:columns:``
    Comma-separated, in order, from ``identifier`` (the document
    identifier), ``title``, ``alias`` (the document alias). Default:
    ``identifier, title``.
``:empty-text:``
    Shown instead of the table when the group has no document. Default:
    "No documents registered."

The rows follow the group's order (``order: desc`` reverses it). In HTML a
title links the document, like the cross-document navigation; in every other
builder it is plain text — a PDF has no sibling HTML tree to link into.

The directive only leaves a placeholder: the table is built per build in a
``doctree-resolved`` handler, from that build's ``zdocs_registry_lists``
(set by ``zdocs_conf.configure`` from ``docrefs.load``). The html and latex
builders of a document may share one doctree cache, and their links differ.
"""

from docutils import nodes
from docutils.parsers.rst import directives
from sphinx.util import logging
from sphinx.util.docutils import SphinxDirective

logger = logging.getLogger(__name__)

_COLUMNS = {"identifier": "Identifier", "title": "Title", "alias": "Alias"}
_DEFAULT_COLUMNS = ("identifier", "title")
_DEFAULT_EMPTY = "No documents registered."


class registry_list_node(nodes.General, nodes.Element):
    """Placeholder, replaced by the table in `_resolve`."""


def _columns(argument):
    columns = tuple(c.strip() for c in (argument or "").split(",") if c.strip())
    unknown = [c for c in columns if c not in _COLUMNS]
    if unknown or not columns:
        raise ValueError(
            f"unknown or no column(s) {unknown} — use a comma-separated list "
            f"of {sorted(_COLUMNS)}"
        )
    return columns


class RegistryListDirective(SphinxDirective):
    required_arguments = 1
    has_content = False
    option_spec = {
        "columns": _columns,
        "empty-text": directives.unchanged,
    }

    def run(self):
        node = registry_list_node()
        node["group"] = self.arguments[0]
        node["columns"] = self.options.get("columns", _DEFAULT_COLUMNS)
        node["empty_text"] = self.options.get("empty-text") or _DEFAULT_EMPTY
        self.set_source_info(node)
        # The table comes from the registry, not from this page's source: a
        # document added (a new drop-in) does not make the page outdated, so
        # have it re-read on every build.
        self.env.note_reread()
        return [node]


def _href(item, docname):
    """The item's link as seen from page ``docname``: the registry's links
    are relative to the document's HTML root, a page in a sub-folder needs
    ``../`` per level in front (like the navigation's content_root)."""
    href = item["href"]
    if not href or "://" in href or href.startswith("/"):
        return href
    return "../" * docname.count("/") + href


def _cell(text):
    entry = nodes.entry()
    entry += nodes.paragraph(text=text) if isinstance(text, str) else text
    return entry


def _title_cell(item, docname, linked):
    para = nodes.paragraph()
    href = _href(item, docname)
    if linked and href:
        para += nodes.reference("", item["title"], refuri=href, internal=False)
    else:
        para += nodes.Text(item["title"])
    return _cell(para)


def _table(items, columns, docname, linked):
    table = nodes.table(classes=["registry-list"])
    tgroup = nodes.tgroup(cols=len(columns))
    table += tgroup
    for column in columns:
        tgroup += nodes.colspec(colwidth=3 if column == "title" else 2)
    head = nodes.thead()
    row = nodes.row()
    for column in columns:
        row += _cell(_COLUMNS[column])
    head += row
    tgroup += head
    body = nodes.tbody()
    for item in items:
        row = nodes.row()
        for column in columns:
            if column == "title":
                row += _title_cell(item, docname, linked)
            else:
                row += _cell(nodes.literal(text=item[column]))
        body += row
    tgroup += body
    return table


def _resolve(app, doctree, docname):
    lists = app.config.zdocs_registry_lists or {}
    linked = app.builder.format == "html"
    for node in list(doctree.findall(registry_list_node)):
        group = node["group"]
        if group not in lists:
            if lists:  # without a registry there is nothing to check against
                logger.warning(
                    f"registry-list: '{group}' is not a group of the document "
                    f"registry (known: {sorted(lists)})",
                    location=node,
                )
            node.replace_self(nodes.paragraph(text=node["empty_text"]))
            continue
        items = lists[group]["documents"]
        if not items:
            node.replace_self(nodes.paragraph(text=node["empty_text"]))
            continue
        node.replace_self(_table(items, node["columns"], docname, linked))


def setup(app):
    # No rebuild on change: the value differs between the html and latex
    # builds (their links), which must not invalidate a shared doctree cache;
    # the pages that use the directive are re-read on every build instead.
    app.add_config_value("zdocs_registry_lists", {}, "")
    app.add_node(registry_list_node)
    app.add_directive("registry-list", RegistryListDirective)
    app.connect("doctree-resolved", _resolve)
    return {
        "version": "0.1",
        "parallel_read_safe": True,
        "parallel_write_safe": True,
    }
