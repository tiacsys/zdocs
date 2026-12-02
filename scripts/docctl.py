#!/usr/bin/env python3
# Copyright (c) 2026 inovex GmbH
# Copyright (c) 2026 almedso GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""Author/review/approve controlled documents by editing their
``.. doc_control::`` directive and committing the change with the caller's
own git identity.

    docctl list [--long]
    docctl author <document> [--version VERSION]
                             [--force --user NAME --email EMAIL]
                             [--gpg | --no-gpg]
    docctl review <document> [--force] [--user NAME] [--email EMAIL]
                             [--gpg | --no-gpg]
    docctl approve <document> [--effective-date YYYY-MM-DD] [--force]
                              [--user NAME] [--email EMAIL] [--gpg | --no-gpg]
    docctl bump-version <document> [--major | --minor] [--gpg | --no-gpg]

    docctl record  <record> [--record-date YYYY-MM-DD] [--force]
                            [--user NAME] [--email EMAIL] [--gpg | --no-gpg]
    docctl sign    <record> --as confirmed|approved|attended [--final]
                            [--force] [--user NAME] [--email EMAIL]
                            [--gpg | --no-gpg]
    docctl correct <record> --reason TEXT [--gpg | --no-gpg]

A *record* (``classification: Record``, SOP-DOCCTL "Records") is evidence of
an activity: it is recorded and signed once, not authored, reviewed and
approved per version. ``record`` sets ``recorded_by`` (and ``record_date``,
and edition ``001``) and commits "Record edition <N>" with a ``Recorded-by:``
trailer. ``sign`` adds one signature of the roles the registry entry's
``signatures:`` requires and commits "Sign edition <N>" with a
``Confirmed-by:``/``Approved-by:``/``Attended-by:`` trailer; a signer is not
the recorder (except ``attended``) — for ``approved`` not even with
``--force``. The signature that completes the record
(for ``attended``: the one given with ``--final``) also tags it
``<identifier>/<edition>``; a record requiring no signature is tagged by
``record``. ``correct`` starts the next edition of a completed record,
committing "Correct edition <N> -> <M>" with a ``Correction-reason:``
trailer and clearing ``recorded_by`` and the signatures. ``author``,
``review`` and ``approve`` still work on a record, with a warning.

``<document>`` is the document's alias (its key in the ``documents.yaml``
registry given with ``--registry``, e.g. ``swrs``) or its document identifier
(its ``document_id:``, e.g. ``MDR.TF.01.07.02``) — see "Document identity"
in docrefs. The commit subjects name the alias, the release tags the
identifier.

All three subcommands:
  * take the caller's identity from ``git config user.name``/``user.email``
    (i.e. the same ``.gitconfig`` git itself uses for authorship);
  * stage only the one file changed and commit it signed-off (``-s``),
    GPG-signed (``-S``) or not — see "GPG signing" below;
  * commit with a subject line of "docs(<alias>): <Action> version
    <version-no>" — the document's current version (or, for ``author``,
    the new ``--version`` if given), read from the directive before
    editing it.

``author``'s commit relies on the ``-s``-generated ``Signed-off-by:`` line
alone. ``review``/``approve`` add a further trailer recording which action
was taken, since a plain Signed-off-by doesn't distinguish "I wrote this"
from "I reviewed/approved this": ``Reviewed-by:`` / ``Approved-by:``.

``review`` refuses to run unless ``author`` is already set (i.e. ``docctl
author`` ran first); ``approve`` likewise refuses unless ``reviewed_by`` is
already set *and* backed by an actual commit (``git blame`` on that line
resolves to a real commit, not an uncommitted edit) — i.e. ``docctl review``
ran and its commit succeeded. This enforces the author -> review -> approve
order.

``approve`` additionally creates a tag on the new commit — signed
(``git tag -s``) or annotated (``git tag -a``), see "GPG signing" — named ``<identifier>/<version>`` per SOP-DOCCTL's "Released
Versions" — the same ``<identifier>/*`` scheme ``docrefs.resolve_version``
matches against to render the sidebar's version (``docrefs.version_scope``).

``review`` also refuses (segregation of duties — SOP-DOCCTL: "enforces that
author is a different person than the reviewer") if the commit that set
``author`` (found via ``git blame`` on that line) was made by the same
person now running ``review``, identified by committer email.

``--user``/``--email`` are for reviewers and approvers who don't use git and
just sign the PDF — and, on ``author``, for people without a git account who
author a *record* (``classification: Record``, e.g. a training
confirmation), never another controlled document. On ``author`` they
require ``--force``, which is refused for anything but a Record. In all
cases: the given name/email is
stamped into the document instead of git's (each falling back to git config
if only one is given), and the segregation-of-duties check applies to that
stamped person. The commit is still signed off by the git identity actually
committing; its body records that the action was entered on behalf of the
stamped person, who authorized it, and that the PDF signature is the
evidence of record, and the Authored-by/Reviewed-by/Approved-by trailer
names that person.

``--force`` overrides a check: on ``author`` it allows authoring a Record on
behalf of someone else (with ``--user``/``--email``); on ``review`` it
allows self-review; on ``approve`` it allows approving without a committed
review.

``review``'s self-review check compares the reviewer (as stamped) with both
the committer of the ``author`` commit and the author stamped into the
document, so an author entered on someone's behalf cannot review their own
record either.

``bump-version`` starts a new version cycle for an already-released
controlled document (see SOP-DOCCTL's "Starting an Updated Version") —
refused for ``classification: Record`` documents, which use their own
edition-per-folder versioning instead. ``--minor`` (default) bumps
``x.Y`` -> ``x.Y+1``; ``--major`` bumps ``X.y`` -> ``X+1.0``; the current
version must already be ``major.minor``. It then, in one commit:
  * sets ``:version:`` to the new version;
  * removes ``:author:``, ``:reviewed_by:``, ``:approved_by:`` and
    ``:approval_date:`` from the directive entirely (not just blanks
    them), so doc_control.py's own "not-authored-yet"/etc. placeholders
    take over until the new version is actually authored/reviewed/
    approved again;
  * if a release tag ``<identifier>/<old-version>`` exists, points the
    document's ``.. git_changelog::`` directive's ``:rev-list:`` at
    ``<identifier>/<old-version>..HEAD``, so the rendered change history
    covers only this new version's commits instead of an arbitrary
    window of recent commits;
  * commits with subject "docs(<alias>): Bump version to
    <new-version>" and a plain ``Signed-off-by:`` trailer (like
    ``author``).

