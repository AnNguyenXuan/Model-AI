# Hướng Dẫn Triển Khai 24/7 Trên VPS Linux (Docker)

Tài liệu hướng dẫn cài đặt từ con số 0 đến khi bot chạy ổn định 24/7 trên VPS Ubuntu/Debian (tối thiểu 1 vCPU, 1 GB RAM, 10 GB ổ cứng).

---

## Bước 1 — Chuẩn bị API Key & Telegram Bot

### 1.1 Lấy Twelve Data API Key (Miễn phí)
1. Đăng ký tài khoản miễn phí tại [twelvedata.com](https://twelvedata.com/).
2. Vào mục **API Keys** trong Dashboard và copy API Key (gói Free cho 800 req/ngày — bot Swing 1H chỉ dùng ~24–72 req/ngày).

### 1.2 Tạo Telegram Bot & lấy Chat ID
1. Mở Telegram, tìm `@BotFather` → gõ `/newbot` → đặt tên bot → nhận `TELEGRAM_BOT_TOKEN`.
2. Nhắn một tin bất kỳ cho bot vừa tạo (hoặc thêm bot vào nhóm nhận tín hiệu).
3. Mở trình duyệt truy cập:
   ```text
   https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/getUpdates
   ```
   Tìm trường `"chat": {"id": ...}` để lấy `TELEGRAM_CHAT_ID` (nếu là nhóm, ID thường bắt đầu bằng dấu `-`, ví dụ `-1001234567890`).

---

## Bước 2 — Cài đặt Docker trên VPS Linux (Ubuntu/Debian)

SSH vào VPS và chạy:

```bash
sudo apt update && sudo apt install -y ca-certificates curl git
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
# Đăng xuất và SSH lại để quyền docker có hiệu lực
```

Kiểm tra Docker & Compose:
```bash
docker --version
docker compose version
```

---

## Bước 3 — Triển khai Gold Signal Bot

```bash
# 1. Clone source code lên VPS
git clone <URL_REPO_CUA_BAN> gold-signal-bot
cd gold-signal-bot

# 2. Tạo file .env chứa secrets (không bao giờ commit file này lên Git)
cp .env.example .env
nano .env
```

Điền đầy đủ 3 biến trong `.env`:
```env
TWELVEDATA_API_KEY=your_real_twelvedata_key
TELEGRAM_BOT_TOKEN=123456789:ABCDEF...
TELEGRAM_CHAT_ID=-1001234567890
LOG_LEVEL=INFO
TZ=UTC
```

---

## Bước 4 — Kiểm tra kết nối & Chạy Backtest trước khi bật Live

```bash
# 1. Build image Docker
docker compose build

# 2. Kiểm tra gửi tin nhắn thử tới Telegram
docker compose run --rm gold-signal-bot python main.py --mode test-telegram

# 3. (Khuyến nghị) Tải lịch sử XAUUSD 2 năm và chạy Backtest kiểm chứng
docker compose run --rm gold-signal-bot python scripts/download_history.py --start-date 2024-01-01 --end-date 2025-12-31
docker compose run --rm gold-signal-bot python main.py --mode backtest --provider csv

# 4. Chạy thử đúng 1 chu kỳ live để kiểm tra API & SQLite
docker compose run --rm gold-signal-bot python main.py --mode live --once
```

---

## Bước 5 — Bật chạy nền 24/7 & Giám sát

```bash
# Khởi chạy 24/7 (tự khởi động lại nếu container lỗi hoặc VPS reboot)
docker compose up -d

# Xem log realtime
docker compose logs -f --tail=100

# Kiểm tra trạng thái container
docker compose ps
```

### Các lệnh bảo trì thường dùng
```bash
# Cập nhật code / config mới và khởi động lại an toàn (không mất dữ liệu SQLite)
git pull
docker compose up -d --build

# Xem nhanh lịch sử tín hiệu đã lưu trong SQLite
sqlite3 data/signals.db "SELECT signal_id, direction, entry, stop_loss, tp1, status, realized_r FROM signals ORDER BY timestamp DESC LIMIT 10;"

# Dừng bot an toàn (graceful shutdown)
docker compose down
```

### Kiểm soát dung lượng ổ đĩa 24/7
- Python log trong `logs/bot.log` tự xoay vòng tối đa **5 file × 5 MB = 25 MB**.
- Docker container log tự giới hạn tối đa **3 file × 10 MB = 30 MB**.
- File SQLite `data/signals.db` chỉ tăng vài KB mỗi tháng.
