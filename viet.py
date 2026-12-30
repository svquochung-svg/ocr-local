"""Engine VietOCR: đọc chữ Việt trên bản scan, chạy được cả Windows lẫn Mac.

VietOCR (https://github.com/pbcquoc/vietocr, Apache-2.0) chỉ đọc từng dòng chữ đã cắt
sẵn, và không biết các ký hiệu như ≥ ≤ ± ° µ. Vì vậy:
- RapidOCR tìm vị trí các dòng và đọc ký hiệu (nó đọc sai dấu tiếng Việt).
- VietOCR đọc chữ. merge_symbols() đưa ký hiệu của RapidOCR vào chữ của VietOCR.
- Docling dựng bố cục (đề mục, bảng).
"""
import os
import re
import sys
import threading
import unicodedata
from pathlib import Path
from typing import ClassVar, Literal

import numpy as np
from docling.datamodel.pipeline_options import RapidOcrOptions
from docling.models.stages.ocr.rapid_ocr_model import RapidOcrModel

WEIGHTS_URL = "https://vocr.vn/data/vietocr/vgg_transformer.pth"
WEIGHTS_SIZE = 151_815_373
WEIGHTS_SHA256 = "380512193a8b6cbf6fad80deacdc9b6939d10d473d199892fc6408d13775ea59"
HEIGHT = 32
MAX_WIDTH = 512        # VietOCR ép dòng dài hơn mức này lại, chữ dính vào nhau
BATCH = 16

# Cấu hình vgg_transformer của VietOCR (config/base.yml + config/vgg-transformer.yml).
# Ghi sẵn ở đây để khỏi phải tải từ mạng mỗi lần chạy.
VOCAB = (
    "aAàÀảẢãÃáÁạẠăĂằẰẳẲẵẴắẮặẶâÂầẦẩẨẫẪấẤậẬbBcCdDđĐeEèÈẻẺẽẼéÉẹẸêÊềỀểỂễỄếẾệỆfFgGhHiIìÌỉỈĩĨíÍịỊ"
    "jJkKlLmMnNoOòÒỏỎõÕóÓọỌôÔồỒổỔỗỖốỐộỘơƠờỜởỞỡỠớỚợỢpPqQrRsStTuUùÙủỦũŨúÚụỤưƯừỪửỬữỮứỨựỰ"
    "vVwWxXyYỳỲỷỶỹỸýÝỵỴzZ0123456789!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~ ")


def _weights() -> Path:
    """File trọng số, tải một lần rồi giữ lại (đặt VIETOCR_WEIGHTS để dùng file có sẵn)."""
    if own := os.environ.get("VIETOCR_WEIGHTS"):
        return Path(own).expanduser()
    out = Path.home() / ".cache" / "ocr-local" / "vgg_transformer.pth"
    if out.is_file() and out.stat().st_size == WEIGHTS_SIZE:
        return out
    import hashlib
    import requests
    out.parent.mkdir(parents=True, exist_ok=True)
    print(f"Đang tải mô hình VietOCR (152 MB), chỉ lần đầu: {WEIGHTS_URL}", file=sys.stderr)
    part, digest = out.with_suffix(f".{os.getpid()}.part"), hashlib.sha256()
    try:
        with requests.get(WEIGHTS_URL, stream=True, timeout=60) as r, open(part, "wb") as f:
            r.raise_for_status()
            for chunk in r.iter_content(1 << 20):
                digest.update(chunk)
                f.write(chunk)
        if digest.hexdigest() != WEIGHTS_SHA256:
            raise RuntimeError("Mô hình VietOCR tải về không đúng bản gốc, hãy thử lại")
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    return out


_predictor, _lock = None, threading.Lock()


def _load():
    global _predictor
    with _lock:
        if _predictor is None:
            import torch
            from vietocr.tool.predictor import Predictor
            pool = [[2, 2], [2, 2], [2, 1], [2, 1], [1, 1]]
            _predictor = Predictor({
                "vocab": VOCAB,
                "device": "cuda:0" if torch.cuda.is_available() else "cpu",
                "weights": str(_weights()),
                "backbone": "vgg19_bn",
                "cnn": {"pretrained": False, "ss": pool, "ks": pool, "hidden": 256},
                "seq_modeling": "transformer",
                "transformer": {
                    "d_model": 256, "nhead": 8, "num_encoder_layers": 6,
                    "num_decoder_layers": 6, "dim_feedforward": 2048,
                    "max_seq_length": 1024, "pos_dropout": 0.1, "trans_dropout": 0.1},
                "dataset": {"image_height": HEIGHT, "image_min_width": 32,
                            "image_max_width": MAX_WIDTH},
                "predictor": {"beamsearch": False},
            })
        return _predictor


