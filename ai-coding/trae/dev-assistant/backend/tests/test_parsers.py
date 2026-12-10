from pathlib import Path

from app.core.config import get_settings
from app.services import parsers


def test_extract_markdown_preserves_headings(tmp_path):
    path = tmp_path / "doc.md"
    path.write_text("# Title\n\nintro\n\n## Section\n\ncontent", encoding="utf-8")
    text = parsers.extract_text(str(path), "md")
    assert "# Title" in text
    assert "## Section" in text


def test_extract_txt(tmp_path):
    path = tmp_path / "doc.txt"
    path.write_text("plain text", encoding="utf-8")
    assert parsers.extract_text(str(path), "txt") == "plain text"


def test_extract_docx(tmp_path):
    from docx import Document

    path = tmp_path / "doc.docx"
    document = Document()
    document.add_paragraph("hello docx")
    document.save(path)
    assert "hello docx" in parsers.extract_text(str(path), "docx")


def test_extract_xlsx(tmp_path):
    from openpyxl import Workbook

    path = tmp_path / "doc.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Users"
    sheet.append(["name", "role"])
    sheet.append(["alice", "admin"])
    workbook.save(path)
    text = parsers.extract_text(str(path), "xlsx")
    assert "Users" in text
    assert "alice" in text


def test_extract_pdf_returns_text(tmp_path):
    from pypdf import PdfWriter

    path = tmp_path / "doc.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    with path.open("wb") as file:
        writer.write(file)
    assert isinstance(parsers.extract_text(str(path), "pdf"), str)


def test_markdown_chunks_include_heading_path():
    settings = get_settings()
    chunks = parsers.chunk_text("# Title\n\nsection content", "md", settings)
    assert any("Title" in chunk and "section content" in chunk for chunk in chunks)
