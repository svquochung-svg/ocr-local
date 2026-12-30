"""Xử lý trang scan: phân loại trang, xoay đúng hướng, đối chiếu hai engine OCR."""
import csv
import io
import re
import shutil
import subprocess
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path

DPI = 300
MAX_PIXELS = 9_000_000  # khoảng A4 300 dpi; Docling còn phóng to thêm 3 lần
MIN_WORDS = 20         # ít từ hơn thì không đủ cơ sở để kết luận ảnh kém
LOW_AGREEMENT = 0.80   # hai engine khớp nhau dưới mức này: ảnh có thể quá kém


def has_tesseract() -> bool:
    return shutil.which("tesseract") is not None


# ---------- 1. Phân loại từng trang PDF ----------

def page_is_scan(page) -> bool:
    """True nếu trang phải OCR: ảnh phủ trang, hoặc lớp chữ trống/hỏng."""
    import pymupdf
    text = page.get_text().strip()
    n = len(text)
    bad = sum(c == "\ufffd" or unicodedata.category(c) == "Co" for c in text)
    if n and bad / n > 0.05:
        return True
    area = abs(page.rect) or 1
    images = sum(abs(pymupdf.Rect(i["bbox"]) & page.rect) for i in page.get_image_info())
    if images / area >= 0.5:
        return n < 300                  # ảnh cả trang, chỉ kèm vài chữ (chữ ký số, số trang)
    if n >= 30:
        return False
    return images > 0 or len(page.get_drawings()) > 50


def scan_pages(p: Path) -> list[bool]:
    import pymupdf
    with pymupdf.open(str(p)) as doc:
        return [page_is_scan(page) for page in doc]


# ---------- 2. Xoay trang đúng hướng ----------

def _tesseract(png: bytes, *args: str) -> str:
    r = subprocess.run(["tesseract", "stdin", "stdout", "--dpi", str(DPI), *args],
                       input=png, capture_output=True, env=_env())
    return r.stdout.decode("utf-8", "replace")


def _env():
    import os
    return {**os.environ, "OMP_THREAD_LIMIT": "1"}   # đã chạy song song theo trang


def _words(png: bytes) -> list[dict]:
    rows = csv.DictReader(io.StringIO(_tesseract(png, "-l", "vie", "tsv")),
                          delimiter="\t", quoting=csv.QUOTE_NONE)
    out = []
    for r in rows:
        if r.get("level") == "5" and (r.get("text") or "").strip():
            x, y, w, h = (int(r[k]) for k in ("left", "top", "width", "height"))
            out.append({"text": r["text"].strip(), "conf": float(r["conf"]),
                        "x": x + w / 2, "y": y + h / 2, "flat": w > h})
    return out


def _good(words) -> int:
    # chỉ đếm từ nằm ngang: Tesseract đọc được cả chữ dọc trên trang chưa xoay
    return sum(w["conf"] >= 70 and len(w["text"]) >= 3 and w["flat"] for w in words)


def _rotate(png: bytes, angle: int) -> bytes:
    from PIL import Image
    if not angle:
        return png
    buf = io.BytesIO()
    with Image.open(io.BytesIO(png)) as im:
        im.rotate(-angle, expand=True).save(buf, "PNG")
    return buf.getvalue()


def find_rotation(png: bytes) -> int:
    """Góc (0/90/180/270, theo chiều kim đồng hồ) cần xoay để chữ đứng thẳng."""
    osd = _tesseract(png, "--psm", "0")
    m = re.search(r"Rotate: (\d+)", osd)
    c = re.search(r"Orientation confidence: ([\d.]+)", osd)
    angle, conf = (int(m[1]), float(c[1])) if m and c else (0, 0.0)
    if conf >= 5:
        return angle
    # Không chắc: chỉ xoay khi đọc được nhiều từ hơn hẳn so với để nguyên.
    base = _good(_words(png))
    if angle == 0 and base >= MIN_WORDS:
        return 0
    tries = [angle] if angle else [90, 180, 270]
    best = max(tries, key=lambda a: _good(_words(_rotate(png, a))))
    return best if _good(_words(_rotate(png, best))) > max(5, 1.5 * base) else 0