def _crop(img: np.ndarray, quad) -> np.ndarray:
    """Cắt một dòng theo 4 góc, nắn thẳng nếu hơi nghiêng, chừa lề để không mất dấu."""
    import cv2
    q = np.asarray(quad, dtype=np.float32)
    w = max(np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[3]), 1)
    h = max(np.linalg.norm(q[3] - q[0]), np.linalg.norm(q[2] - q[1]), 1)
    pad = h * 0.12
    dst = np.array([[pad, pad], [pad + w, pad], [pad + w, pad + h], [pad, pad + h]], np.float32)
    size = (max(1, round(w + 2 * pad)), max(1, round(h + 2 * pad)))
    out = cv2.warpPerspective(img, cv2.getPerspectiveTransform(q, dst), size,
                              flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return np.rot90(out) if h > 1.5 * w else out        # chữ chạy dọc: như RapidOCR


def split_line(line: np.ndarray) -> list[np.ndarray]:
    """Chia dòng dài thành các khúc vừa khổ của VietOCR, chỉ cắt ở khoảng trắng."""
    h, w = line.shape[:2]
    limit = int(h * MAX_WIDTH / HEIGHT)
    if w <= limit:
        return [line]
    gray = line.mean(axis=2) if line.ndim == 3 else line
    spread = gray.max(axis=0) - gray.min(axis=0)
    blank = spread < 0.35 * max(float(np.percentile(spread, 90)), 1)
    gaps, start = [], None                              # (tâm, độ rộng) từng khoảng trắng
    for x in range(w + 1):
        if x < w and blank[x]:
            start = x if start is None else start
        elif start is not None:
            gaps.append(((start + x) // 2, x - start))
            start = None
    out, left = [], 0
    while w - left > limit:
        near = [g for g in gaps if left + limit // 3 < g[0] <= left + limit]
        words = [g for g in near if g[1] >= 0.18 * h]   # đủ rộng để là khoảng cách từ
        if words:
            cut = words[-1][0]
        else:
            cut = max(near, key=lambda g: g[1])[0] if near else left + limit
        out.append(line[:, left:cut])
        left = cut
    return out + [line[:, left:]]


def read_lines(img: np.ndarray, quads) -> list[tuple[str, float]]:
    """Đọc các dòng. Trả về (chữ, độ chắc 0..1) theo đúng thứ tự quads."""
    from PIL import Image
    parts, owner = [], []
    for i, quad in enumerate(quads):
        for piece in split_line(_crop(img, quad)):
            parts.append(Image.fromarray(np.ascontiguousarray(piece)))
            owner.append(i)
    model, texts, probs = _load(), [""] * len(parts), [0.0] * len(parts)
    # Gom khúc rộng gần bằng nhau vào một lô, giới hạn cỡ lô để không tràn bộ nhớ
    order = sorted(range(len(parts)), key=lambda k: parts[k].width / parts[k].height)
    for s in range(0, len(order), BATCH):
        idx = order[s:s + BATCH]
        for k, t, p in zip(idx, *model.predict_batch([parts[k] for k in idx], return_prob=True)):
            texts[k], probs[k] = t.strip(), float(p)
    out = []
    for i in range(len(quads)):
        mine = [k for k, o in enumerate(owner) if o == i]
        score = min((probs[k] for k in mine), default=0.0)
        out.append((" ".join(texts[k] for k in mine if texts[k]), score if score == score else 0.0))
    return out


# ---------- Ghép ký hiệu ----------

SYMBOLS = "≥≤><±°µ×÷≠≈αβγδ"        # > < có trong VietOCR nhưng hay bị đọc thành "-"
_SYM = re.compile(f"[{SYMBOLS}]")


def _tidy(s: str) -> str:
    return unicodedata.normalize("NFC", s).replace("\u03bc", "µ").replace("⩾", "≥").replace("⩽", "≤")


def _skel(s: str) -> str:
    """Bỏ dấu, chỉ giữ chữ và số, để so hai cách đọc."""
    d = unicodedata.normalize("NFD", s.lower().replace("đ", "d"))
    return "".join(c for c in d if c.isalnum() and c not in SYMBOLS)


def _is_subseq(a: str, b: str) -> bool:
    it = iter(b)
    return all(c in it for c in a)


def _match(v: str, r: str) -> float:
    """Điểm hai từ là một: 1 = giống hẳn, 0 = khác hẳn (RapidOCR hay bỏ mất chữ có dấu)."""
    a, b = _skel(v), _skel(r)
    if not a and not b:
        return 1.0 if v == r else 0.6
    if not b:                                           # ký hiệu đứng một mình
        return 0.6 if len(v) <= 2 and not _has_mark(v) else 0.0
    if a == b:
        return 1.0
    if _is_subseq(b, a) or _is_subseq(a, b):
        return 0.4 + 0.5 * min(len(a), len(b)) / max(len(a), len(b))
    same = sum(x == y for x, y in zip(a, b))
    return 0.6 * same / max(len(a), len(b))


def _has_mark(s: str) -> bool:
    return any(unicodedata.combining(c) for c in unicodedata.normalize("NFD", s)) or "đ" in s.lower()


def _align(v: list[str], r: list[str]) -> list[tuple[int | None, int | None]]:
    """Ghép cặp từ giữa hai cách đọc cùng một dòng (Needleman-Wunsch)."""
    gap = -0.25
    n, m = len(v), len(r)
    best = [[(0.0, 0)] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        best[i][0] = (i * gap, 1)
    for j in range(1, m + 1):
        best[0][j] = (j * gap, 2)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            s = _match(v[i - 1], r[j - 1])
            # Hòa điểm thì để dành từ thừa về phía sau, sát ký hiệu bị đọc nhầm
            best[i][j] = max((best[i - 1][j][0] + gap, 1),
                             (best[i - 1][j - 1][0] + (s if s >= 0.3 else -0.6), 0),
                             (best[i][j - 1][0] + gap, 2),
                             key=lambda x: x[0])
    out, i, j = [], n, m
    while i or j:
        way = best[i][j][1]
        if way == 0:
            i, j = i - 1, j - 1
            out.append((i, j))
        elif way == 1:
            i -= 1
            out.append((i, None))
        else:
            j -= 1
            out.append((None, j))
    return out[::-1]


def _put(v: str, r: str) -> tuple[str, bool]:
    """Đưa ký hiệu của r vào v. Trả về (từ, chắc hay không)."""
    if _SYM.findall(v) == _SYM.findall(r):
        return v, True
    if v.count("/") == r.count("/") > 0:                # µg/kg/phút: ghép từng phần
        parts = [_put(x, y) for x, y in zip(v.split("/"), r.split("/"))]
        return "/".join(p[0] for p in parts), all(p[1] for p in parts)
    if _has_mark(v):
        return v, False                                 # r có thể đã mất chữ có dấu
    a, b = _skel(v), _skel(r)
    if not _is_subseq(b, a) or len(a) - len(b) > len(_SYM.findall(r)):
        return v, False
    # 265 so với ≥65: bỏ một chữ số thì vẫn báo để người dùng so lại
    return r, sum(map(str.isdigit, a)) == sum(map(str.isdigit, b))


_LEAD = re.compile(r"([≥≤><±≠≈])[ ]*")


def _split(s: str) -> tuple[list[str], set[int]]:
    """Tách từ, gắn dấu so sánh vào từ đi sau. Trả về (từ, vị trí vốn có khoảng trắng sau dấu)."""
    spaced, words = set(), []
    for w in _LEAD.sub(lambda m: f" {m[1]}" + ("\0" if m[0] != m[1] else ""), s).split():
        if "\0" in w:
            spaced.add(len(words))
        words.append(w.replace("\0", ""))
    return words, spaced


def merge_symbols(viet: str, rapid: str) -> tuple[str, bool]:
    """Trả về (chữ đã ghép ký hiệu, chắc hay không)."""
    viet, rapid = _tidy(viet), _tidy(rapid)
    if not _SYM.search(rapid):
        return viet, not _SYM.search(viet)
    (v, _), (r, spaced) = _split(viet), _split(rapid)
    out, ok, stray = [], True, False                    # stray: từ cuối của out không có cặp
    for i, j in _align(v, r):
        if j is None:
            out.append(v[i])
            stray = len(v[i]) == 1 and not _has_mark(v[i])
            continue
        if i is None:
            if _SYM.search(r[j]):
                if _skel(r[j]):
                    ok = False                          # cả cụm chỉ một bên đọc được
                else:
                    out.append(r[j])
        else:
            word, sure = _put(v[i], r[j])
            ok &= sure
            if stray and _LEAD.match(word) and not _LEAD.match(v[i]):
                out.pop()                               # "2 65" so với "≥65": 2 chính là ≥
            if j in spaced and _LEAD.match(word):
                word = f"{word[0]} {word[1:]}".rstrip()
            out.append(word)
        stray = False
    text = " ".join(out)
    return text, ok and _SYM.findall(text) == _SYM.findall(rapid)


doubts: list[tuple[str, str]] = []
"""(dòng đã ghi, dòng RapidOCR đọc) mà ký hiệu chưa ghép chắc; server.py lấy ra để cảnh báo."""


class VietOcrOptions(RapidOcrOptions):
    kind: ClassVar[Literal["vietocr"]] = "vietocr"


class VietOcrModel(RapidOcrModel):
    def _read(self, image):
        img = np.asarray(image.convert("RGB"))
        found = self.reader(img, use_det=True, use_cls=False, use_rec=True, text_score=0.0)
        if found is None or found.boxes is None or not len(found.boxes):
            return None
        quads, out = found.boxes.tolist(), []
        for q, (text, p), rapid, score in zip(quads, read_lines(img, quads), found.txts, found.scores):
            if max(p, score) < self.options.text_score:
                continue                                # cả hai đều không chắc: không phải chữ
            text, ok = merge_symbols(text, rapid if score >= 0.5 else "")
            if text:
                out.append((q, text, p))
                if not ok:
                    doubts.append((text, rapid))
        return out

    @classmethod
    def get_options_type(cls):
        return VietOcrOptions


def register() -> None:
    """Đăng ký engine với Docling."""
    from docling.models.factories import get_ocr_factory
    factory = get_ocr_factory(allow_external_plugins=False)
    if VietOcrOptions not in factory.classes:
        factory.register(VietOcrModel, "ocr-local", __name__)
