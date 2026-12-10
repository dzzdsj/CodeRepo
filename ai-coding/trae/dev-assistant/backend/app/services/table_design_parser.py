import re
from dataclasses import dataclass, field


@dataclass
class TableField:
    name: str
    type: str = ""
    comment: str = ""


@dataclass
class TableDesign:
    name: str
    fields: list[TableField] = field(default_factory=list)
    comment: str | None = None


CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"\[]?(?P<name>[\w.]+)[`\"\]]?\s*"
    r"\((?P<body>.*?)\)\s*(?:ENGINE\b[^;]*)?(?:;|$)",
    re.IGNORECASE | re.DOTALL,
)
TABLE_COMMENT_RE = re.compile(r"COMMENT\s*=\s*'([^']*)'", re.IGNORECASE)
FIELD_RE = re.compile(
    r"^[`\"\[]?(?P<name>[A-Za-z_][\w$]*)[`\"\]]?\s+"
    r"(?P<type>[A-Za-z]+(?:\s*\([^)]*\))?(?:\s+UNSIGNED)?)",
    re.IGNORECASE,
)
INLINE_COMMENT_RE = re.compile(r"--\s*(?P<comment>.+)$")
COLUMN_COMMENT_RE = re.compile(r"COMMENT\s+'([^']*)'", re.IGNORECASE)
CONSTRAINT_KEYWORDS = (
    "PRIMARY KEY",
    "UNIQUE KEY",
    "UNIQUE INDEX",
    "FULLTEXT KEY",
    "FOREIGN KEY",
    "CONSTRAINT",
    "KEY ",
    "INDEX ",
    "CHECK ",
)

HEADING_RE = re.compile(r"(?m)^(?P<level>#{2,6})\s+(?P<title>.+?)\s*$")
TABLE_ROW_RE = re.compile(r"^\s*\|(?P<cells>.+)\|\s*$")
SEPARATOR_CELL_RE = re.compile(r"^:?-{2,}:?$")
FIELD_KEYS = ("字段", "字段名", "列名", "列", "name")
TYPE_KEYS = ("类型", "数据类型", "type")
COMMENT_KEYS = ("说明", "注释", "备注", "描述", "comment")


def _preceding_comment(text: str, position: int) -> str | None:
    prefix = text[:position].rstrip()
    if not prefix:
        return None
    last_line = prefix.splitlines()[-1].strip()
    if not last_line.startswith("--") or "=" in last_line:
        return None
    comment = last_line.lstrip("-").strip()
    return comment or None


def _field_comment(line: str) -> str:
    column_comment = COLUMN_COMMENT_RE.search(line)
    if column_comment:
        return column_comment.group(1).strip()
    inline = INLINE_COMMENT_RE.search(line)
    if inline:
        return inline.group("comment").strip()
    return ""


def _parse_sql_tables(text: str) -> list[TableDesign]:
    tables: list[TableDesign] = []
    for match in CREATE_TABLE_RE.finditer(text):
        name = match.group("name").split(".")[-1]
        body = match.group("body")

        comment: str | None = None
        table_comment = TABLE_COMMENT_RE.search(match.group(0))
        if table_comment:
            comment = table_comment.group(1).strip() or None
        if comment is None:
            comment = _preceding_comment(text, match.start())

        fields: list[TableField] = []
        for raw_line in body.splitlines():
            line = raw_line.strip().rstrip(",").strip()
            if not line or line.startswith("--"):
                continue
            if line.upper().startswith(CONSTRAINT_KEYWORDS):
                continue
            field_match = FIELD_RE.match(line)
            if field_match is None:
                continue
            fields.append(
                TableField(
                    name=field_match.group("name"),
                    type=field_match.group("type").strip(),
                    comment=_field_comment(line),
                )
            )

        if fields:
            tables.append(TableDesign(name=name, fields=fields, comment=comment))
    return tables


def _split_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _find_index(header: list[str], keys: tuple[str, ...]) -> int | None:
    lowered = [cell.lower() for cell in header]
    for index, cell in enumerate(lowered):
        if any(key in cell for key in keys):
            return index
    return None


def _clean_table_name(title: str) -> str:
    cleaned = title.replace("`", "").strip()
    cleaned = re.sub(r"^表\s*[:：]?\s*", "", cleaned)
    cleaned = re.sub(r"[（(].*?[)）]", "", cleaned).strip()
    ascii_match = re.match(r"[A-Za-z_][\w$]*", cleaned)
    if ascii_match:
        return ascii_match.group(0)
    return cleaned or title.strip()


def _parse_markdown_section(title: str, section: str) -> list[TableDesign]:
    tables: list[TableDesign] = []
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in section.splitlines():
        if TABLE_ROW_RE.match(line):
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)

    for block in blocks:
        header = _split_cells(block[0])
        field_idx = _find_index(header, FIELD_KEYS)
        if field_idx is None:
            continue
        type_idx = _find_index(header, TYPE_KEYS)
        comment_idx = _find_index(header, COMMENT_KEYS)
        if type_idx is None and comment_idx is None:
            continue

        data_rows = block[1:]
        if data_rows and all(SEPARATOR_CELL_RE.match(cell) for cell in _split_cells(data_rows[0])):
            data_rows = data_rows[1:]

        fields: list[TableField] = []
        for row in data_rows:
            cells = _split_cells(row)
            if len(cells) <= field_idx:
                continue
            name = cells[field_idx].strip("` ")
            if not name:
                continue
            fields.append(
                TableField(
                    name=name,
                    type=cells[type_idx] if type_idx is not None and type_idx < len(cells) else "",
                    comment=(
                        cells[comment_idx]
                        if comment_idx is not None and comment_idx < len(cells)
                        else ""
                    ),
                )
            )

        if fields:
            tables.append(TableDesign(name=_clean_table_name(title), fields=fields))
    return tables


def _parse_markdown_tables(text: str) -> list[TableDesign]:
    headings = list(HEADING_RE.finditer(text))
    tables: list[TableDesign] = []
    for index, heading in enumerate(headings):
        start = heading.end()
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        tables.extend(_parse_markdown_section(heading.group("title"), text[start:end]))
    return tables


def parse_tables(text: str) -> list[TableDesign]:
    tables = _parse_sql_tables(text)
    seen = {table.name for table in tables}
    for table in _parse_markdown_tables(text):
        if table.name not in seen:
            tables.append(table)
            seen.add(table.name)
    return tables


def render_table(table: TableDesign) -> str:
    lines = [f"表名：{table.name}"]
    if table.comment:
        lines.append(f"表注释：{table.comment}")
    lines.append(f"字段数：{len(table.fields)}")
    lines.append("字段：")
    for item in table.fields:
        type_part = f"（{item.type}）" if item.type else ""
        comment_part = f"：{item.comment}" if item.comment else ""
        lines.append(f"- {item.name}{type_part}{comment_part}")
    return "\n".join(lines)
