# OCR local

Chuyển PDF, Word, Excel, PowerPoint, HTML và ảnh sang Markdown ngay trên máy của bạn. Dùng được như một MCP server cho Claude.

Tài liệu không rời khỏi máy. Mạng chỉ cần khi cài đặt và ở lần đầu đọc bản scan, để tải mô hình đọc chữ (gồm mô hình VietOCR 152 MB từ `vocr.vn`). Ngoại lệ: đừng đưa file âm thanh vào, vì thư viện MarkItDown gửi âm thanh tới Google để chép lời.

## Cần có

- Mac chip Apple (M1 trở lên), hoặc Windows 10/11 64-bit chip Intel/AMD. Không chạy trên Mac chip Intel và Windows chip ARM.
- Khoảng 5 GB ổ đĩa trống.
- Không cần cài Python trước: `uv` tự tải Python 3.13.

Bản Windows được thử tự động trên máy Windows của GitHub, chưa thử trên máy người dùng.

## Cài trên Mac

Mở ứng dụng **Terminal**, dán từng lệnh rồi nhấn Enter.

1. Cài `uv`, xong thì đóng Terminal và mở lại:

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. Cài Tesseract và tiếng Việt (cần [Homebrew](https://brew.sh)). Dùng để xoay trang và đối chiếu kết quả:

   ```bash
   brew install tesseract tesseract-lang
   ```

3. Trên trang này bấm **Code → Download ZIP**, giải nén. Đổi tên thư mục `ocr-local-main` thành `ocr-mcp`, rồi chuyển vào thư mục nhà của bạn (Finder → menu **Go → Home**).

4. Cài đặt:

   ```bash
   cd ~/ocr-mcp && uv sync --locked --python 3.13
   ```

5. Kiểm tra, phải thấy chữ `OK`:

   ```bash
   cd ~/ocr-mcp && .venv/bin/python -c "import server, viet, pymupdf4llm, pytesseract as t; print('OK' if 'vie' in t.get_languages() else 'Thieu tieng Viet cua Tesseract')"
   ```

## Cài trên Windows

Mở **PowerShell**, dán từng lệnh rồi nhấn Enter.

1. Cài `uv`, xong thì đóng PowerShell và mở lại:

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

2. Cài Tesseract từ [trang của UB Mannheim](https://github.com/UB-Mannheim/tesseract/wiki). Khi cài, mở mục **Additional language data** và chọn **Vietnamese**. Sau đó thêm Tesseract vào PATH, rồi đóng và mở lại PowerShell:

   ```powershell
   [Environment]::SetEnvironmentVariable('Path', [Environment]::GetEnvironmentVariable('Path','User') + ';C:\Program Files\Tesseract-OCR', 'User')
   ```

3. Trên trang này bấm **Code → Download ZIP**, giải nén. Đổi tên thư mục `ocr-local-main` thành `ocr-mcp`, rồi chuyển vào `C:\Users\<tên bạn>`. Mở `ocr-mcp` ra phải thấy ngay file `server.py`, không phải thêm một thư mục nữa.

4. Cài đặt:

   ```powershell
   cd $HOME\ocr-mcp; uv sync --locked --python 3.13
   ```

5. Kiểm tra, phải thấy chữ `OK`:

   ```powershell
   cd $HOME\ocr-mcp; .venv\Scripts\python.exe -c "import server, viet, pymupdf4llm, pytesseract as t; print('OK' if 'vie' in t.get_languages() else 'Thieu tieng Viet cua Tesseract')"
   ```

Thư mục phải tên là `ocr-mcp` và nằm trong thư mục nhà, vì quy trình hồ sơ tri thức tìm nó ở đó.

## Cập nhật từ bản cũ

Tắt hẳn Claude. Tải ZIP mới, giải nén, chép đè các file vào thư mục `ocr-mcp`, rồi chạy lại lệnh ở bước 4. Các bản đã phát hành nằm ở mục **Releases**.

## Nối với Claude (không bắt buộc)

Chỉ cần khi muốn gọi OCR trực tiếp trong Claude. Trong Claude Desktop, vào **Settings → Developer → Edit Config**, thêm `local-ocr` vào mục `mcpServers`, thay `<tên bạn>`, lưu, rồi tắt hẳn và mở lại Claude.

```json
{
  "mcpServers": {
    "local-ocr": {
      "command": "/Users/<tên bạn>/ocr-mcp/.venv/bin/python",
      "args": ["/Users/<tên bạn>/ocr-mcp/server.py"],
      "env": {
        "PATH": "/opt/homebrew/bin:/usr/bin:/bin",
        "TMPDIR": "/Users/<tên bạn>/Library/Caches"
      }
    }
  }
}
```

Hai dòng trong `env` cần để đọc được file ảnh trên Mac. Trên Windows bỏ cả khối `env`, và dùng `C:\\Users\\<tên bạn>\\ocr-mcp\\.venv\\Scripts\\python.exe` và `C:\\Users\\<tên bạn>\\ocr-mcp\\server.py`.

| Công cụ | Việc |
|---|---|
| `convert_to_markdown` | Trả nội dung file dạng Markdown |
| `save_markdown` | Lưu thành file `.md`, nên dùng cho tài liệu dài |
| `convert_to_json` | Trả cấu trúc đề mục, đoạn, bảng |
| `which_engine` | Cho biết file sẽ được đọc bằng bộ nào |

## Máy tự chọn bộ đọc

| Loại file | Trên Mac | Trên Windows |
|---|---|---|
| Trang PDF có chữ chọn được | PyMuPDF4LLM | PyMuPDF4LLM |
| Trang PDF scan, ảnh | Apple Vision (`vision`) | VietOCR (`vietocr`) |
| Word, Excel, PowerPoint, HTML | MarkItDown | MarkItDown |

PDF lẫn hai loại trang được chọn theo từng trang. Trang scan bị xoay sẽ được xoay lại.

Apple Vision là tính năng của macOS nên không có trên Windows. Trên Mac vẫn dùng được VietOCR bằng cách chọn `engine="vietocr"`.

VietOCR chỉ đọc từng dòng chữ và không biết các ký hiệu như `≥ ≤ ± ° µ`. Vì vậy RapidOCR tìm vị trí các dòng và đọc ký hiệu, VietOCR đọc chữ, rồi chương trình ghép lại.

## File `.kiem-tra.md`

Khi dùng `save_markdown` với bản scan, nếu có chỗ đáng ngờ thì chương trình ghi thêm file `<tên>.kiem-tra.md` cạnh file kết quả, gồm:

- Phiếu xét nghiệm có số liệu mâu thuẫn, ví dụ kết quả ngoài khoảng mà thiếu cờ H hoặc L.
- Dòng có ký hiệu `≥ ≤ > < ± ° µ` chưa chắc (chỉ với VietOCR).
- Số, mã, email chỉ một bộ đọc được, và chỗ hai bộ đọc khác nhau.
- Trang có ảnh quá kém, nên scan lại.

File kết quả được giữ nguyên, không tự sửa theo cảnh báo.

## Giới hạn

- Hai bộ đọc vẫn có thể cùng sai, nên không có cảnh báo không có nghĩa là đúng. Mọi con số, liều thuốc và ngưỡng lấy từ bản scan hoặc ảnh phải đối chiếu lại với bản gốc trước khi dùng.
- VietOCR đôi khi nhầm dấu gần giống nhau (`chẩn` thành `chần`) và nhầm `1` với `l` (`HbA1c` thành `HbAlc`).
- VietOCR chậm hơn Apple Vision nhiều: khoảng 11 giây mỗi trang so với 1 giây, đo trên Mac chip Apple. Máy Windows có thể chậm hơn nữa, nên tách tài liệu dài thành từng phần.
- Không có Tesseract thì vẫn đọc được, nhưng không tự xoay trang và không đối chiếu.
- Lần đầu đọc một bản scan sẽ lâu, vì phải tải mô hình.

## Thử nghiệm

```bash
uv run python -m unittest discover tests
uv run python tests/thu_doc.py vietocr
```

Lệnh đầu chạy trong vài giây, không cần mạng. Lệnh sau đọc thật một trang mẫu giả lập.

## Giấy phép

Mã nguồn phát hành theo GNU AGPL-3.0, xem file `LICENSE`. Chương trình dùng PyMuPDF (AGPL-3.0 hoặc giấy phép thương mại của Artifex), Docling, MarkItDown, RapidOCR, Tesseract và [VietOCR](https://github.com/pbcquoc/vietocr) (Apache-2.0); mỗi thư viện giữ giấy phép riêng.