def upright(p: Path, folder: Path, pages: list[int] | None = None):
    """Tạo bản sao đã xoay đúng trong folder. Trả về (file, [ảnh PNG từng trang]).

    pages: các trang PDF cần lấy (đếm từ 0); None là tất cả. File gốc không đổi.
    """
    import pymupdf
    from PIL import Image, ImageOps, ImageSequence
    turn = find_rotation if has_tesseract() else (lambda png: 0)

    if p.suffix.lower() == ".pdf":
        out = folder / "scan.pdf"
        with pymupdf.open(str(p)) as doc:
            if pages is not None:
                doc.select(pages)
            pngs = []
            for page in doc:
                # trang khổ lớn: giảm dpi để ảnh không vượt quá ~5000 px
                dpi = min(DPI, int(5000 * 72 / max(page.rect.width, page.rect.height)))
                pngs.append(page.get_pixmap(dpi=dpi).tobytes("png"))
            with ThreadPoolExecutor(4) as pool:
                angles = list(pool.map(turn, pngs))
            for page, a in zip(doc, angles):
                if a:
                    page.set_rotation((page.rotation + a) % 360)
            doc.save(str(out))
    else:
        pngs = []
        with Image.open(p) as im:
            for frame in ImageSequence.Iterator(im):
                f = ImageOps.exif_transpose(frame).convert("RGB")   # hướng do điện thoại ghi
                k = (MAX_PIXELS / (f.width * f.height)) ** 0.5
                if k < 1:
                    f = f.resize((round(f.width * k), round(f.height * k)), Image.LANCZOS)
                buf = io.BytesIO()
                f.save(buf, "PNG")
                pngs.append(buf.getvalue())
        with ThreadPoolExecutor(4) as pool:
            angles = list(pool.map(turn, pngs))
        frames = [Image.open(io.BytesIO(_rotate(b, a))) for b, a in zip(pngs, angles)]
        if len(frames) == 1:
            out = folder / "scan.png"
            frames[0].save(out)
        else:
            out = folder / "scan.tiff"
            frames[0].save(out, save_all=True, append_images=frames[1:])
    if any(angles):
        print("Đã xoay trang:", {i + 1: a for i, a in enumerate(angles) if a}, file=sys.stderr)
    return out, [_rotate(b, a) for b, a in zip(pngs, angles)]


# ---------- 3. Đối chiếu engine chính (Vision hoặc VietOCR) với Tesseract ----------

def _tokens(s: str) -> list[str]:
    s = unicodedata.normalize("NFC", s)
    return re.findall(r"\d+(?:[.,]\d+)*|[^\W\d_]+", s)


def _key(t: str):
    """Khóa so sánh: bỏ qua hoa/thường, vị trí dấu (khoẻ = khỏe) và I/l/1."""
    if t[0].isdigit():
        return t.replace(",", ".")
    d = unicodedata.normalize("NFD", t.lower())
    base = "".join(c for c in d if not unicodedata.combining(c)).replace("i", "l")
    return base, "".join(sorted(c for c in d if unicodedata.combining(c)))


def _plain(t: str) -> str:
    d = unicodedata.normalize("NFD", t.lower().replace("đ", "d"))
    return "".join(c for c in d if not unicodedata.combining(c)).replace("i", "l")


def _same_letters(a: str, b: str) -> bool:
    """Chỉ khác cách tách từ hoặc l/1/I (HbA 1 c = HbAlc). Không áp dụng cho số thuần."""
    a, b = (re.sub(r"\s", "", t) for t in (a, b))
    if not (re.search(r"[^\W\d_]", a) and re.search(r"[^\W\d_]", b)):
        return False
    return _key("x" + a.replace("1", "l")) == _key("x" + b.replace("1", "l"))


def _reread(im, box, lang: str = "vie", zoom: int = 2) -> str:
    """Cắt riêng một dòng, phóng to rồi cho Tesseract đọc lại."""
    l, t, r, b = box
    pad = (b - t) * 0.25
    crop = im.crop((int(l - pad), int(t - pad), int(r + pad), int(b + pad))).convert("L")
    crop = crop.resize((crop.width * zoom, crop.height * zoom))
    buf = io.BytesIO()
    crop.save(buf, "PNG")
    return _tesseract(buf.getvalue(), "-l", lang, "--psm", "7")


