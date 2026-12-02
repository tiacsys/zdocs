The registry schema
====================

``documents.yaml`` is the :term:`registry`. It is read and validated by
:external+zdocs-api:py:func:`docrefs.load` (per-document view, used by every
``conf.py``) and :external+zdocs-api:py:func:`docrefs.manifest` (whole-registry
view, used by :external+zdocs-api:cmake:command:`add_docs_from_registry <command:add_docs_from_registry>`) — both
built on the same validation pass, so a registry that CMake accepts is a
registry every document's ``conf.py`` also accepts. See :doc:`../explanation/the-registry`
for how the derived structures are used; this page is the field-by-field
contract.

An invalid registry is a configure-time ``ValueError``, naming the offending
document. Nothing described as "required" below degrades gracefully — a
missing field is a hard failure, not a silently empty result.

Top level
---------

``groups`` (required, non-empty)
   A list of :ref:`group entries <registry-groups>`. Every document must
   belong to one of the ids declared here.

``documents`` (required)
   A mapping of document id to :ref:`document entry <registry-documents>`.

``base_url``
   The set's :term:`base URL`, used for cross-document links in output outside
   ``deploy/html/`` (PDFs, ``html-live``); the HTML tree links its peers
   relatively. There is no validation requiring this key to be present: an
   absent ``base_url`` resolves to the empty string, which the engine then
   turns into a single ``"/"`` (``"".rstrip("/") + "/"``) — those links would
   then be absolute URLs rooted at ``/``. Treat this as effectively required
   for any set that builds PDFs. Overridable per build
   with ``-DZDOCS_DOC_BASE_URL=…`` (:doc:`consumer-contract`).

``external_base_url``
   Prefix for a ``remote-url:`` that has no scheme (see ``kind: external``
   below). Lets a whole externally-hosted document set move by editing one
   value. Overridable with the ``ZDOCS_DOC_EXTERNAL_BASE_URL`` environment
   variable.

``check_external_urls``
   Boolean (YAML truthy strings also accepted via the
   ``ZDOCS_DOC_CHECK_EXTERNAL_URLS`` environment override), default off. When
   on, every remote document's URL gets a best-effort HTTP ``HEAD`` at build
   time; a network error is reported as "not reachable", never as a build
   failure. Off by default because a build host may have no route to an
   internal-only site.

``xref_smoketest``
   Deploy-relative path (e.g. ``"html/runbook/xref-test.html"``) to a page
   ``doccheck`` scans for cross-reference bullets that rendered as plain text
   or empty — see :doc:`cli`. Optional; without it, ``doc-check`` simply skips
   that one check.

``doc_check_accepted``
   Optional list of ``doccheck`` findings to let through, for defects the
   consumer cannot fix (e.g. one inside a generated upstream API):

   .. code-block:: yaml

      doc_check_accepted:
        - finding: "html/api/structfoo.html: dead link -> structfoo_1_1_0d13.html"
          reason: "Doxygen does not generate nested anonymous struct pages"

   ``finding`` is the finding's exact printed text, never a pattern, so an
   acceptance cannot swallow a new, different finding. ``reason`` is required.
   Accepted findings do not fail the check, but they are still printed under
   ``accepted (N)`` with their reason. An entry that no longer matches anything
   is printed under ``accepted but no longer found`` without failing, so fixing
   the defect never breaks the build and the list does not rot. A malformed
   entry is a bad invocation (exit 2).

``doxygen_xml``
   Project-scoped boolean, default off. When true, **every** ``kind: doxygen``
   document in the registry generates XML into
   ``deploy/xml/<bare-name>/`` — not per document, and not influenced by what
   any individual ``Doxyfile.in`` says about ``GENERATE_XML`` (the engine
   forces it in both directions; see :ref:`registry-doxyfile-keys` below).
   Required for the ``testmodule`` directive, which parses that XML.

