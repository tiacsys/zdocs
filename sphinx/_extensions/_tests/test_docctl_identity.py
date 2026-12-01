# Copyright (c) 2026 almedso GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""docctl names a document by alias or identifier, finds its sources where
the registry says (``doc_dir:``), and lists the three names of each."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import docctl  # noqa: E402

REGISTRY = """\
groups:
  - id: docs
    title: Documents
    dir: docs
documents:
  swrs:
    kind: sphinx
    group: docs
    document_id: MDR.TF.01.07.02
    doc_dir: docctl/swrs
  guide:
    kind: sphinx
    group: docs
"""

DOC_CONTROL = ".. doc_control::\n   :version: 1.0\n"


@pytest.fixture
def registry(tmp_path):
    path = tmp_path / "documents.yaml"
    path.write_text(REGISTRY)
    for folder in ("docctl/swrs", "docs/docs/guide"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "index.rst").write_text(DOC_CONTROL)
    return path


def test_a_document_is_named_by_alias_or_identifier(registry):
    data = docctl._load_registry(registry)
    assert docctl._alias_for(data, "swrs") == "swrs"
    assert docctl._alias_for(data, "MDR.TF.01.07.02") == "swrs"
    with pytest.raises(docctl.DocctlError, match=r"swrs \(MDR.TF.01.07.02\)"):
        docctl._alias_for(data, "MDR.TF.01.07.03")


def test_doc_dir_relocates_the_sources(registry):
    data = docctl._load_registry(registry)
    assert docctl._confdir_for(registry, "swrs", data) == registry.parent / "docctl" / "swrs"
    assert docctl._confdir_for(registry, "guide", data) == registry.parent / "docs" / "docs" / "guide"


def test_list(registry, capsys):
    docctl.main(["--registry", str(registry), "list"])
    assert capsys.readouterr().out == "guide\nswrs\n"


def test_list_long_names_identifier_alias_and_version(registry, capsys, monkeypatch):
    monkeypatch.setenv("VERSION", "1.0")
    docctl.main(["--registry", str(registry), "list", "--long"])
    assert capsys.readouterr().out.splitlines() == [
        "IDENTIFIER       ALIAS  VERSION",
        "MDR.TF.01.07.02  swrs   1.0",
        "guide            guide  1.0",
    ]
