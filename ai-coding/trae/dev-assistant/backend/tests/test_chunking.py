from app.core.config import ParserSettings, get_settings
from app.services import parsers


def make_settings(size: int, overlap: int):
    return get_settings().model_copy(
        update={"parser": ParserSettings(chunk_size=size, chunk_overlap=overlap)}
    )


def test_paragraph_chunks_respect_size():
    paragraph = "A" * 100
    text = "\n\n".join([paragraph] * 10)

    chunks = parsers.chunk_text(text, "txt", make_settings(250, 50))

    assert len(chunks) > 1
    assert all(len(chunk) <= 250 for chunk in chunks)


def test_paragraph_kept_together_when_fits():
    first = "A" * 80
    second = "B" * 80

    chunks = parsers.chunk_text(f"{first}\n\n{second}", "txt", make_settings(300, 0))

    assert len(chunks) == 1
    assert first in chunks[0]
    assert second in chunks[0]


def test_oversized_paragraph_slides_with_overlap():
    text = "X" * 600

    chunks = parsers.chunk_text(text, "txt", make_settings(200, 50))

    assert len(chunks) == 4
    assert all(len(chunk) <= 200 for chunk in chunks)


def test_xlsx_chunks_split_by_sheet(tmp_path):
    from openpyxl import Workbook

    workbook = Workbook()
    users = workbook.active
    users.title = "Users"
    users.append(["name", "role"])
    users.append(["alice", "admin"])
    orders = workbook.create_sheet("Orders")
    orders.append(["id", "amount"])
    orders.append([1, 100])
    path = tmp_path / "data.xlsx"
    workbook.save(path)

    text = parsers.extract_text(str(path), "xlsx")
    chunks = parsers.chunk_text(text, "xlsx", make_settings(1000, 0))

    assert len(chunks) == 2
    assert "Users" in chunks[0] and "alice" in chunks[0]
    assert "Orders" in chunks[1] and "alice" not in chunks[1]


def test_markdown_keeps_heading_path_and_size():
    body = "content " * 60
    text = f"# Title\n\n## Section\n\n{body}"

    chunks = parsers.chunk_text(text, "md", make_settings(300, 50))

    assert chunks
    assert all(len(chunk) <= 300 for chunk in chunks)
    assert any("Title > Section" in chunk for chunk in chunks)
