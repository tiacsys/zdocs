# Copyright (c) 2026 almedso GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""Records (SOP-DOCCTL "Records"): the registry's ``signatures:``, the
``doc_control`` directive of a record, and ``docctl record|sign|correct``."""

import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import docctl  # noqa: E402
import docrefs  # noqa: E402
import doc_control  # noqa: E402

# -- registry --------------------------------------------------------------------


def _registry(tmp_path, signatures):
    path = tmp_path / "documents.yaml"
    path.write_text(
        "groups:\n  - id: g\n    title: G\ndocuments:\n"
        f"  rec:\n    group: g\n    signatures: {signatures}\n"
    )
    return path


def test_signatures_are_returned_in_role_order(tmp_path):
    meta = docrefs.registry_data(_registry(tmp_path, "[attended, confirmed]"))["documents"]["rec"]
    assert docrefs.record_signatures(meta) == ["confirmed", "attended"]
    assert docrefs.record_signatures({}) is None


@pytest.mark.parametrize("value", ["[signed]", "approved", "[approved, approved]"])
def test_bad_signatures_are_rejected(tmp_path, value):
    with pytest.raises(ValueError, match="signature"):
        docrefs.registry_data(_registry(tmp_path, value))


# -- doc_control -----------------------------------------------------------------

_CONF = """\
import sys
sys.path.insert(0, {ext!r})
extensions = ["doc_control"]
project = "Release Notes 1.2"
zdocs_doc_id = "MDR.TF.01.07.10.CYGN.V0102"
zdocs_doc_alias = "rn-v0102"
zdocs_record_signatures = {sigs!r}
signature_section = "bottom"
latex_documents = [("index", "rec.tex", "Rec", "A", "howto")]
"""


def _build(make_app, tmp_path, options, sigs=None, builder="html"):
    src = tmp_path / "doc"
    src.mkdir(exist_ok=True)
    (src / "conf.py").write_text(_CONF.format(ext=str(Path(doc_control.__file__).parent), sigs=sigs))
    body = "\n".join(f"   :{k}: {v}" for k, v in options.items())
    (src / "index.rst").write_text(f"Rec\n###\n\n.. doc_control::\n{body}\n\nText.\n")
    app = make_app(builder, srcdir=src)
    app.build()
    return app


def _text(app):
    import html
    import re

    page = (Path(app.outdir) / "index.html").read_text()
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


def test_a_record_shows_its_record_fields_and_required_signatures(make_app, tmp_path):
    app = _build(make_app, tmp_path, {
        "classification": "Record", "version": "001", "subject": "Cygnus 1.2",
        "record_date": "2026-12-01", "recorded_by": "Rita <rita@x.org>",
    }, sigs=["approved"])
    text = _text(app)
    assert "Edition 001" in text and "Subject Cygnus 1.2" in text
    assert "Recorded By Rita <rita@x.org>" in text
    assert "Approved By not-signed-yet" in text
    assert "Effective Date" not in text and "Reviewed By" not in text
    assert "WARNING" not in app._warning.getvalue() and "ERROR" not in app._warning.getvalue()


def test_a_record_needs_no_owner(make_app, tmp_path):
    app = _build(make_app, tmp_path, {"classification": "Record"}, sigs=[])
    assert "Missing required fields" not in app._warning.getvalue()
    assert "Recorded By not-recorded-yet" in _text(app)


@pytest.mark.parametrize("field", ["author", "reviewed_by", "approval_date", "effective_date"])
def test_a_record_rejects_controlled_document_fields(make_app, tmp_path, field):
    app = _build(make_app, tmp_path, {
        "classification": "Record", "recorded_by": "R <r@x.org>", field: "2026-12-01",
    }, sigs=["approved"])
    assert "A record has no" in app._warning.getvalue()


def test_a_record_from_before_records_renders_as_before(make_app, tmp_path):
    # Classified Record, but no record field and no registry signatures:
    # e.g. a PTCC authored/reviewed/approved before records were introduced.
    app = _build(make_app, tmp_path, {
        "classification": "Record", "owner": "QA", "author": "A <a@x.org>",
        "reviewed_by": "R <r@x.org>", "approved_by": "P <p@x.org>",
        "approval_date": "2026-11-01",
    })
    text = _text(app)
    assert "Reviewed By R <r@x.org>" in text and "Edition" not in text
    assert "ERROR" not in app._warning.getvalue()


def test_the_pdf_has_a_signature_line_per_required_signature(make_app, tmp_path):
    app = _build(make_app, tmp_path, {
        "classification": "Record", "recorded_by": "Rita <rita@x.org>",
        "attended_by": "Rita <rita@x.org>; Paul <paul@x.org>",
    }, sigs=["confirmed", "attended"], builder="latex")
    tex = (Path(app.outdir) / "rec.tex").read_text()
    assert r"\signatureline{Recorded by}{Rita <rita@x.org>}" in tex
    assert r"\signatureline{Confirmed by}{}" in tex
    assert r"\signatureline{Participant}{Paul <paul@x.org>}" in tex
    assert r"\signatureline{Reviewer}" not in tex


# -- docctl record / sign / correct -------------------------------------------------


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "rn" / "rn-v0102").mkdir(parents=True)
    (tmp_path / "documents.yaml").write_text(
        'docs_root: "."\ngroups:\n  - id: rn\n    title: RN\n    dir: rn\n    scan: true\n'
        "    defaults: {signatures: [approved]}\n"
    )
    (tmp_path / "rn" / "rn-v0102" / "document.yaml").write_text(
        "document_id: MDR.TF.01.07.10.CYGN.V0102\n"
    )
    (tmp_path / "rn" / "rn-v0102" / "index.rst").write_text(
        "RN\n==\n\n.. doc_control::\n   :classification: Record\n\nText.\n"
    )
    _git(tmp_path, "init", "-q")
    for key, value in (("commit.gpgSign", "false"), ("tag.gpgSign", "false"),
                       ("user.name", "Rita"), ("user.email", "rita@x.org")):
        _git(tmp_path, "config", key, value)
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "init")
    return tmp_path


def _docctl(repo, *args):
    docctl.main(["--registry", str(repo / "documents.yaml"), *args])


def _as(repo, name, email):
    _git(repo, "config", "user.name", name)
    _git(repo, "config", "user.email", email)


def _tags(repo):
    return subprocess.run(["git", "tag"], cwd=repo, capture_output=True, text=True).stdout.split()


def test_record_then_sign_completes_and_tags_the_record(repo):
    _docctl(repo, "record", "rn-v0102", "--record-date", "2026-12-01")
    fields = docctl._read_doc_control(repo / "rn/rn-v0102/index.rst")
    assert fields["recorded_by"] == "Rita <rita@x.org>" and fields["version"] == "001"
    assert _tags(repo) == []
    _as(repo, "Anna", "anna@x.org")
    _docctl(repo, "sign", "rn-v0102", "--as", "approved")
    assert _tags(repo) == ["MDR.TF.01.07.10.CYGN.V0102/001"]
    log = subprocess.run(["git", "log", "-1", "--format=%B"], cwd=repo,
                         capture_output=True, text=True).stdout
    assert "Approved-by: Anna <anna@x.org>" in log


def test_the_recorder_cannot_sign_and_an_unrequired_role_is_refused(repo, capsys):
    _docctl(repo, "record", "rn-v0102")
    with pytest.raises(SystemExit):
        _docctl(repo, "sign", "rn-v0102", "--as", "approved")
    assert "must come from another person" in capsys.readouterr().err
    _as(repo, "Anna", "anna@x.org")
    with pytest.raises(SystemExit):
        _docctl(repo, "sign", "rn-v0102", "--as", "confirmed")
    assert "does not require" in capsys.readouterr().err


def test_correct_starts_the_next_edition_with_its_reason(repo, capsys):
    _docctl(repo, "record", "rn-v0102")
    with pytest.raises(SystemExit):  # not complete yet: edit it, do not correct it
        _docctl(repo, "correct", "rn-v0102", "--reason", "typo")
    assert "not complete" in capsys.readouterr().err
    _as(repo, "Anna", "anna@x.org")
    _docctl(repo, "sign", "rn-v0102", "--as", "approved")
    _docctl(repo, "correct", "rn-v0102", "--reason", "wrong anomaly list")
    fields = docctl._read_doc_control(repo / "rn/rn-v0102/index.rst")
    assert fields["version"] == "002"
    assert "recorded_by" not in fields and "approved_by" not in fields
    log = subprocess.run(["git", "log", "-1", "--format=%B"], cwd=repo,
                         capture_output=True, text=True).stdout
    assert "Correct edition 001 -> 002" in log and "Correction-reason: wrong anomaly list" in log


def test_author_on_a_record_warns(repo, capsys):
    _docctl(repo, "author", "rn-v0102", "--no-gpg")
    assert "is a Record" in capsys.readouterr().err


def test_force_never_lets_the_recorder_approve(repo, capsys):
    _docctl(repo, "record", "rn-v0102")
    with pytest.raises(SystemExit):
        _docctl(repo, "sign", "rn-v0102", "--as", "approved", "--force")
    assert "--force does not apply to an approval" in capsys.readouterr().err
    assert _tags(repo) == []