``docs_root``
   Default ``"docs"``. **Read only by** ``docctl.py``, to resolve a document's
   source directory as ``<registry dir>/<docs_root>/<group dir>/<document
   alias>`` when locating its ``.. doc_control::`` block (:doc:`cli`), for a
   document without ``doc_dir:`` (with one, ``docctl`` reads the sources
   where ``doc_dir:`` says, as the build does). Neither
   ``docrefs.py`` nor any CMake module reads this key at all — it has no
   effect on where Sphinx or Doxygen look for a document's sources; that is
   entirely ``doc_dir:`` (below) and the ``add_sphinx_target``/
   ``add_doxygen_target`` ``DOCDIR`` convention. A docset that runs no
   ``docctl`` action can ignore this key.

.. _registry-groups:

Groups
------

Each entry in ``groups:``:

``id`` (required)
   Referenced by every document's ``group:``.

``title`` (required)
   The heading shown above this group's links in the navigation sidebar.

``mode``
   One of ``exclude_if_selected`` (default — a page never links to itself),
   ``single_doc_title_merge`` (same exclusion, but rendered merged into the
   caption for a group that always resolves to exactly one document), or
   ``always_keep`` (every document in the group is always listed, including
   the current page).

``display``
   One of ``disabled_collapsing`` (default — always fully shown, no
   expand/collapse control), ``collapsed_at_opening``,
   ``not_collapsed_at_opening``, or ``no-display`` (the group is never shown,
   regardless of how many links it has).

``dir``
   A subdirectory name, read by ``docctl.py`` as the middle segment of the
   ``docs_root``-based path above (unit test: ``test_docctl_identity.py``),
   and the folder a ``scan: true`` group scans.

``scan``
   ``true`` or ``false`` (default). With ``true``, every sub-folder of
   ``<docs_root>/<dir>`` that holds a ``document.yaml`` is a document of this
   group — see `Drop-in documents`_. Needs ``dir``.

``defaults``
   A mapping of document fields applied to this group's drop-in documents
   before their own ``document.yaml`` (which wins). ``{alias}`` in a string
   value is replaced by the document alias, e.g. ``path: "{alias}/html"``.

``order``
   ``asc`` (default) or ``desc``: the order of the group's documents in the
   navigation and in ``registry-list`` — registry order, or reversed (e.g.
   release notes, newest first).

.. _registry-dropins:

Drop-in documents
-----------------

A document of a ``scan: true`` group may be registered by a
``document.yaml`` in its own source folder,
``<docs_root>/<group dir>/<alias>/document.yaml``, instead of an entry in
``documents.yaml`` — like the drop-in files of ``/etc/udev/rules.d``. Two
branches that each add a document then touch different files and merge
without conflict.

.. code-block:: yaml

   # documents.yaml
   groups:
     - id: tool-validation
       title: "Records: Tool Validations"
       dir: records/tool-validation
       scan: true
       defaults:
         builders: [html, latex]
         prefix: "{alias}"
         path: "{alias}/html"

   # records/tool-validation/tval-west/document.yaml
   title: "Tool Validation: west"
   document_id: MDR.TF.00.07.08.WEST

- The folder name is the document alias; the drop-in does not repeat it.
- ``group`` and ``doc_dir`` are implied by where the file lives; a drop-in
  that sets either is rejected. ``doc_dir`` is set to
  ``<docs_root>/<dir>/<alias>``, so every reader finds the folder.
- Otherwise a drop-in holds the same fields as a `document entry
  <registry-documents_>`_, after the group's ``defaults``.
- Drop-ins follow the group's entries in ``documents.yaml``, in folder-name
  order. Folders whose name starts with ``.`` or ``_`` are skipped; a folder
  without ``document.yaml`` is not a document (``docrefs.py sources`` warns
  about it).
- A document registered both in ``documents.yaml`` and by a drop-in, or two
  documents with one identifier, are errors.
