import re
from pathlib import Path

from app.core.config import Settings


def _read_text(file_path: str) -> str:
    return Path(file_path).read_text(encoding="utf-8", errors="replace")


def extract_markdown(file_path: str) -> str:
    return _read_text(file_path)


def extract_text_plain(file_path: str) -> str:
    return _read_text(file_path)


def extract_pdf(file_path: str) -> str:
    from pypdf import PdfReader

    reader = PdfReader(file_path)
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(page for page in pages if page).strip()


def extract_docx(file_path: str) -> str:
    from docx import Document

    document = Document(file_path)
    paragraphs = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    return "\n".join(paragraphs).strip()


def extract_xlsx(file_path: str) -> str:
    from openpyxl import load_workbook

    workbook = load_workbook(file_path, data_only=True, read_only=True)
    sheets = []
    for worksheet in workbook.worksheets:
        rows = []
        for row in worksheet.iter_rows(values_only=True):
            cells = [str(cell) for cell in row if cell is not None]
            if cells:
                rows.append("\t".join(cells))
        if rows:
            sheets.append(f"# Sheet: {worksheet.title}\n" + "\n".join(rows))
    workbook.close()
    return "\n\n".join(sheets).strip()


PARSERS = {
    "md": extract_markdown,
    "markdown": extract_markdown,
    "txt": extract_text_plain,
    "pdf": extract_pdf,
    "docx": extract_docx,
    "xlsx": extract_xlsx,
    "json": extract_text_plain,
    "yaml": extract_text_plain,
    "yml": extract_text_plain,
}


def extract_text(file_path: str, file_type: str) -> str:
    parser = PARSERS.get(file_type.lower())
    if parser is None:
        raise ValueError(f"不支持的文件类型: {file_type}")
    return parser(file_path)


def _slide_chunks(text: str, chunk_size: int, overlap: int) -> list[str]:
    if chunk_size <= 0:
        return [text] if text.strip() else []
    if len(text) <= chunk_size:
        return [text] if text.strip() else []
    step = max(chunk_size - overlap, 1)
    chunks = []
    start = 0
    while start < len(text):
        chunk = text[start : start + chunk_size].strip()
        if chunk:
            chunks.append(chunk)
        start += step
    return chunks


def chunk_plain_text(text: str, settings: Settings) -> list[str]:
    return _slide_chunks(text.strip(), settings.parser.chunk_size, settings.parser.chunk_overlap)


def chunk_markdown(text: str, settings: Settings) -> list[str]:
    lines = text.splitlines()
    heading_stack: list[str] = []
    current: list[str] = []
    sections: list[tuple[str, str]] = []

    def flush() -> None:
        if current:
            heading_path = " > ".join(heading_stack)
            sections.append((heading_path, "\n".join(current).strip()))

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            flush()
            current = [line]
            level = len(stripped) - len(stripped.lstrip("#"))
            title = stripped.lstrip("#").strip()
            heading_stack = heading_stack[: max(level - 1, 0)] + [title]
        else:
            current.append(line)
    flush()

    chunks = []
    for heading_path, content in sections:
        block = f"{heading_path}\n{content}".strip() if heading_path else content
        chunks.extend(_slide_chunks(block, settings.parser.chunk_size, settings.parser.chunk_overlap))
    return chunks


def chunk_text(text: str, file_type: str, settings: Settings) -> list[str]:
    size = settings.parser.chunk_size
    overlap = settings.parser.chunk_overlap
    lowered = file_type.lower()
    if lowered in {"md", "markdown"}:
        return chunk_markdown(text, settings)
    if lowered == "xlsx":
        return chunk_sheets(text, size, overlap)
    if lowered in {"pdf", "docx", "txt", "json", "yaml", "yml"}:
        return chunk_paragraphs(text, size, overlap)
    return chunk_plain_text(text, settings)


def chunk_paragraphs(text: str, chunk_size: int, overlap: int) -> list[str]:
    """按空行段落聚合切片，尽量不截断段落；超长段落退回滑动窗口。"""
    if chunk_size <= 0:
        return [text.strip()] if text.strip() else []

    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        if len(paragraph) > chunk_size:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_slide_chunks(paragraph, chunk_size, overlap))
            continue

        candidate = f"{current}\n\n{paragraph}" if current else paragraph
        if len(candidate) <= chunk_size:
            current = candidate
            continue

        chunks.append(current)
        tail = current[-overlap:] if overlap > 0 else ""
        current = f"{tail}\n\n{paragraph}" if tail else paragraph
        if len(current) > chunk_size:
            chunks.extend(_slide_chunks(current, chunk_size, overlap))
            current = ""

    if current:
        chunks.append(current)
    return chunks


SHEET_MARKER = "# Sheet: "


def chunk_sheets(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Excel 按 sheet 切分，块内保留 sheet 标题与表头行。"""
    parts = re.split(r"(?m)^# Sheet: ", text)
    chunks: list[str] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if not part.startswith(SHEET_MARKER):
            part = f"{SHEET_MARKER}{part}"
        chunks.extend(chunk_paragraphs(part, chunk_size, overlap))
    return chunks