def _kind(a: str, b: str) -> str:
    if re.search(r"\d", a + b):
        return "số liệu"
    return "dấu" if _plain(a) == _plain(b) else "chữ"


def compare_page(cells, size, png: bytes, page_no: int, md: str):
    """cells: [(text, l, t, r, b)] engine chính đã đọc, tọa độ theo size (rộng, cao).
    Trả về (danh sách chỗ lệch, số từ khớp, số từ Tesseract đọc chắc)."""
    from PIL import Image
    im = Image.open(io.BytesIO(png))
    kx, ky = size[0] / im.width, size[1] / im.height
    by_cell, orphans = {}, []
    for w in _words(png):
        x, y = w["x"] * kx, w["y"] * ky
        hit = [i for i, (_, l, t, r, b) in enumerate(cells) if l - 2 <= x <= r + 2 and t <= y <= b]
        if hit:
            i = min(hit, key=lambda i: abs((cells[i][2] + cells[i][4]) / 2 - y))
            by_cell.setdefault(i, []).append(w)
        else:
            orphans.append((w, y))
    issues, same, total = [], 0, 0
    sure = {}                                           # ô -> vị trí từ đã khớp hoặc đã báo

    def add(kind, ours, other, line):
        issues.append({"page": page_no, "kind": kind, "ours": ours, "other": other, "line": line})

    for i, words in sorted(by_cell.items()):
        text, *box = cells[i]
        again = None                                    # chỉ đọc lại khi có số lệch
        a = _tokens(text)
        b = [(t, w["conf"]) for w in words for t in _tokens(w["text"])]
        total += sum(c >= 60 for _, c in b)
        sm = SequenceMatcher(None, [_key(t) for t in a], [_key(t) for t, _ in b], autojunk=False)
        for op, i1, i2, j1, j2 in sm.get_opcodes():
            if op == "equal":
                sure.setdefault(i, set()).update(range(i1, i2))
                same += sum(c >= 60 for _, c in b[j1:j2])
                continue
            ours, theirs = " ".join(a[i1:i2]), " ".join(t for t, _ in b[j1:j2])
            conf = min((c for _, c in b[j1:j2]), default=0)
            kind = _kind(ours, theirs)
            if conf < (60 if kind != "chữ" else 85):
                continue                                # Tesseract cũng không chắc
            if ours and not all(t in md for t in a[i1:i2]):
                continue                                # phần này không có trong .md
            if _same_letters(ours, theirs):
                sure.setdefault(i, set()).update(range(i1, i2))
                continue
            if kind == "số liệu" and ours:
                if again is None:
                    l, t, r_, b_ = box
                    again = [_key(x) for x in _tokens(
                        _reread(im, (l / kx, t / ky, r_ / kx, b_ / ky)))]
                if again == [_key(x) for x in a]:
                    sure[i] = set(range(len(a)))
                    continue                            # đọc lại thì khớp với engine chính
            sure.setdefault(i, set()).update(range(i1, i2))
            add(kind, ours, theirs, text)
    for w, y in orphans:
        t = w["text"].strip(".,:;()[]*•-–|")
        if w["conf"] >= 80 and (re.fullmatch(r"[LH]", t) or re.search(r"\d", t) or len(t) >= 3):
            near = [c for c in cells if c[2] - 3 <= y <= c[4] + 3]
            line = " ".join(c[0] for c in sorted(near, key=lambda c: c[1]))
            add("bỏ sót", "", t, line)
    # Số, mã, email mà Tesseract không đọc khớp: nói rõ là chưa ai xác nhận
    poor = total < MIN_WORDS or same / total < LOW_AGREEMENT
    for i, (text, l, t, r, b) in enumerate(cells):
        todo = _unconfirmed(text, sure.get(i, set()), md)
        if not poor:                                    # trang rõ: bỏ email in ở đầu phiếu
            todo = [c for c in todo if "@" not in c]
        if todo:
            px = (l / kx, t / ky, r / kx, b / ky)
            # số và email là chữ không dấu: model tiếng Anh thường đọc chắc hơn
            again = [{_key(x) for x in _tokens(_reread(im, px, lang, zoom))}
                     for lang, zoom in (("vie", 2), ("eng", 3))]
            for chunk in todo:
                if not any(all(_key(x) in g for x in _tokens(chunk)) for g in again):
                    add(UNCONFIRMED, chunk, "", text)
    return issues, same, total