- Every reader sees the merged registry: :external+zdocs-api:py:func:`docrefs.registry_data`
  (``conf.py``, ``docrefs.py manifest``, ``docctl``). CMake re-configures when
  a drop-in changes or a document folder is added (``docrefs.py sources``).

.. _registry-documents:

Documents
---------

Each entry in ``documents:``, keyed by its id — the :term:`document alias`.
The alias is made of letters, digits, ``.``, ``_`` and ``-``, starts and ends
with a letter or digit, and has no ``..``: it is part of folder names, file
names, tags and URLs (:doc:`../explanation/document-identity`).

``group`` (required)
   Must name a declared group id.

``signatures``
   For a **record** (``classification: Record``): the signatures that
   complete it, a list of distinct roles from ``confirmed``, ``approved``,
   ``attended`` — ``[]`` for a record that needs none. ``doc_control`` shows a
   row and a PDF signature line per role; ``docctl sign`` accepts only these
   roles and tags the record when they are all given. Usually set once per
   record type in a ``scan: true`` group's ``defaults``.

``kind``
   One of ``sphinx`` (default), ``doxygen``, ``external``, ``sphinx-external``,
   ``doxygen-external`` — see :ref:`registry-kinds` below and
   :doc:`../explanation/remote-documents`.

``title``
   Shown in navigation and as the Sphinx project title (``html_title``). Falls
   back to the bare id if omitted. Not part of the PDF's file name
   (:doc:`../explanation/decisions/0015-pdf-names-from-document-identity`).

``document_id``
   The :term:`document identifier`, e.g. ``MDR.TF.01.07.02``; defaults to the
   alias. Named by the doc_control table, the PDF title page and properties,
   the PDF file name ``<identifier>_<alias>_<version>.pdf`` and the release
   tags ``<identifier>/<version>`` (``docctl approve``). Same characters as an
   alias. Configure-time errors: an identifier used by two documents, an
   identifier that is another document's alias, a ``version_scope`` other than
   the identifier, and two documents with a PDF whose
   ``<identifier>_<alias>`` is the same. See
   :doc:`../explanation/document-identity`.

``prefix``
   The document's cross-reference :term:`prefix`. Defaults to the id with
   ``-`` replaced by ``_``. **Not validated for uniqueness** — nothing in
   ``docrefs.py`` rejects two documents sharing a prefix; since
   ``intersphinx_mapping``/``doxylink`` are built by assigning into a plain
   dict keyed by prefix, a collision would silently make one document's
   mapping entry overwrite the other's, in registry order, with no diagnostic.
   Keep prefixes distinct by convention.

``builders``
   Required, non-empty, for a ``sphinx`` document (or one omitting ``kind:``
   entirely) — e.g. ``[html]`` or ``[html, latex]``. A ``sphinx`` entry with no
   ``builders:`` is a configure-time ``FATAL_ERROR`` naming the document,
   raised by :external+zdocs-api:cmake:command:`add_docs_from_registry <command:add_docs_from_registry>` before
   any target in the registry is created. Meaningless (and ignored) for every
   other kind.

``doc_dir``
   Relocates where this document's sources are read from, without changing its
   id, target names or deploy path. When set through
   :external+zdocs-api:cmake:command:`add_docs_from_registry <command:add_docs_from_registry>`, a *relative*
   ``doc_dir:`` is resolved against **the directory containing
   documents.yaml itself** — not against whichever ``CMakeLists.txt`` called
   ``add_docs_from_registry()``. Those two directories are usually the same
   one, but are not the same thing by definition.

