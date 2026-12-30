"""Thử đọc thật một trang mẫu (giả lập, không phải tài liệu thật) bằng chế độ auto.

Chạy: uv run python tests/thu_doc.py [engine]      Lần đầu cần mạng để tải mô hình.
"""
import re
import shutil
import sys
import tempfile
import unicodedata
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import server

for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8")
engine = sys.argv[1] if len(sys.argv) > 1 else "auto"
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    src = Path(shutil.copy(HERE / "mau" / "phieu-mau.jpg", tmp))
    print("auto chọn:", server.which_engine(str(src)))
    print(server.save_markdown(str(src), engine=engine))
    md = src.with_suffix(".md").read_text(encoding="utf-8")
want = (HERE / "mau" / "phieu-mau.txt").read_text(encoding="utf-8")
words = lambda t: Counter(re.findall(r"[^\W_]+(?:[.,/]\d+)*", unicodedata.normalize("NFC", t)))
signs = lambda t: Counter(re.findall("[≥≤><±°µ]", re.sub("<!--.*?-->", "", t)))
a, b = words(want), words(md)
rate = (a & b).total() / a.total()
lost = signs(want) - signs(md)
print(md, f"\nTừ đúng: {rate:.1%}. Sai: {list((a - b).elements())}. Ký hiệu thiếu: {dict(lost)}", sep="\n")
sys.exit(0 if rate >= 0.95 and lost.total() <= 1 else 1)
