# Copyright (c) 2026 almedso GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""Drop-in documents (``scan: true`` groups, ``document.yaml``) and the
``registry-list`` directive."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import docrefs  # noqa: E402
import registry_list  # noqa: E402

REGISTRY = """\
docs_root: "."
groups:
  - id: sops
    title: SOPs
    dir: sop
  - id: tool-validation
    title: "Records: Tool Validations"
    dir: records/tool-validation
    scan: true
    mode: always_keep
    defaults:
      kind: sphinx
      builders: [html, latex]
      prefix: "{alias}"
      path: "{alias}/html"
  - id: release-notes
    title: "Records: Release Notes"
    dir: records/release-notes
    scan: true
    order: desc
    mode: always_keep
documents:
  sop-a:
    title: SOP A
    group: sops
  tval-root:
    title: "Tool Validation: root"
    group: tool-validation
    doc_dir: records/tool-validation/tval-root
"""


def _dropin(root, group_dir, alias, text):
    folder = root / group_dir / alias
    folder.mkdir(parents=True, exist_ok=True)
    if text is not None:
        (folder / "document.yaml").write_text(text)
    return folder


@pytest.fixture
def registry(tmp_path):
    path = tmp_path / "documents.yaml"
    path.write_text(REGISTRY)
    _dropin(tmp_path, "records/tool-validation", "tval-west",
            'title: "Tool Validation: west"\ndocument_id: MDR.TF.00.07.08.WEST\n')
    _dropin(tmp_path, "records/tool-validation", "tval-cmake",
            'title: "Tool Validation: CMake"\ndocument_id: MDR.TF.00.07.08.CMAKE\n'
            "builders: [html]\n")
    _dropin(tmp_path, "records/release-notes", "rn-v0100", 'title: "Release Notes 1.0"\n')
    _dropin(tmp_path, "records/release-notes", "rn-v0102", 'title: "Release Notes 1.2"\n')
    return path


def test_a_dropin_becomes_a_document_with_its_group_folder_and_defaults(registry):
    docs = docrefs.registry_data(registry)["documents"]
    west = docs["tval-west"]
    assert west["group"] == "tool-validation"
    assert west["doc_dir"] == "records/tool-validation/tval-west"
    assert west["document_id"] == "MDR.TF.00.07.08.WEST"
    assert west["prefix"] == "tval-west" and west["path"] == "tval-west/html"
    assert west["builders"] == ["html", "latex"]
    # The drop-in's own fields win over the group's defaults.
    assert docs["tval-cmake"]["builders"] == ["html"]


def test_dropins_follow_the_registry_entries_in_folder_name_order(registry):
    docs = list(docrefs.registry_data(registry)["documents"])
    assert docs == ["sop-a", "tval-root", "tval-cmake", "tval-west", "rn-v0100", "rn-v0102"]


def test_a_group_with_order_desc_lists_its_documents_newest_first(registry):
    data = docrefs.registry_data(registry)
    groups = {g["id"]: g for g in docrefs.grouped_links("sop-a", data, lambda i, m: i)}
    assert [link["label"] for link in groups["release-notes"]["links"]] == [
        "Release Notes 1.2", "Release Notes 1.0",
    ]


def test_hidden_folders_and_folders_without_dropin_are_not_documents(registry, tmp_path):
    _dropin(tmp_path, "records/tool-validation", ".git-like", 'title: "x"\n')
    _dropin(tmp_path, "records/tool-validation", "_template", 'title: "x"\n')
    pending = _dropin(tmp_path, "records/tool-validation", "tval-ninja", None)
    docs = docrefs.registry_data(registry)["documents"]
    assert not {".git-like", "_template", "tval-ninja"} & set(docs)
    files, dirs, unregistered = docrefs.scan_sources(registry)
    assert unregistered == [pending]
    assert registry in files and tmp_path / "records/tool-validation/tval-west/document.yaml" in files
    assert tmp_path / "records/release-notes" in dirs


@pytest.mark.parametrize("text, message", [
    ("title: x\ngroup: sops\n", "implied"),
    ("title: x\ndoc_dir: elsewhere\n", "implied"),
    ("documents:\n  a: {}\n", "whole registry"),
    ("- a\n- b\n", "mapping"),
])
def test_a_dropin_that_names_what_is_implied_or_is_malformed_is_rejected(
        registry, tmp_path, text, message):
    _dropin(tmp_path, "records/tool-validation", "tval-bad", text)
    with pytest.raises(ValueError, match=message):
        docrefs.registry_data(registry)


def test_a_document_registered_twice_is_rejected(registry, tmp_path):
    _dropin(tmp_path, "records/tool-validation", "tval-root", 'title: "again"\n')
    with pytest.raises(ValueError, match="registered twice"):
        docrefs.registry_data(registry)