``version_scope``
   A git-tag namespace (e.g. ``"widget"``, matched as ``<scope>/*`` in the
   consuming repository, then stripped for display — ``widget/2.3`` renders
   as ``2.3``); ``"/"`` matches every tag. Defaults to the
   :term:`document identifier` — the namespace of the release tags
   ``docctl approve`` creates — unless the document sets
   ``version_project:`` or is a remote kind. Next to a ``document_id:`` it may
   only repeat it, so leave it out there.

``version_project``
   An alternative to ``version_scope``: a west project name, whose own tags are
   used instead (``west list --format {abspath} <project>`` then
   ``git describe`` in that path). No sample or fixture in this repository
   sets it; this path is implemented and read
   (:external+zdocs-api:py:func:`docrefs.resolve_version`) but unverified
   against a real registry here.

``path``
   Deploy-relative path override, defaulting to ``html/<id>``. No known
   registry entry in this repository sets it explicitly — every one relies on
   the default, which is also what the builder-first deploy layout
   (:doc:`../explanation/deploy-layout`) assumes everywhere else. Treat an
   explicit override as unverified.

``remote-url``
   Required for ``external``, ``sphinx-external`` and ``doxygen-external``.
   An absolute URL (has a scheme) is used as-is; a relative one is resolved
   against ``external_base_url``.

``remote-tagfile``
   Required for ``doxygen-external`` only, in addition to (never instead of)
   ``remote-url`` — the two are validated independently, since Doxygen tag
   file names are not standardised and one cannot be derived from the other.
   Downloaded at build time and stored locally as ``doxygen.tag``, whatever
   the remote file is actually called.

``crossref``
   Boolean, default ``true``. ``false`` takes the document out of the
   cross-reference graph in both directions: no peer gets an intersphinx,
   doxylink, external-needs or Doxygen ``TAGFILES`` entry for it, and it gets
   none for its peers. It is still built, deployed and listed in the
   navigation. Meant for a large reference build that documents a superset of
   its peers' symbols — a project's full API beside a scoped subset. Doxygen
   projects that import each other's tag files leave shared symbols to the
   other project, so neither generates their pages. A quoted ``"false"`` is a
   configure-time error rather than a truthy string.

``needs``
   Opt-in sub-block; presence is what makes this document importable as
   external needs by every peer. Two shapes:

   .. code-block:: yaml

      needs:
        source: json     # this document already runs sphinx-needs

   .. code-block:: yaml

      needs:
        source: inventory   # synthesize needs from a plain objects.inv
        filter: "^DUTY_"    # regex on the label name; default matches all
        type: requirement   # need type stamped on every synthesized need
        status: approved
        version: "1.0"

   ``source: inventory`` is for a Sphinx document that publishes labels but
   runs no sphinx-needs of its own (e.g. a requirements tool that only emits
   an ``objects.inv``); the stub is regenerated whenever the inventory is
   newer than the last-generated one. A ``testmodule.spec:`` (below) must
   point at a document with
   ``source: json`` specifically — a ``source: inventory`` document is
   rejected at configure time as a ``spec:`` target, because ``testreport``
   correlates against ``needs.json``, and the synthesized stub is not that.

   When the needs that a peer imports from this document change, the peer
   reads all its sources again on the next incremental build (the engine's
   ``needs_config_state`` extension). Otherwise the pages of the peer do not
   show a new incoming link from this document.

``doxygen_tag``
   Opt-in; publishes this document's needs as Doxygen requirements, so a
   ``\verifies`` or ``\satisfies`` in any ``kind: doxygen`` peer resolves
   against requirements authored in reStructuredText, and links to their
   Sphinx pages. Two shapes:

   .. code-block:: yaml

      doxygen_tag: true                # every need this document defines

   .. code-block:: yaml

      doxygen_tag:
        types: [requirement]           # only needs of these types

   Requires ``kind: sphinx`` and ``needs: {source: json}``, because the tag file
   is generated from this document's own ``needs.json``. Anything else is a
   configure-time error, as are an unknown key and an empty or non-list
   ``types``. The engine adds a ``<id>-needstag`` target that writes
   ``deploy/html/<id>/needs.tag`` after the document's stage-1 index, and lists
   that file in every Doxygen peer's ``TAGFILES``. Imported (external) needs are
   left out, because their own document publishes them.

   Nothing but Sphinx parses the requirements, so no ``.dox`` is generated and
   no Doxygen project is built for them. A ``\verifies`` naming an id the tag
   does not declare warns ``Reference to unknown requirement``, which the
   stage-2 warning gate (``ZDOCS_DOXYGEN_WARN_FAIL_PATTERNS``) fails on.
   ``crossref: false`` on either side removes the entry, as for any tag file.
   Needs Doxygen 1.16 or newer.

``symbol_needs``
   Opt-in sub-block; loads the ``symbolneeds`` directive
   (:doc:`directives-and-roles`) into this document, which emits one need per
   API symbol that carries a Doxygen ``\satisfies``, linked to the
   requirements it names. One key, required:

   .. code-block:: yaml

      api-documentation:
        kind: sphinx
        builders: [html]
        needs:
          source: json                     # so peers import the symbol needs
        symbol_needs:
          doxygen_source: dox-safety-api   # a kind: doxygen document

   ``doxygen_source`` names the ``kind: doxygen`` document whose XML
   (``deploy/xml/<id>/``, so the top-level ``doxygen_xml: true`` is needed)
   holds the symbols; every stage-2 builder of this document waits for it, as
   for ``testmodule.doxygen_source``. Its HTML is what each need links to.
   Only a ``kind: sphinx`` document may carry the block; a missing or unknown
   key, a non-mapping value, or a ``doxygen_source`` that is not an existing
   ``kind: doxygen`` document is a configure-time error.

   Add ``needs: {source: json}`` as shown: it is what makes every peer import
   the symbol needs, so a requirement authored in another document lists its
   implementing symbols ("satisfied by", or whatever incoming name your
   ``needs_config.toml`` gives the link) beside its verifying test cases.
   Without the block, nothing changes: the extension is not loaded.

``testmodule``
   Opt-in sub-block (see :doc:`../explanation/testmodule-and-twister` and
   :doc:`directives-and-roles`); its presence is the sole trigger that loads
   the ``test_module`` extension for this document. Allowed keys, each
   optional individually but validated when present:

   ``doxygen_source``
      Id of a ``kind: doxygen`` document whose XML the ``testmodule`` directive
      parses. Must exist and must be ``kind: doxygen`` — otherwise a
      configure-time error naming this document, its field and the bad id.

   ``api_reference``
      Same existence/kind requirement as ``doxygen_source``, for where
      ``@see`` cross-references resolve. A symbol Doxygen resolved through
      another document's tag file links into that document instead (Doxygen
      records the tag file on the reference); ``api_reference`` takes only
      the references no registry document's tag file accounts for. A
      ``@see`` target that no Doxygen project documents has no reference.
      It shows as a literal in the "See also" line, without a link. The
      line has the targets of all ``@see`` lines of the test, in order.

   ``coverage_source_docs``
      A list of ``kind: doxygen`` document ids. The ``testcoverage``
      directive links the place of each body to the source listing of the
      first of these documents that has the file (see
      :doc:`directives-and-roles`). Every stage-2 builder of this document
      waits for each of them, as for ``doxygen_source``. The links read the
      XML (``deploy/xml/<id>/``), so the top-level ``doxygen_xml: true`` is
      necessary. A value that is not a list, or an id that is not an
      existing ``kind: doxygen`` document, is a configure-time error.

   ``spec``
      Id of the sphinx document whose exported needs a ``testreport`` document
      correlates against. Must exist, and must carry ``needs: {source: json}``
      — a ``spec:`` pointing at a document with no needs export, or a
      ``source: inventory`` one, is a configure-time error.

   An unknown key anywhere in this block (a typo like ``doxygen_src``) is
   itself a configure-time error naming the allowed set, rather than being
   silently ignored — silently ignoring it would degrade to "no XML parsed"
   with no diagnostic at all.

.. _registry-kinds:

The five kinds
---------------

======================  =========================================================  =========================================
``kind``                 What it produces                                          Required fields
======================  =========================================================  =========================================
``sphinx`` (default)     A local Sphinx build; an ``objects.inv``/needs.json peer   ``builders``
``doxygen``              A local Doxygen build; a ``doxygen.tag`` peer              — (no ``builders``; see below)
``external``             No build; a ``:qmsdoc:`` target only                      ``remote-url``
``sphinx-external``      No local build; a real intersphinx fetch at build time     ``remote-url``
``doxygen-external``     No local build; the engine downloads the tag file itself   ``remote-url``, ``remote-tagfile``
======================  =========================================================  =========================================

A ``kind: doxygen`` document's registry id is taken verbatim: it becomes the
target name, the default source folder and both deploy paths, with nothing
prepended or stripped —
:external+zdocs-api:cmake:command:`add_docs_from_registry <command:add_docs_from_registry>`
passes the id straight through to
:external+zdocs-api:cmake:command:`add_doxygen_target <command:add_doxygen_target>`.
The engine has no naming convention of its own here; a consumer who wants
one writes it into the id. An id of ``widget`` gets a bare target, folder and
deploy path; an id of ``dox-widget`` gets a ``dox-`` prefix on all of them,
opaque to the engine either way.

.. _registry-doxyfile-keys:

Doxyfile keys the engine owns
-------------------------------

A line in your ``Doxyfile.in`` setting one of these is read, then discarded —
the engine's own value is appended to the *generated* doxyfile after your
template is expanded, and Doxygen keeps only the last value of a repeated key
(:doc:`../explanation/architecture/crosscutting`). Source:
``cmake/doxygen.cmake``.

Assigned outright (a consumer's own line is fully overridden):

- ``HTML_OUTPUT`` — forced to ``"."`` (Doxygen's syntax for "no subfolder"),
  because ``OUTPUT_DIRECTORY`` is itself already the document's final public
  HTML directory under the builder-first deploy layout.
- ``GENERATE_TAGFILE`` — forced to ``<html dir>/doxygen.tag``.
- ``GENERATE_XML`` — forced to ``NO``, or ``YES`` when the top-level
  ``doxygen_xml:`` opt-in is on. Either way, this overrides your own setting in
  both directions.
- ``XML_OUTPUT`` — forced to an absolute path outside the servable tree, only
  when XML is enabled.
- ``HTML_STYLESHEET``, ``HTML_EXTRA_STYLESHEET``, ``HTML_EXTRA_FILES`` — reset
  to empty first (so a template shipping its own copy of the vendored theme
  does not load two versions of it), then appended to as below.
- ``HTML_HEADER`` — the engine's own header template.
- ``GENERATE_TREEVIEW``, ``HTML_COLORSTYLE`` — fixed theme settings.
- ``HTML_FOOTER`` — set only when a ``REGISTRY`` is given (cross-document nav
  needs siblings to list).

Appended to with ``+=`` (a consumer's own entries survive, engine entries are
added):

- ``TAGFILES`` — one entry per other ``kind: doxygen``/``doxygen-external``
  peer, derived from the registry.
- ``STRIP_FROM_PATH``, ``STRIP_FROM_INC_PATH`` — ``ZDOCS_PROJECT_BASE``,
  ``ZDOCS_WEST_TOPDIR`` and ``ZDOCS_DOXYGEN_INC_ROOTS``.
- ``HTML_EXTRA_STYLESHEET``, ``HTML_EXTRA_FILES`` — the vendored theme, then
  (if set) ``ZDOCS_PROJECT_LOGO``/``ZDOCS_DOXYGEN_EXTRA_CSS``, then the
  cross-document navigation widget last, so its overrides win over everything
  before it.

A separate, stage-1-only mechanic is not in this list because it is not part
of the generated doxyfile at all: the stage-1 build runs against a tiny
overlay file that ``@INCLUDE``\ s the full doxyfile and then blanks
``TAGFILES`` with a plain (non-appending) assignment, so a document's own
first build never depends on a peer's not-yet-built tag file.
