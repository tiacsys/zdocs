# Copyright (c) 2026 inovex GmbH
#
# SPDX-License-Identifier: Apache-2.0

"""The PDF set: deploy/pdf holds <identifier>_<alias>_<version>.pdf per
document, linked to each other."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import docrefs  # noqa: E402

REGISTRY = """\
groups:
  - id: docs
    title: Documents
documents:
  swrs:
    title: "Requirement Specification"
    kind: sphinx
    group: docs
    document_id: MDR.TF.01.07.02
    builders: [html, latex]
  test-report:
    title: "Test Report"
    kind: sphinx
    group: docs
    builders: [html, latex]
  notes:
    title: "Notes"
    kind: sphinx
    group: docs
    builders: [html]
"""


def _registry(tmp_path, text=REGISTRY):
    path = tmp_path / "documents.yaml"
    path.write_text(text)
    return path


@pytest.mark.parametrize(
    "alias, meta, version, name",
    [
        ("swrs", {"document_id": "MDR.TF.01.07.02"}, "1.2", "MDR.TF.01.07.02_swrs_1.2.pdf"),
        (
            "swds",
            {"document_id": "MDR.TF.01.07.03"},
            "1.2-3-gabc1234",
            "MDR.TF.01.07.03_swds_1.2-3-gabc1234.pdf",
        ),
        ("test-report", {}, "v0.0-dev+ge63ae8c", "test-report_v0.0-dev+ge63ae8c.pdf"),
        ("sop-req_design", {}, "1.0-dirty", "sop-req_design_1.0-dirty.pdf"),
        # A version is the last part of the name: no "_" in it.
        ("swrs", {"document_id": "MDR.TF.01.07.02"}, "rel_1/0", "MDR.TF.01.07.02_swrs_rel1-0.pdf"),
    ],
)
def test_pdf_file_name(alias, meta, version, name):
    assert docrefs.pdf_file_name(alias, meta, version) == name


def test_the_title_is_not_part_of_the_name(tmp_path, monkeypatch):
    monkeypatch.setenv("VERSION", "1.2")
    text = REGISTRY.replace('title: "Requirement Specification"', 'title: "SW Requirements"')
    documents = docrefs._registry(_registry(tmp_path, text))["documents"]
    assert docrefs.pdf_files(documents)["swrs"] == "MDR.TF.01.07.02_swrs_1.2.pdf"


def test_only_a_document_with_a_latex_builder_is_in_the_set(tmp_path, monkeypatch):
    monkeypatch.setenv("VERSION", "1.2")
    documents = docrefs._registry(_registry(tmp_path))["documents"]
    assert docrefs.pdf_files(documents) == {
        "swrs": "MDR.TF.01.07.02_swrs_1.2.pdf",
        "test-report": "test-report_1.2.pdf",
    }


def test_two_documents_with_one_file_name_are_an_error(tmp_path):
    # "MDR_swrs" (an alias alone) and "MDR" + "swrs" (identifier and alias).
    text = REGISTRY.replace("  test-report:\n", "  MDR_swrs:\n").replace(
        "document_id: MDR.TF.01.07.02", "document_id: MDR"
    )
    with pytest.raises(ValueError, match="same PDF file name"):
        docrefs.manifest(_registry(tmp_path, text))


def test_deliver_keeps_one_version_of_a_document(tmp_path, monkeypatch):
    registry = _registry(tmp_path)
    pdf_dir = tmp_path / "deploy" / "pdf"
    pdf_dir.mkdir(parents=True)
    (pdf_dir / "MDR.TF.01.07.02_swrs_1.1.pdf").write_bytes(b"old")
    # Another document's PDFs: an alias that continues this one's name.
    (pdf_dir / "MDR.TF.01.07.02_swrs_annex_1.1.pdf").write_bytes(b"other document")
    (pdf_dir / "MDR.TF.01.07.02_swrs-annex_1.1.pdf").write_bytes(b"other document")
    latexmk_pdf = tmp_path / "swrs.pdf"
    latexmk_pdf.write_bytes(b"new")
    monkeypatch.setenv("VERSION", "1.2")
    target = docrefs.deliver_pdf("swrs", latexmk_pdf, pdf_dir, registry)
    assert target == pdf_dir / "MDR.TF.01.07.02_swrs_1.2.pdf"
    assert sorted(p.name for p in pdf_dir.iterdir()) == [
        "MDR.TF.01.07.02_swrs-annex_1.1.pdf",
        "MDR.TF.01.07.02_swrs_1.2.pdf",
        "MDR.TF.01.07.02_swrs_annex_1.1.pdf",
    ]
    docrefs.remove_pdfs("swrs", pdf_dir, registry)
    assert sorted(p.name for p in pdf_dir.iterdir()) == [
        "MDR.TF.01.07.02_swrs-annex_1.1.pdf",
        "MDR.TF.01.07.02_swrs_annex_1.1.pdf",
    ]


def test_without_a_registry_the_doc_id_names_the_pdf(tmp_path, monkeypatch):
    pdf_dir = tmp_path / "pdf"
    latexmk_pdf = tmp_path / "handbook.pdf"
    latexmk_pdf.write_bytes(b"pdf")
    monkeypatch.setenv("VERSION", "2.0")
    assert docrefs.deliver_pdf("handbook", latexmk_pdf, pdf_dir).name == "handbook_2.0.pdf"


def test_a_pdf_build_knows_the_pdfs_of_its_peers(tmp_path, monkeypatch):
    monkeypatch.setenv("VERSION", "1.2")
    monkeypatch.setenv("ZDOCS_DOC_BASE_URL", "https://docs.example.org/")
    monkeypatch.setenv("ZDOCS_DOC_BUILD_DIR", str(tmp_path))
    monkeypatch.setenv("ZDOCS_DOC_ID", "test-report")
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "test-report" / "latex"))
    refs = docrefs.load("test-report", _registry(tmp_path))
    peer = "https://docs.example.org/html/swrs"
    assert refs.pdf_peers == {peer: "MDR.TF.01.07.02_swrs_1.2.pdf"}
    assert docrefs.build_root() == tmp_path.resolve()
    assert docrefs._this_doc() == "test-report"

    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "deploy" / "html" / "test-report"))
    assert docrefs.load("test-report", _registry(tmp_path)).pdf_peers == {}
