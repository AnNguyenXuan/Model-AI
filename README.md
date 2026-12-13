# Gold Signal Bot (XAUUSD Realtime Signal System)

Hệ thống phát hiện tín hiệu giao dịch Vàng (`XAUUSD`) tự động theo phong cách **Swing đa khung (4H/1D + 1H)**, tính sẵn **Entry / Stop Loss / TP1 / TP2** theo cấu trúc và ATR, gửi cảnh báo realtime qua **Telegram** và vận hành **24/7 trên VPS Linux bằng Docker**.

## Tính năng chính

- **Dùng chung 1 lõi cho Backtest & Live:** Mọi bước tính chỉ báo (`EMA`, `RSI`, `ATR`, `ADX`), lọc xu hướng 4H/1D, tìm điểm hồi 1H và lập kế hoạch SL/TP đều chạy chung một pipeline — loại bỏ sai lệch giữa kiểm thử và thực tế.
- **Chống Lookahead Bias & Chống Repaint tuyệt đối:**
  - Chỉ đánh giá trên nến 1H **đã đóng cửa** (`HH:00:15 UTC`).
  - Đồng bộ đa khung `1H -> 4H/1D` đảm bảo tại nến 1H chỉ đọc nến 4H/1D đã đóng trước hoặc cùng thời điểm.
- **Chiến lược đặc thù cho Vàng (4 lớp lọc):** Xu hướng 4H/1D + `ADX >= 20` + Pullback vùng giá trị 1H + chặn giờ rollover giãn spread (`21-22h UTC`), sát giờ đóng cửa Thứ 6 và nến tin sốc (`> 2.5 ATR`).
- **Quản lý vòng đời tín hiệu bền vững (SQLite):** Tự động theo dõi tín hiệu đang mở, gửi cập nhật Telegram khi chạm **TP1 (gợi ý dời SL về hòa vốn)**, **TP2**, **SL**, **BE** hoặc **Hết hạn**, và chống spam trùng tín hiệu ngay cả khi VPS khởi động lại.
- **Giám sát 24/7:** Daily Heartbeat lúc 08:00 giờ VN, cảnh báo lỗi API liên tiếp qua Telegram, log xoay vòng tránh đầy đĩa.

## Cấu trúc thư mục

```text
├── config/config.yaml           # Toàn bộ tham số chiến lược, risk, phiên, Telegram
├── docs/
│   ├── architecture.md          # Kiến trúc tổng thể & luồng dữ liệu
│   ├── strategy_spec.md         # Đặc tả toán học chiến lược & SL/TP
│   ├── deployment_vps.md        # Hướng dẫn deploy Docker 24/7 trên VPS Linux
│   └── roadmap.md               # Lộ trình nâng cấp dài hạn
├── src/
│   ├── config.py                # Đọc YAML, .env và RotatingFileHandler logging
│   ├── models.py                # Domain models (Candle, MarketContext, TradePlan...)
│   ├── data/                    # Providers (Twelve Data, CSV) & MTF Pipeline
│   ├── features/                # Chỉ báo nhân quả (EMA, RSI, ATR, ADX, MACD) & Registry
│   ├── strategy/                # Bộ lọc phiên/biến động Vàng & GoldSwingStrategy
│   ├── risk/                    # TradePlanner tính SL/TP + theo dõi vòng đời lệnh
│   ├── backtest/                # Backtest Engine (có spread) & Metrics định lượng
│   ├── storage/                 # SQLite StateStore chống trùng & lưu trạng thái
│   ├── notifier/                # TelegramNotifier (HTML safe, retry, heartbeat, alert)
│   └── runner/                  # BacktestRunner & LiveRunner 24/7
├── scripts/download_history.py  # Tải dữ liệu lịch sử XAU/USD ra CSV để backtest
├── tests/                       # Bộ unit test kiểm chứng toàn bộ hệ thống
├── Dockerfile & docker-compose.yml
└── main.py                      # Điểm khởi chạy CLI duy nhất
```

## Bắt đầu nhanh (Local)

```bash
# 1. Cài thư viện
pip install -r requirements.txt

# 2. Tạo file .env từ mẫu và điền API Key Twelve Data + Telegram Token/Chat ID
cp .env.example .env

# 3. Kiểm tra kết nối Telegram
python main.py --mode test-telegram

# 4. Tải dữ liệu lịch sử XAUUSD và chạy Backtest kiểm chứng
python scripts/download_history.py --start-date 2024-01-01 --end-date 2025-12-31
python main.py --mode backtest --provider csv

# 5. Chạy thử 1 chu kỳ Live
python main.py --mode live --once

# 6. Chạy Unit Tests
python -m unittest discover -s tests -v
```

Xem chi tiết kiến trúc tại [docs/architecture.md](docs/architecture.md), đặc tả chiến lược tại [docs/strategy_spec.md](docs/strategy_spec.md) và hướng dẫn chạy 24/7 trên VPS Linux tại [docs/deployment_vps.md](docs/deployment_vps.md).
