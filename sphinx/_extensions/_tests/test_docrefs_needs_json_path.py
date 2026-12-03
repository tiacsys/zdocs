# Copyright (c) 2026 inovex GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""``needs.json_path`` imports a needs.json from a file outside the deploy tree.

The use case is a document that is built elsewhere and must stay off the
published site (for example a licensed standard). A ``kind: external`` entry
names its needs.json with ``json_path``; when the file is missing, the import
is skipped and the build goes on.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import docrefs  # noqa: E402

REGISTRY = """\
base_url: "http://localhost:8000/"
groups:
  - id: reference
    title: Reference
documents:
  guide:
    kind: sphinx
    group: reference
    builders: [html]
    needs:
      source: json
  norm:
    kind: external
    group: reference
    title: A local-only standard
    remote-url: "http://localhost:8001/norm/"
    needs:
      source: json
      json_path: JSON_PATH
"""


def _write_registry(tmp_path, json_path, text=REGISTRY):
    path = tmp_path / "doc" / "documents.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.replace("JSON_PATH", json_path))
    return path


def _needs_json(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"current_version": "", "versions": {"": {"needs": {}}}}))
    return path


@pytest.fixture
def load(tmp_path, monkeypatch):
    def _load(registry, doc_id="guide"):
        # load() derives the build root from the per-target OUTPUT_DIR.
        monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "build" / "deploy" / "html" / doc_id))
        return docrefs.load(doc_id, registry=registry)

    return _load


def test_external_document_imports_the_named_needs_json(tmp_path, load):
    needs = _needs_json(tmp_path / "norm-build" / "needs.json")
    refs = load(_write_registry(tmp_path, str(needs)))
    assert refs.needs_external_needs == [
        {"json_path": str(needs), "base_url": "http://localhost:8001/norm/"}
    ]


def test_missing_needs_json_is_skipped(tmp_path, load):
    refs = load(_write_registry(tmp_path, str(tmp_path / "not-built" / "needs.json")))
    assert refs.needs_external_needs == []


def test_external_document_gets_no_other_link_maps(tmp_path, load):
    needs = _needs_json(tmp_path / "norm-build" / "needs.json")
    refs = load(_write_registry(tmp_path, str(needs)))
    assert "norm" not in refs.intersphinx_mapping
    assert "norm" not in refs.doxylink


def test_relative_path_is_resolved_against_the_registry_directory(tmp_path, load):
    needs = _needs_json(tmp_path / "norm-build" / "needs.json")
    refs = load(_write_registry(tmp_path, "../norm-build/needs.json"))
    assert [Path(e["json_path"]) for e in refs.needs_external_needs] == [needs]


def test_environment_variable_is_expanded(tmp_path, load, monkeypatch):
    needs = _needs_json(tmp_path / "norm-build" / "needs.json")
    monkeypatch.setenv("ZDOCS_TEST_NORM_DEPLOY", str(tmp_path / "norm-build"))
    refs = load(_write_registry(tmp_path, "${ZDOCS_TEST_NORM_DEPLOY}/needs.json"))
    assert [e["json_path"] for e in refs.needs_external_needs] == [str(needs)]


def test_unset_environment_variable_skips_the_import(tmp_path, load, monkeypatch):
    monkeypatch.delenv("ZDOCS_TEST_NORM_DEPLOY", raising=False)
    refs = load(_write_registry(tmp_path, "${ZDOCS_TEST_NORM_DEPLOY}/needs.json"))
    assert refs.needs_external_needs == []


def test_json_path_overrides_the_deploy_tree_of_a_sphinx_peer(tmp_path, load):
    needs = _needs_json(tmp_path / "elsewhere" / "needs.json")
    text = REGISTRY.replace(
        "  guide:\n    kind: sphinx\n    group: reference\n    builders: [html]\n"
        "    needs:\n      source: json\n",
        "  guide:\n    kind: sphinx\n    group: reference\n    builders: [html]\n"
        f"    needs:\n      source: json\n      json_path: {needs}\n",
    )
    registry = _write_registry(tmp_path, str(tmp_path / "absent.json"), text)
    refs = load(registry, doc_id="norm")
    assert [e["json_path"] for e in refs.needs_external_needs] == [str(needs)]


@pytest.mark.parametrize(
    "needs_block, message",
    [
        ("      source: json\n", "without 'json_path:'"),
        ("      source: inventory\n      json_path: x.json\n", "needs 'source: json'"),
        ("      source: json\n      json_path: ''\n", "non-empty path string"),
        ("      source: json\n      json_paht: x.json\n", "unknown key"),
        ("      source: jsn\n      json_path: x.json\n", "not one of"),
    ],
)
def test_invalid_needs_block_is_a_configure_time_error(tmp_path, needs_block, message):
    text = REGISTRY.replace("      source: json\n      json_path: JSON_PATH\n", needs_block)
    registry = _write_registry(tmp_path, "", text)
    with pytest.raises(ValueError, match=message):
        docrefs.tagfiles("guide", tmp_path / "deploy", registry=registry)