def _unconfirmed(text: str, sure: set, md: str) -> list[str]:
    """Các cụm có chữ số hoặc @ trong dòng, có trong .md mà chưa được đối chiếu."""
    out, k = [], 0
    for chunk in unicodedata.normalize("NFC", text).split():
        n = len(_tokens(chunk))
        if (re.search(r"\d|@", chunk) and chunk in md
                and not all(j in sure for j in range(k, k + n))):
            out.append(chunk)
        k += n
    return out


def compare(pages, pngs, page_nos, md: str):
    """pages: [(cells, size)]. Trả về (issues, {trang: tỷ lệ khớp})."""
    with ThreadPoolExecutor(4) as pool:
        res = list(pool.map(lambda a: compare_page(a[0][0], a[0][1], a[1], a[2], md),
                            zip(pages, pngs, page_nos)))
    issues = [x for r in res for x in r[0]]
    rate = {n: same / total for n, (_, same, total) in zip(page_nos, res) if total >= MIN_WORDS}
    return issues, rate


# ---------- 4. Kiểm tra logic phiếu xét nghiệm ----------

_NUM = r"\d+(?:[.,]\d+)?"
_RANGE = re.compile(rf"^({_NUM})\s*[-–—]\s*({_NUM})\s*([HL])?$")
_LIMIT = re.compile(rf"^([<>≤≥])\s*=?\s*({_NUM})\s*([HL])?$")
_RESULT = re.compile(rf"^([<>≤≥])?\s*({_NUM})(?:\s*\(.*\))?$")


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def _limits(s: str):
    """Khoảng tham chiếu -> (thấp nhất, cao nhất, cờ dính kèm); None nếu không phải."""
    s = s.strip()
    if m := _RANGE.match(s):
        return _num(m[1]), _num(m[2]), m[3]
    if m := _LIMIT.match(s):
        v = _num(m[2])
        return (None, v, m[3]) if m[1] in "<≤" else (v, None, m[3])
    return None


def lab_row(cells: list[str]):
    """Một dòng bảng -> (tên, kết quả, khoảng, cờ); None nếu không phải dòng xét nghiệm.
    Dò theo nội dung vì bảng sang trang thường không có dòng tiêu đề."""
    cells = [c.strip() for c in cells]
    for j in range(len(cells) - 1, 0, -1):
        lim = _limits(cells[j])
        if not lim:
            continue
        for i in range(j - 1, 0, -1):       # cột 0 là số thứ tự hoặc tên
            if _RESULT.match(cells[i]):
                name = max(cells[:i], key=len)
                if not re.search(r"[^\W\d_]", name):
                    return None
                flag = lim[2] or next((c for c in cells[j + 1:] if c in ("H", "L")), "")
                return name, cells[i], cells[j], flag
    return None


def check_lab(rows, uses_flags: bool):
    """rows: [(trang, [ô])]. Trả về các chỗ mâu thuẫn, không phụ thuộc engine OCR."""
    issues = []
    for page, cells in rows:
        row = lab_row(cells)
        if not row:
            continue
        name, result, ref, flag = row
        lo, hi, _ = _limits(ref)
        op, value = _RESULT.match(result).groups()
        v, why = _num(value), ""
        if lo is not None and hi is not None and lo > hi:
            why = "khoảng tham chiếu có số đầu lớn hơn số cuối"
        elif uses_flags and not op:         # "<1.73" không cho biết giá trị chính xác
            want = "L" if lo is not None and v < lo else "H" if hi is not None and v > hi else ""
            if want and not flag:
                why = f"ngoài khoảng nhưng thiếu cờ {want}"
            elif want and flag != want:
                why = f"cờ ghi {flag}, theo số thì phải là {want}"
            elif flag and not want:
                why = f"có cờ {flag} nhưng kết quả nằm trong khoảng"
        if why:
            issues.append({"page": page, "kind": LOGIC, "ours": f"{result} (khoảng {ref})",
                           "other": why, "line": name})
    return issues


