import contextlib
import html
import json
import re
import sys
from collections import Counter
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("local-ocr")

IMG_EXT = {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp"}
ENGINES = ("auto", "markitdown", "docling", "tesseract", "pymupdf")
REPEAT_MIN = 10  # dòng văn bản lặp từ ngần này lần trở lên coi là tiêu đề/chân trang


def _check(path: str) -> Path:
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise ValueError(f"Không tìm thấy file: {p}")
    return p


def _quiet():
    # stdout là kênh giao thức của MCP: mọi thứ thư viện in ra phải chuyển sang stderr
    return contextlib.redirect_stdout(sys.stderr)


def _pdf_has_text(p: Path) -> bool:
    """True nếu PDF có text chọn được (không phải bản scan)."""
    import pymupdf
    with pymupdf.open(str(p)) as doc:
        pages = len(doc)
        chars = sum(len(page.get_text().strip()) for page in doc)
    return pages > 0 and chars / pages >= 100


def _clean_pymupdf(md: str) -> str:
    """Làm sạch đầu ra của PyMuPDF4LLM."""
    md = md.replace("-<br>", "-")                  # từ bị ngắt dòng: giữ gạch nối, bỏ <br>
    md = re.sub(r"\s*<br\s*/?>\s*", " ", md)        # <br> còn lại -> khoảng trắng
    md = re.sub(r"</?u>", "", md)                   # thẻ gạch chân
    md = re.sub(r"(?<=\w)\*{5,}(?=\w)", "* ", md)   # chuỗi * thừa giữa hai từ

    # Xóa tiêu đề/chân trang lặp lại. Bỏ qua dòng bảng, heading, danh sách.
    lines = md.split("\n")
    counts = Counter(l.strip() for l in lines if l.strip())
    skip = ("|", "#", "-", "*", "<!--", "```")
    kept = []
    for l in lines:
        s = l.strip()
        if (counts.get(s, 0) >= REPEAT_MIN and 8 <= len(s) < 150
                and not s.startswith(skip)):
            continue
        kept.append(l)
    md = "\n".join(kept)
    return re.sub(r"\n{3,}", "\n\n", md)            # gộp dòng trống thừa


def _markitdown(p: Path) -> str:
    from markitdown import MarkItDown
    return MarkItDown().convert(str(p)).text_content


def _docling(p: Path) -> str:
    from docling.document_converter import DocumentConverter
    md = DocumentConverter().convert(str(p)).document.export_to_markdown()
    return html.unescape(md)                        # &gt; -> >


def _tesseract(p: Path) -> str:
    import pytesseract
    from PIL import Image
    return pytesseract.image_to_string(Image.open(p), lang="vie+eng")


def _pymupdf(p: Path) -> str:
    import pymupdf4llm
    # use_ocr=False: PDF scan sẽ do Docling xử lý (ở chế độ auto)
    return _clean_pymupdf(pymupdf4llm.to_markdown(str(p), use_ocr=False))


_RUN = {
    "markitdown": _markitdown,
    "docling": _docling,
    "tesseract": _tesseract,
    "pymupdf": _pymupdf,
}


def _pick_engine(p: Path) -> str:
    ext = p.suffix.lower()
    if ext in IMG_EXT:
        return "tesseract"
    if ext == ".pdf":
        return "pymupdf" if _pdf_has_text(p) else "docling"
    return "markitdown"


@mcp.tool()
def convert_to_markdown(path: str, engine: str = "auto") -> str:
    """Chuyển file (pdf, docx, pptx, xlsx, html, ảnh...) sang Markdown.
    engine: auto | markitdown | docling | tesseract | pymupdf.
    auto: ảnh -> tesseract; PDF có text -> pymupdf (nhanh, đã làm sạch);
    PDF scan -> docling; còn lại -> markitdown."""
    if engine not in ENGINES:
        raise ValueError(f"engine không hợp lệ: {engine}. Chọn một trong {ENGINES}")
    p = _check(path)
    if engine == "auto":
        engine = _pick_engine(p)
    with _quiet():
        return _RUN[engine](p)


@mcp.tool()
def convert_to_json(path: str) -> str:
    """Chuyển file sang JSON có cấu trúc (heading, đoạn, bảng) bằng Docling."""
    from docling.document_converter import DocumentConverter
    p = _check(path)
    with _quiet():
        doc = DocumentConverter().convert(str(p)).document
        return json.dumps(doc.export_to_dict(), ensure_ascii=False)


@mcp.tool()
def save_markdown(path: str, output_dir: str = "", engine: str = "auto") -> str:
    """Chuyển file sang Markdown và lưu thành file .md cạnh file gốc
    (hoặc vào output_dir). Trả về đường dẫn file .md. Nên dùng cho tài liệu dài."""
    p = _check(path)
    md = convert_to_markdown(str(p), engine)
    folder = Path(output_dir).expanduser() if output_dir else p.parent
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{p.stem}.md"
    out.write_text(md, encoding="utf-8")
    return str(out)


@mcp.tool()
def which_engine(path: str) -> str:
    """Cho biết chế độ auto sẽ chọn engine nào cho file này (không chuyển đổi)."""
    return _pick_engine(_check(path))


if __name__ == "__main__":
    mcp.run()