def test_two_dropins_with_one_identifier_are_rejected(registry, tmp_path):
    _dropin(tmp_path, "records/tool-validation", "tval-west2",
            'title: "west again"\ndocument_id: MDR.TF.00.07.08.WEST\n')
    with pytest.raises(ValueError, match="same document identifier"):
        docrefs.registry_data(registry)


@pytest.mark.parametrize("change, message", [
    (("    scan: true\n    mode: always_keep\n    defaults:", "    scan: yes please\n    mode: always_keep\n    defaults:"), "not a boolean"),
    (("    dir: records/release-notes\n", ""), "no 'dir:'"),
    (("    order: desc\n", "    order: newest\n"), "order"),
])
def test_bad_group_settings_are_rejected(tmp_path, change, message):
    path = tmp_path / "documents.yaml"
    path.write_text(REGISTRY.replace(*change))
    with pytest.raises(ValueError, match=message):
        docrefs.registry_data(path)


def test_a_registry_without_scan_groups_is_read_as_before(tmp_path):
    path = tmp_path / "documents.yaml"
    path.write_text("groups:\n  - id: g\n    title: G\ndocuments:\n  a:\n    group: g\n")
    assert list(docrefs.registry_data(path)["documents"]) == ["a"]


# -- registry-list --------------------------------------------------------------

_CONF = """\
import sys
sys.path.insert(0, {ext!r})
extensions = ["registry_list"]
zdocs_registry_lists = {lists!r}
"""

_LISTS = {
    "tool-validation": {
        "title": "Records: Tool Validations",
        "documents": [
            {"alias": "tval-cmake", "identifier": "MDR.TF.00.07.08.CMAKE",
             "title": "Tool Validation: CMake", "href": "../tval-cmake/html/index.html",
             "this": False},
            {"alias": "sop-a", "identifier": "sop-a", "title": "SOP A", "href": "",
             "this": True},
        ],
    },
    "empty": {"title": "Empty", "documents": []},
}


def _build(make_app, tmp_path, rst, builder="html"):
    src = tmp_path / "doc"
    (src / "sub").mkdir(parents=True)
    (src / "conf.py").write_text(_CONF.format(
        ext=str(Path(registry_list.__file__).parent), lists=_LISTS))
    (src / "index.rst").write_text("Index\n#####\n\n" + rst + "\n\n.. toctree::\n\n   sub/page\n")
    (src / "sub" / "page.rst").write_text("Page\n####\n\n" + rst + "\n")
    app = make_app(builder, srcdir=src)
    app.build()
    return app


def test_the_directive_renders_the_group_as_a_linked_table(make_app, tmp_path):
    app = _build(make_app, tmp_path, ".. registry-list:: tool-validation")
    html = (Path(app.outdir) / "index.html").read_text()
    assert 'href="../tval-cmake/html/index.html"' in html
    assert "MDR.TF.00.07.08.CMAKE" in html and "Tool Validation: CMake" in html
    # The current document is listed, without a link to itself.
    assert "SOP A" in html
    # A page one folder down gets one more ../ in front.
    sub = (Path(app.outdir) / "sub" / "page.html").read_text()
    assert 'href="../../tval-cmake/html/index.html"' in sub
    assert "WARNING" not in app._warning.getvalue(), app._warning.getvalue()


def test_columns_choose_and_order_the_table(make_app, tmp_path):
    app = _build(make_app, tmp_path,
                 ".. registry-list:: tool-validation\n   :columns: alias, title")
    html = (Path(app.outdir) / "index.html").read_text()
    assert "tval-cmake" in html and "MDR.TF.00.07.08.CMAKE" not in html


def test_an_empty_group_renders_the_empty_text(make_app, tmp_path):
    app = _build(make_app, tmp_path,
                 ".. registry-list:: empty\n   :empty-text: Nothing validated yet.")
    assert "Nothing validated yet." in (Path(app.outdir) / "index.html").read_text()


def test_an_unknown_group_warns(make_app, tmp_path):
    app = _build(make_app, tmp_path, ".. registry-list:: nope")
    assert "'nope' is not a group" in app._warning.getvalue()


def test_in_latex_the_titles_are_plain_text(make_app, tmp_path):
    app = _build(make_app, tmp_path, ".. registry-list:: tool-validation", builder="latex")
    tex = next(Path(app.outdir).glob("*.tex")).read_text()
    assert "Tool Validation: CMake" in tex
    assert "tval-cmake/html/index.html" not in tex


def test_a_folder_registered_in_documents_yaml_is_not_a_missing_dropin(registry, tmp_path):
    # tval-root is an entry of documents.yaml in the scan group, with no drop-in.
    _dropin(tmp_path, "records/tool-validation", "tval-root", None)
    docs = docrefs.registry_data(registry)["documents"]
    assert "tval-root" in docs
    _, _, unregistered = docrefs.scan_sources(registry)
    assert unregistered == []
