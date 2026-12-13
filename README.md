# Multi-Asset Realtime Signal System (Gold XAUUSD & Bitcoin BTCUSDT)

Hệ thống phát hiện tín hiệu giao dịch tự động tách thành **2 nhánh độc lập** dùng chung một lõi (pipeline, indicators, backtest, trade planner, SQLite state store, Telegram, LiveRunner 24/7):

1. **Nhánh Vàng (`config/config.yaml` — Twelve Data):** 3-Engine Swing đa khung `1H/4H/1D`, lọc cuối tuần & giờ NY-Close, chốt theo `TP1/TP2`.
2. **Nhánh Bitcoin (`config/btc.yaml` — Binance Public API 24/7):** 2-Engine Short-Term Turtle (`1H DC96 + 4H EMA50/200` và `1H DC72`), 2 chiều `BUY/SELL`, cắt lỗ cứng `2.5 ATR` (trần đòn bẩy `2.0x`) và thoát lệnh chủ động theo kênh Donchian `36H` (`SIGNAL_EXIT`).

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
├── config/
│   ├── config.yaml              # Nhánh Vàng (XAUUSD — Twelve Data, đóng băng)
│   └── btc.yaml                 # Nhánh Bitcoin (BTCUSDT — Binance 24/7)
├── docs/
│   ├── architecture.md          # Kiến trúc tổng thể & luồng dữ liệu
│   ├── strategy_spec.md         # Đặc tả toán học chiến lược & SL/TP
│   ├── deployment_vps.md        # Hướng dẫn deploy Docker 24/7 trên VPS Linux
│   └── roadmap.md               # Lộ trình nâng cấp dài hạn
├── src/
│   ├── config.py                # [Dùng chung] Đọc YAML, .env và RotatingFileHandler logging
│   ├── models.py                # [Dùng chung] Domain models (Candle, MarketContext, TradePlan...)
│   ├── data/                    # Providers (TwelveData, Binance, CSV) & MTF Pipeline
│   ├── features/                # [Dùng chung] Chỉ báo nhân quả (EMA, RSI, ATR, ADX, MACD)
│   ├── strategy/
│   │   ├── gold_*.py            # [Nhánh Vàng] 3-Engine Swing (DC4H, Dip-Buy 1D, Pullback-BO)
│   │   └── btc/                 # [Nhánh BTC] BtcTurtleBreakoutStrategy (1H DC + Exit DC36)
│   ├── risk/                    # [Dùng chung] TradePlanner (fixed_tp & signal_exit, max_leverage)
│   ├── backtest/                # [Dùng chung] Backtest Engine (close & next_open) & Metrics
│   ├── storage/                 # [Dùng chung] SQLite StateStore (tách riêng DB cho Gold & BTC)
│   ├── notifier/                # [Dùng chung] TelegramNotifier (hỗ trợ nhiều tài sản & SIGNAL_EXIT)
│   └── runner/                  # [Dùng chung] BacktestRunner & LiveRunner (metals_fx & crypto_24_7)
├── scripts/download_history.py  # Tải dữ liệu lịch sử từ Twelve Data hoặc Binance ra CSV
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

# 4. Chạy Backtest từng nhánh độc lập
python main.py --mode backtest --config config/config.yaml   # Nhánh Vàng (XAUUSD)
python main.py --mode backtest --config config/btc.yaml      # Nhánh Bitcoin (BTCUSDT)

# Tải dữ liệu mới từ Binance cho BTC (không cần API key):
python scripts/download_history.py --provider binance --symbol BTCUSDT --timeframe 1h --start-date 2020-01-01 --end-date 2026-12-31

# 5. Chạy thử 1 chu kỳ Live cho từng nhánh
python main.py --mode live --config config/config.yaml --once
python main.py --mode live --config config/btc.yaml --once

# 6. Chạy Unit Tests (cả 2 nhánh)
python -m unittest discover -s tests -v
```

Xem chi tiết kiến trúc tại [docs/architecture.md](docs/architecture.md), đặc tả chiến lược tại [docs/strategy_spec.md](docs/strategy_spec.md) và hướng dẫn chạy 24/7 trên VPS Linux tại [docs/deployment_vps.md](docs/deployment_vps.md).
