# Copyright (c) 2026 inovex GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""zdocs_conf: the stylesheets of ZDOCS_SPHINX_EXTRA_CSS, for every document."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # sphinx/
import zdocs_conf  # noqa: E402


def _configure(tmp_path, monkeypatch, extra_css=None, **kwargs):
    monkeypatch.setenv("VERSION", "1.2")
    for name in ("ZDOCS_REGISTRY", "ZDOCS_PROJECT_BASE", "LATEX_DOC", "ZDOCS_SPHINX_EXTRA_CSS"):
        monkeypatch.delenv(name, raising=False)
    if extra_css is not None:
        monkeypatch.setenv("ZDOCS_SPHINX_EXTRA_CSS", extra_css)
    doc_dir = tmp_path / "handbook"
    doc_dir.mkdir()
    namespace = {}
    zdocs_conf.configure(namespace, doc_dir, **kwargs)
    return namespace


def test_without_extra_stylesheets(tmp_path, monkeypatch):
    namespace = _configure(tmp_path, monkeypatch)
    assert namespace["html_css_files"] == ["zdocs-sphinx.css", "zdocs-needs.css"]


def test_the_extra_stylesheets_come_last(tmp_path, monkeypatch):
    docset = tmp_path / "docset"
    docset.mkdir()
    (docset / "roles.css").write_text("")
    (docset / "brand.css").write_text("")
    own = tmp_path / "own"
    namespace = _configure(tmp_path, monkeypatch, extra_css=f"{docset / 'roles.css'}|{docset / 'brand.css'}",
                           static_path=[own], css_files=["own.css"])
    # After the engine's and the document's own stylesheets, in their order.
    assert namespace["html_css_files"] == ["zdocs-sphinx.css", "zdocs-needs.css", "own.css", "roles.css", "brand.css"]
    # Each folder once.
    assert namespace["html_static_path"][1:] == [str(own), str(docset)]


def test_a_missing_extra_stylesheet_fails(tmp_path, monkeypatch):
    with pytest.raises(FileNotFoundError, match="ZDOCS_SPHINX_EXTRA_CSS: no file"):
        _configure(tmp_path, monkeypatch, extra_css=str(tmp_path / "missing.css"))
