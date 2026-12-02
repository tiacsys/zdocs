Command-line tools
===================

Standalone scripts under ``scripts/``, run directly with ``python3``, not
installed as console entry points — there is no packaging for any
(:doc:`../explanation/documentation-guidelines` — this docset's own
``README.rst`` is the same way). Both take ``--registry`` explicitly rather
than defaulting to one, since these scripts ship with the engine, which has no
registry of its own.

``docctl.py`` — controlled-document workflow
------------------------------------------------

.. code-block:: console

   $ python3 <zdocs>/scripts/docctl.py --registry documents.yaml <command> ...

Drives the author → review → approve lifecycle of a ``.. doc_control::`` block
(:doc:`directives-and-roles`) by editing it in place and committing the change
with your own git identity (``git config user.name``/``user.email``). Source:
:external+zdocs-api:py:mod:`docctl`.

``<document>`` is either name of a document: its :term:`document alias`
(``swrs``) or its :term:`document identifier` (``MDR.TF.01.07.02``). Commit
subjects name the alias, ``docs(<alias>): <Action> version <version>``;
release tags name the identifier, ``<identifier>/<version>``
(:doc:`../explanation/document-identity`). The document's sources are found at
its ``doc_dir:`` (relative to the registry), else at
``<docs_root>/<group dir>/<alias>``.

``list [--long]``
   Print the alias of every document that the other subcommands can actually
   operate on — one resolving to a source directory containing exactly one
   ``.. doc_control::`` directive. A registry entry with no such directive, an
   unresolvable ``doc_dir``, or more than one directive in its top-level files
   is silently excluded from this list, not reported as an error. ``--long``
   prints a table of identifier, alias and version, sorted by identifier:

   .. code-block:: text

      IDENTIFIER       ALIAS  VERSION
      MDR.TF.01.07.01  swdp   1.0
      MDR.TF.01.07.02  swrs   1.1-4-g3e2a9c1

``author <document> [--version VERSION] [--force --user NAME --email EMAIL] [--gpg | --no-gpg]``
   Sets ``:author:`` to your git identity and commits
   (``Signed-off-by:`` only). ``--version`` also overwrites ``:version:``.
   ``--user``/``--email`` stamp another person as author — for someone
   without a git account authoring a **record** (``classification:
   Record``, e.g. a training confirmation). They require ``--force``, and
   ``--force`` is refused for any document that is not a Record (and without
   ``--user``/``--email``). The commit body then says the authoring was
   entered on that person's behalf, with their signature on the archived PDF
   as the evidence of record, and adds an ``Authored-by:`` trailer naming
   them; ``Signed-off-by:`` stays the committer.

``review <document> [--force] [--gpg | --no-gpg]``
   Requires ``author`` to have already run. Refuses if the commit that set
   ``:author:`` (found via ``git blame``) has the same committer email as you,
   or if the author stamped in ``:author:`` has your email — a reviewer must
   be a different person — unless ``--force``. Commits with
   a ``Reviewed-by:`` trailer in addition to ``Signed-off-by:``.