GPG signing (``author``, ``review``, ``approve``, ``bump-version``):

  * ``--gpg``     sign the commit (``-S``) and, for ``approve``, the tag
                  (``-s``); a missing or unusable signing key is a hard
                  failure, not a silent skip;
  * ``--no-gpg``  do not sign: ``--no-gpg-sign`` on the commit, an annotated
                  unsigned tag (``-a --no-sign``) — overrides a git config
                  that would sign;
  * neither       derive it from git's own configuration, exactly as git
                  resolves it for the repository (local, then global
                  ``~/.gitconfig``, then system): ``commit.gpgSign`` for the
                  commit, ``tag.gpgSign`` for the tag (falling back to the
                  commit's choice when unset). Unset means unsigned.

When signing is chosen (either way), docctl first checks that git can sign
in this repository, by signing a throwaway commit object: a run that
cannot sign fails before the document is edited and changes nothing.

The ``Signed-off-by:`` trailer (``-s``) is added in every case.
"""

import argparse
import datetime
import re
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import docrefs  # noqa: E402  (the document identity: alias, identifier, version)

# No default registry: this script ships with the ENGINE, which has no documents
# of its own. It used to default to `<script>/../doc/documents.yaml`, which was
# right while it lived in the consuming repository and resolves to a
# non-existent file here — and the failure would have been the quiet kind,
# because `list` silently drops entries whose confdir does not resolve and would
# have printed nothing at all.
#
# A project that runs this often should wrap it:
#   alias docctl='python3 <zdocs>/scripts/docctl.py --registry <repo>/doc/documents.yaml'

DOC_CONTROL_RE = re.compile(r"^\.\. doc_control::\s*$")
# The directive is written with or without a space before '::' across
# existing SOPs ('.. git_changelog ::' / '.. git_changelog::') — match both.
GIT_CHANGELOG_RE = re.compile(r"^\.\.\s+git_changelog\s*::\s*$")
OPTION_RE = re.compile(r"^(?P<indent>[ \t]+):(?P<key>[a-zA-Z_]+):\s*(?P<value>.*)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VERSION_RE = re.compile(r"^(\d+)\.(\d+)$")


class DocctlError(Exception):
    """A user-facing error; caught at the top level and printed without a traceback."""


def _load_registry(registry_path):
    """The merged, validated registry (documents.yaml plus the drop-in
    ``document.yaml`` files of its ``scan: true`` groups)."""
    try:
        return docrefs.registry_data(registry_path)
    except ValueError as e:
        raise DocctlError(str(e)) from e


def _alias_for(data, name):
    """The alias of the document ``name`` names (its alias or identifier)."""
    documents = data.get("documents", {})
    alias = docrefs.find_document(documents, name)
    if alias is None:
        known = ", ".join(
            alias if docrefs.document_id(alias, meta) == alias
            else f"{alias} ({docrefs.document_id(alias, meta)})"
            for alias, meta in sorted(documents.items())
        )
        raise DocctlError(f"Unknown document '{name}'. Known (alias (identifier)): {known}")
    return alias


def _confdir_for(registry_path, document_id, data):
    """The source folder of the document with alias ``document_id``."""
    documents = data.get("documents", {})
    if document_id not in documents:
        _alias_for(data, document_id)  # raises with the list of known names

    meta = documents[document_id]
    # `doc_dir:` relocates the sources, relative to the registry's folder — as
    # add_docs_from_registry reads it.
    if meta.get("doc_dir"):
        return (registry_path.parent / meta["doc_dir"]).resolve()
    group_id = meta.get("group")
    group_dir = ""
    for g in data.get("groups", []):
        if g["id"] == group_id:
            group_dir = g.get("dir", "")
            break

    # <registry dir>/<docs_root>/<group dir>/<document id>, skipping the parts
    # that are empty or ".".
    #
    # `docs_root` is registry-level and defaults to "docs", which is the layout
    # this script was written against (qms-base: registry at the repo root,
    # documents under docs/<group.dir>/<id>).
    root = registry_path.parent
    parts = [data.get("docs_root", "docs"), group_dir, document_id]
    for part in parts:
        if part and part != ".":
            root = root / part
    return root


def _find_doc_control_file(confdir):
    candidates = []
    for path in sorted(confdir.glob("*.rst")):
        text = path.read_text(encoding="utf-8")
        if any(DOC_CONTROL_RE.match(line) for line in text.splitlines()):
            candidates.append(path)

    if not candidates:
        raise DocctlError(f"No '.. doc_control::' directive found under {confdir}")
    if len(candidates) > 1:
        names = ", ".join(p.name for p in candidates)
        raise DocctlError(
            f"Multiple '.. doc_control::' directives found directly under {confdir} "
            f"({names}) — docctl only knows how to update a single, unambiguous one"
        )
    return candidates[0]


def _read_directive_options(path, directive_re):
    """Existing option -> value pairs in the block introduced by the first
    line matching ``directive_re`` (e.g. ``.. doc_control::`` or
    ``.. git_changelog::``). Returns None if no matching directive is
    found — the caller decides whether that's an error (doc_control always
    is) or just "nothing to do" (git_changelog is optional).
    """
    lines = path.read_text(encoding="utf-8").splitlines()

    start = next((i for i, line in enumerate(lines) if directive_re.match(line)), None)
    if start is None:
        return None

    values = {}
    i = start + 1
    while i < len(lines):
        m = OPTION_RE.match(lines[i])
        if not m:
            break
        values[m.group("key")] = m.group("value").strip()
        i += 1
    return values


def _read_doc_control(path):
    """Existing option -> value pairs in ``path``'s ``.. doc_control::``
    block. A key absent here means the option isn't set in the source at
    all (the "not-authored-yet"/etc. placeholders doc_control.py renders
    are synthesized at build time, never written back to the source).
    """
    values = _read_directive_options(path, DOC_CONTROL_RE)
    if values is None:
        raise DocctlError(f"No '.. doc_control::' directive found in {path}")
    return values


def _require(doc_file, document_id, field, prior_command):
    """Raise unless ``field`` is already set (non-blank) in doc_file — used
    to enforce the author -> review -> approve order.
    """
    existing = _read_doc_control(doc_file)
    if not existing.get(field, "").strip():
        raise DocctlError(
            f"{doc_file} has no '{field}' set yet — run "
            f"`docctl {prior_command} {document_id}` first"
        )
    return existing


def _identity_email(identity):
    """Extract the "<email>" out of an "Name <email>" identity string."""
    m = re.search(r"<(.+)>\s*$", identity)
    return (m.group(1) if m else identity).strip().lower()


def _field_committer_email(repo_root, doc_file, field):
    """Committer email of the commit that last set/changed the exact
    ':<field>:' line in doc_file, via ``git blame`` — used to check the
    reviewer/author segregation-of-duties rule (see SOP-DOCCTL's "enforces
    that author is a different person than the reviewer"). Returns None
    if the field isn't currently set, or blame can't attribute a commit
    (e.g. an uncommitted edit) — in either case there's nothing to check.
    """
    lines = doc_file.read_text(encoding="utf-8").splitlines()
    line_no = next(
        (
            i + 1
            for i, line in enumerate(lines)
            if (m := OPTION_RE.match(line)) and m.group("key") == field and m.group("value").strip()
        ),
        None,
    )
    if line_no is None:
        return None

    rel_path = doc_file.relative_to(repo_root)
    blame = _git(
        ["blame", "--porcelain", "-L", f"{line_no},{line_no}", "--", str(rel_path)],
        cwd=repo_root,
        check=False,
    )
    if not blame:
        return None
    commit_hash = blame.splitlines()[0].split()[0]
    if set(commit_hash) == {"0"}:
        return None  # uncommitted/working-tree line

    email = _git(["log", "-1", "--format=%cE", commit_hash], cwd=repo_root, check=False)
    return email.strip().lower() or None


def _update_directive_options(path, updates, directive_re):
    """Set/replace ``updates`` (option -> value) in the block introduced by
    the first line matching ``directive_re``: existing options are updated
    in place, missing ones appended before the blank line that ends the
    block. Raises if no matching directive is found.
    """
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)

    start = next(
        (i for i, line in enumerate(lines) if directive_re.match(line.rstrip("\n"))),
        None,
    )
    if start is None:
        raise DocctlError(f"No directive matching {directive_re.pattern!r} found in {path}")

    indent = "   "
    found_keys = set()
    end = start + 1
    while end < len(lines):
        stripped = lines[end].rstrip("\n")
        m = OPTION_RE.match(stripped)
        if not m:
            break
        indent = m.group("indent")
        key = m.group("key")
        found_keys.add(key)
        if key in updates:
            lines[end] = f"{indent}:{key}: {updates[key]}\n"
        end += 1

    missing = [k for k in updates if k not in found_keys]
    if missing:
        new_lines = [f"{indent}:{k}: {updates[k]}\n" for k in missing]
        lines[end:end] = new_lines

    path.write_text("".join(lines), encoding="utf-8")


def _update_doc_control(path, updates):
    """Set/replace ``updates`` (option -> value) in the file's
    ``.. doc_control::`` block: existing options are updated in place,
    missing ones appended before the blank line that ends the block.
    """
    _update_directive_options(path, updates, DOC_CONTROL_RE)


def _remove_doc_control_fields(path, keys):
    """Delete whichever of ``keys`` are currently set in ``path``'s
    ``.. doc_control::`` block outright (not just blank their value) — used
    by ``bump-version`` to reset author/review/approval back to "not set"
    for a new version cycle, so doc_control.py's own "not-authored-yet"/
    "not-reviewed-yet"/"not-approved-yet" placeholders take over again
    instead of rendering an empty cell.
    """
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)

    start = next(
        (i for i, line in enumerate(lines) if DOC_CONTROL_RE.match(line.rstrip("\n"))),
        None,
    )
    if start is None:
        raise DocctlError(f"No '.. doc_control::' directive found in {path}")

    end = start + 1
    keep = []
    while end < len(lines):
        m = OPTION_RE.match(lines[end].rstrip("\n"))
        if not m:
            break
        if m.group("key") not in keys:
            keep.append(lines[end])
        end += 1

    lines[start + 1 : end] = keep
    path.write_text("".join(lines), encoding="utf-8")


def _update_git_changelog_rev_list(doc_file, rev_range):
    """Point ``doc_file``'s ``.. git_changelog::`` directive's
    ``:rev-list:`` at ``rev_range`` — used by ``bump-version`` so the
    rendered change history restarts from the previous release instead of
    an arbitrary window of recent commits (see sphinx_git's own default:
    the last 10 commits repo-wide, filtered by ``filename_filter`` — a
    range with no bound at all if this document hasn't been touched
    recently). Returns False (no-op) if this document has no
    ``.. git_changelog::`` directive to begin with — not every document
    necessarily has one, and that's not this command's problem to fix.
    """
    if _read_directive_options(doc_file, GIT_CHANGELOG_RE) is None:
        return False
    _update_directive_options(doc_file, {"rev-list": rev_range}, GIT_CHANGELOG_RE)
    return True


def _git(args, cwd, check=True, stdin=None):
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        input=stdin,
    )
    if check and result.returncode != 0:
        raise DocctlError(f"'git {' '.join(args)}' failed:\n{result.stderr.strip()}")
    return result.stdout.strip()


def _git_identity(repo_root):
    name = _git(["config", "user.name"], cwd=repo_root)
    email = _git(["config", "user.email"], cwd=repo_root)
    if not name or not email:
        raise DocctlError(
            "git user.name/user.email are not configured — set them (git config "
            "user.name / user.email) before running docctl"
        )
    return f"{name} <{email}>"


def _stamped_identity(git_identity, user=None, email=None):
    """Identity to stamp into the document: ``user``/``email`` (from
    ``--user``/``--email``) replace the matching part of ``git_identity``
    ("Name <email>"); an option not given falls back to git config.
    Returns ``(stamped_identity, on_behalf)`` — ``on_behalf`` is True when
    at least one override was given, i.e. the person stamped is not (fully)
    the person running docctl.
    """
    for opt, value in (("--user", user), ("--email", email)):
        if value is not None and not value.strip():
            raise DocctlError(f"{opt} must not be empty")
    if email is not None and "@" not in email:
        raise DocctlError(f"--email must be an email address, got: {email!r}")

    m = re.match(r"^(?P<name>.*?)\s*<(?P<email>[^>]*)>\s*$", git_identity)
    git_name, git_email = (m.group("name"), m.group("email")) if m else (git_identity, "")
    name = user.strip() if user is not None else git_name
    mail = email.strip() if email is not None else git_email
    return f"{name} <{mail}>", user is not None or email is not None


def _git_config_bool(repo_root, key):
    """``key`` as git resolves it for ``repo_root`` (local, global, system
    config), as a bool; None if it is not set anywhere."""
    value = _git(["config", "--type=bool", "--get", key], cwd=repo_root, check=False)
    return {"true": True, "false": False}.get(value)


def _signing(args, repo_root):
    """Decide GPG signing for this run: ``(sign_commit, sign_tag, source)``.

    ``--gpg`` / ``--no-gpg`` decide both; otherwise git config does —
    ``commit.gpgSign`` for the commit, ``tag.gpgSign`` (else the commit's
    choice) for the tag. ``source`` says where the decision came from.
    """
    choice = getattr(args, "gpg", None)
    if choice is not None:
        return choice, choice, "--gpg" if choice else "--no-gpg"
    commit_cfg = _git_config_bool(repo_root, "commit.gpgSign")
    tag_cfg = _git_config_bool(repo_root, "tag.gpgSign")
    sign_commit = bool(commit_cfg)
    sign_tag = sign_commit if tag_cfg is None else tag_cfg
    source = "git config commit.gpgSign" + (
        "" if commit_cfg is not None else " (unset)"
    )
    if tag_cfg is not None:
        source += ", tag.gpgSign"
    return sign_commit, sign_tag, source


def _check_signing(repo_root, source):
    """Fail now — before any file is edited — if git cannot sign here.

    Signs a throwaway commit object (empty tree, no parent, no ref updated)
    through ``git commit-tree -S``: the same code path, ``gpg.format``,
    ``gpg.program`` and ``user.signingKey`` the real commit and tag use. The
    object is unreferenced and left to ``git gc``.
    """
    empty_tree = _git(["mktree"], cwd=repo_root, check=False, stdin="")
    result = subprocess.run(
        ["git", "commit-tree", "-S", empty_tree, "-m", "docctl signing probe"],
        cwd=repo_root, text=True, capture_output=True,
    )
    if result.returncode != 0:
        raise DocctlError(
            f"GPG signing was requested ({source}) but git cannot sign in this "
            f"repository — nothing was changed:\n{result.stderr.strip()}\n"
            "Configure a signing key (git config user.signingKey, gpg.format), "
            "or run with --no-gpg"
        )


def _announce_signing(args, repo_root, with_tag=False):
    """Decide, verify and print the signing for this run — call it before
    the document is edited, so a run that cannot sign changes nothing."""
    sign_commit, sign_tag, source = _signing(args, repo_root)
    what = f"commit {'GPG-signed' if sign_commit else 'not GPG-signed'}"
    if with_tag:
        what += f", tag {'GPG-signed' if sign_tag else 'not GPG-signed'}"
    if sign_commit or (with_tag and sign_tag):
        _check_signing(repo_root, source)
    print(f"Signing: {what} (from {source})")
    return sign_commit, sign_tag


def _commit(repo_root, path, subject, identity, trailer_key=None, on_behalf_of=None,
            sign=True, extra_trailers=None):
    """Stage ``path`` and commit signed-off (``-s``), and GPG-signed
    (``-S``) if ``sign`` — else explicitly unsigned (``--no-gpg-sign``, so a
    ``commit.gpgSign`` config does not sign it behind ``--no-gpg``'s back).
    ``-s`` already appends a ``Signed-off-by:`` trailer using the git
    config identity (the person actually committing); pass ``trailer_key``
    to additionally record a distinct action (e.g. "Reviewed-by") when a
    plain Signed-off-by doesn't say enough on its own.

    ``on_behalf_of`` (a stamped identity that differs from the committer,
    see ``--user``/``--email``) adds a body line saying so, and makes the
    ``trailer_key`` trailer name that person rather than the committer —
    the Signed-off-by (committer) vs Reviewed-by/Approved-by (stamped
    person) pair then records both who acted and who they acted for.
    """
    _git(["add", "--", str(path)], cwd=repo_root)
    message = f"{subject}\n"
    if on_behalf_of:
        action = {
            "Authored-by": "Authoring",
            "Reviewed-by": "Review",
            "Approved-by": "Approval",
            "Recorded-by": "Recording",
            "Confirmed-by": "Confirmation",
            "Attended-by": "Attendance",
        }.get(trailer_key, "Entry")
        message += (
            f"\n{action} recorded by {identity} on behalf of {on_behalf_of}, "
            f"who authorized this entry.\n"
            f"Evidence of record: the signature of {on_behalf_of} on the archived "
            f"PDF document; this commit only transcribes it.\n"
        )
    trailers = [f"{key}: {value}" for key, value in (extra_trailers or [])]
    if trailer_key:
        trailers.append(f"{trailer_key}: {on_behalf_of or identity}")
    if trailers:
        message += "\n" + "\n".join(trailers) + "\n"
    _git(["commit", "-s", "-S" if sign else "--no-gpg-sign", "-m", message], cwd=repo_root)
    sha = _git(["rev-parse", "--short", "HEAD"], cwd=repo_root)
    print(f"Committed {sha}: {subject}")


def _tag(repo_root, name, message, sign=True):
    """Release tag on HEAD (SOP-DOCCTL's "Released Versions"): GPG-signed
    (``-s``) if ``sign``, else annotated and explicitly unsigned (``-a
    --no-sign``, so a ``tag.gpgSign`` config does not sign it)."""
    flags = ["-s"] if sign else ["-a", "--no-sign"]
    _git(["tag", *flags, name, "-m", message], cwd=repo_root)
    print(f"Tagged {name}" + ("" if sign else " (not GPG-signed)"))


def _resolve(args):
    """(doc_file, repo_root, identity) for args.document_id.

    ``args.document_id`` may name the document by alias or identifier; it is
    replaced by the alias, the scope of the commit subjects. Also sets
    ``args.tag_prefix``: the document identifier its release tags
    ``<identifier>/<version>`` are named after — the registry entry's
    ``document_id:`` (e.g. ``MDR.TF.01.07.02``), else the alias.
    """
    registry_path = args.registry.resolve()
    data = _load_registry(registry_path)
    args.document_id = _alias_for(data, args.document_id)
    confdir = _confdir_for(registry_path, args.document_id, data)
    meta = data.get("documents", {}).get(args.document_id) or {}
    args.tag_prefix = docrefs.document_id(args.document_id, meta)
    args.meta = meta
    doc_file = _find_doc_control_file(confdir)
    repo_root = registry_path.parent
    identity = _git_identity(repo_root)
    return doc_file, repo_root, identity


def _subject(action, document_id, version):
    """Commit subject line: "docs(<alias>): <Action> version <version>",
    (if known) — e.g. "docs(sop-docctl): Approve version 1.0".
    """
    subject = f"docs({document_id}): {action}"
    return f"{subject} version {version}" if version else subject


def cmd_list(args):
    """The documents author/review/approve can actually operate on — i.e.
    resolve to a confdir containing exactly one ``.. doc_control::`` (see
    _find_doc_control_file). Registry entries that don't (missing confdir,
    no directive, or an ambiguous multi-directive project) are silently
    excluded: they aren't valid targets for the other subcommands.

    Prints their aliases; with ``--long`` a table of the alias, identifier
    and version (as the document shows it, from its release tags) of each,
    sorted by identifier.
    """
    registry_path = args.registry.resolve()
    data = _load_registry(registry_path)
    documents = data.get("documents", {})

    aliases = []
    for document_id in documents:
        try:
            confdir = _confdir_for(registry_path, document_id, data)
            _find_doc_control_file(confdir)
        except DocctlError:
            continue
        aliases.append(document_id)

    if not args.long:
        for alias in sorted(aliases):
            print(alias)
        return

    rows = [
        docrefs.identity(alias, documents[alias], repo_root=registry_path.parent)
        for alias in aliases
    ]
    rows.sort(key=lambda row: (row.identifier, row.alias))
    header = docrefs.DocumentIdentity("IDENTIFIER", "ALIAS", "VERSION")
    widths = [max(len(row[i]) for row in [header, *rows]) for i in range(2)]
    for row in [header, *rows]:
        print(f"{row.identifier:<{widths[0]}}  {row.alias:<{widths[1]}}  {row.version}")


def _warn_if_record(args, doc_file, command):
    """author/review/approve are the controlled-document workflow; a record
    is recorded and signed (SOP-DOCCTL "Records"). Still allowed — records
    created before that, and branches in flight, use them — but say so."""
    if _read_doc_control(doc_file).get("classification") == "Record":
        print(
            f"docctl: warning: {args.document_id} is a Record — records are "
            f"recorded and signed (`docctl record` / `docctl sign`), not "
            f"{command}d; see SOP-DOCCTL Records",
            file=sys.stderr,
        )


def cmd_author(args):
    doc_file, repo_root, committer = _resolve(args)
    _warn_if_record(args, doc_file, "author")
    identity, on_behalf = _stamped_identity(committer, args.user, args.email)
    existing = _read_doc_control(doc_file)

    if on_behalf and not args.force:
        raise DocctlError(
            "authoring on behalf of someone else (--user/--email) requires "
            "--force — and is only allowed for Records"
        )
    if args.force:
        if not on_behalf:
            raise DocctlError(
                "--force on author only applies together with --user/--email "
                "(authoring a Record for someone without a git account)"
            )
        if existing.get("classification") != "Record":
            raise DocctlError(
                f"{args.document_id} is classified as "
                f"{existing.get('classification') or 'unclassified'!r}, not a "
                "Record — only Records may be authored on behalf of someone "
                "without a git account; a controlled document's author commits "
                "it themselves"
            )

    sign_commit, _ = _announce_signing(args, repo_root)

    updates = {"author": identity}
    if args.doc_version:
        updates["version"] = args.doc_version

    _update_doc_control(doc_file, updates)
    print(f"Updated {doc_file}: " + ", ".join(f"{k} = {v}" for k, v in updates.items()))

    version = args.doc_version or existing.get("version", "")
    _commit(
        repo_root,
        doc_file,
        _subject("Author", args.document_id, version),
        committer,
        "Authored-by" if on_behalf else None,
        on_behalf_of=identity if on_behalf else None,
        sign=sign_commit,
    )


def cmd_review(args):
    doc_file, repo_root, committer = _resolve(args)
    _warn_if_record(args, doc_file, "review")
    identity, on_behalf = _stamped_identity(committer, args.user, args.email)
    existing = _require(doc_file, args.document_id, "author", "author")

    if not args.force:
        reviewer_email = _identity_email(identity)
        author_email = _field_committer_email(repo_root, doc_file, "author")
        if author_email and author_email == reviewer_email:
            raise DocctlError(
                f"the 'author' commit for {args.document_id} was made by you "
                f"({author_email}) — a reviewer must be a different person "
                "from the author (pass --force to override)"
            )
        stamped_author = existing.get("author", "")
        if stamped_author and _identity_email(stamped_author) == reviewer_email:
            raise DocctlError(
                f"{args.document_id}'s author is {stamped_author} — a reviewer "
                "must be a different person from the author (pass --force to "
                "override)"
            )

    sign_commit, _ = _announce_signing(args, repo_root)

    _update_doc_control(doc_file, {"reviewed_by": identity})
    print(f"Updated {doc_file}: reviewed_by = {identity}")

    _commit(
        repo_root,
        doc_file,
        _subject("Review", args.document_id, existing.get("version", "")),
        committer,
        "Reviewed-by",
        on_behalf_of=identity if on_behalf else None,
        sign=sign_commit,
    )


def cmd_approve(args):
    doc_file, repo_root, committer = _resolve(args)
    _warn_if_record(args, doc_file, "approve")
    identity, on_behalf = _stamped_identity(committer, args.user, args.email)

    if not args.force:
        existing = _require(doc_file, args.document_id, "reviewed_by", "review")
        if not _field_committer_email(repo_root, doc_file, "reviewed_by"):
            raise DocctlError(
                f"{doc_file}'s 'reviewed_by' isn't backed by a commit — run "
                f"`docctl review {args.document_id}` and commit it first "
                "(pass --force to override)"
            )
    else:
        existing = _read_doc_control(doc_file)

    version = existing.get("version", "")
    if not version:
        raise DocctlError(
            f"{doc_file} has no 'version' set — cannot create the release "
            f"tag '{args.tag_prefix}/<version>' without one"
        )

    approval_date = datetime.date.today().isoformat()
    updates = {"approved_by": identity, "approval_date": approval_date}

    if args.effective_date:
        if not DATE_RE.match(args.effective_date):
            raise DocctlError(f"--effective-date must be YYYY-MM-DD, got: {args.effective_date!r}")
        if args.effective_date < approval_date:
            raise DocctlError(
                f"--effective-date ({args.effective_date}) must be >= "
                f"approval_date ({approval_date})"
            )
        updates["effective_date"] = args.effective_date

    sign_commit, sign_tag = _announce_signing(args, repo_root, with_tag=True)

    _update_doc_control(doc_file, updates)
    print(f"Updated {doc_file}: " + ", ".join(f"{k} = {v}" for k, v in updates.items()))

    subject = _subject("Approve", args.document_id, version)
    _commit(
        repo_root,
        doc_file,
        subject,
        committer,
        "Approved-by",
        on_behalf_of=identity if on_behalf else None,
        sign=sign_commit,
    )
    _tag(repo_root, f"{args.tag_prefix}/{version}", subject, sign=sign_tag)


def _bump(version, major):
    """New ``major.minor`` version string: ``--major`` increments the major
    component and resets minor to 0; otherwise (default) the minor
    component is incremented. Raises if ``version`` isn't already
    ``major.minor`` — e.g. a Record's own edition numbering, which
    bump-version doesn't apply to (see cmd_bump_version's own check).
    """
    m = VERSION_RE.match(version)
    if not m:
        raise DocctlError(
            f"current version {version!r} is not 'major.minor' — bump-version "
            "only applies to major.minor-versioned controlled documents"
        )
    maj, min_ = int(m.group(1)), int(m.group(2))
    return f"{maj + 1}.0" if major else f"{maj}.{min_ + 1}"


def cmd_bump_version(args):
    doc_file, repo_root, identity = _resolve(args)
    existing = _read_doc_control(doc_file)

    if existing.get("classification") == "Record":
        raise DocctlError(
            f"{args.document_id} is classified as a Record — Records use their "
            "own edition-per-folder versioning, not major.minor bump-version "
            "(see SOP-DOCCTL's Version Numbering)"
        )

    old_version = existing.get("version", "")
    new_version = _bump(old_version, args.major)

    sign_commit, _ = _announce_signing(args, repo_root)

    _update_doc_control(doc_file, {"version": new_version})
    _remove_doc_control_fields(doc_file, {"author", "reviewed_by", "approved_by", "approval_date"})

    changelog_note = ""
    old_tag = f"{args.tag_prefix}/{old_version}"
    if _git(["rev-parse", "--verify", "--quiet", old_tag], cwd=repo_root, check=False):
        rev_range = f"{old_tag}..HEAD"
        if _update_git_changelog_rev_list(doc_file, rev_range):
            changelog_note = f"; git_changelog rev-list = {rev_range}"

    print(
        f"Updated {doc_file}: version = {new_version}; cleared author, "
        f"reviewed_by, approved_by, approval_date{changelog_note}"
    )

    subject = _subject(f"Bump version to {new_version}", args.document_id, None)
    _commit(repo_root, doc_file, subject, identity, sign=sign_commit)


# -- Records (SOP-DOCCTL "Records") -------------------------------------------
#
#   record  -> recorded_by (+ record_date, edition 001), "Record edition N"
#   sign    -> <role>_by, "Sign edition N" with a <Role>-by: trailer; the
#              signature that completes the record also tags it
#              <identifier>/<edition>
#   correct -> next edition of a completed record, "Correct edition N -> M"
#              with Correction-reason:; record and sign it again

_ROLE_TRAILERS = {"confirmed": "Confirmed-by", "approved": "Approved-by", "attended": "Attended-by"}


def _require_record(args, doc_file):
    """The doc_control fields of a record, after checking it is one."""
    existing = _read_doc_control(doc_file)
    if existing.get("classification") != "Record":
        raise DocctlError(
            f"{args.document_id} is classified as "
            f"{existing.get('classification') or 'unclassified'!r}, not a Record — "
            "use author/review/approve for a controlled document"
        )
    return existing


def _required_signatures(args):
    """The signature roles the registry requires of this record; a record
    without `signatures:` in the registry requires none."""
    return docrefs.record_signatures(args.meta) or []


def _edition(existing):
    return existing.get("version") or "001"


def _attendees(value):
    return [p.strip() for p in (value or "").split(";") if p.strip()]


def _is_complete(existing, required, final):
    """All required signatures are given; for `attended`, the signer says
    so with --final (the number of participants is not known in advance)."""
    for role in required:
        if role == "attended":
            if not (_attendees(existing.get("attended_by")) and final):
                return False
        elif not existing.get(f"{role}_by"):
            return False
    return True


def _complete(args, repo_root, existing, required, subject, sign_tag, final=False):
    """Tag the record <identifier>/<edition> once it is complete."""
    if not _is_complete(existing, required, final):
        missing = [r for r in required if r != "attended" and not existing.get(f"{r}_by")]
        if "attended" in required and not final:
            missing.append("attended (last participant: --final)")
        print(f"Record not complete yet — signatures missing: {', '.join(missing)}")
        return
    tag = f"{args.tag_prefix}/{_edition(existing)}"
    if _git(["rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"], cwd=repo_root, check=False):
        raise DocctlError(f"tag {tag} exists already — correct the record (`docctl correct`)")
    _tag(repo_root, tag, subject, sign=sign_tag)
    print(f"Record complete: {tag}")


def cmd_record(args):
    doc_file, repo_root, committer = _resolve(args)
    identity, on_behalf = _stamped_identity(committer, args.user, args.email)
    existing = _require_record(args, doc_file)
    required = _required_signatures(args)

    if existing.get("recorded_by") and not args.force:
        raise DocctlError(
            f"{args.document_id} is already recorded by {existing['recorded_by']} "
            "(pass --force to record it again, e.g. after a correction was started)"
        )
    record_date = args.record_date or existing.get("record_date") or datetime.date.today().isoformat()
    if not DATE_RE.match(record_date):
        raise DocctlError(f"--record-date must be YYYY-MM-DD, got: {record_date!r}")

    sign_commit, sign_tag = _announce_signing(args, repo_root, with_tag=not required)

    updates = {"recorded_by": identity, "record_date": record_date}
    if not existing.get("version"):
        updates["version"] = "001"
    _update_doc_control(doc_file, updates)
    print(f"Updated {doc_file}: " + ", ".join(f"{k} = {v}" for k, v in updates.items()))

    edition = updates.get("version") or _edition(existing)
    subject = f"docs({args.document_id}): Record edition {edition}"
    _commit(
        repo_root, doc_file, subject, committer, "Recorded-by",
        on_behalf_of=identity if on_behalf else None, sign=sign_commit,
    )
    _complete(args, repo_root, _read_doc_control(doc_file), required, subject, sign_tag)


def cmd_sign(args):
    doc_file, repo_root, committer = _resolve(args)
    identity, on_behalf = _stamped_identity(committer, args.user, args.email)
    existing = _require_record(args, doc_file)
    required = _required_signatures(args)
    role = args.role
    field = f"{role}_by"

    if not existing.get("recorded_by"):
        raise DocctlError(f"{args.document_id} is not recorded yet — run `docctl record` first")
    if not _field_committer_email(repo_root, doc_file, "recorded_by"):
        raise DocctlError(
            f"{doc_file}'s 'recorded_by' isn't backed by a commit — commit the "
            "recording (`docctl record`) first"
        )
    if role not in required and not args.force:
        raise DocctlError(
            f"{args.document_id} does not require a '{role}' signature (its "
            f"record type requires {required or 'none'}; pass --force to sign anyway)"
        )
    signer_email = _identity_email(identity)
    # The recorder never approves their own record — not even with --force:
    # an approval is the independent judgement (e.g. of an identity
    # verification, where nobody may vouch for themselves). A confirmation
    # by the recorder may be forced, an approval may not.
    if role != "attended" and (role == "approved" or not args.force):
        recorder = {_identity_email(existing["recorded_by"]),
                    _field_committer_email(repo_root, doc_file, "recorded_by")}
        if signer_email in recorder:
            hint = (
                "--force does not apply to an approval"
                if role == "approved" else "pass --force to override"
            )
            raise DocctlError(
                f"you ({signer_email}) recorded {args.document_id} — a '{role}' "
                f"signature must come from another person ({hint})"
            )
    if role == "attended":
        people = _attendees(existing.get(field))
        if any(_identity_email(p) == signer_email for p in people):
            raise DocctlError(f"{identity} has signed the attendance already")
        value = "; ".join(people + [identity])
    else:
        if existing.get(field):
            raise DocctlError(f"{args.document_id} is already {role} by {existing[field]}")
        value = identity

    sign_commit, sign_tag = _announce_signing(args, repo_root, with_tag=True)
    _update_doc_control(doc_file, {field: value})
    print(f"Updated {doc_file}: {field} = {value}")

    subject = f"docs({args.document_id}): Sign edition {_edition(existing)}"
    _commit(
        repo_root, doc_file, subject, committer, _ROLE_TRAILERS[role],
        on_behalf_of=identity if on_behalf else None, sign=sign_commit,
    )
    _complete(args, repo_root, _read_doc_control(doc_file), required, subject, sign_tag,
              final=args.final)


def cmd_correct(args):
    doc_file, repo_root, identity = _resolve(args)
    existing = _require_record(args, doc_file)
    if not args.reason or not args.reason.strip():
        raise DocctlError("--reason must say why the record is corrected")
    edition = _edition(existing)
    tag = f"{args.tag_prefix}/{edition}"
    if not _git(["rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"], cwd=repo_root, check=False):
        raise DocctlError(
            f"{args.document_id} edition {edition} is not complete (no tag {tag}) — "
            "an incomplete record is simply edited, not corrected"
        )
    if not edition.isdigit():
        raise DocctlError(f"edition {edition!r} is not a number like 001")
    new_edition = str(int(edition) + 1).zfill(len(edition))

    sign_commit, _ = _announce_signing(args, repo_root)
    _update_doc_control(doc_file, {"version": new_edition})
    _remove_doc_control_fields(
        doc_file, {"recorded_by"} | {f"{r}_by" for r in docrefs.RECORD_SIGNATURES}
    )
    print(f"Updated {doc_file}: version = {new_edition}; cleared recorded_by and signatures")

    subject = f"docs({args.document_id}): Correct edition {edition} -> {new_edition}"
    _commit(
        repo_root, doc_file, subject, identity, sign=sign_commit,
        extra_trailers=[("Correction-reason", args.reason.strip())],
    )
    print(
        f"Now make the correction, then `docctl record` and `docctl sign` "
        f"edition {new_edition} again."
    )


def _add_gpg_options(subparser):
    """``--gpg`` / ``--no-gpg``: explicit choice; neither = git config."""
    group = subparser.add_mutually_exclusive_group()
    group.add_argument(
        "--gpg",
        dest="gpg",
        action="store_const",
        const=True,
        default=None,
        help="GPG-sign the commit (and, for approve, the tag); fails if no "
        "signing key is usable",
    )
    group.add_argument(
        "--no-gpg",
        dest="gpg",
        action="store_const",
        const=False,
        help="do not GPG-sign, even if git config (commit.gpgSign / "
        "tag.gpgSign) says so. Default without --gpg/--no-gpg: as git "
        "config says (local repo, then ~/.gitconfig); unset = unsigned",
    )


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="docctl", description="Review/approve controlled documents."
    )
    parser.add_argument(
        "--registry",
        type=Path,
        required=True,
        metavar="documents.yaml",
        help="registry file to resolve documents against (required: this "
        "script ships with zdocs, which has no documents of its own)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser(
        "list", help="list the documents author/review/approve can operate on"
    )
    p_list.add_argument(
        "--long", "-l", action="store_true",
        help="print each document's identifier, alias and version",
    )
    p_list.set_defaults(func=cmd_list)

    p_author = sub.add_parser("author", help="set author and commit")
    p_author.add_argument("document_id", help="alias or identifier of the document to author")
    p_author.add_argument(
        "--version",
        dest="doc_version",
        metavar="VERSION",
        help="also overwrite the document's version on the doc_control directive",
    )
    p_author.add_argument(
        "--force",
        action="store_true",
        help="allow authoring on behalf of someone without a git account "
        "(with --user/--email) — Records only",
    )
    p_author.add_argument(
        "--user",
        metavar="NAME",
        help="stamp this name as author instead of git's user.name — needs "
        "--force, Records only; the commit records it as done on their behalf",
    )
    p_author.add_argument(
        "--email",
        metavar="EMAIL",
        help="stamp this email instead of git's user.email (see --user)",
    )
    _add_gpg_options(p_author)
    p_author.set_defaults(func=cmd_author)

    p_review = sub.add_parser("review", help="set reviewed_by and commit")
    p_review.add_argument("document_id", help="alias or identifier of the document to review")
    p_review.add_argument(
        "--force",
        action="store_true",
        help="allow reviewing a document whose 'author' commit is your own (normally refused)",
    )
    p_review.add_argument(
        "--user",
        metavar="NAME",
        help="stamp this name instead of git's user.name — for a reviewer who "
        "signs the PDF rather than using git; the commit records it as "
        "done on their behalf",
    )
    p_review.add_argument(
        "--email",
        metavar="EMAIL",
        help="stamp this email instead of git's user.email (see --user)",
    )
    _add_gpg_options(p_review)
    p_review.set_defaults(func=cmd_review)

    p_approve = sub.add_parser("approve", help="set approved_by/approval_date and commit")
    p_approve.add_argument("document_id", help="alias or identifier of the document to approve")
    p_approve.add_argument(
        "--effective-date",
        metavar="YYYY-MM-DD",
        help="also set effective_date on the doc_control directive",
    )
    p_approve.add_argument(
        "--force",
        action="store_true",
        help="allow approving a document whose 'reviewed_by' isn't backed by "
        "a commit (normally refused)",
    )
    p_approve.add_argument(
        "--user",
        metavar="NAME",
        help="stamp this name instead of git's user.name — for an approver who "
        "signs the PDF rather than using git; the commit records it as "
        "done on their behalf",
    )
    p_approve.add_argument(
        "--email",
        metavar="EMAIL",
        help="stamp this email instead of git's user.email (see --user)",
    )
    _add_gpg_options(p_approve)
    p_approve.set_defaults(func=cmd_approve)

    p_bump = sub.add_parser(
        "bump-version",
        help="start a new version cycle: bump version, clear author/review/"
        "approval, rebase the change history",
    )
    p_bump.add_argument("document_id", help="alias or identifier of the document to bump")
    bump_group = p_bump.add_mutually_exclusive_group()
    bump_group.add_argument(
        "--major", action="store_true", help="bump the major version (X.y -> X+1.0)"
    )
    bump_group.add_argument(
        "--minor",
        action="store_true",
        help="bump the minor version (x.Y -> x.Y+1) — default",
    )
    _add_gpg_options(p_bump)
    p_bump.set_defaults(func=cmd_bump_version)

    def _on_behalf(p, who):
        p.add_argument(
            "--user", metavar="NAME",
            help=f"stamp this name instead of git's user.name — for a {who} "
            "without git; the commit records it as done on their behalf",
        )
        p.add_argument(
            "--email", metavar="EMAIL",
            help="stamp this email instead of git's user.email (see --user)",
        )

    p_record = sub.add_parser(
        "record", help="record a Record: set recorded_by/record_date and commit"
    )
    p_record.add_argument("document_id", help="alias or identifier of the record")
    p_record.add_argument(
        "--record-date", metavar="YYYY-MM-DD",
        help="date of the recorded activity (default: as set, else today)",
    )
    p_record.add_argument(
        "--force", action="store_true",
        help="record again although recorded_by is already set",
    )
    _on_behalf(p_record, "recorder")
    _add_gpg_options(p_record)
    p_record.set_defaults(func=cmd_record)

    p_sign = sub.add_parser(
        "sign", help="sign a Record (confirmed/approved/attended) and commit; "
        "the signature completing it also tags it <identifier>/<edition>",
    )
    p_sign.add_argument("document_id", help="alias or identifier of the record")
    p_sign.add_argument(
        "--as", dest="role", required=True, choices=list(docrefs.RECORD_SIGNATURES),
        help="the role of the signature, as the record type requires",
    )
    p_sign.add_argument(
        "--final", action="store_true",
        help="for --as attended: the last participant — completes the record",
    )
    p_sign.add_argument(
        "--force", action="store_true",
        help="allow a signature the record type does not require, or a "
        "'confirmed' one by the recorder — never an 'approved' one by the recorder",
    )
    _on_behalf(p_sign, "signer")
    _add_gpg_options(p_sign)
    p_sign.set_defaults(func=cmd_sign)

    p_correct = sub.add_parser(
        "correct", help="start the next edition of a completed Record, with the reason"
    )
    p_correct.add_argument("document_id", help="alias or identifier of the record")
    p_correct.add_argument(
        "--reason", required=True, help="why the record is corrected (Correction-reason:)"
    )
    _add_gpg_options(p_correct)
    p_correct.set_defaults(func=cmd_correct)

    args = parser.parse_args(argv)
    try:
        args.func(args)
    except DocctlError as e:
        print(f"docctl: error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
