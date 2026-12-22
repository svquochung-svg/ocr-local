# OCR local

Chuyển PDF, Word, Excel, PowerPoint, HTML và ảnh sang Markdown ngay trên máy của bạn. Dùng được như một MCP server cho Claude.

Tài liệu không rời khỏi máy. Mạng chỉ cần khi cài đặt và ở lần đầu đọc bản scan, để tải mô hình đọc chữ. Ngoại lệ: đừng đưa file âm thanh vào, vì thư viện MarkItDown gửi âm thanh tới Google để chép lời.

## Cần có

- Mac chip Apple (M1 trở lên), hoặc Windows 10/11 64-bit chip Intel/AMD. Không chạy trên Mac chip Intel và Windows chip ARM.
- Khoảng 5 GB ổ đĩa trống.
- Không cần cài Python trước: `uv` tự tải Python 3.13.

Bản Windows chưa được thử trên máy thật.

## Cài trên Mac

Mở ứng dụng **Terminal**, dán từng lệnh rồi nhấn Enter.

1. Cài `uv`, xong thì đóng Terminal và mở lại:

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. Cài Tesseract và tiếng Việt (cần [Homebrew](https://brew.sh)). Chỉ dùng cho file ảnh:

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
   cd ~/ocr-mcp && .venv/bin/python -c "import server, docling, pymupdf4llm, pytesseract as t; print('OK' if 'vie' in t.get_languages() else 'Thieu tieng Viet cua Tesseract')"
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
   cd $HOME\ocr-mcp; .venv\Scripts\python.exe -c "import server, docling, pymupdf4llm, pytesseract as t; print('OK' if 'vie' in t.get_languages() else 'Thieu tieng Viet cua Tesseract')"
   ```

Thư mục phải tên là `ocr-mcp` và nằm trong thư mục nhà, vì quy trình hồ sơ tri thức tìm nó ở đó.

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

| Loại file | Bộ đọc |
|---|---|
| PDF có chữ chọn được | PyMuPDF4LLM |
| PDF scan | Docling |
| Ảnh | Tesseract, tiếng Việt và tiếng Anh |
| Word, Excel, PowerPoint, HTML | MarkItDown |

## Giới hạn

- **PDF scan tiếng Việt:** chữ thường bị mất dấu.
- **Ảnh:** dấu `≥` có thể bị đọc thành `>`.
- Mọi con số, liều thuốc và ngưỡng lấy từ bản scan hoặc ảnh phải đối chiếu lại với bản gốc trước khi dùng.
- Lần đầu đọc một bản scan sẽ lâu, vì phải tải mô hình.

## Giấy phép

Mã nguồn phát hành theo GNU AGPL-3.0, xem file `LICENSE`. Chương trình dùng PyMuPDF (AGPL-3.0 hoặc giấy phép thương mại của Artifex), Docling, MarkItDown và Tesseract; mỗi thư viện giữ giấy phép riêng.
