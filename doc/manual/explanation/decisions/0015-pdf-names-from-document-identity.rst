0015. A document has an identifier, an alias and a version; its PDF is named by them
=====================================================================================

Status
------

Accepted, 2026-12-01. Changes the file names of
:doc:`0013-linked-pdf-set`.

Context
-------

A regulated project numbers its controlled documents: the software
requirements specification of a technical file is ``MDR.TF.01.07.02``, not
``swrs``. The number is what the file index, an auditor and a notified body
cite. Before this decision, a zdocs document had one name, its registry key,
and that name was used for everything: folder, build target, URL, commit
scope, release tag, the title page. A project could make the key the number,
and then type ``MDR.TF.01.07.02`` for every folder, URL and commit; or keep a
readable key, and then the number appeared nowhere.

The PDFs were named ``<title>_<version>.pdf``. The title is the least stable
of the names: it is edited for wording, and each edit renamed the file and
broke the links of the other PDFs into it. Titles also carry white space and
non-ASCII characters, which upload portals and mail clients handle badly.

Decision
--------

Every document has three names (:doc:`../document-identity`):

- the **document alias**: the registry key, as before. It names the folder,
  the target, the deploy path, the cross-reference prefix and the commit
  scope;
- the **document identifier**: the new, optional ``document_id:``, else the
  alias. It names the release tags ``<identifier>/<version>``, the
  doc_control table, the title page and the PDF properties;
- the **document version**: ``git describe`` of those release tags.
  ``version_scope`` defaults to the identifier.

The PDF of a document in the PDF set is
``<identifier>_<alias>_<version>.pdf`` (``MDR.TF.01.07.02_swrs_1.2.pdf``),
or ``<alias>_<version>.pdf`` if the identifier is the alias. The title is no
longer part of it.

``docctl`` takes either name. The registry rejects names that cannot be part
of a file name, a tag or a URL, an identifier used twice, an alias that is
another document's identifier, a ``version_scope`` that differs from the
``document_id``, and two PDFs with the same ``<identifier>_<alias>``.

Consequences
------------

- A file listing of the PDF set sorts by identifier: in a technical file, the
  order of its index.
- Retitling a document no longer renames its PDF. A new version still does,
  as before (:doc:`0013-linked-pdf-set`).
- Every PDF of an existing set gets a new name. A consumer that picked up
  ``deploy/pdf/<title>_<version>.pdf`` takes
  ``deploy/pdf/<identifier>_<alias>_<version>.pdf`` instead. PDFs under the
  old names are not removed by ``pdf-deliver``; a clean build drops them.
- A document without ``document_id:`` keeps all its names except the PDF's,
  and its version is now looked up in the tags ``<alias>/*`` by default. These
  are the tags ``docctl approve`` always created, so an approved document
  without ``version_scope:`` now shows its released version instead of a
  development version.
- A ``conf.py`` that looked a document up in the registry by
  ``zdocs_doc_id`` must use ``zdocs_doc_alias``: with a ``document_id:``, the
  two differ.
- An identifier with ``_`` makes a PDF name harder to read at a glance, but it
  is still unambiguous: the registry rejects two documents whose names
  collide, and the version, the last part, has no ``_``.
