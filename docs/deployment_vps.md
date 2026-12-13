# Hướng Dẫn Triển Khai & Vận Hành 24/7 Trên VPS Linux (Docker)

Tài liệu hướng dẫn triển khai đồng thời cả **3 container tín hiệu độc lập** (`gold-signal-bot`, `btc-signal-bot`, `btc-h2b-signal-bot`) trên VPS Linux (**Ubuntu/Debian** hoặc **Rocky Linux 9.x / RHEL**).

- **Cấu hình VPS tối thiểu:** 1 vCPU, 1 GB RAM, 10 GB ổ cứng (mỗi container chỉ tốn ~35–50 MB RAM).
- **Tính an toàn:** Cả 3 bot chạy ở chế độ **Signal-Only** (chỉ gửi tín hiệu Telegram, không chứa API Key giao dịch sàn, không tự đặt lệnh) và chạy bằng user non-root `botuser` trong Docker.

---

## Bước 1 — Chuẩn bị Secrets (`.env`)

Tạo file `.env` trực tiếp trên VPS (file này đã nằm trong `.gitignore`, **không bao giờ commit lên Git**):

```env
TWELVEDATA_API_KEY=your_real_twelvedata_key
TELEGRAM_BOT_TOKEN=123456789:ABCDEF...
TELEGRAM_CHAT_ID=-1001234567890
LOG_LEVEL=INFO
TZ=UTC
```

- **`TWELVEDATA_API_KEY`:** Chỉ cần cho `gold-signal-bot` (gói Free 800 req/ngày; bot Swing 1H dùng ~24–72 req/ngày).
- **Binance Public API:** `btc-signal-bot` và `btc-h2b-signal-bot` dùng endpoint công khai (`/api/v3/klines`, `/fapi/v1/klines`, `/ticker/price`) nên **không cần Binance API Key**.
- **`TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID`:** Lấy qua `@BotFather` và `https://api.telegram.org/bot<TOKEN>/getUpdates`.

---

## Bước 2 — Cài đặt Docker trên VPS Linux

### 2.1 Trên Ubuntu / Debian
```bash
sudo apt update && sudo apt install -y ca-certificates curl git
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
```

### 2.2 Trên Rocky Linux 9.x / RHEL
```bash
sudo dnf install -y dnf-plugins-core git curl
sudo dnf config-manager --add-repo https://download.docker.com/linux/rhel/docker-ce.repo
sudo dnf install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo systemctl enable --now docker
```

> **Lưu ý tường lửa trên Rocky Linux 9.x (`nftables` / `firewalld`):**
> Nếu VPS dùng `nftables` chính sách `drop` mặc định trên chain `forward`, container Docker sẽ không gọi ra được Internet (lỗi DNS / timeout khi gọi Twelve Data, Binance hoặc Telegram). Cần cho phép lưu lượng `docker0` / `br-*` đi qua `forward` và kiểm tra bằng `docker run --rm curlimages/curl -I https://api.binance.com/api/v3/ping`.

---

## Bước 3 — Clone repo & Khởi chạy 3 Container song song

```bash
# 1. Clone source code vào /opt/gold-signal-bot
git clone https://github.com/AnNguyenXuan/Model-AI.git /opt/gold-signal-bot
cd /opt/gold-signal-bot

# 2. Tạo file .env (điền đủ secrets như Bước 1) và khóa quyền đọc
nano .env
chmod 600 .env

# 3. Đảm bảo thư mục data/ và logs/ có quyền ghi cho botuser (UID 1000)
mkdir -p data logs
chown -R 1000:1000 data logs

# 4. Build image & kiểm tra kết nối Telegram
docker compose build
docker compose run --rm gold-signal-bot python main.py --mode test-telegram --config config/config.yaml

# 5. Khởi chạy toàn bộ 3 bot 24/7
docker compose up -d
```

---

## Bước 4 — Vận hành & Cập nhật an toàn từng nhánh độc lập

> **Nguyên tắc vàng khi đang Forward Test:** Khi cập nhật code cho một nhánh mới, chỉ build và khởi động lại **đúng service cần cập nhật** (`--no-deps`) để không làm gián đoạn các bot đang chạy forward test.

```bash
# Cập nhật riêng 1 bot (vd chỉ khởi động lại btc-h2b-signal-bot, giữ nguyên Gold và BTC CORE)
cd /opt/gold-signal-bot
git pull --ff-only origin main
docker compose build btc-h2b-signal-bot
docker compose up -d --no-deps btc-h2b-signal-bot
```

### Các lệnh giám sát hàng ngày

```bash
# 1. Kiểm tra trạng thái sức khỏe (healthy) của cả 3 container
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.RunningFor}}'

# 2. Xem log realtime của từng bot
docker logs -f --tail=50 gold-signal-bot
docker logs -f --tail=50 btc-signal-bot
docker logs -f --tail=50 btc-h2b-signal-bot

# 3. Xem nhật ký đo trượt giá thật của 2 bot BTC
cat /opt/gold-signal-bot/logs/btc_slippage_log.csv
cat /opt/gold-signal-bot/logs/btc_h2b_slippage_log.csv

# 4. Kiểm tra các tín hiệu gần nhất lưu trong SQLite riêng từng bot
docker exec gold-signal-bot python -c "import sqlite3; c=sqlite3.connect('data/signals.db'); print(c.execute('SELECT signal_id, strategy_name, direction, entry, status, realized_r FROM signals ORDER BY timestamp DESC LIMIT 10').fetchall())"
docker exec btc-signal-bot python -c "import sqlite3; c=sqlite3.connect('data/btc_signals.db'); print(c.execute('SELECT signal_id, strategy_name, direction, entry, status, realized_r FROM signals ORDER BY timestamp DESC LIMIT 10').fetchall())"
docker exec btc-h2b-signal-bot python -c "import sqlite3; c=sqlite3.connect('data/btc_h2b_signals.db'); print(c.execute('SELECT signal_id, strategy_name, direction, entry, status, realized_r FROM signals ORDER BY timestamp DESC LIMIT 10').fetchall())"
```

### Kiểm soát dung lượng ổ đĩa 24/7
- Log file trong `logs/` tự xoay vòng tối đa **5 file × 5 MB = 25 MB** cho mỗi bot.
- Docker `json-file` log tự giới hạn **3 file × 10 MB = 30 MB** cho mỗi container.
- Các file SQLite (`data/signals.db`, `data/btc_signals.db`, `data/btc_h2b_signals.db`) chỉ tăng vài KB mỗi tháng.

### Dừng khẩn cấp (khi chạm Kill-Switch)
```bash
# Dừng riêng 1 nhánh chạm điều kiện dừng (không ảnh hưởng 2 nhánh còn lại)
docker compose stop btc-signal-bot       # nếu BTC CORE chạm -20R
docker compose stop btc-h2b-signal-bot   # nếu BTC H2B chạm -15R
docker compose stop gold-signal-bot      # nếu Vàng chạm điều kiện dừng
```
