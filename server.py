import contextlib
import html
import importlib.util
import json
import re
import sys
import tempfile
from collections import Counter
from itertools import groupby
from pathlib import Path

import scan
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("local-ocr")

IMG_EXT = {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp"}
ENGINES = ("auto", "markitdown", "vision", "vietocr", "docling", "tesseract",
           "pymupdf")
REPEAT_MIN = 10  # dòng văn bản lặp từ ngần này lần trở lên coi là tiêu đề/chân trang


def _check(path: str) -> Path:
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise ValueError(f"Không tìm thấy file: {p}")
    return p


def _tmp():
    # Windows không cho xóa file còn đang mở: khi đó để hệ thống dọn sau, đừng báo lỗi
    return tempfile.TemporaryDirectory(ignore_cleanup_errors=True)


def _quiet():
    # stdout là kênh giao thức của MCP: mọi thứ thư viện in ra phải chuyển sang stderr
    return contextlib.redirect_stdout(sys.stderr)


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


def _converter(ocr_options):
    """Docling dựng bố cục (heading, bảng); ocr_options quyết định ai đọc chữ."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import (
        DocumentConverter, ImageFormatOption, PdfFormatOption)
    opts = PdfPipelineOptions(do_ocr=True, ocr_options=ocr_options,
                              generate_parsed_pages=True)   # giữ chữ + tọa độ để đối chiếu
    return DocumentConverter(format_options={
        InputFormat.PDF: PdfFormatOption(pipeline_options=opts),
        InputFormat.IMAGE: ImageFormatOption(pipeline_options=opts),
    })


def _ocr_options(engine: str, full_page: bool = True):
    from docling.datamodel.pipeline_options import OcrMacOptions, OcrMode, RapidOcrOptions
    if engine == "docling":
        # Ghim RapidOCR: nếu để tự chọn, Docling sẽ chuyển sang ocrmac khi có gói này.
        # Bộ ký tự của RapidOCR thiếu nhiều chữ Việt có dấu, không dùng cho tiếng Việt.
        return RapidOcrOptions()
    if engine == "vietocr":
        import viet
        viet.register()
        return viet.VietOcrOptions(mode=OcrMode.FULL_PAGE if full_page else OcrMode.DEFAULT)
    # Phải nêu rõ tiếng Việt: để trống thì Vision không ưu tiên vi-VT.
    return OcrMacOptions(lang=["iso:vi", "iso:en"],
                         mode=OcrMode.FULL_PAGE if full_page else OcrMode.DEFAULT)


def _has_vision() -> bool:
    return sys.platform == "darwin" and importlib.util.find_spec("ocrmac") is not None


def _has_vietocr() -> bool:
    return importlib.util.find_spec("vietocr") is not None


def _scan_engine() -> str:
    """Apple Vision chỉ có trên Mac; máy khác dùng VietOCR."""
    if _has_vision():
        return "vision"
    return "vietocr" if _has_vietocr() else "docling"


def _scan(p: Path, engine: str, pages: list[int] | None = None, check: bool = False,
          conv=None):
    """OCR ảnh/PDF scan: xoay đúng hướng, Docling dựng bố cục, engine đọc chữ.
    Trả về (markdown, chỗ lệch, tỷ lệ khớp từng trang)."""
    conv = conv or _converter(_ocr_options(engine))
    if p.suffix.lower() not in IMG_EXT | {".pdf"}:     # docx, html...: không phải bản scan
        return html.unescape(conv.convert(str(p)).document.export_to_markdown()), [], {}
    with _tmp() as tmp:
        src, pngs = scan.upright(p, Path(tmp), pages)
        if engine == "vietocr":
            import viet
            viet.doubts.clear()
        res = conv.convert(str(src))
        md = html.unescape(res.document.export_to_markdown())     # &gt; -> >
        if not check:
            return md, [], {}
        nos = [n + 1 for n in pages] if pages is not None else list(range(1, len(pngs) + 1))
        logic = scan.lab_issues(res.document.tables, nos)
        read = []
        for pg in res.pages:
            boxes = [(c.text, c.rect.to_bounding_box())
                     for c in (pg.parsed_page.textline_cells if pg.parsed_page else [])]
            read.append(([(t, b.l, b.t, b.r, b.b) for t, b in boxes],
                         (pg.size.width, pg.size.height)))
        if engine == "vietocr":
            logic += scan.symbol_issues(viet.doubts, read, nos)
        if not (engine in ("vision", "vietocr") and scan.has_tesseract()):
            return md, logic, {}
        issues, rate = scan.compare(read, pngs, nos, md)
        return md, logic + issues, rate


def _pdf_auto(p: Path, check: bool = False):
    """PDF: trang có chữ -> PyMuPDF4LLM, trang scan -> OCR, ghép đúng thứ tự."""
    import pymupdf4llm
    parts, issues, rate, conv = [], [], {}, None
    for is_scan, run in groupby(enumerate(scan.scan_pages(p)), key=lambda x: x[1]):
        pages = [i for i, _ in run]
        if is_scan:
            conv = conv or _converter(_ocr_options(_scan_engine()))   # nạp model một lần
            md, iss, rt = _scan(p, _scan_engine(), pages, check, conv)
            issues += iss
            rate |= rt
        else:
            md = pymupdf4llm.to_markdown(str(p), pages=pages, use_ocr=False)
        parts.append((is_scan, md))
    # Làm sạch gộp các phần có chữ, để vẫn nhận ra tiêu đề/chân trang lặp lại
    sep = "\n\n\0\n\n"
    text = iter(_clean_pymupdf(sep.join(m for s, m in parts if not s)).split("\0"))
    md = "\n\n".join((m if s else next(text)).strip("\n") for s, m in parts)
    return md + "\n", issues, rate


def _tesseract(p: Path) -> str:
    import pytesseract
    from PIL import Image
    return pytesseract.image_to_string(Image.open(p), lang="vie+eng")


def _pymupdf(p: Path) -> str:
    import pymupdf4llm
    # use_ocr=False: trang scan do vision/vietocr xử lý (ở chế độ auto)
    return _clean_pymupdf(pymupdf4llm.to_markdown(str(p), use_ocr=False))


_RUN = {
    "markitdown": _markitdown,
    "tesseract": _tesseract,
    "pymupdf": _pymupdf,
}


def _pick_engine(p: Path) -> str:
    ext = p.suffix.lower()
    if ext in IMG_EXT:
        engine = _scan_engine()
        return "tesseract" if engine == "docling" else engine
    if ext == ".pdf":
        kinds = set(scan.scan_pages(p))
        if kinds == {True, False}:
            return f"pymupdf+{_scan_engine()}"
        return _scan_engine() if True in kinds else "pymupdf"
    return "markitdown"


def _convert(p: Path, engine: str, check: bool = False):
    if engine not in ENGINES:
        raise ValueError(f"engine không hợp lệ: {engine}. Chọn một trong {ENGINES}")
    with _quiet():
        if engine == "auto":
            if p.suffix.lower() == ".pdf":
                return _pdf_auto(p, check)
            engine = _pick_engine(p)
        if engine in ("vision", "vietocr", "docling"):
            return _scan(p, engine, check=check)
        return _RUN[engine](p), [], {}


@mcp.tool()
def convert_to_markdown(path: str, engine: str = "auto") -> str:
    """Chuyển file (pdf, docx, pptx, xlsx, html, ảnh...) sang Markdown.
    engine: auto | markitdown | vision | vietocr | docling | tesseract | pymupdf.
    auto: ảnh và PDF scan -> vision trên Mac (Apple Vision), vietocr trên Windows,
    cả hai đọc được tiếng Việt;
    PDF có text -> pymupdf (nhanh, đã làm sạch); còn lại -> markitdown.
    PDF lẫn hai loại được chọn theo từng trang. Trang xoay sai được tự xoay lại."""
    return _convert(_check(path), engine)[0]


@mcp.tool()
def convert_to_json(path: str) -> str:
    """Chuyển file sang JSON có cấu trúc (heading, đoạn, bảng) bằng Docling."""
    p = _check(path)
    with _quiet(), _tmp() as tmp:
        # Trang PDF đã có chữ thì giữ nguyên chữ gốc, chỉ OCR phần ảnh
        full = p.suffix.lower() in IMG_EXT
        if p.suffix.lower() == ".pdf":
            full = all(scan.scan_pages(p))
        src = scan.upright(p, Path(tmp))[0] if full else p
        opts = _ocr_options(_scan_engine(), full_page=full)
        doc = _converter(opts).convert(str(src)).document
        return json.dumps(doc.export_to_dict(), ensure_ascii=False)


@mcp.tool()
def save_markdown(path: str, output_dir: str = "", engine: str = "auto") -> str:
    """Chuyển file sang Markdown và lưu thành file .md cạnh file gốc
    (hoặc vào output_dir). Trả về đường dẫn file .md. Nên dùng cho tài liệu dài.
    Với bản scan, nếu có số liệu mâu thuẫn, số chưa được xác nhận hoặc hai engine OCR
    đọc lệch nhau thì ghi thêm <tên>.kiem-tra.md
    và báo ở dòng thứ hai của kết quả."""
    p = _check(path)
    md, issues, rate = _convert(p, engine, check=True)
    folder = Path(output_dir).expanduser() if output_dir else p.parent
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{p.stem}.md"
    out.write_text(md, encoding="utf-8")
    note = folder / f"{p.stem}.kiem-tra.md"
    text = scan.report(p.name, issues, rate)
    if not text:
        note.unlink(missing_ok=True)                # xóa cảnh báo cũ đã hết đúng
        return str(out)
    note.write_text(text, encoding="utf-8")
    return f"{out}\nCần kiểm tra {len(issues)} chỗ: {note}"


@mcp.tool()
def which_engine(path: str) -> str:
    """Cho biết chế độ auto sẽ chọn engine nào cho file này (không chuyển đổi)."""
    return _pick_engine(_check(path))


if __name__ == "__main__":
    mcp.run()
