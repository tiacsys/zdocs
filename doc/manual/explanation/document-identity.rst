Document identity: identifier, alias, version
==============================================

Every :term:`document` of a set has three names. They are not three spellings
of one name: each answers a different question, is read by a different
audience, and has its own rules. zdocs keeps them apart in the registry, in
the generated output and in its tools.

.. list-table::
   :header-rows: 1
   :widths: 18 30 52

   * - Name
     - Example
     - Answers
   * - :term:`document identifier`
     - ``MDR.TF.01.07.02``
     - *Which controlled document is this?* Authoritative and stable: the
       name a regulatory file, an audit or a contract cites.
   * - :term:`document alias`
     - ``swrs``
     - *Which document do I mean while I work?* Short and memorable: the
       name people type, read in a folder listing, and write in a commit.
   * - :term:`document version`
     - ``1.2``, ``1.2-3-gabc1234``, ``1.2-dirty``
     - *Which edition?* Derived from git, never typed by hand: a released
       version is a tag, everything else says how far it is from one.

Where each name comes from
--------------------------

The **alias** is the document's key in the :term:`registry`:

.. code-block:: yaml

   documents:
     swrs:                          # the alias
       title: "Software Requirements Specification"
       document_id: MDR.TF.01.07.02 # the identifier
       builders: [html, latex]

The **identifier** is the optional ``document_id:``. Without one, the
identifier is the alias: a set that has no numbering scheme of its own loses
nothing, and every document still has all three names.

The **version** is what ``git describe`` makes of the document's release tags,
``<identifier>/<version>`` (``MDR.TF.01.07.02/1.2``): ``1.2`` at the tag,
``1.2-3-gabc1234`` three commits past it, ``-dirty`` with uncommitted changes,
and ``v0.0-dev+g<sha>`` before the first release. The tags are found by the
document's ``version_scope``, which defaults to the identifier. ``VERSION=…``
overrides it for a reproducible build. See
:external+zdocs-api:py:func:`docrefs.resolve_version`.

Where each name appears
-----------------------

.. list-table::
   :header-rows: 1
   :widths: 40 20 20 20

   * - Place
     - Identifier
     - Alias
     - Version
   * - Source folder, ``doc_dir`` default, build target, deploy path
       ``deploy/html/<alias>``
     -
     - ✓
     -
   * - Cross-reference :term:`prefix` (default: alias, ``-`` as ``_``)
     -
     - ✓
     -
   * - Commit subjects of ``docctl``, ``docs(<alias>): Approve version 1.2``
     -
     - ✓
     - ✓
   * - Release tags, ``<identifier>/<version>``
     - ✓
     -
     - ✓
   * - ``.. doc_control::`` table: *Document Id*, *Document Alias*,
       *Version*
     - ✓
     - ✓
     - ✓
   * - PDF title page: *Document*, *Alias*; the version under the title
     - ✓
     - ✓
     - ✓
   * - PDF running header
     -
     -
     - ✓
   * - PDF file name, ``<identifier>_<alias>_<version>.pdf``
     - ✓
     - ✓
     - ✓
   * - PDF properties: subject and keywords
     - ✓
     - ✓
     - ✓
   * - Sidebar version (HTML)
     -
     -
     - ✓

The alias is shown in the doc_control table and on the title page only if it
differs from the identifier.

The rules
---------

Both names are part of file names, git tag names and URLs, so both are made of
letters, digits, ``.``, ``_`` and ``-``, start and end with a letter or digit,
and contain no ``..``. The registry is checked when it is read
(:external+zdocs-api:py:func:`docrefs.load`, :external+zdocs-api:py:func:`docrefs.manifest`):

- each identifier names one document;
- no alias is the identifier of *another* document, because the tools accept
  either name;
- a ``version_scope:`` next to a ``document_id:`` must be the identifier —
  ``docctl approve`` tags ``<identifier>/<version>``, and any other scope
  would never find those tags, so the document would silently show a
  development version for ever. Leave it out: it defaults to the identifier;
- no two documents with a PDF have the same ``<identifier>_<alias>``.

Why two names and not one
-------------------------

A numbering scheme such as ``MDR.TF.01.07.02`` is what an auditor, a notified
body or a technical-file index cites. It sorts, it is unique, and it does not
change when a document is renamed. It is also unreadable: nobody remembers
whether ``.03`` is the design or the risk file, and a typo in it names a
different, valid document.

An alias is the opposite: ``swrs`` is obvious to the team, quick to type, and
a typo in it is almost never another document. But it means nothing outside
the team and carries no order.

So each is used where its strength matters. Everything people *work with* —
folders, targets, URLs, commits, the command line — uses the alias.
Everything that *leaves* the team — the document itself, its PDF, its release
tags — carries the identifier, and the alias next to it where a person reads
it.

The PDF file name
-----------------

A PDF leaves the deploy tree: it is mailed, uploaded, filed and signed. Its
file name is the one place where all three names are needed at once:

.. code-block:: text

   MDR.TF.01.07.01_swdp_1.0.pdf
   MDR.TF.01.07.02_swrs_1.2.pdf
   MDR.TF.01.07.03_swds_1.2.pdf

- the identifier first, so a folder lists the set in the order of the file it
  belongs to, and the name is the one an index cites;
- the alias second, so the reader sees which document it is;
- the version last, so two editions can be filed side by side.

``_`` separates the parts, because the identifier and the version contain
dots. The version never contains ``_``, so the part after the last ``_`` is
always the version. A document whose identifier is its alias is named
``<alias>_<version>.pdf``. The title is not part of the name: titles are
edited, and each edit would rename the file and break the links of the other
PDFs into it. See :doc:`decisions/0015-pdf-names-from-document-identity`.

The tools
---------

``docctl`` (:doc:`../reference/cli`)
   Takes a document by either name — ``docctl approve swrs`` and
   ``docctl approve MDR.TF.01.07.02`` are the same command — writes the alias
   into the commit subject and tags the identifier. ``docctl list --long``
   prints the three names of every controlled document.

``docrefs.py identity`` (:doc:`../reference/cli`)
   Prints the three names of one document, and the tags its version comes
   from, for a script that needs them (``--json``).

Python (:external+zdocs-api:py:mod:`docrefs`)
   ``document_id``, ``document_alias``, ``version_scope``,
   ``document_version``, ``identity`` (a ``DocumentIdentity`` of the three),
   ``find_document`` (either name to the alias) and ``pdf_file_name``. A
   ``conf.py`` gets the names of its own document as ``refs.document_id`` and
   ``refs.document_alias``, and as the Sphinx config values ``zdocs_doc_id``
   and ``zdocs_doc_alias``. Look a document up in the registry by its alias,
   never by ``zdocs_doc_id``.