def lab_issues(tables, page_nos):
    """tables: bảng của Docling."""
    rows, uses_flags = [], False
    for t in tables:
        page = page_nos[t.prov[0].page_no - 1] if t.prov else page_nos[0]
        for grid in t.data.grid:
            cells, last = [], None
            for c in grid:                  # ô gộp nhiều cột chỉ tính một lần
                pos = (c.start_col_offset_idx, c.end_col_offset_idx)
                if pos != last:
                    cells.append(c.text)
                last = pos
            rows.append((page, cells))
            row = lab_row(cells)
            uses_flags |= bool(row and row[3]) or "ghi chú" in " ".join(cells).lower()
    return check_lab(rows, uses_flags)


# ---------- 5. File .kiem-tra.md ----------

LOGIC, UNCONFIRMED, SYMBOL = "logic", "chưa xác nhận", "ký hiệu"
ORDER = ["số liệu", "bỏ sót", "dấu", "chữ"]


def symbol_issues(doubts, pages, page_nos):
    """doubts: [(dòng đã ghi, dòng RapidOCR đọc)] có ký hiệu ≥ ≤ > < ± ° µ chưa chắc."""
    out = []
    for ours, other in doubts:
        page = next((n for n, (cells, _) in zip(page_nos, pages)
                     if any(c[0] == ours for c in cells)), page_nos[0])
        out.append({"page": page, "kind": SYMBOL, "ours": ours, "other": other, "line": ours})
    return out


def report(name: str, issues, rate) -> str:
    """Nội dung file .kiem-tra.md; chuỗi rỗng nếu không có gì đáng ngờ."""
    low = {n: r for n, r in rate.items() if r < LOW_AGREEMENT}
    if not issues and not low:
        return ""
    esc = lambda s: s.replace("|", "\\|") or "(không có)"
    out = [f"# Cần kiểm tra: {name}", "",
           "File .md giữ nguyên kết quả OCR, chưa sửa gì. Hãy so các chỗ dưới đây với bản gốc.",
           ""]
    for n, r in low.items():
        out.append(f"- **Trang {n}: chất lượng ảnh có thể quá kém** (hai engine chỉ khớp "
                   f"{r:.0%}). Nên scan hoặc chụp lại, tối thiểu 150 dpi.")
    if low:
        out.append("")
    logic = [x for x in issues if x["kind"] == LOGIC]
    if logic:
        out += ["## Phiếu xét nghiệm có số liệu mâu thuẫn", "",
                "| Trang | Xét nghiệm | File .md ghi | Vấn đề |", "|---|---|---|---|"]
        out += [f"| {x['page']} | {esc(x['line'][:80])} | {esc(x['ours'])} | {x['other']} |"
                for x in logic] + [""]
    signs = [x for x in issues if x["kind"] == SYMBOL]
    if signs:
        out += ["## Dòng có ký hiệu (≥ ≤ > < ± ° µ) chưa chắc", "",
                "| Trang | File .md ghi | RapidOCR đọc |", "|---|---|---|"]
        out += [f"| {x['page']} | {esc(x['ours'][:160])} | {esc(x['other'][:160])} |"
                for x in signs] + [""]
    alone = [x for x in issues if x["kind"] == UNCONFIRMED]
    if alone:
        out += ["## Số, mã, email chỉ một engine đọc được", "",
                "| Trang | File .md ghi | Trong dòng |", "|---|---|---|"]
        out += [f"| {x['page']} | {esc(x['ours'])} | {esc(x['line'][:120])} |"
                for x in alone] + [""]
    issues = [x for x in issues if x["kind"] in ORDER]
    if issues:
        out += ["## Hai engine đọc khác nhau", "",
                "| Trang | Loại | File .md ghi | Tesseract đọc | Trong dòng |",
                "|---|---|---|---|---|"]
        for x in sorted(issues, key=lambda x: (ORDER.index(x["kind"]), x["page"])):
            out.append(f"| {x['page']} | {x['kind']} | {esc(x['ours'])} | {esc(x['other'])} "
                       f"| {esc(x['line'][:120])} |")
    return "\n".join(out) + "\n"