``approve <document> [--effective-date YYYY-MM-DD] [--force] [--gpg | --no-gpg]``
   Requires ``reviewed_by`` to be set **and backed by a real commit** (not an
   uncommitted edit), unless ``--force``. Sets ``:approved_by:`` and
   ``:approval_date:`` (today), commits with an ``Approved-by:`` trailer, and
   creates the git tag ``<identifier>/<version>`` (GPG-signed or annotated,
   see below) — the same
   ``<identifier>/*`` pattern :external+zdocs-api:py:func:`docrefs.resolve_version`
   matches against for the sidebar version (the document's ``version_scope``,
   which defaults to the identifier).

``bump-version <document> [--major | --minor] [--gpg | --no-gpg]``
   Starts a new version cycle on an already-released document: bumps
   ``:version:`` (``--minor`` is the default, ``x.Y`` → ``x.Y+1``; ``--major``
   is ``X.y`` → ``X+1.0``, and the current version must already be
   ``major.minor``), then **removes** ``:author:``, ``:reviewed_by:``,
   ``:approved_by:`` and ``:approval_date:`` outright (not blanks them), so
   ``doc_control``'s own placeholders take over again. Refused for
   ``classification: Record`` documents, which version by folder/edition
   instead. If a release tag for the *old* version exists, also repoints a
   ``.. git_changelog::`` directive's ``:rev-list:`` at
   ``<old-tag>..HEAD`` — but only if the document actually has one; nothing in
   this engine loads the ``sphinx_git`` extension that directive belongs to
   (neither ``zdocs_conf.py``'s extension list nor
   ``sphinx/requirements-doc.txt`` mentions it), so a document wanting
   ``git_changelog`` needs to add the package and the extension itself.

``record <record> [--record-date YYYY-MM-DD] [--force] [--user NAME --email EMAIL] [--gpg | --no-gpg]``
   For a **record** (``classification: Record``) instead of ``author``: sets
   ``:recorded_by:``, ``:record_date:`` (``--record-date``, else as set, else
   today) and, if unset, ``:version: 001`` (the edition), and commits
   ``docs(<alias>): Record edition <N>`` with a ``Recorded-by:`` trailer.
   Refused for a controlled document, and for a record already recorded
   (unless ``--force``). ``--user``/``--email`` record on behalf of someone
   without git. A record whose registry entry requires no signature
   (``signatures: []``) is complete now and tagged ``<identifier>/<edition>``.

``sign <record> --as confirmed|approved|attended [--final] [--force] [--user NAME --email EMAIL] [--gpg | --no-gpg]``
   Adds one signature: sets ``:confirmed_by:`` / ``:approved_by:``, or appends
   to ``:attended_by:`` (``;``-separated), and commits ``docs(<alias>): Sign
   edition <N>`` with a ``Confirmed-by:`` / ``Approved-by:`` / ``Attended-by:``
   trailer. Requires a committed recording; refuses a role the registry's
   ``signatures:`` does not require, a ``confirmed``/``approved`` signature by
   the recorder (by the stamped ``recorded_by`` or the committer of that
   line), and a second signature of the same role. ``--force`` allows a role the
   record type does not require and a ``confirmed`` signature by the
   recorder — never an ``approved`` one: the recorder cannot approve their
   own record. The signature that completes the record — all required roles
   signed; for ``attended``, the one given with ``--final`` — also tags it
   ``<identifier>/<edition>``.

``correct <record> --reason TEXT [--gpg | --no-gpg]``
   Starts the next edition of a **completed** (tagged) record: ``:version:``
   ``001`` → ``002``, ``:recorded_by:`` and the signatures removed, committed
   as ``docs(<alias>): Correct edition 001 -> 002`` with a
   ``Correction-reason:`` trailer. The earlier edition stays at its tag. An
   incomplete record is refused: it is simply edited. Then ``record`` and
   ``sign`` the new edition.

``author``, ``review`` and ``approve`` on a record still work, with a warning
(records created before ``record``/``sign`` used them).

Every commit is ``-s`` (signed-off, a ``Signed-off-by:`` trailer). Whether
it is also GPG-signed is chosen per run:

``--gpg``
   GPG-sign the commit (``-S``) and, for ``approve``, the tag (``-s``). A
   missing or unusable signing key is a hard failure, not a silent skip.

``--no-gpg``
   Do not GPG-sign: the commit gets ``--no-gpg-sign``, the tag is annotated
   and unsigned (``-a --no-sign``) — even where git config would sign.

neither
   Follow git's own configuration as git resolves it for the repository
   (local ``.git/config``, then the global ``~/.gitconfig``, then the system
   config): ``commit.gpgSign`` for the commit, ``tag.gpgSign`` for the tag,
   falling back to the commit's choice when ``tag.gpgSign`` is unset. Unset
   means unsigned. A signing configuration that cannot sign (no key, no
   ``gpg``) fails like ``--gpg``.

When signing is chosen either way, ``docctl`` first checks that git can sign
in the repository, by signing a throwaway commit object (``git commit-tree
-S``, no ref updated): a run that cannot sign stops before the document is
edited and changes nothing.

Each run prints its choice and where it came from, e.g. ``Signing: commit
GPG-signed, tag GPG-signed (from git config commit.gpgSign)``. On error, ``docctl`` prints ``docctl: error: ...`` to
stderr and exits **1**; a successful run exits **0**. There is no dry-run
mode.

``docrefs.py identity`` — the names of a document
------------------------------------------------------

.. code-block:: console

   $ python3 <zdocs>/scripts/docrefs.py identity MDR.TF.01.07.02 \
       --registry documents.yaml --repo-root .
   identifier  MDR.TF.01.07.02
   alias       swrs
   version     1.2
   tags        MDR.TF.01.07.02/<version>

Prints the :term:`document identifier`, :term:`document alias` and
:term:`document version` of the document named by either name, and the tags
its version comes from; ``--json`` prints
``{"identifier": …, "alias": …, "version": …}`` for a script. ``--repo-root``
is the repository whose tags give the version, ``--west`` the west workspace
for a ``version_project:``. Exit code 1 if no document has that name. The
other ``docrefs.py`` subcommands are called by the CMake build, not by hand.

``docrefs.py sources`` — what the registry is read from
---------------------------------------------------------

.. code-block:: console

   $ python3 <zdocs>/scripts/docrefs.py sources --registry documents.yaml

Prints, one path per line, ``documents.yaml``, every drop-in
``document.yaml`` of its ``scan: true`` groups and the folders those groups
scan (:ref:`registry-dropins`). :external+zdocs-api:cmake:command:`add_docs_from_registry <command:add_docs_from_registry>`
makes them re-configure dependencies, so a new or changed drop-in, or a new
document folder, re-runs CMake. Warns on stderr about a document folder in
such a group that has no ``document.yaml`` yet.

``doccheck.py`` — cross-reference integrity gate
----------------------------------------------------

.. code-block:: console

   $ python3 <zdocs>/scripts/doccheck.py --registry documents.yaml \
       --deploy build/deploy

Wired automatically as a ``POST_BUILD`` step of ``all-docs`` by
:external+zdocs-api:cmake:command:`add_doc_check <command:add_doc_check>` (so an ordinary build already
runs it) and as the standalone ``doc-check`` target, for re-checking an
existing deploy tree without rebuilding it. Source:
:external+zdocs-api:py:mod:`doccheck`.

Three checks, none of which a green ``sphinx-build``/``doxygen`` log catches on
its own. All read the built deploy tree, so ``--deploy`` is required — there
is no sources-only mode, because a run that checks nothing must not be able to
report success.

A. **Unresolved cross-references** — requires a registry
   ``xref_smoketest:`` page. Parses that one rendered page's cross-reference
   bullets and flags any that rendered as an empty node (a parse-time role
   whose target inventory was not built yet) or as plain text (the target
   itself is missing from this build) instead of a real link. Skipped, with a
   note in the final summary line, if no ``xref_smoketest:`` is configured —
   this docset does not currently set one, so check A does not run against it.

B. **Dead deploy links** — scans every rendered
   ``*.html`` page's ``href``s; resolves an absolute one starting with the
   registry's ``base_url`` back into the deploy tree, a bare relative one
   against the page's own directory, and skips anything that escapes the
   deploy tree entirely (external links, ``mailto:``, and similar) — policing
   those is not this check's job.

C. **Dead links between the PDFs** — reads each PDF of the PDF set
   (``deploy/pdf``) and flags a link into another PDF whose file is not in
   the set or has no such named destination
   (:doc:`../explanation/decisions/0013-linked-pdf-set`). Needs ``pypdf``
   (``sphinx/requirements-doc.txt``); without it, a set with PDFs is a
   finding. Without PDFs, the check has nothing to read.

Exit codes: **0** clean, **1** one or more findings (printed to stderr, grouped
by check, with a final ``doccheck: FAILED with N finding(s)`` line), **2** bad
invocation (registry or deploy path does not exist). A clean run with no
``xref_smoketest:`` configured still exits 0, but says so explicitly in its
summary rather than reporting "OK" the same way a fully-covered run does.

.. note::

   A third check was removed from ``doccheck`` rather than fixed. It scanned
   document sources for tokens shaped like a document id and reported any the
   registry did not declare, to catch content still naming a deleted document.
   Recognising an id by shape means hardcoding a naming convention into the
   engine — the pattern was ``dox-``/``docctl-``/``sop-`` — and it cannot be
   derived from the registry instead, since an id that *is* declared is exactly
   the case the check must stay silent about. It also made documentation about
   zdocs unwritable: every example id in a tutorial was a finding.
