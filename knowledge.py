"""Read source files and retain the original text and coordinates."""
import io
import re
from pypdf import PdfReader

DEFAULT_SCOPE = "只回答套餐、授权和退款问题。"
FILE_LIMIT = 10 * 1024 * 1024
TEXT_LIMIT = 60000
MATERIAL = re.compile(r"(找|发|给|搜|提供|下载).{0,12}(海报|宣传图|物料|宣传片|素材包)")
Q_PREFIX = re.compile(r"^(?:问(?:题)?|Q)\s*[:：]\s*", re.I)
A_PREFIX = re.compile(r"^(?:答(?:案)?|A)\s*[:：]\s*", re.I)


def read_pages(kind, raw):
    if len(raw) > FILE_LIMIT:
        raise ValueError("文件超过 10 MiB，请拆分后导入。")
    if kind == "pdf":
        try:
            reader = PdfReader(io.BytesIO(raw))
            if reader.is_encrypted:
                raise ValueError("请使用未加密的文字型 PDF。")
            if len(reader.pages) > 50:
                raise ValueError("PDF 超过 50 页，请拆分后导入。")
            pages = []
            count = 0
            for page in reader.pages:
                txt = page.extract_text() or ""
                count += len(txt)
                if count > TEXT_LIMIT:
                    raise ValueError("可提取文字超过 6 万字符。")
                pages.append(txt)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("无法读取 PDF，请确认文件完整且含文字。") from exc
    else:
        for codec in (
            ("utf-16",) if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "gb18030")
        ):
            try:
                pages = [raw.decode(codec)]
                break
            except UnicodeError:
                continue
        else:
            raise ValueError("TXT 编码无法读取，请另存为 UTF-8。")
    if not any(re.search(r"[\w\u3400-\u9fff]", p) for p in pages):
        raise ValueError("没有可提取的文字，请使用文字型 PDF 或粘贴原文。")
    if sum(map(len, pages)) > TEXT_LIMIT or any("\x00" in p for p in pages):
        raise ValueError("请使用 6 万字符以内的可读文字。")
    return pages


OPTION = re.compile(r"--?[a-zA-Z][\w-]*(?:[= ]<[^>]+>)?")
TABLE_SEPARATOR = re.compile(r"\s*\|\s*|\t+")


def structured_lines(lines, page, is_pdf, warnings):
    """Keep short option definitions and explicitly delimited rows together.

    A repeated header and its data row are two source lines. Record both
    coordinates and leave the cell texts untouched. Never infer missing cells.
    """
    def location(start, end):
        label = f"第 {start + 1}、{end + 1} 行"
        return f"第 {page} 页，{label}" if is_pdf else label

    def cells(text):
        value = text.strip().removeprefix("|").removesuffix("|").strip()
        return TABLE_SEPARATOR.split(value)

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if OPTION.fullmatch(line):
            j = i + 1
            while j < len(lines) and OPTION.fullmatch(lines[j].strip()):
                j += 1
            if j < len(lines) and lines[j].strip() and not Q_PREFIX.match(lines[j].strip()):
                block = "\n".join(lines[i:j + 1]).strip()
                if len(block) <= 600:
                    loc = f"第 {page} 页" if is_pdf else f"第 {i + 1}–{j + 1} 行"
                    yield i + 1, block, loc
                    i = j + 1
                    continue
        header = cells(line)
        if len(header) > 1 and all(header) and i + 1 < len(lines) and len(cells(lines[i + 1])) > 1:
            j = i + 1
            while j < len(lines) and len(values := cells(lines[j])) > 1:
                row = lines[j].strip()
                if not all(re.fullmatch(r":?-{3,}:?", v) for v in values):
                    loc = location(i, j)
                    if len(values) != len(header) or not all(values) or len(line) + len(row) >= 600:
                        warnings.append(loc + "的表格列无法可靠对应，请核对原表并按行粘贴。")
                    else:
                        yield j + 1, line + "\n" + row, loc
                j += 1
            i = j
            continue
        # Standalone integers following a flattened index/value header are
        # indistinguishable from page numbers after PDF text extraction.
        if (line.lower() in {"索引", "下标", "序号", "index"} and i + 3 < len(lines)
                and lines[i + 1].strip().lower() in {"值", "名称", "字段", "value", "name"}
                and lines[i + 2].strip().isdigit()):
            j = i + 2
            while j + 1 < len(lines) and lines[j].strip().isdigit() and lines[j + 1].strip():
                j += 2
            warnings.append(location(i, j - 1) + "之间的表格已拆成单列，无法核对下标与字段，请保留表头和行分隔符重新导入。")
            i = j
            continue
        yield i + 1, line, ""
        i += 1


def segments_from(pages, is_pdf, warnings=None):
    segments = []
    if warnings is None:
        warnings = []
    pending = title = ""
    for page, text in enumerate(pages, 1):
        lines = text.splitlines()
        last_content = max(
            (i for i, line in enumerate(lines, 1) if line.strip() and not line.strip().isdigit()),
            default=0,
        )
        for line_no, line, block_location in structured_lines(lines, page, is_pdf, warnings):
            if block_location:
                segments.append(dict(id=len(segments) + 1, quote=line, title=title, question=pending,
                                     page=page, line=line_no, location=block_location))
                pending = ""
                continue
            if not line or re.fullmatch(r"(?:第\s*)?\d+\s*页?|\d+\s*/\s*\d+", line):
                continue
            if Q_PREFIX.match(line) or line.endswith(("？", "?")):
                parts = re.split(r"\s+(?:答(?:案)?|A)\s*[:：]\s*", line, maxsplit=1)
                pending = Q_PREFIX.sub("", parts[0])
                if len(parts) == 1:
                    continue
                line = parts[1]
            if (
                line_no < last_content
                and not pending
                and len(line) <= 14
                and not re.search(
                    r"[。！？；：:，,\d]|(?:支持|允许|有效|可以|必须|禁止|需要|可用|限于|仅限|包含|免费|包邮|位于|位在|为|是|[一二三四五六七八九十两]+[天年月个])",
                    line,
                )
            ):
                title = line.lstrip("# ").strip()
                continue
            line = A_PREFIX.sub("", line)
            for sentence in re.findall(r"[^。！？；\n]{1,600}[。！？；]?", line):
                quote = sentence.strip()
                if not quote:
                    continue
                loc = f"第 {page} 页" if is_pdf else f"第 {line_no} 行"
                segments.append(
                    dict(
                        id=len(segments) + 1,
                        quote=quote,
                        title=title,
                        question=pending,
                        page=page,
                        line=line_no,
                        location=loc,
                    )
                )
            pending = ""
    return segments
