# Copyright (c) 2026 almedso GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""The identity of a document: its document identifier (``document_id:``),
its document alias (the registry key) and its document version (from the
release tags ``<identifier>/<version>``). The title page, the PDF and the
release tags name the identifier; folders, targets and commit scopes the
alias."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import docrefs  # noqa: E402

HEAD = """\
base_url: "http://localhost:8000/"
groups:
  - id: docs
    title: Documents
documents:
"""

SWRS = """\
  swrs:
    kind: sphinx
    group: docs
    document_id: MDR.TF.01.07.02
    version_scope: MDR.TF.01.07.02
  guide:
    kind: sphinx
    group: docs
"""


def write(tmp_path, documents):
    path = tmp_path / "documents.yaml"
    path.write_text(HEAD + documents)
    return path


def load(tmp_path, monkeypatch, registry, doc_id):
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "deploy" / "html" / doc_id))
    return docrefs.load(doc_id, registry=registry)


def test_the_document_id_is_the_registered_one(tmp_path, monkeypatch):
    refs = load(tmp_path, monkeypatch, write(tmp_path, SWRS), "swrs")
    assert refs.document_id == "MDR.TF.01.07.02"
    assert refs.version_scope == "MDR.TF.01.07.02"


def test_without_one_the_document_id_is_the_registry_key(tmp_path, monkeypatch):
    refs = load(tmp_path, monkeypatch, write(tmp_path, SWRS), "guide")
    assert refs.document_id == "guide"


def test_document_ids_are_unique(tmp_path, monkeypatch):
    registry = write(
        tmp_path,
        SWRS + "  swrs-copy:\n    kind: sphinx\n    group: docs\n"
        "    document_id: MDR.TF.01.07.02\n",
    )
    with pytest.raises(ValueError, match="same document identifier 'MDR.TF.01.07.02'"):
        load(tmp_path, monkeypatch, registry, "swrs")


def test_a_document_id_may_not_be_another_documents_key(tmp_path, monkeypatch):
    registry = write(
        tmp_path, SWRS + "  other:\n    kind: sphinx\n    group: docs\n    document_id: guide\n"
    )
    with pytest.raises(ValueError, match="same document identifier 'guide'"):
        load(tmp_path, monkeypatch, registry, "swrs")


@pytest.mark.parametrize("bad", ['""', '"MDR TF"', "42", "MDR/TF", ".MDR", "MDR..TF", "MDR."])
def test_a_document_id_is_a_string_without_whitespace(tmp_path, monkeypatch, bad):
    registry = write(
        tmp_path, f"  swrs:\n    kind: sphinx\n    group: docs\n    document_id: {bad}\n"
    )
    with pytest.raises(ValueError, match="which is not a name of letters"):
        load(tmp_path, monkeypatch, registry, "swrs")


def test_the_version_scope_must_match_the_document_id(tmp_path, monkeypatch):
    registry = write(
        tmp_path,
        "  swrs:\n    kind: sphinx\n    group: docs\n"
        "    document_id: MDR.TF.01.07.02\n    version_scope: docs/swrs\n",
    )
    with pytest.raises(ValueError, match="drop version_scope"):
        load(tmp_path, monkeypatch, registry, "swrs")


def test_the_version_scope_defaults_to_the_document_id(tmp_path, monkeypatch):
    registry = write(tmp_path, "  swrs:\n    kind: sphinx\n    group: docs\n"
                     "    document_id: MDR.TF.01.07.02\n")
    refs = load(tmp_path, monkeypatch, registry, "swrs")
    assert refs.version_scope == "MDR.TF.01.07.02"
    assert refs.document_alias == "swrs"


def test_without_a_document_id_the_version_scope_is_the_alias(tmp_path, monkeypatch):
    assert load(tmp_path, monkeypatch, write(tmp_path, SWRS), "guide").version_scope == "guide"


@pytest.mark.parametrize(
    "meta, scope",
    [
        ({"version_scope": "/"}, "/"),
        ({"version_project": "zephyr"}, None),
        ({"kind": "external", "remote-url": "https://example.org/"}, None),
    ],
)
def test_a_version_from_elsewhere_has_no_default_scope(meta, scope):
    assert docrefs.version_scope("guide", meta) == scope


@pytest.mark.parametrize("bad", ["-swrs", "sw rs", "swrs/x", "swrs.", "a..b"])
def test_an_alias_is_a_name_for_files_tags_and_urls(tmp_path, monkeypatch, bad):
    registry = write(tmp_path, f'  "{bad}":\n    kind: sphinx\n    group: docs\n')
    with pytest.raises(ValueError, match="document alias"):
        docrefs.manifest(registry)


def test_an_alias_may_not_be_another_documents_identifier(tmp_path):
    registry = write(
        tmp_path,
        SWRS + "  MDR.TF.01.07.09:\n    kind: sphinx\n    group: docs\n"
        "    document_id: MDR.TF.01.07.10\n"
        "  other:\n    kind: sphinx\n    group: docs\n    document_id: MDR.TF.01.07.09\n",
    )
    with pytest.raises(ValueError, match="a name must mean one document"):
        docrefs.manifest(registry)


def test_a_document_is_found_by_alias_or_identifier():
    documents = {"swrs": {"document_id": "MDR.TF.01.07.02"}, "guide": {}}
    assert docrefs.find_document(documents, "swrs") == "swrs"
    assert docrefs.find_document(documents, "MDR.TF.01.07.02") == "swrs"
    assert docrefs.find_document(documents, "guide") == "guide"
    assert docrefs.find_document(documents, "MDR.TF.01.07.03") is None


def test_the_identity_has_three_names(monkeypatch):
    monkeypatch.setenv("VERSION", "1.0")
    ident = docrefs.identity("swrs", {"document_id": "MDR.TF.01.07.02"})
    assert ident == ("MDR.TF.01.07.02", "swrs", "1.0")
    assert (ident.identifier, ident.alias, ident.version) == ident


def test_the_identity_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VERSION", "2.0")
    registry = write(tmp_path, SWRS)
    monkeypatch.setattr(
        sys, "argv", ["docrefs.py", "identity", "MDR.TF.01.07.02", "--registry", str(registry), "--json"]
    )
    docrefs._cli()
    assert capsys.readouterr().out == (
        '{"identifier": "MDR.TF.01.07.02", "alias": "swrs", "version": "2.0"}\n'
    )
