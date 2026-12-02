# Copyright (c) 2026 inovex GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""Central cross-document reference registry for the safety documentation set.

All inter-document links are derived from a single registry file,
``doc/documents.yaml``, so each ``conf.py`` only has to declare its own
identity (implicitly, via its build output directory) and pick up the derived
structures::

    import docrefs
    refs = docrefs.load(registry=DOC_BASE / "doc" / "documents.yaml")

    html_context = {"reference_groups": refs.reference_groups}
    intersphinx_mapping  = refs.intersphinx_mapping      # sphinx docs
    needs_external_needs = refs.needs_external_needs      # sphinx-needs docs
    version_scope        = refs.version_scope            # this doc's git-tag scope
    # doxylink = refs.doxylink                            # requires sphinxcontrib-doxylink

``reference_groups``, ``intersphinx_mapping`` and ``doxylink`` are emitted
unconditionally for every *other* document (no filesystem probing). This
determinism matters for the two-stage build (see ``xref_builder.py``): the
config a document produces is then identical in stage 1 (xref index) and
stage 2 (html), so Sphinx keeps the shared doctree cache valid and the html
build skips re-parsing. A target whose inventory/tag does not exist yet (e.g.
during stage 1) just produces a warning and resolves once stage 2 runs.

``needs_external_needs`` is the exception: sphinx-needs *raises* on a missing
external ``json_path`` (intersphinx and doxylink only warn), so it is gated on
the target's ``needs.json`` actually existing. A sphinx-needs document's config
therefore differs between stages until every peer index is built, so it re-reads
in stage 2 — an acceptable cost limited to the sphinx-needs documents.
"""

import argparse
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import NamedTuple
from urllib.error import URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

import yaml

#: Filename of the Doxygen tag file every zdocs-built Doxygen document emits,
#: mirroring Sphinx's own fixed ``objects.inv``. Doxygen tag file names are not
#: standardised the way ``objects.inv`` is, so this is purely an engine
#: convention — which is exactly why it is named in one place: the value is
#: shared with ``cmake/doxygen.cmake`` (which WRITES it, via the appended
#: ``GENERATE_TAGFILE``) and ``cmake/registry.cmake`` (which downloads a
#: ``kind: doxygen-external`` peer's remote tag file TO it). Those two must be
#: changed together with this one.
#:
#: This is the LOCAL name only. A ``doxygen-external`` peer's remote tag file
#: is named by its own ``remote-tagfile:`` field and may be called anything;
#: the engine renames it to this on download.
DOXYGEN_TAGFILE = "doxygen.tag"

#: Filename of the Doxygen tag file a ``doxygen_tag:`` Sphinx document publishes
#: beside its ``needs.json`` (see :func:`needs_tag`). Named apart from
#: :data:`DOXYGEN_TAGFILE` because it is not written by Doxygen and describes
#: needs, not symbols. Shared with ``cmake/registry.cmake`` only through the
#: ``needs-tag`` CLI, which writes it.
NEEDS_TAGFILE = "needs.tag"


def _crossref(meta):
    """Whether a document takes part in cross-document linking.

    ``crossref: false`` keeps a document's build, deploy tree and navigation
    entry but removes it from the link graph in both directions: no peer gets
    an intersphinx, doxylink, needs or ``TAGFILES`` entry for it, and it gets
    none for its peers. For a large reference build that documents a superset
    of its peers' symbols (e.g. a project's full API beside a scoped subset),
    importing each other's tag files makes each Doxygen project defer the
    shared symbols to the other, so neither generates their pages.
    """
    return meta.get("crossref", True)


def _registry(registry):
    """Load, parse and validate the registry YAML.

    ``registry`` is required: this is a generic script, so the caller (a
    conf.py, or the CLI ``--registry`` flag) provides the path to its
    documents.yaml.

    Validation is centralised here so every entry point (conf.py import,
    ``tagfiles``, ``navlinks``) enforces the same rules and hard-errors on any
    problem instead of silently defaulting.
    """
    if not registry:
        raise ValueError("docrefs: a registry path (documents.yaml) is required")
    with open(registry) as f:
        data = yaml.safe_load(f)
    _expand_scans(data, Path(registry))
    _validate(data)
    return data


def registry_data(registry):
    """The registry as every consumer must see it: ``documents.yaml`` with the
    drop-in documents of its ``scan: true`` groups merged in, validated.

    The one loader for all readers (``conf.py`` via `load`, CMake via
    `manifest`, ``docctl``, a consumer's own build script): reading the YAML
    file directly would miss the drop-in documents."""
    return _registry(registry)


# -- Drop-in documents: groups with `scan: true` ------------------------------
#
# A document of a `scan: true` group may be registered by a small
# `document.yaml` in its own source folder, <docs_root>/<group dir>/<alias>/,
# instead of an entry in documents.yaml — so documents added on parallel
# branches do not all edit (and conflict in) the one registry file, like the
# drop-in files of /etc/udev/rules.d. The folder name is the alias; the group
# and the folder are implied; the group's `defaults:` fill in what the
# drop-in leaves out.

#: The drop-in file name, in each document folder of a `scan: true` group.
SCAN_FILE = "document.yaml"

#: Keys a drop-in must not set: both are implied by where the file lives.
_SCAN_IMPLIED_KEYS = ("group", "doc_dir")

#: Group ``order:`` values: the registry order of its documents, or reversed.
_GROUP_ORDERS = ("asc", "desc")

#: The signatures a record may require (a document's ``signatures:`` list, see
#: SOP-DOCCTL "Record Types"): each is a ``docctl sign --as <role>`` and a
#: ``<Role>-by:`` commit trailer.
RECORD_SIGNATURES = ("confirmed", "approved", "attended")


def record_signatures(meta):
    """The signatures registry entry ``meta`` requires as a record, in
    `RECORD_SIGNATURES` order; ``None`` when it declares none (``signatures:``
    absent — not a record by the registry's account)."""
    sigs = meta.get("signatures")
    if sigs is None:
        return None
    return [role for role in RECORD_SIGNATURES if role in sigs]


def _docs_root(data):
    """``docs_root``: where the group folders live, relative to the registry
    (default ``docs``, as for ``docctl``)."""
    return data.get("docs_root", "docs")


def _scan_folders(data, registry):
    """``[(group, folder Path, document.yaml Path or None)]`` for every
    document folder of every ``scan: true`` group, in group order and, within
    a group, in folder-name order. Folders whose name starts with ``.`` or
    ``_`` are skipped."""
    found = []
    for group in data.get("groups") or []:
        scan = group.get("scan", False)
        if not isinstance(scan, bool):
            raise ValueError(
                f"docrefs: group '{group.get('id')}' has scan '{scan}', which is "
                f"not a boolean (true/false)"
            )
        if not scan:
            continue
        if not group.get("dir"):
            raise ValueError(
                f"docrefs: group '{group.get('id')}' has 'scan: true' but no "
                f"'dir:' — name the folder whose sub-folders hold the "
                f"{SCAN_FILE} drop-ins"
            )
        scan_dir = registry.parent / _docs_root(data) / group["dir"]
        if not scan_dir.is_dir():
            continue
        for folder in sorted(scan_dir.iterdir(), key=lambda p: p.name):
            if not folder.is_dir() or folder.name[:1] in (".", "_"):
                continue
            dropin = folder / SCAN_FILE
            found.append((group, folder, dropin if dropin.is_file() else None))
    return found


def _expand_scans(data, registry):
    """Merge the drop-in documents of the ``scan: true`` groups into
    ``data["documents"]``, after the entries of documents.yaml."""
    if data.get("documents") is None:
        data["documents"] = {}
    documents = data["documents"]
    for group in data.get("groups") or []:
        defaults = group.get("defaults")
        if defaults is not None and not isinstance(defaults, dict):
            raise ValueError(
                f"docrefs: group '{group.get('id')}' has defaults '{defaults}' — "
                f"use a mapping of document fields"
            )
    for group, folder, dropin in _scan_folders(data, registry):
        if dropin is None:
            continue  # not (yet) a document; see `scan_sources`
        alias = folder.name
        with open(dropin, encoding="utf-8") as f:
            meta = yaml.safe_load(f) or {}
        if not isinstance(meta, dict):
            raise ValueError(f"docrefs: {dropin} must be a mapping of document fields")
        if "documents" in meta or "groups" in meta:
            raise ValueError(
                f"docrefs: {dropin} looks like a whole registry — a {SCAN_FILE} "
                f"holds the fields of its one document (title, document_id, "
                f"builders, ...), the folder name '{alias}' is its alias"
            )
        implied = sorted(k for k in _SCAN_IMPLIED_KEYS if k in meta)
        if implied:
            raise ValueError(
                f"docrefs: {dropin} sets {implied} — a drop-in's group and folder "
                f"are implied by where it lives (group '{group['id']}', folder "
                f"'{alias}')"
            )
        if alias in documents:
            raise ValueError(
                f"docrefs: document '{alias}' is registered twice: in the "
                f"registry and by {dropin}"
            )
        entry = {
            key: value.format(alias=alias) if isinstance(value, str) else value
            for key, value in (group.get("defaults") or {}).items()
        }
        entry.update(meta)
        entry["group"] = group["id"]
        entry["doc_dir"] = Path(_docs_root(data), group["dir"], alias).as_posix()
        documents[alias] = entry


def scan_sources(registry):
    """What the merged registry is read from: ``(files, dirs, unregistered)``
    — the registry and every drop-in, the folders scanned (a new document
    folder changes them), and the document folders of a ``scan: true`` group
    that have no drop-in yet and no entry in documents.yaml either. For a build system's re-configure dependencies
    and for a consumer's checks."""
    registry = Path(registry)
    with open(registry) as f:
        data = yaml.safe_load(f)
    folders = _scan_folders(data, registry)
    files = [registry] + [d for _, _, d in folders if d is not None]
    dirs = []
    for group in data.get("groups") or []:
        if group.get("scan") and group.get("dir"):
            scan_dir = registry.parent / _docs_root(data) / group["dir"]
            if scan_dir.is_dir():
                dirs.append(scan_dir)
    # A folder registered by an entry in documents.yaml itself (e.g. one that
    # predates its group's `scan: true`) is a document, not a missing drop-in.
    registered = set((data.get("documents") or {}))
    unregistered = [
        folder for _, folder, d in folders if d is None and folder.name not in registered
    ]
    return files, dirs, unregistered


#: Group ``mode:`` values (see documents.yaml's per-group field docs):
#:   "exclude_if_selected"    this_doc is excluded from its own group's nav
#:                            links (a page doesn't link to itself). Default
#:                            when a group has no ``mode:``.
#:   "single_doc_title_merge" same exclusion as "exclude_if_selected", for a
#:                            group whose membership always resolves to
#:                            exactly one document (e.g. the landing page) —
#:                            that single link then renders merged into the
#:                            caption instead of a caption + one-item list
#:                            (see the {% if group.links|length == 1 %}
#:                            check in _templates/layout.html).
#:   "always_keep"            every document in the group is always listed,
#:                            including this_doc.
_GROUP_MODES = ("exclude_if_selected", "single_doc_title_merge", "always_keep")

#: Group ``display:`` values (see documents.yaml's per-group field docs):
#:   "disabled_collapsing"      no expand/collapse control; the group is
#:                              always fully shown. Default when a group
#:                              has no ``display:``.
#:   "collapsed_at_opening"     the group is collapsible and starts
#:                              collapsed when the page loads.
#:   "not_collapsed_at_opening" the group is collapsible and starts
#:                              expanded when the page loads.
#:   "no-display"               the group is not shown at all, regardless
#:                              of how many links it would otherwise have.
_GROUP_DISPLAYS = (
    "disabled_collapsing",
    "collapsed_at_opening",
    "not_collapsed_at_opening",
    "no-display",
)

#: Document ``kind:`` values (see documents.yaml's per-document field docs).
_KINDS = ("sphinx", "doxygen", "external", "sphinx-external", "doxygen-external")

#: Allowed keys inside a document's ``testmodule:`` sub-block (step 27). One
#: block name shared by both halves of a spec/report pair — a document uses
#: only the keys its own directives need (see documents.yaml's own
#: ``testmodule:`` comments for the shape). An unknown key here (e.g. a
#: typo'd ``doxygen_src:``) must be a configure-time error, not silently
#: ignored: silently ignoring it would degrade to "no XML" with no
#: diagnostic at all.
_TESTMODULE_KEYS = ("doxygen_source", "api_reference", "spec", "coverage_source_docs")


#: Allowed keys inside a document's ``symbol_needs:`` block. ``doxygen_source``
#: is required: it is the only thing the block says.
_SYMBOL_NEEDS_KEYS = ("doxygen_source",)


def _validate_symbol_needs(doc_id, kind, block, documents):
    """Raise ``ValueError`` unless ``symbol_needs:`` is usable on ``doc_id``."""
    if kind != "sphinx":
        raise ValueError(
            f"docrefs: document '{doc_id}' has 'symbol_needs:' but is kind "
            f"'{kind}' — only a 'kind: sphinx' document emits needs"
        )
    if not isinstance(block, dict):
        raise ValueError(
            f"docrefs: document '{doc_id}' has symbol_needs '{block}' — use a "
            f"mapping such as '{{doxygen_source: <kind: doxygen document id>}}'"
        )
    unknown = sorted(set(block) - set(_SYMBOL_NEEDS_KEYS))
    if unknown:
        raise ValueError(
            f"docrefs: document '{doc_id}' has unknown key(s) {unknown} in its "
            f"'symbol_needs:' block — allowed keys are {_SYMBOL_NEEDS_KEYS}"
        )
    ref_id = block.get("doxygen_source")
    if ref_id is None:
        raise ValueError(
            f"docrefs: document '{doc_id}' has 'symbol_needs:' without "
            f"'doxygen_source:' — name the kind: doxygen document whose XML "
            f"holds the symbols"
        )
    ref_meta = documents.get(ref_id)
    if ref_meta is None:
        raise ValueError(
            f"docrefs: document '{doc_id}' has symbol_needs.doxygen_source: "
            f"'{ref_id}', which does not exist in the registry"
        )
    ref_kind = ref_meta.get("kind", "sphinx")
    if ref_kind != "doxygen":
        raise ValueError(
            f"docrefs: document '{doc_id}' has symbol_needs.doxygen_source: "
            f"'{ref_id}', which is kind '{ref_kind}', not 'doxygen'"
        )


#: Allowed keys inside a document's ``doxygen_tag:`` block.
_DOXYGEN_TAG_KEYS = ("types",)


def _validate_doxygen_tag(doc_id, meta, kind, doxygen_tag):
    """Raise ``ValueError`` unless ``doxygen_tag:`` is usable on ``doc_id``."""
    if kind != "sphinx":
        raise ValueError(
            f"docrefs: document '{doc_id}' has 'doxygen_tag:' but is kind "
            f"'{kind}' — only a 'kind: sphinx' document publishes its needs "
            f"as a Doxygen tag file"
        )
    needs = meta.get("needs")
    if needs is None or needs.get("source") != "json":
        raise ValueError(
            f"docrefs: document '{doc_id}' has 'doxygen_tag:' but no "
            f"'needs: {{source: json}}' — the tag file is generated from this "
            f"document's own needs.json export"
        )
    if doxygen_tag is True:
        return
    if not isinstance(doxygen_tag, dict):
        # `false` included: absence already means "off", and a second spelling
        # of it only invites a quoted "false" that would read as true.
        raise ValueError(
            f"docrefs: document '{doc_id}' has doxygen_tag '{doxygen_tag}' — "
            f"use 'true' or a mapping such as '{{types: [requirement]}}'"
        )
    unknown = sorted(set(doxygen_tag) - set(_DOXYGEN_TAG_KEYS))
    if unknown:
        raise ValueError(
            f"docrefs: document '{doc_id}' has unknown key(s) {unknown} in its "
            f"'doxygen_tag:' block — allowed keys are {_DOXYGEN_TAG_KEYS}"
        )
    types = doxygen_tag.get("types")
    if types is not None and (
        not isinstance(types, list) or not types or not all(isinstance(t, str) for t in types)
    ):
        raise ValueError(
            f"docrefs: document '{doc_id}' has doxygen_tag.types '{types}' — "
            f"it must be a non-empty list of need type names"
        )


# -- Document identity: identifier, alias, version --------------------------
#
# Every document of a set has three names, and each has its own job
# (doc/manual/explanation/document-identity.rst):
#
# - the document ALIAS is the registry key (``swrs``): short and memorable.
#   It names the source folder, the build target, the deploy path and the
#   scope of the commit subjects, ``docs(<alias>): ...``.
# - the document IDENTIFIER is ``document_id:`` (``MDR.TF.01.07.02``), else
#   the alias. It is authoritative: the title page, doc_control, the PDF and
#   the release tags ``<identifier>/<version>`` name it.
# - the document VERSION is what ``git describe`` makes of the release tags:
#   ``1.0`` at a tag, ``1.0-3-g<sha>`` past it, ``-dirty`` with changes.
#
# A PDF carries all three in its file name: ``<identifier>_<alias>_<version>.pdf``.

#: An identifier or an alias: part of file names, git tag names and URLs.
_NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")

_REMOTE_KINDS = ("external", "sphinx-external", "doxygen-external")


class DocumentIdentity(NamedTuple):
    """The three names of a document (see `identity`)."""

    identifier: str
    alias: str
    version: str


def document_alias(alias, meta=None):
    """The document alias of registry entry ``alias``: the registry key itself.

    A function anyway, so that the code says which of the three names it
    means where it uses one."""
    return alias


def document_id(alias, meta):
    """The document identifier of registry entry ``alias``: its optional
    ``document_id:`` (e.g. ``MDR.TF.01.07.02``), else the alias."""
    return meta.get("document_id") or alias


def version_scope(alias, meta):
    """The git-tag namespace of the document's version: ``version_scope:``,
    else the document identifier — its release tags are
    ``<identifier>/<version>`` (``docctl approve``). ``None`` for a document
    whose version comes from elsewhere (``version_project:``) or that is
    not built here (a remote kind)."""
    scope = meta.get("version_scope")
    if scope is not None:
        return scope
    if meta.get("version_project") or meta.get("kind") in _REMOTE_KINDS:
        return None
    return document_id(alias, meta)


def document_version(alias, meta, repo_root=None, west=None):
    """The document version of registry entry ``alias`` (`resolve_version`
    of its `version_scope` or ``version_project:``)."""
    return resolve_version(
        scope=version_scope(alias, meta),
        project=meta.get("version_project"),
        repo_root=repo_root,
        west=west,
    )


def identity(alias, meta, repo_root=None, west=None):
    """The `DocumentIdentity` of registry entry ``alias``."""
    return DocumentIdentity(
        document_id(alias, meta),
        document_alias(alias, meta),
        document_version(alias, meta, repo_root, west),
    )


def find_document(documents, name):
    """The alias of the document that ``name`` names: its alias or its
    document identifier. ``None`` if no document has that name; `_validate`
    makes sure that no two documents share one."""
    if name in documents:
        return name
    for alias, meta in documents.items():
        if document_id(alias, meta) == name:
            return alias
    return None


def _validate_document_ids(documents):
    """Aliases and identifiers are names a file, a tag and a URL can carry;
    each identifier names one document, and no name means two documents; a
    ``version_scope`` next to a ``document_id`` is the same name."""
    seen = {}
    for alias, meta in documents.items():
        if not isinstance(alias, str) or not _NAME_RE.match(alias) or ".." in alias:
            raise ValueError(
                f"docrefs: document alias {alias!r} may contain only letters, "
                "digits, '.', '_' and '-', and must start and end with a letter "
                "or digit (it is part of file names, tags and URLs)"
            )
        explicit = meta.get("document_id")
        if explicit is not None:
            if not isinstance(explicit, str) or not _NAME_RE.match(explicit) or ".." in explicit:
                raise ValueError(
                    f"docrefs: document '{alias}' has document_id {explicit!r}, "
                    "which is not a name of letters, digits, '.', '_' and '-' "
                    "that starts and ends with a letter or digit"
                )
            scope = meta.get("version_scope")
            if scope is not None and scope != explicit:
                # docctl tags a release "<document_id>/<version>"; a different
                # scope would never find those tags, so the shown version
                # would silently stay a dev version.
                raise ValueError(
                    f"docrefs: document '{alias}' has document_id '{explicit}' "
                    f"but version_scope '{scope}' — drop version_scope (it "
                    "defaults to the document_id: its release tags are "
                    "'<document_id>/<version>')"
                )
        effective = document_id(alias, meta)
        if effective in seen:
            raise ValueError(
                f"docrefs: documents '{seen[effective]}' and '{alias}' have the "
                f"same document identifier '{effective}'"
            )
        seen[effective] = alias
    # An alias may not be another document's identifier: docctl takes either.
    for alias in documents:
        owner = seen.get(alias)
        if owner is not None and owner != alias:
            raise ValueError(
                f"docrefs: '{alias}' is the alias of one document and the "
                f"document identifier of '{owner}' — a name must mean one document"
            )


def _validate(data):
    """Raise ``ValueError`` on any registry validation problem."""
    _validate_document_ids(data.get("documents", {}))
    groups = data.get("groups")
    if not groups:
        raise ValueError(
            "docrefs: registry 'groups:' is missing or empty — declare at least "
            "one group with an 'id' and 'title'"
        )
    group_ids = {g["id"] for g in groups}

    for group in groups:
        mode = group.get("mode", "exclude_if_selected")
        if mode not in _GROUP_MODES:
            raise ValueError(
                f"docrefs: group '{group['id']}' has mode '{mode}', which is "
                f"not one of {_GROUP_MODES}"
            )
        order = group.get("order", "asc")
        if order not in _GROUP_ORDERS:
            raise ValueError(
                f"docrefs: group '{group['id']}' has order '{order}', which is "
                f"not one of {_GROUP_ORDERS}"
            )
        display = group.get("display", "disabled_collapsing")
        if display not in _GROUP_DISPLAYS:
            raise ValueError(
                f"docrefs: group '{group['id']}' has display '{display}', which is "
                f"not one of {_GROUP_DISPLAYS}"
            )

    for doc_id, meta in data.get("documents", {}).items():
        group = meta.get("group")
        if group is None:
            raise ValueError(f"docrefs: document '{doc_id}' is missing a 'group:' field")
        if group not in group_ids:
            raise ValueError(
                f"docrefs: document '{doc_id}' has group '{group}', which is not "
                f"a declared group id (known groups: {sorted(group_ids)})"
            )
        kind = meta.get("kind", "sphinx")
        if kind not in _KINDS:
            raise ValueError(
                f"docrefs: document '{doc_id}' has kind '{kind}', which is not one of {_KINDS}"
            )
        signatures = meta.get("signatures")
        if signatures is not None:
            if (
                not isinstance(signatures, list)
                or not all(isinstance(r, str) for r in signatures)
                or len(set(signatures)) != len(signatures)
            ):
                raise ValueError(
                    f"docrefs: document '{doc_id}' has signatures '{signatures}' — "
                    f"use a list of distinct roles from {RECORD_SIGNATURES} "
                    f"(an empty list: the record needs no signature)"
                )
            unknown = sorted(set(signatures) - set(RECORD_SIGNATURES))
            if unknown:
                raise ValueError(
                    f"docrefs: document '{doc_id}' has unknown signature role(s) "
                    f"{unknown} — allowed are {RECORD_SIGNATURES}"
                )
        if not isinstance(meta.get("crossref", True), bool):
            # A quoted "false" is a truthy string: accepting it would leave
            # the document linked while the registry says it is not.
            raise ValueError(
                f"docrefs: document '{doc_id}' has crossref "
                f"'{meta['crossref']}', which is not a boolean (true/false)"
            )
        if (
            kind in ("external", "sphinx-external", "doxygen-external")
            and meta.get("remote-url") is None
        ):
            # "remote-url" not in meta, or present but empty (YAML
            # `remote-url:` with no value) — an *empty string* ("root of
            # external_base_url") is deliberately valid and distinct from
            # this, so this checks for None specifically rather than
            # falsiness.
            raise ValueError(
                f"docrefs: {kind} document '{doc_id}' is missing a 'remote-url:' field"
            )
        if kind == "doxygen-external" and meta.get("remote-tagfile") is None:
            # A SEPARATE, independently-checked requirement from
            # 'remote-url:' above — a doxygen-external document needs BOTH
            # fields, and one being present must never mask the other being
            # absent (Doxygen tag-file names aren't standardized the way
            # Sphinx's objects.inv is, so there is no way to derive one from
            # the other).
            raise ValueError(
                f"docrefs: {kind} document '{doc_id}' is missing a 'remote-tagfile:' field"
            )

        # -- doxygen_tag: publish the needs as a Doxygen tag file ---------
        #
        # Only a Sphinx document that exports its own needs.json can publish
        # one: the tag is generated FROM that export. Rejected here rather than
        # at build time, where a missing needs.json would leave every
        # `\verifies` in the peers "unknown" with no hint why.
        doxygen_tag = meta.get("doxygen_tag")
        if doxygen_tag is not None:
            _validate_doxygen_tag(doc_id, meta, kind, doxygen_tag)

        # -- symbol_needs: one need per API symbol with \satisfies --------
        symbol_needs = meta.get("symbol_needs")
        if symbol_needs is not None:
            _validate_symbol_needs(doc_id, kind, symbol_needs, data.get("documents", {}))

        # -- testmodule: sub-block (step 27) -----------------------------
        #
        # Rejected at CONFIGURE time (rule 6), naming the offending document,
        # rather than degrading at build time: an unresolvable reference here
        # would otherwise leave testmodule_xml_dir/testspec_needs_json empty
        # and the directives silently render nothing.
        testmodule = meta.get("testmodule")
        if testmodule is not None:
            unknown = sorted(set(testmodule) - set(_TESTMODULE_KEYS))
            if unknown:
                raise ValueError(
                    f"docrefs: document '{doc_id}' has unknown key(s) "
                    f"{unknown} in its 'testmodule:' block — allowed keys "
                    f"are {_TESTMODULE_KEYS}. A typo'd key (e.g. "
                    f"'doxygen_src' for 'doxygen_source') must not be "
                    f"silently ignored, or it would degrade to \"no XML\" "
                    f"with no diagnostic at all"
                )

            for field in ("doxygen_source", "api_reference"):
                ref_id = testmodule.get(field)
                if ref_id is None:
                    continue
                ref_meta = data.get("documents", {}).get(ref_id)
                if ref_meta is None:
                    raise ValueError(
                        f"docrefs: document '{doc_id}' has "
                        f"testmodule.{field}: '{ref_id}', which does not "
                        f"exist in the registry — fix the id, or add "
                        f"'{ref_id}' as a document"
                    )
                ref_kind = ref_meta.get("kind", "sphinx")
                if ref_kind != "doxygen":
                    raise ValueError(
                        f"docrefs: document '{doc_id}' has "
                        f"testmodule.{field}: '{ref_id}', which is kind "
                        f"'{ref_kind}', not 'doxygen' — {field} must name a "
                        f"'kind: doxygen' document"
                    )

            # The Doxygen documents whose source listings the testcoverage
            # directive links the bodies to, in order. A list, so each id is
            # checked as doxygen_source is; the build waits for each of them.
            coverage_docs = testmodule.get("coverage_source_docs")
            if coverage_docs is not None:
                if not isinstance(coverage_docs, list):
                    raise ValueError(
                        f"docrefs: document '{doc_id}' has "
                        f"testmodule.coverage_source_docs: '{coverage_docs}' "
                        f"— use a list of 'kind: doxygen' document ids"
                    )
                for ref_id in coverage_docs:
                    ref_meta = data.get("documents", {}).get(ref_id)
                    if ref_meta is None:
                        raise ValueError(
                            f"docrefs: document '{doc_id}' has "
                            f"testmodule.coverage_source_docs: '{ref_id}', "
                            f"which does not exist in the registry"
                        )
                    ref_kind = ref_meta.get("kind", "sphinx")
                    if ref_kind != "doxygen":
                        raise ValueError(
                            f"docrefs: document '{doc_id}' has "
                            f"testmodule.coverage_source_docs: '{ref_id}', "
                            f"which is kind '{ref_kind}', not 'doxygen'"
                        )

            spec_id = testmodule.get("spec")
            if spec_id is not None:
                spec_meta = data.get("documents", {}).get(spec_id)
                if spec_meta is None:
                    raise ValueError(
                        f"docrefs: document '{doc_id}' has testmodule.spec: "
                        f"'{spec_id}', which does not exist in the registry "
                        f"— fix the id, or add '{spec_id}' as a document"
                    )
                spec_needs = spec_meta.get("needs")
                # Precise about the source kind: a `needs: source: inventory`
                # document (the real-world "requirements doc" shape) is
                # synthesized on the fly from an objects.inv (see
                # _needs_stub_from_inventory below) and is NOT the needs.json
                # testreport correlates against — only `source: json` is.
                # Left unrejected, this yields an empty testreport with a
                # clean exit at BUILD time (rule 5's failure shape) rather
                # than a loud configure-time refusal.
                if spec_needs is None or spec_needs.get("source") != "json":
                    raise ValueError(
                        f"docrefs: document '{doc_id}' has testmodule.spec: "
                        f"'{spec_id}', which does not publish a needs "
                        f"export ('needs: {{source: json}}') — testreport "
                        f"would correlate against nothing. Add "
                        f"'needs: {{source: json}}' to '{spec_id}', or "
                        f"point spec: at a document that already has it"
                    )

    # -- The PDF set: one file name per document ------------------------------
    #
    # The PDFs go into one folder as <identifier>_<alias>_<version>.pdf
    # (pdf_file_name). Two documents with the same <identifier>_<alias> part
    # would share a name, and one PDF would replace the other.
    by_stem = {}
    for doc_id, meta in data.get("documents", {}).items():
        if meta.get("kind", "sphinx") == "sphinx" and "latex" in meta.get("builders", []):
            by_stem.setdefault(pdf_stem(doc_id, meta), []).append(doc_id)
    clash = {stem: ids for stem, ids in by_stem.items() if len(ids) > 1}
    if clash:
        raise ValueError(
            f"docrefs: documents with a 'latex' builder have the same PDF file "
            f"name ({clash}) — <document identifier>_<alias> must differ"
        )


def _groups(data):
    """Ordered ``[{id, title, mode, display, order}]`` from the registry ``groups:`` list."""
    return [
        {
            "id": g["id"],
            "title": g["title"],
            "mode": g.get("mode", "exclude_if_selected"),
            "display": g.get("display", "disabled_collapsing"),
            "order": g.get("order", "asc"),
        }
        for g in data["groups"]
    ]


def grouped_links(this_doc, data, href_fn):
    """Ordered grouped cross-document links for ``this_doc``.

    Returns ``[{"id", "title", "mode", "display", "links": [{"label", "href"}]}]``:
      * groups in registry ``groups:`` order; documents in registry order
        (drop-ins after the entries of documents.yaml), reversed for a group
        with ``order: desc``;
      * groups with ``display: "no-display"`` are dropped entirely, as are
        groups left empty after filtering (no dangling heading);
      * ``label`` is the document ``title``; ``href`` is ``href_fn(doc_id, meta)``;
      * ``this_doc`` is excluded from its own group's links, unless that
        group's ``mode`` is ``"always_keep"`` (see ``_GROUP_MODES``).
    """
    documents = data["documents"]
    result = []
    for group in _groups(data):
        if group["display"] == "no-display":
            continue
        keep_current = group["mode"] == "always_keep"
        links = []
        for doc_id, meta in documents.items():
            if meta.get("group") != group["id"]:
                continue
            if doc_id == this_doc and not keep_current:
                continue
            links.append(
                {
                    "label": meta.get("title", doc_id),
                    "href": href_fn(doc_id, meta),
                }
            )
        if group["order"] == "desc":
            links.reverse()
        if links:
            result.append(
                {
                    "id": group["id"],
                    "title": group["title"],
                    "mode": group["mode"],
                    "display": group["display"],
                    "links": links,
                }
            )
    return result


def build_root():
    """Deploy build root, derived from the per-target ``OUTPUT_DIR``.

    ``OUTPUT_DIR`` is the HTML output directory ``<root>/deploy/html/<id>``
    (step 22: builder-first layout), so the build root is three levels up —
    unchanged from the pre-step-22 ``<root>/deploy/<id>/html`` shape, since
    both nest the same two path segments (a builder name and a doc id, in
    either order) between ``deploy`` and the root. Useful for locating
    sibling deploy artifacts (e.g. a Doxygen project's XML for Breathe).

    ``ZDOCS_DOC_BUILD_DIR`` (set by cmake/sphinx.cmake) wins: the LaTeX build
    writes outside ``deploy/`` (its PDF goes into ``deploy/pdf`` afterwards),
    so its ``OUTPUT_DIR`` does not have this shape.
    """
    if os.environ.get("ZDOCS_DOC_BUILD_DIR"):
        return Path(os.environ["ZDOCS_DOC_BUILD_DIR"]).resolve()
    return Path(os.environ["OUTPUT_DIR"]).resolve().parents[2]


def _this_doc():
    """Registry id of the document currently being built (its deploy dir name).

    Step 22 moved the doc id from being ``OUTPUT_DIR``'s PARENT's name
    (``deploy/<id>/html``) to being ``OUTPUT_DIR``'s OWN name
    (``deploy/html/<id>``) — the builder folder and the doc id swapped
    places, so the doc id is now the last path segment, not the second-to-last.
    ``ZDOCS_DOC_ID`` (set by cmake/sphinx.cmake) wins, as in `build_root`.
    """
    if os.environ.get("ZDOCS_DOC_ID"):
        return os.environ["ZDOCS_DOC_ID"]
    return Path(os.environ["OUTPUT_DIR"]).resolve().name


def _needs_stub_from_inventory(html_dir, doc_id, cfg):
    """Synthesize a sphinx-needs external-needs JSON from a plain sphinx doc's
    ``objects.inv``.

    Lets documents that only publish an intersphinx inventory (e.g. the
    StrictDoc requirements document) still be imported as external needs. The
    stub is written next to the inventory and regenerated only when the
    inventory is newer.

    Returns the stub path once it has been generated, or ``None`` if the source
    inventory does not exist yet (stage 1, before the requirements doc's own
    index is built) — the caller then omits the entry, because sphinx-needs
    raises on a missing external ``json_path``.
    """
    inv_path = html_dir / "objects.inv"
    json_path = html_dir / "objects.json"
    out_path = html_dir / f"{doc_id}-needs.json"

    if not inv_path.exists():
        return None

    # Regenerate the sphobjinv JSON only when the inventory has changed.
    if not json_path.exists() or json_path.stat().st_mtime < inv_path.stat().st_mtime:
        subprocess.run(
            ["sphobjinv", "co", "json", str(inv_path), "--overwrite"],
            check=True,
            capture_output=True,
        )

    with open(json_path) as f:
        inv_data = json.load(f)

    label_re = re.compile(cfg.get("filter", r".*"))
    need_type = cfg.get("type", "requirement")
    status = cfg.get("status", "approved")

    needs = {}
    for k, v in inv_data.items():
        if k in ("project", "version", "count"):
            continue
        if v["role"] != "label" or not label_re.match(v["name"]):
            continue
        name = v["name"]
        title = v["dispname"] if v["dispname"] not in ("-", name) else name
        # sphobjinv uses '$' as a placeholder for the entry name in the URI.
        uri = v["uri"].replace("$", name)
        docname = uri.split(".html")[0]
        needs[name] = {
            "id": name,
            "type": need_type,
            "title": title,
            "content": "",
            "status": status,
            "docname": docname,
        }

    version = str(cfg.get("version", "1.0"))
    stub = {
        "current_version": version,
        "versions": {version: {"needs": needs, "needs_amount": len(needs)}},
    }
    with open(out_path, "w") as f:
        json.dump(stub, f, indent=2)
    return out_path


def _fallback_version(repo_root=None):
    """Graceful dev fallback: ``v0.0-dev+g<short-sha of repo_root>``.

    Never raises. Falls back further to a bare ``v0.0-dev`` if even
    ``git rev-parse`` fails (e.g. no git repo).
    """
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        if sha:
            return f"v0.0-dev+g{sha}"
    except Exception:
        pass
    return "v0.0-dev"


def resolve_version(*, scope=None, project=None, repo_root=None, west=None):
    """Resolve a document's displayed version. Single shared implementation.

    Used by both the sphinx path (``conf_common.py``) and the doxygen path (the
    ``version`` CLI subcommand). Resolution order:

      1. The ``VERSION`` env var (CI / reproducible-build escape hatch) wins.
      2. ``scope``: ``git -C <repo_root> describe --tags --match "<scope>/*"
         --dirty``; the leading ``"<scope>/"`` is stripped so the version
         displays clean (``proj/0.1-dirty`` -> ``0.1-dirty``). No mandatory
         "v" prefix on the version component — SOP-DOCCTL's release tags
         (``<document-id>/<version>``, e.g. ``sop-docctl/1.0``, created by
         ``docctl approve``) don't use one; a scope pattern that required
         "v" never matched those tags and silently fell back to (4) below.
      3. ``project``: a west project name — its path is resolved via
         ``west list --format {abspath} <project>`` (run in the west topdir),
         then
         ``git -C <path> describe --tags --always --dirty`` (its own tag, else
         short sha, ``-dirty`` on a dirty tree).
      4. Otherwise / on any error -> graceful dev fallback
         (``v0.0-dev+g<short-sha of repo_root>``).

    Never raises. Deterministic for a given HEAD so the value is identical
    across the two sphinx build stages (xref and html).
    """
    version = os.environ.get("VERSION")
    if version:
        return version.strip()
    if scope:
        try:
            if scope == "/":
                described = subprocess.check_output(
                    ["git", "describe", "--tags", "--dirty"],
                    cwd=repo_root,
                    text=True,
                    stderr=subprocess.DEVNULL,
                ).strip()
            else:
                described = subprocess.check_output(
                    ["git", "describe", "--tags", "--match", f"{scope}/*", "--dirty"],
                    cwd=repo_root,
                    text=True,
                    stderr=subprocess.DEVNULL,
                ).strip()
        except Exception:
            return _fallback_version(repo_root)
        if not described:
            return _fallback_version(repo_root)
        prefix = f"{scope}/"
        if described.startswith(prefix):
            described = described[len(prefix) :]
        return described

    if project:
        try:
            path = subprocess.check_output(
                ["west", "list", "--format", "{abspath}", project],
                cwd=str(west) if west else None,
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            described = subprocess.check_output(
                ["git", "describe", "--tags", "--always", "--dirty"],
                cwd=path,
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except Exception:
            return _fallback_version(repo_root)
        if not described:
            return _fallback_version(repo_root)
        return described

    return _fallback_version(repo_root)


def _file_part(text, keep):
    """``text`` as a part of a file name: ASCII letters, digits, ``-`` and the
    characters in ``keep``; white space and ``/`` become ``-``."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[\s/]+", "-", text.strip())
    text = re.sub(rf"[^A-Za-z0-9{re.escape(keep)}-]", "", text)
    return re.sub(r"-{2,}", "-", text).strip("-")


def pdf_stem(alias, meta):
    """The PDF file name of a document without its version:
    ``<identifier>_<alias>`` (``MDR.TF.01.07.02_swrs``), or only the alias
    if the document has no identifier of its own."""
    ident = _file_part(document_id(alias, meta), "._")
    alias = _file_part(document_alias(alias, meta), "._")
    return alias if ident == alias else f"{ident}_{alias}"


def _pdf_version_part(version):
    """The version as the last part of a PDF file name: no ``_`` in it, so the
    part after the last ``_`` of a name is always the version."""
    return _file_part(version, ".+")


def pdf_file_name(alias, meta, version):
    """The file name of a document's PDF in the PDF set:
    ``<identifier>_<alias>_<version>.pdf``, e.g.
    ``MDR.TF.01.07.02_swrs_1.2.pdf``; ``<alias>_<version>.pdf`` if the
    document has no identifier of its own (`pdf_stem`).

    The identifier sorts the set in the order of the file it belongs to; the
    alias says which document it is at a glance; the version tells two
    editions apart. The title is not part of it: titles are edited, and each
    edit would rename the file and break the links into it."""
    return f"{pdf_stem(alias, meta)}_{_pdf_version_part(version)}.pdf"


def pdf_files(documents, repo_root=None):
    """``{alias: PDF file name}`` of each document of the set with a ``latex`` builder.

    The version is the one the document shows (`document_version` in
    ``repo_root``), so a document's PDF and the links of its peers into it
    name the same file. `_validate` rejects two documents with the same
    `pdf_stem`.
    """
    files = {}
    for doc_id, meta in documents.items():
        if meta.get("kind", "sphinx") != "sphinx" or "latex" not in meta.get("builders", []):
            continue
        version = resolve_version(scope=version_scope(doc_id, meta), repo_root=repo_root)
        files[doc_id] = pdf_file_name(doc_id, meta, version)
    return files


def _pdf_meta(doc_id, registry):
    """The registry entry of ``doc_id`` as `pdf_files` reads it; without a
    registry (a standalone add_sphinx_target), the doc id is the alias and
    the identifier."""
    meta = dict(_registry(registry)["documents"][doc_id]) if registry else {}
    meta.setdefault("builders", ["latex"])
    if "latex" not in meta["builders"]:
        meta["builders"] = [*meta["builders"], "latex"]
    return meta


def remove_pdfs(doc_id, pdf_dir, registry=None, keep=None):
    """Remove the PDFs of ``doc_id`` from ``pdf_dir``, but not ``keep`` (a file name)."""
    meta = _pdf_meta(doc_id, registry)
    # <stem>_<version>.pdf, the version without "_": the PDFs of a document
    # whose stem is "<this stem>_<more>" are not this document's.
    name_re = re.compile(re.escape(pdf_stem(doc_id, meta)) + r"_[^_]+\.pdf")
    for old in Path(pdf_dir).glob("*.pdf"):
        if name_re.fullmatch(old.name) and old.name != keep:
            old.unlink()


def deliver_pdf(doc_id, pdf, pdf_dir, registry=None, repo_root=None):
    """Copy ``pdf`` (latexmk's output) into ``pdf_dir`` as this document's set file.

    Other versions of this document's PDF in ``pdf_dir`` are removed: the set
    holds one version of each document. Returns the path of the copy.
    """
    name = pdf_files({doc_id: _pdf_meta(doc_id, registry)}, repo_root)[doc_id]
    pdf_dir = Path(pdf_dir)
    pdf_dir.mkdir(parents=True, exist_ok=True)
    remove_pdfs(doc_id, pdf_dir, registry, keep=name)
    target = pdf_dir / name
    shutil.copyfile(pdf, target)
    return target


class Refs:
    """Derived cross-document link structures for the current document."""

    def __init__(
        self,
        reference_groups,
        intersphinx_mapping,
        needs_external_needs,
        doxylink,
        version_scope=None,
        version_project=None,
        rel_urls=None,
        deploy_dirs=None,
        testmodule=None,
        symbol_needs=None,
        doxygen_docs=None,
        pdf_peers=None,
        document_id=None,
        document_alias=None,
        registry_lists=None,
        record_signatures=None,
    ):
        self.reference_groups = reference_groups
        #: ``{group id: {title, documents: [{alias, identifier, title, href,
        #: this}]}}`` — every group's documents, for the ``registry-list``
        #: directive.
        self.registry_lists = registry_lists or {}
        #: The signatures this document requires as a record (its registry
        #: ``signatures:``), or ``None`` if it declares none.
        self.record_signatures = record_signatures
        self.intersphinx_mapping = intersphinx_mapping
        self.needs_external_needs = needs_external_needs
        self.doxylink = doxylink
        self.version_scope = version_scope
        self.version_project = version_project
        self.rel_urls = rel_urls or {}
        self.deploy_dirs = deploy_dirs or {}
        #: This document's own resolved ``testmodule:`` block (step 27), or
        #: ``None`` when it has none — the registry entry IS the opt-in
        #: signal ``zdocs_conf.configure()`` uses to load the ``test_module``
        #: extension (decision 2), so ``None`` here must mean "do nothing",
        #: never a dict of empty strings. A dict with keys ``xml_dir``,
        #: ``doxygen_url``, ``api_url``, ``needs_json`` (each ``""`` when the
        #: corresponding ``testmodule:`` field is absent, e.g. no
        #: ``api_reference:``), and ``tag_urls`` (see `tag_urls`).
        self.testmodule = testmodule
        #: This document's own resolved ``symbol_needs:`` block, or ``None``
        #: when it has none (then the ``symbol_needs`` extension is not
        #: loaded). A dict with ``xml_dir`` (the Doxygen document's XML) and
        #: ``doxygen_url`` (its HTML, relative to this document's root).
        self.symbol_needs = symbol_needs
        #: Every ``kind: doxygen`` document: ``{id: {"xml_dir", "html_url"}}``,
        #: its XML and its HTML relative to this document's root. For an
        #: extension that a ``conf.py`` points at a Doxygen document by id
        #: (``testcoverage_source_docs``).
        self.doxygen_docs = doxygen_docs or {}
        #: ``{peer URL: PDF file name}`` of the peers in the PDF set, for a
        #: build outside ``deploy/html`` (empty in HTML). ``pdf_links`` turns
        #: a link into such a peer into a link to its PDF.
        self.pdf_peers = pdf_peers or {}
        #: This document's document identifier (``document_id:``, else its
        #: alias; ``None`` without a this_doc) — see `document_id`.
        self.document_id = document_id
        #: This document's document alias, its registry key (``None``
        #: without a this_doc) — see `document_alias`.
        self.document_alias = document_alias


def _resolve_external_url(url, external_base_url):
    """A ``kind: external`` document's ``remote-url:``, resolved against
    ``external_base_url`` if it's relative (no scheme, e.g. ``"html/sop-
    docctl/index.html"``) — left untouched if it's already absolute (has a
    scheme, e.g. ``"https://www.zephyrproject.org/"``), since not every
    external link lives under the same host as ``external_base_url``.
    """
    if urlsplit(url).scheme:
        return url
    return f"{external_base_url}/{url.lstrip('/')}"


def _intersphinx_target_dir(remote_url):
    """Derive a base directory URL from a ``remote-url:`` — strips a trailing
    FILENAME segment (one that looks like one, i.e. contains a ``.``, e.g.
    ``index.html``) and ensures a trailing slash, e.g.
    ``"https://docs.zephyrproject.org/latest/index.html"`` ->
    ``"https://docs.zephyrproject.org/latest/"``. A ``remote-url:`` already
    ending in ``"/"`` is returned unchanged.

    A ``remote-url:`` that is already a BARE DIRECTORY path — its last
    segment has no ``.`` (e.g. ``".../latest"``, or ``".../doxygen/html"``) —
    is NOT stripped: that last segment is a real path component, not a
    filename, so only a trailing slash is appended, e.g.
    ``"https://docs.zephyrproject.org/latest"`` ->
    ``"https://docs.zephyrproject.org/latest/"`` (the ``"latest"`` segment is
    kept). Splitting on ``"."`` rather than assuming the last segment is
    always a filename matters because a real ``remote-url:`` is written
    either way depending on the remote site's own convention, and the two
    must not collapse to the same (wrong, truncated) result.

    Used by both ``kind: sphinx-external`` (intersphinx's own target
    directory convention, hence the name) and ``kind: doxygen-external``
    (the absolute location half of a ``TAGFILES`` entry, and the
    ``doxylink`` base url) — reused verbatim rather than renamed for the
    second use, since test_20_sphinx_external.py's own
    ``test_intersphinx_target_dir_strips_a_trailing_filename_and_keeps_a_trailing_slash``
    pins this exact name via ``getattr(docrefs, "_intersphinx_target_dir", ...)``,
    and that existing, already-passing test must not be broken to satisfy a
    naming preference this step's own test module explicitly left as a
    judgment call (see its module docstring).
    """
    if remote_url.endswith("/"):
        return remote_url
    scheme, netloc, path, query, fragment = urlsplit(remote_url)
    head, _, last_segment = path.rpartition("/")
    if "." in last_segment:
        # The last segment looks like a filename (e.g. "index.html") —
        # strip it, keeping everything before it.
        path = head + "/"
    else:
        # The last segment is a bare directory name (e.g. "latest") — keep
        # it, just add the trailing slash.
        path = path + "/"
    return urlunsplit((scheme, netloc, path, query, fragment))


def external_doc(doc_id, registry=None):
    """``(title, url)`` for a ``kind: external``/``kind: sphinx-external``/
    ``kind: doxygen-external`` registry document, or ``None`` if ``doc_id``
    doesn't exist or isn't one of those kinds.

    Used by the ``qmsdoc`` role (``sphinx/_extensions/qms_ref.py``) to
    reference e.g. a QMS SOP from content — standard ``:ref:``/
    ``:external+prefix:ref:`` roles can't resolve these: they have no
    local label, and (for ``kind: external``) are deliberately excluded
    from ``intersphinx_mapping`` (no ``objects.inv`` to fetch — see
    documents.yaml's own field docs). A ``kind: sphinx-external``
    document IS also in ``intersphinx_mapping`` (see ``load()``), and a
    ``kind: doxygen-external`` document IS also in ``doxylink`` (see
    ``load()``), but ``:qmsdoc:`` still resolves any of them the same
    whole-document way as a plain ``external`` one.
    """
    data = _registry(registry)
    meta = data.get("documents", {}).get(doc_id)
    if meta is None or meta.get("kind") not in (
        "external",
        "sphinx-external",
        "doxygen-external",
    ):
        return None
    external_base_url = os.environ.get(
        "ZDOCS_DOC_EXTERNAL_BASE_URL", data.get("external_base_url", "")
    ).rstrip("/")
    url = _resolve_external_url(meta["remote-url"], external_base_url)
    return meta.get("title", doc_id), url


def _url_exists(url, timeout=5):
    """Best-effort HTTP existence check (HEAD request, any 2xx/3xx response
    counts). Never raises: a network error — including a genuinely
    unreachable or access-restricted host — is reported as "doesn't exist"
    rather than failing the build. Only called when check_external_urls is
    enabled (see load()); off by default, since the build job may have no
    route to some external hosts (e.g. an internal-only site).
    """
    try:
        with urlopen(Request(url, method="HEAD"), timeout=timeout) as response:
            return 200 <= response.status < 400
    except (URLError, ValueError, OSError):
        return False


def load(this_doc=None, registry=None):
    """Build the cross-document link structures for ``this_doc``.

    ``this_doc`` defaults to the document currently being built (detected from
    ``OUTPUT_DIR``); pass it explicitly to override. ``registry`` defaults to
    ``doc/documents.yaml``.
    """
    data = _registry(registry)

    # ZDOCS_-prefixed, matching the rest of the environment contract that
    # cmake/sphinx.cmake sets. These used to read DOC_BASE_URL and friends while
    # the build system passed <PROJECT>_DOC_BASE_URL, so the documented CMake
    # option silently did nothing and the registry's base_url always won —
    # invisible, because the registry value is usually right.
    base_url = os.environ.get("ZDOCS_DOC_BASE_URL") or data.get("base_url", "")
    base_url = base_url.rstrip("/") + "/"
    external_base_url = os.environ.get(
        "ZDOCS_DOC_EXTERNAL_BASE_URL", data.get("external_base_url", "")
    )
    external_base_url = external_base_url.rstrip("/")
    # Off by default: the build job may have no network route to some
    # external hosts (e.g. an access-restricted internal site), so probing
    # must be something a CI job opts into, not something it has to opt out
    # of just to get a working build.
    check_external_urls = str(
        os.environ.get("ZDOCS_DOC_CHECK_EXTERNAL_URLS", data.get("check_external_urls", False))
    ).strip().lower() in ("1", "true", "yes", "on")
    documents = data["documents"]
    deploy = build_root() / "deploy"
    this_doc = this_doc or _this_doc()
    # HTML in the deploy tree links its peers by relative path, so the tree
    # works wherever (and on whatever port) it is served, and from file://.
    # Everything else — a PDF, the html-live preview — has no sibling tree to
    # be relative to and uses the absolute base_url instead. The stage-1 xref
    # index writes into deploy/html too, so it gets the same config as stage 2.
    relative_links = Path(os.environ["OUTPUT_DIR"]).resolve().parent.name == "html"

    # Registry-derived cross-document maps for extensions that need paths/URLs
    # to peer documents (e.g. test_module). Keyed by registry doc id; external
    # docs are skipped (they have no build output). `rel_urls` are deploy-relative
    # (from THIS doc's html root, portable); `deploy_dirs` are filesystem paths.
    this_path = documents.get(this_doc, {}).get("path", f"html/{this_doc}")
    rel_urls = {}  # doc_id -> URL relative to THIS doc's html root
    deploy_dirs = {}  # doc_id -> filesystem path (str) of that doc's html output dir
    for _doc_id, _meta in documents.items():
        if _meta.get("kind") in ("external", "sphinx-external", "doxygen-external"):
            continue
        _path = _meta.get("path", f"html/{_doc_id}")
        rel_urls[_doc_id] = posixpath.relpath(_path, this_path)
        deploy_dirs[_doc_id] = str(deploy / _path)

    def _peer_url(doc_id, meta):
        """Base URL of a locally built peer: relative to THIS doc's html root
        (``rel_urls``) for HTML output, ``base_url``-rooted otherwise."""
        if relative_links and doc_id in rel_urls:
            return rel_urls[doc_id]
        return base_url + meta.get("path", f"html/{doc_id}")

    # The URL by which this document's output links into a locally built
    # peer: ``rel_urls`` in HTML, the ``base_url``-rooted URL in a PDF, which
    # has no sibling tree to be relative to. The extensions put the page's
    # ``../`` prefix only in front of a relative one.
    link_urls = {doc_id: _peer_url(doc_id, documents[doc_id]) for doc_id in rel_urls}

    # The PDF set (deploy/pdf): the peers with a PDF, by the URL by which this
    # output links them. A PDF links such a peer's PDF instead (pdf_links).
    # Not in HTML: each entry costs a `git describe`.
    pdf_peers = {}
    if not relative_links:
        pdf_set = pdf_files(documents, os.environ.get("ZDOCS_PROJECT_BASE") or None)
        pdf_peers = {
            _peer_url(doc_id, documents[doc_id]): name
            for doc_id, name in pdf_set.items()
            if doc_id != this_doc
        }

    # Nav links, grouped by the registry's `groups:`. sphinx/doxygen -> the
    # peer's index page (relative ones are relative to this doc's html root;
    # layout.html prefixes them with the page's own content_root); external ->
    # its `remote-url`, resolved against external_base_url if relative (see
    # _resolve_external_url).
    def _nav_href(doc_id, meta):
        if meta.get("kind") in ("external", "sphinx-external", "doxygen-external"):
            return _resolve_external_url(meta["remote-url"], external_base_url)
        if relative_links:
            return f"{rel_urls[doc_id]}/index.html"
        return _peer_url(doc_id, meta)

    reference_groups = grouped_links(this_doc, data, _nav_href)

    # The `registry-list` directive's data: every group's documents —
    # including this one, in the group's order — with the nav's links.
    registry_lists = {}
    for group in _groups(data):
        items = [
            {
                "alias": document_alias(doc_id, meta),
                "identifier": document_id(doc_id, meta),
                "title": meta.get("title", doc_id),
                "href": _nav_href(doc_id, meta) if doc_id != this_doc else "",
                "this": doc_id == this_doc,
            }
            for doc_id, meta in documents.items()
            if meta.get("group") == group["id"]
            and (doc_id == this_doc or meta.get("kind") in _REMOTE_KINDS or doc_id in rel_urls)
        ]
        if group["order"] == "desc":
            items.reverse()
        registry_lists[group["id"]] = {"title": group["title"], "documents": items}

    if check_external_urls:
        for doc_id, meta in documents.items():
            if meta.get("kind") not in ("external", "sphinx-external", "doxygen-external"):
                continue
            url = _resolve_external_url(meta["remote-url"], external_base_url)
            if not _url_exists(url):
                print(
                    f"docrefs: WARNING: external document '{doc_id}' url '{url}' is not reachable",
                    file=sys.stderr,
                )

    intersphinx_mapping = {}
    needs_external_needs = []
    doxylink = {}

    this_crossref = _crossref(documents.get(this_doc, {}))
    for doc_id, meta in documents.items():
        if doc_id == this_doc or not (this_crossref and _crossref(meta)):
            continue

        kind = meta.get("kind", "sphinx")
        # External links have no build outputs — no inventory/tag/needs.
        if kind == "external":
            continue

        path = meta.get("path", f"html/{doc_id}")
        # A relative url is resolved per page by each consumer: intersphinx
        # and sphinx-needs against the referencing document's depth, doxylink
        # against the source file's.
        url = _peer_url(doc_id, meta)
        html_dir = deploy / path
        prefix = meta.get("prefix", doc_id.replace("-", "_"))

        if kind == "sphinx":
            # Local inventory only (no URL fallback / no trailing None): a
            # missing inventory then warns instead of triggering a slow network
            # fetch of <url>/objects.inv. Emitted unconditionally so the config
            # stays stable across build stages (keeps the doctree cache valid).
            intersphinx_mapping[prefix] = (url, str(html_dir / "objects.inv"))
        elif kind == "sphinx-external":
            # `None` inventory is DELIBERATE here (unlike the "sphinx" branch
            # above, which never uses `None` for its own stated reasons):
            # this document has no local build at all, so there is no
            # `objects.inv` on disk to point at — `None` tells Sphinx's own
            # intersphinx extension to fetch it itself, at build time, from
            # the target directory derived from `remote-url:`.
            intersphinx_mapping[prefix] = (_intersphinx_target_dir(meta["remote-url"]), None)
        elif kind == "doxygen":
            doxylink[prefix] = (str(html_dir / DOXYGEN_TAGFILE), url)
        elif kind == "doxygen-external":
            # Like "sphinx-external" above, this document has no local build
            # of its own: `html_dir` is where the engine downloads
            # `remote-tagfile:` to (see registry.cmake's doxygen-external
            # branch), and the base url is derived from `remote-url:` the
            # same way intersphinx's own target directory is.
            base_dir_url = _intersphinx_target_dir(meta["remote-url"])
            doxylink[prefix] = (str(html_dir / DOXYGEN_TAGFILE), base_dir_url)

        needs_cfg = meta.get("needs")
        if needs_cfg is not None:
            if needs_cfg.get("source") == "inventory":
                json_path = _needs_stub_from_inventory(html_dir, doc_id, needs_cfg)
            else:
                candidate = html_dir / "needs.json"
                json_path = candidate if candidate.exists() else None
            # Unlike intersphinx, sphinx-needs RAISES on a missing external
            # json_path, so this one entry must be gated on existence. It
            # resolves once the target's needs.json is built (by stage 2).
            if json_path is not None:
                needs_external_needs.append(
                    {
                        "json_path": str(json_path),
                        "base_url": url,
                    }
                )

    # The current document's own version source (its scope — by default its
    # document identifier, see `version_scope` — or a west project name), used
    # by conf_common / the version CLI to derive its displayed version.
    # this_doc is excluded from the link structures above, but reading its own
    # meta here is fine.
    this_meta = documents.get(this_doc, {})
    this_scope = version_scope(this_doc, this_meta) if this_doc else None
    version_project = this_meta.get("version_project")

    # This document's own testmodule: block (step 27), resolved from the
    # rel_urls/deploy_dirs maps just built above. `_validate()` (via
    # `_registry()`, already called at the top of this function) has already
    # guaranteed every referenced id exists, is the right kind, and (for
    # `spec`) publishes a needs export — so no further existence/kind
    # checking is needed here.
    testmodule_block = this_meta.get("testmodule")
    testmodule = None
    if testmodule_block is not None:
        doxygen_source = testmodule_block.get("doxygen_source")
        api_reference = testmodule_block.get("api_reference")
        spec = testmodule_block.get("spec")

        xml_dir = ""
        if doxygen_source:
            # Step 22/23 deploy layout: Doxygen XML lives at
            # `deploy/xml/<id>/`, keyed on the registry id verbatim — the
            # SAME id `add_docs_from_registry` now passes straight through
            # to `add_doxygen_target` (step 24b removed the two compensating
            # strips that used to derive a bare name here and in
            # cmake/registry.cmake), NOT `Path(html).parent / "xml"` (the
            # never-migrated conf_test_common.py:42-43 expression, which
            # predates the step 22 rewrite entirely and is wrong for this
            # engine).
            xml_dir = str(deploy / "xml" / doxygen_source)

        needs_json = ""
        if spec:
            needs_json = str(Path(deploy_dirs[spec]) / "needs.json")

        testmodule = {
            "xml_dir": xml_dir,
            "doxygen_url": link_urls.get(doxygen_source, "") if doxygen_source else "",
            "api_url": link_urls.get(api_reference, "") if api_reference else "",
            "needs_json": needs_json,
            "tag_urls": tag_urls(documents, deploy, link_urls),
            "coverage_source_docs": list(testmodule_block.get("coverage_source_docs") or []),
        }

    symbol_needs = None
    symbol_block = this_meta.get("symbol_needs")
    if symbol_block is not None:
        source = symbol_block["doxygen_source"]
        symbol_needs = {
            "xml_dir": str(deploy / "xml" / source),
            "doxygen_url": link_urls.get(source, ""),
        }

    doxygen_docs = {
        doc_id: {"xml_dir": str(deploy / "xml" / doc_id), "html_url": link_urls[doc_id]}
        for doc_id, meta in documents.items()
        if meta.get("kind") == "doxygen" and doc_id in link_urls
    }

    return Refs(
        reference_groups,
        intersphinx_mapping,
        needs_external_needs,
        doxylink,
        this_scope,
        version_project,
        rel_urls=rel_urls,
        deploy_dirs=deploy_dirs,
        testmodule=testmodule,
        symbol_needs=symbol_needs,
        doxygen_docs=doxygen_docs,
        pdf_peers=pdf_peers,
        document_id=document_id(this_doc, this_meta) if this_doc else None,
        document_alias=document_alias(this_doc, this_meta) if this_doc else None,
        registry_lists=registry_lists,
        record_signatures=record_signatures(this_meta) if this_doc else None,
    )


def tag_urls(documents, deploy, link_urls):
    """``{tag file path: HTML directory URL}`` for every tag file `tagfiles` can name.

    Doxygen marks a reference it resolved through a tag file with
    ``external="<tag file path>"``, the path exactly as ``TAGFILES`` gave it.
    This map sends such a reference to the document whose tag file it is:
    for a ``kind: doxygen`` peer its HTML directory (``link_urls``: relative
    to this document's root in HTML, absolute in a PDF), for a
    ``kind: doxygen-external`` peer its absolute remote directory, and for a
    needs tag its Sphinx root.
    """
    urls = {}
    for doc_id, meta in documents.items():
        kind = meta.get("kind")
        path = meta.get("path", f"html/{doc_id}")
        if kind == "doxygen" and doc_id in link_urls:
            urls[(deploy / path / DOXYGEN_TAGFILE).as_posix()] = link_urls[doc_id]
        elif kind == "doxygen-external":
            # Without its trailing slash: the reader appends "/<page>".
            base_dir_url = _intersphinx_target_dir(meta["remote-url"]).rstrip("/")
            urls[(deploy / path / DOXYGEN_TAGFILE).as_posix()] = base_dir_url
        elif (
            kind in (None, "sphinx")
            and meta.get("doxygen_tag") is not None
            and doc_id in link_urls
        ):
            urls[(deploy / path / NEEDS_TAGFILE).as_posix()] = link_urls[doc_id]
    return urls


def tagfiles(this_doc, deploy_dir, registry=None):
    """Doxygen ``TAGFILES`` value for ``this_doc``: an entry for every OTHER
    ``kind: doxygen`` document in the registry, so any doxygen doc can resolve
    symbols defined in the others (e.g. testspec → safety-api) — plus an entry
    for every ``kind: doxygen-external`` peer, so an internal doxygen document
    can also resolve symbols documented in an externally-hosted one.

    Each entry is ``<tagfile>=<location>``. For an internal ``kind: doxygen``
    peer, ``location`` is the target's HTML dir relative to this doc's HTML
    dir (a filesystem hop, since both live under the same ``deploy/``). For a
    ``kind: doxygen-external`` peer there is no local HTML dir to be relative
    to — the tag file is downloaded, but the HTML it links into is hosted
    remotely — so ``location`` is instead the ABSOLUTE remote base directory
    url derived from ``remote-url:`` (Doxygen's ``TAGFILES`` natively accepts
    an absolute URL as the location half — the standard way to link against
    an externally-hosted Doxygen site). Unlike the build-time helpers this
    runs at CMake configure time (no ``OUTPUT_DIR``), so ``deploy_dir`` is
    passed in and entries are emitted unconditionally — Doxygen simply warns
    (and continues) for a tag file that has not been generated yet.
    """
    documents = _registry(registry)["documents"]
    deploy = Path(deploy_dir)
    this_path = documents.get(this_doc, {}).get("path", f"html/{this_doc}")
    this_html = (deploy / this_path).as_posix()

    entries = []
    if not _crossref(documents.get(this_doc, {})):
        return ""
    for doc_id, meta in documents.items():
        if doc_id == this_doc or not _crossref(meta):
            continue
        kind = meta.get("kind")
        if kind == "doxygen":
            path = meta.get("path", f"html/{doc_id}")
            tag = (deploy / path / DOXYGEN_TAGFILE).as_posix()
            location = posixpath.relpath((deploy / path).as_posix(), this_html)
            entries.append(f"{tag}={location}")
        elif kind == "doxygen-external":
            path = meta.get("path", f"html/{doc_id}")
            tag = (deploy / path / DOXYGEN_TAGFILE).as_posix()
            base_dir_url = _intersphinx_target_dir(meta["remote-url"])
            entries.append(f"{tag}={base_dir_url}")
        elif kind in (None, "sphinx") and meta.get("doxygen_tag") is not None:
            # `kind` is read raw above; omitted means sphinx.
            # A needs tag (see needs_tag()): its compounds' filenames are the
            # Sphinx pages, relative to that document's html root.
            path = meta.get("path", f"html/{doc_id}")
            tag = (deploy / path / NEEDS_TAGFILE).as_posix()
            location = posixpath.relpath((deploy / path).as_posix(), this_html)
            entries.append(f"{tag}={location}")
    return " ".join(entries)


def _needs_tag_xml(needs, types):
    """Doxygen tag-file XML declaring each need in ``needs`` as a requirement.

    Doxygen >= 1.16 resolves ``\\verifies`` / ``\\satisfies`` against a
    ``<compound kind="requirement">`` from any tag file in ``TAGFILES``, and
    links to ``<location>/<filename>#<id>`` — it appends the anchor itself. So
    ``filename`` is the need's page, and the anchor is the need id, which is
    what sphinx-needs uses for the need's target. An id no compound declares
    still warns "Reference to unknown requirement", which is what the stage-2
    warn-log gate keys on.

    ``title`` is the bare need title: Doxygen already parenthesises it where it
    renders a reference (``SD-REQ-001 (Title)``). It is XML-escaped only,
    which is what Doxygen writes into its own tag files. Doxygen then reads the
    title as markup, and inconsistently: the requirements page interprets
    commands (``@c``, ``\\b``) that the reference text shows verbatim, and a
    backslash escape is consumed in one place but printed in the other. No
    encoding is right in both, so a title with Doxygen markup characters
    renders as Doxygen would render the same ``\\requirement`` title, and a
    ``<word>`` in it warns "Unsupported xml/html tag". The warning is harmless
    to the build, because it doesn't match the stage-2 gate's pattern.
    """
    from xml.sax.saxutils import escape

    lines = [
        "<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>",
        "<!-- Generated by zdocs (docrefs.py needs-tag) from needs.json. Do not edit. -->",
        "<tagfile>",
    ]
    for need_id in sorted(needs):
        need = needs[need_id]
        if need.get("is_external"):
            # Imported from a peer: that peer publishes it, if anyone does.
            continue
        if types is not None and need.get("type") not in types:
            continue
        lines += [
            '  <compound kind="requirement">',
            f"    <id>{escape(need_id)}</id>",
            f"    <title>{escape(need.get('title') or '')}</title>",
            f"    <filename>{escape(need['docname'])}.html</filename>",
            "  </compound>",
        ]
    lines.append("</tagfile>")
    return "\n".join(lines) + "\n"


def needs_tag(doc_id, deploy_dir, registry=None):
    """Write ``doc_id``'s needs as a Doxygen tag file; return its path.

    Reads the ``needs.json`` that the document's own stage-1 ``xref`` build
    exported, and writes :data:`NEEDS_TAGFILE` beside it. It is the only link
    from sphinx-needs sources to Doxygen's ``\\requirement`` vocabulary, so
    the requirements stay authored in reStructuredText and are parsed by
    Sphinx alone. There is no second parser and no generated ``.dox``.

    Nothing reads the tag before stage 2 (stage-1 Doxygen blanks ``TAGFILES``),
    so ``cmake/registry.cmake`` builds it after ``<doc>-index`` and outside
    ``doc-tags``. That ordering is what keeps this cycle-free.

    The file is rewritten only when its content changes, so an unchanged
    requirement set does not look new to anything that tracks timestamps.
    """
    documents = _registry(registry)["documents"]
    meta = documents.get(doc_id)
    if meta is None or meta.get("doxygen_tag") is None:
        raise ValueError(f"docrefs: document '{doc_id}' does not declare 'doxygen_tag:'")
    html_dir = Path(deploy_dir) / meta.get("path", f"html/{doc_id}")
    needs_json = html_dir / "needs.json"
    if not needs_json.is_file():
        raise ValueError(
            f"docrefs: {needs_json} not found — '{doc_id}' must be built "
            f"(its stage-1 index) before its needs tag"
        )
    export = json.loads(needs_json.read_text())
    needs = export["versions"][export["current_version"]]["needs"]
    types = meta["doxygen_tag"].get("types") if isinstance(meta["doxygen_tag"], dict) else None

    out = html_dir / NEEDS_TAGFILE
    content = _needs_tag_xml(needs, types)
    if not out.is_file() or out.read_text() != content:
        out.write_text(content)
    return out


def navlinks(this_doc, registry=None):
    """Grouped cross-document navigation entries for ``this_doc``.

    Returns the grouped list ``[{id, title, links: [{label, href}]}]`` for every
    OTHER document in the registry, grouped by the registry's ``groups:``.

    Consumed by the doxygen cross-doc nav widget (doxygen/cross-doc-nav.js).
    ``href`` is deploy-relative (``<path>/index.html``) for sphinx/doxygen docs so
    the widget resolves it against the deploy/ root regardless of where the site
    is served; ``external``/``sphinx-external``/``doxygen-external`` docs use
    their absolute ``remote-url`` verbatim instead — a relative deploy-path
    href for one of these would resolve, in the reader's browser, against the
    CURRENT page's own URL rather than the deploy root, silently landing back
    on this site instead of the real remote one. Mirrors the sphinx sidebar's
    grouped document list (``load()``'s own ``_nav_href``), which is derived
    from the same registry (``reference_groups``) and has covered all three
    kinds since steps 20/21.
    """
    data = _registry(registry)

    def _rel_href(doc_id, meta):
        if meta.get("kind") in ("external", "sphinx-external", "doxygen-external"):
            return meta["remote-url"]
        path = meta.get("path", f"html/{doc_id}")
        return f"{path}/index.html"

    return grouped_links(this_doc, data, _rel_href)


def xml_enabled(registry=None):
    """Whether the project-scoped ``doxygen_xml:`` opt-in (step 23) is on.

    A single top-level boolean in the registry — NOT per-document — so this
    takes no ``doc_id``: when the key is present and true, EVERY ``kind:
    doxygen`` document in the registry generates XML; when it is absent (the
    common case: nothing in this registry ever wrote it) or explicitly
    false, NONE do, regardless of what any individual document's own
    ``Doxyfile.in`` says about ``GENERATE_XML`` (see the module docstring's
    ``load()`` example and ``zdocs-design-deploy-layout.md`` §3.4).

    The factory (``add_doxygen_target``, ``cmake/doxygen.cmake``) calls this
    itself, the same way it already shells out to ``tagfiles``/``navlinks``,
    rather than being handed the answer as a CMake argument by
    ``add_docs_from_registry`` — that is what makes a document declared via
    a hand-written ``add_doxygen_target(... REGISTRY ...)`` call (bypassing
    ``add_docs_from_registry`` entirely, as ``doc-broken-xref``'s fixture
    does) see the exact same answer as one declared through the registry
    dispatcher.
    """
    data = _registry(registry)
    return bool(data.get("doxygen_xml", False))


def manifest(registry=None):
    """The whole registry, as a plain list of ``{id, kind, group, doc_dir,
    builders, remote_tagfile}`` dicts, in registry order.

    Unlike ``navlinks``/``tagfiles`` (per-document views, keyed on
    ``this_doc``), this is a view over the WHOLE registry with no document
    excluded — the consumer is CMake's ``add_docs_from_registry``, which needs
    every entry (including ``kind: external`` ones, so it can skip them) to
    generate the per-document ``add_sphinx_target``/``add_doxygen_target``
    calls a consumer used to write by hand.

    Each field:
      * ``id`` — the document's key in the registry.
      * ``kind`` — defaults to ``"sphinx"``, matching ``load()``'s own
        convention (a document with no ``kind:`` is a plain Sphinx document).
      * ``group`` — as declared; ``_validate()`` (via ``_registry()``) already
        guarantees this is never missing.
      * ``doc_dir`` — the RAW value from the registry (``None`` if absent).
        Deliberately not resolved to an absolute path here: only CMake knows
        where ``documents.yaml`` lives when it wants to resolve one, and
        resolving it in Python would bake this script's notion of "relative
        to" into the output instead of leaving that to the caller.
      * ``builders`` — ``meta.get("builders", [])`` for a ``sphinx`` document
        (the only kind that takes one); ``[]`` for every other kind, since
        neither doxygen nor external documents have a BUILDERS concept.
      * ``remote_tagfile`` — ``meta.get("remote-tagfile")`` (``None`` for
        every kind other than ``doxygen-external``, which is the only one
        that has this field at all). CMake needs this to build the
        ``<id>-tag`` download target's command; it has no other way to
        read a single registry field without re-parsing the whole YAML file
        itself.
      * ``testmodule_doxygen_source`` — this document's own ``testmodule:``
        block's ``doxygen_source`` field (``None`` when the document carries
        no ``testmodule:`` block, or the block omits that field). Step 28b:
        ``add_docs_from_registry`` uses this to wire
        ``add_dependencies(<doc>-<builder> <doxygen_source>)`` — the surviving
        ordering edge from ``zdocs-brief-step28b-twister-report.md`` §2
        decision 2/3, fixing the concurrency hazard between a report
        document's stage-2 build and its doxygen source's own stage-2 run
        both touching ``deploy/xml/<id>/``. The value is the RAW registry
        id (e.g. ``"dox-checks"``, the fixture that keeps its prefix on
        purpose), which already IS the doxygen document's own CMake target
        name (``add_doxygen_target`` takes the id verbatim, since step 24b)
        — no prefix stripping needed here, nor in the "doxygen" dispatch
        branch below any more; before that step this edge already needed
        none while that branch did.
      * ``testmodule_spec`` — this document's own ``testmodule:`` block's
        ``spec`` field (``None`` when absent). Step 28b (decision 2,
        corrected a second time — the edge this field drives was first
        called redundant, then found to guard a real stage-1 race and
        reinstated): ``add_docs_from_registry`` wires
        ``add_dependencies(<doc>-index <spec>-index)`` — both documents'
        stage-1 targets are otherwise unordered siblings under ``doc-tags``,
        so a report document's stage-1 ``testreport``/``twisterinfo`` can run
        BEFORE its spec's stage-1 has exported ``needs.json``, silently
        yielding an incomplete export from whatever DID already run. Unlike
        ``doxygen_source``, ``spec`` names a SPHINX document (e.g.
        ``"duties"``), so the target name is ``<spec>-index``, not the raw
        value itself — see ``add_sphinx_target``'s own ``<doc_name>-index``
        stage-1 target convention. Directional by construction (a document is
        never its own spec), so this cannot cycle; it is deliberately NOT
        generalised to every needs-importer/publisher pair, which CAN cycle
        and is its own, deferred step.
      * ``testmodule_coverage_source_docs`` — this document's own
        ``testmodule.coverage_source_docs`` (``[]`` without it). Every
        stage-2 builder of the document waits for each of these Doxygen
        documents, as for ``testmodule_doxygen_source``.
      * ``symbol_needs_doxygen_source`` — this document's own
        ``symbol_needs:`` block's ``doxygen_source`` (``None`` without the
        block). Wired like ``testmodule_doxygen_source``: every stage-2
        builder of the document waits for that Doxygen document.
      * ``doxygen_tag`` — ``True`` when the document declares
        ``doxygen_tag:``. ``add_docs_from_registry`` then adds the
        ``<doc>-needstag`` target (see :func:`needs_tag`).
    """
    documents = _registry(registry)["documents"]
    entries = []
    for doc_id, meta in documents.items():
        kind = meta.get("kind", "sphinx")
        testmodule = meta.get("testmodule") or {}
        entries.append(
            {
                "id": doc_id,
                "kind": kind,
                "group": meta.get("group"),
                "doc_dir": meta.get("doc_dir"),
                "builders": meta.get("builders", []) if kind == "sphinx" else [],
                "remote_tagfile": meta.get("remote-tagfile"),
                "testmodule_doxygen_source": testmodule.get("doxygen_source"),
                "testmodule_spec": testmodule.get("spec"),
                "testmodule_coverage_source_docs": list(
                    testmodule.get("coverage_source_docs") or []
                ),
                "symbol_needs_doxygen_source": (meta.get("symbol_needs") or {}).get(
                    "doxygen_source"
                ),
                "doxygen_tag": meta.get("doxygen_tag") is not None,
            }
        )
    return entries


def _cli(argv=None):
    """Command-line entry point (used by CMake at configure time)."""
    parser = argparse.ArgumentParser(
        prog="docrefs",
        description="Query the central document registry (documents.yaml).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_tagfiles = sub.add_parser(
        "tagfiles",
        help="print the Doxygen TAGFILES string for a document",
        description="Print the Doxygen TAGFILES entries linking this document "
        "to every other doxygen document in the registry.",
    )
    p_tagfiles.add_argument(
        "doc_id", help="registry id of this document, e.g. doxygen-zephyr-safety-api"
    )
    p_tagfiles.add_argument(
        "deploy_dir", help="path to the deploy/ directory holding the built docs"
    )
    p_tagfiles.add_argument(
        "--registry",
        metavar="documents.yaml",
        required=True,
        help="path to the document registry (documents.yaml)",
    )

    p_navlinks = sub.add_parser(
        "navlinks",
        help="print the cross-document nav links JS for a document",
        description="Print 'window.ZDOCS_NAV_LINKS = [...]' listing every other "
        "document in the registry, for the doxygen cross-doc nav widget.",
    )
    p_navlinks.add_argument(
        "doc_id", help="registry id of this document, taken verbatim, e.g. widget"
    )
    p_navlinks.add_argument(
        "--registry",
        metavar="documents.yaml",
        required=True,
        help="path to the document registry (documents.yaml)",
    )

    p_xml_enabled = sub.add_parser(
        "xml-enabled",
        help="print whether the project-scoped doxygen_xml: opt-in is on",
        description="Print TRUE or FALSE depending on whether the registry's "
        "top-level doxygen_xml: key is present and true (step 23). "
        "Project-scoped, not per-document: takes no doc_id.",
    )
    p_xml_enabled.add_argument(
        "--registry",
        metavar="documents.yaml",
        required=True,
        help="path to the document registry (documents.yaml)",
    )

    p_manifest = sub.add_parser(
        "manifest",
        help="print the whole registry as a JSON array",
        description="Print every document in the registry as a JSON array of "
        "{id, kind, group, doc_dir, builders} objects, in registry "
        "order — for CMake's add_docs_from_registry to parse "
        "directly via string(JSON ...).",
    )
    p_manifest.add_argument(
        "--registry",
        metavar="documents.yaml",
        required=True,
        help="path to the document registry (documents.yaml)",
    )

    p_sources = sub.add_parser(
        "sources",
        help="print the files and folders the registry is read from",
        description="Print documents.yaml, every drop-in "
        f"{SCAN_FILE} of its 'scan: true' groups and the folders scanned, one "
        "path per line — for CMake's re-configure dependencies. Warns on "
        f"stderr about document folders without a {SCAN_FILE}.",
    )
    p_sources.add_argument(
        "--registry",
        metavar="documents.yaml",
        required=True,
        help="path to the document registry (documents.yaml)",
    )

    p_needs_tag = sub.add_parser(
        "needs-tag",
        help="write a document's needs as a Doxygen tag file",
        description="Read a doxygen_tag: document's needs.json and write "
        f"{NEEDS_TAGFILE} beside it, declaring each need as a Doxygen "
        "requirement so \\verifies / \\satisfies resolve against it.",
    )
    p_needs_tag.add_argument("doc_id", help="registry id of the Sphinx document")
    p_needs_tag.add_argument(
        "deploy_dir", help="path to the deploy/ directory holding the built docs"
    )
    p_needs_tag.add_argument(
        "--registry",
        metavar="documents.yaml",
        required=True,
        help="path to the document registry (documents.yaml)",
    )

    p_pdf = sub.add_parser(
        "pdf-deliver",
        help="copy a document's PDF into the PDF set as "
        "<identifier>_<alias>_<version>.pdf",
        description="Copy latexmk's PDF of a document into the PDF set folder "
        "(deploy/pdf) under the name its peers link to, "
        "<identifier>_<alias>_<version>.pdf, and remove the other versions of "
        "this document's PDF there.",
    )
    p_pdf.add_argument("doc_id", help="registry id of the document")
    p_pdf.add_argument("pdf", help="the PDF that latexmk wrote")
    p_pdf.add_argument("pdf_dir", help="the PDF set folder, e.g. <build>/deploy/pdf")
    p_pdf.add_argument("--registry", metavar="documents.yaml", default=None)
    p_pdf.add_argument(
        "--repo-root", metavar="DIR", default=None,
        help="the repository whose tags give the version (ZDOCS_PROJECT_BASE)",
    )

    p_pdf_rm = sub.add_parser(
        "pdf-remove", help="remove a document's PDFs from the PDF set folder"
    )
    p_pdf_rm.add_argument("doc_id", help="registry id of the document")
    p_pdf_rm.add_argument("pdf_dir", help="the PDF set folder, e.g. <build>/deploy/pdf")
    p_pdf_rm.add_argument("--registry", metavar="documents.yaml", default=None)

    p_version = sub.add_parser(
        "version",
        help="print a document's git-derived version string",
        description="Resolve and print a document's displayed version from its "
        "version_scope (consuming repo git tags) or version_project "
        "(a west project's own git describe).",
    )
    p_version.add_argument(
        "doc_id", help="alias (registry id) or identifier of the document, e.g. widget"
    )
    p_version.add_argument(
        "--registry",
        metavar="documents.yaml",
        required=True,
        help="path to the document registry (documents.yaml)",
    )
    p_version.add_argument(
        "--repo-root",
        metavar="DIR",
        default=None,
        help="path to the consuming project's git root (for version_scope)",
    )
    p_version.add_argument(
        "--west", metavar="DIR", default=None, help="west workspace topdir (for version_project)"
    )

    p_identity = sub.add_parser(
        "identity",
        help="print a document's identifier, alias and version",
        description="Print the three names of a document: its document "
        "identifier, its document alias (registry key) and its document "
        "version, and the release tags its version comes from.",
    )
    p_identity.add_argument("name", help="the document's alias or identifier")
    p_identity.add_argument(
        "--registry", metavar="documents.yaml", required=True,
        help="path to the document registry (documents.yaml)",
    )
    p_identity.add_argument(
        "--repo-root", metavar="DIR", default=None,
        help="path to the consuming project's git root (for the version)",
    )
    p_identity.add_argument(
        "--west", metavar="DIR", default=None, help="west workspace topdir (for version_project)"
    )
    p_identity.add_argument("--json", action="store_true", help="print it as JSON")

    args = parser.parse_args(argv)

    if args.command == "tagfiles":
        sys.stdout.write(tagfiles(args.doc_id, args.deploy_dir, args.registry))
    elif args.command == "navlinks":
        links = navlinks(args.doc_id, args.registry)
        sys.stdout.write("window.ZDOCS_NAV_LINKS = " + json.dumps(links, indent=2) + ";\n")
    elif args.command == "xml-enabled":
        sys.stdout.write("TRUE" if xml_enabled(args.registry) else "FALSE")
    elif args.command == "manifest":
        sys.stdout.write(json.dumps(manifest(args.registry)))
    elif args.command == "sources":
        files, dirs, unregistered = scan_sources(args.registry)
        for path in files + dirs:
            sys.stdout.write(f"{path}\n")
        for folder in unregistered:
            print(
                f"docrefs: WARNING: {folder} is in a 'scan: true' group but has "
                f"no {SCAN_FILE} — it is not a document (yet)",
                file=sys.stderr,
            )
    elif args.command == "needs-tag":
        try:
            needs_tag(args.doc_id, args.deploy_dir, args.registry)
        except ValueError as exc:
            sys.exit(str(exc))
    elif args.command == "pdf-deliver":
        target = deliver_pdf(
            args.doc_id, args.pdf, args.pdf_dir, args.registry, args.repo_root or None
        )
        sys.stdout.write(f"{target}\n")
    elif args.command == "pdf-remove":
        remove_pdfs(args.doc_id, args.pdf_dir, args.registry or None)
    elif args.command == "version":
        documents = _registry(args.registry)["documents"]
        alias = find_document(documents, args.doc_id) or args.doc_id
        sys.stdout.write(
            document_version(alias, documents.get(alias, {}), args.repo_root, args.west)
        )
    elif args.command == "identity":
        documents = _registry(args.registry)["documents"]
        alias = find_document(documents, args.name)
        if alias is None:
            sys.exit(f"docrefs: no document has the alias or identifier '{args.name}'")
        ident = identity(alias, documents[alias], args.repo_root, args.west)
        if args.json:
            sys.stdout.write(json.dumps(ident._asdict()) + "\n")
        else:
            scope = version_scope(alias, documents[alias])
            sys.stdout.write(
                f"identifier  {ident.identifier}\n"
                f"alias       {ident.alias}\n"
                f"version     {ident.version}\n"
                f"tags        {scope + '/<version>' if scope else '-'}\n"
            )


if __name__ == "__main__":
    _cli()
