# Multi-Asset Realtime Trading Signal System (XAUUSD & BTCUSDT)

Hệ thống phát hiện và gửi tín hiệu giao dịch realtime (**Signal-Only qua Telegram**) theo kỷ luật định lượng nghiêm ngặt, vận hành **24/7 trên VPS Linux bằng Docker**.

Toàn bộ hệ thống được tổ chức thành **1 lõi dùng chung** (`pipeline`, `indicators`, `trade_planner`, `backtest`, `state_store`, `telegram`, `live_runner`) và **các nhánh tài sản/chiến lược độc lập** để tinh chỉnh, backtest và triển khai tách biệt mà không ảnh hưởng lẫn nhau.

---

## 1. Tổng quan 3 Bot đang vận hành song song

| Container / Nhánh | Tài sản & Nguồn dữ liệu | Chiến lược kích hoạt | Biểu tượng & Mã Telegram | DB & Log riêng | Trạng thái |
|---|---|---|---|---|---|
| **`gold-signal-bot`** | `XAUUSD` · Twelve Data (lọc cuối tuần, ngày lễ, chuẩn hóa NY-Close) | **3-Engine Gold Swing:** `4H Donchian-20`, `1D Dip-Buy`, `4H Pullback-BO8` (`0.75%/nhánh`) | 🟡 `TÍN HIỆU VÀNG` · `#XAUUSD-DC4H/DIP1D/PB4H-...` | `data/signals.db` · `logs/bot.log` | Forward test đóng băng |
| **`btc-signal-bot`** | `BTCUSDT` · Binance Spot Public API (24/7 UTC) | **BTC CORE (`btc_turtle_4h`):** `1H Donchian 96H + 4H EMA50/200 + Exit DC36` (`0.50%`, `MaxLev 2x`) | 🟠 `TÍN HIỆU BITCOIN` · `#BTCUSDT-BTC96-...` | `data/btc_signals.db` · `logs/btc_slippage_log.csv` | Forward test đóng băng |
| **`btc-h2b-signal-bot`** | `BTCUSDT` · Binance USDT-M Futures Public API (24/7 UTC) | **BTC H2B (`btc_h2b_orderflow`):** `24h Net Taker USD Delta Z>=2.0 + 4H EMA50/200 + Exit DC36` (`0.50%`, `MaxLev 2x`) | 🔵 `TÍN HIỆU BITCOIN [H2B ORDER-FLOW]` · `#BTCUSDT-H2B24-...` | `data/btc_h2b_signals.db` · `logs/btc_h2b_bot.log` · `logs/btc_h2b_slippage_log.csv` | Forward test đóng băng |

---

## 2. Nguyên tắc thiết kế cốt lõi

- **Dùng chung 100% lõi Backtest & Live:** Chỉ báo, đồng bộ đa khung, điều kiện vào/thoát lệnh và quản trị rủi ro chạy trên cùng một codebase — loại bỏ sai lệch giữa kiểm thử và thực tế.
- **Chống Lookahead Bias & Chống Repaint tuyệt đối:**
  - Chỉ đánh giá trên nến **đã đóng cửa** (`drop_unclosed_candles`).
  - Đồng bộ đa khung `1H → 4H/1D` chỉ ghép các nến khung lớn có `htf_close_time <= entry_close_time`.
  - Mọi nhánh đều có **Truncation Test** (cắt dữ liệu tại thời điểm `t`, toàn bộ tín hiệu trước `t` phải bất biến).
- **Quản trị chi phí & đo trượt giá thật:**
  - Mô phỏng kiểm chứng BTC tính đủ phí taker (`10 bps`), trượt giá (`5–10 bps`) và **Funding Rate 8h thật của Binance**.
  - Ở chế độ Live, bot BTC tự động gọi Ticker API ngay giây phát tín hiệu để ghi nhận **giá tín hiệu vs giá thị trường lúc gửi** ra cả Telegram và file CSV đo trượt giá thật.
- **Kỷ luật Forward Test & Kill-Switch:** Mỗi nhánh đều có tài liệu đăng ký trước điều kiện dừng (Kill-Switch) và nguyên tắc không chỉnh sửa tham số trong suốt kỳ forward test.

---

## 3. Cấu trúc thư mục

```text
├── config/
│   ├── config.yaml                       # Nhánh Vàng (XAUUSD 3-Engine — Twelve Data)
│   ├── btc.yaml                          # Nhánh BTC CORE (1H DC96 + 4H EMA — Binance Spot)
│   └── btc_h2b.yaml                      # Nhánh BTC H2B (24h USD Delta Z>=2.0 — Binance Futures)
├── docs/
│   ├── architecture.md                   # Kiến trúc hệ thống đa tài sản & luồng dữ liệu
│   ├── strategy_spec.md                  # Đặc tả toán học chi tiết cho Gold, BTC CORE & BTC H2B
│   ├── testing.md                        # Tài liệu Unit Test, Backtest & Kiểm toán định lượng
│   ├── deployment_vps.md                 # Hướng dẫn deploy & vận hành 3 bot trên VPS Linux
│   ├── roadmap.md                        # Lộ trình phát triển & trạng thái các giai đoạn
│   ├── sealed_test_preregistration.md    # [Đóng băng] Đăng ký trước Sealed Test nhánh Vàng
│   ├── forward_test_protocol.md          # [Đóng băng] Giao thức Forward Test & Kill-Switch Vàng
│   ├── btc_forward_test_protocol.md      # [Đóng băng] Giao thức Forward Test & Kill-Switch BTC CORE
│   └── btc_h2b_sealed_preregistration.md # [Đóng băng] Đăng ký trước Sealed Vault BTC H2B
├── src/
│   ├── config.py                         # [Core] Đọc YAML, .env và RotatingFileHandler logging
│   ├── models.py                         # [Core] Domain models (Candle + Order-Flow, TradePlan, TradeStatus)
│   ├── data/
│   │   ├── pipeline.py                   # [Core] Làm sạch, lọc cuối tuần/lễ NY-Close, resample & align MTF
│   │   └── providers/                    # TwelveDataProvider, BinanceProvider (Spot/Futures), CsvDataProvider
│   ├── features/                         # [Core] Chỉ báo nhân quả (EMA, RSI, ATR, ADX, MACD) & Registry
│   ├── strategy/
│   │   ├── base.py & factory.py          # [Core] BaseStrategy (evaluate + should_exit) & Factory đăng ký
│   │   ├── filters.py                    # Bộ lọc phiên Vàng, ngày lễ & nến tin sốc
│   │   ├── gold_swing.py                 # [Nhánh Vàng] CORE — 4H Donchian-20 Breakout
│   │   ├── gold_daily_dip.py             # [Nhánh Vàng] S1 — 1D RSI(5) Dip-Buy
│   │   ├── gold_pullback_bo.py           # [Nhánh Vàng] S4 — 4H Pullback EMA20 + Breakout 8
│   │   └── btc/
│   │       ├── turtle_breakout.py        # [Nhánh BTC] BtcTurtleBreakoutStrategy (CORE DC96 / FAST DC72)
│   │       └── orderflow_delta.py        # [Nhánh BTC] BtcOrderFlowDeltaStrategy (H2B 24h USD Delta Z-score)
│   ├── risk/trade_planner.py             # [Core] Tính SL/TP, trần đòn bẩy, vòng đời fixed_tp & signal_exit
│   ├── backtest/                         # [Core] BacktestEngine (close & next_open) & Metrics định lượng
│   ├── storage/state_store.py            # [Core] SQLite StateStore tách riêng DB theo từng bot
│   ├── notifier/telegram.py              # [Core] TelegramNotifier (nhãn chiến lược, slippage, heartbeat, alert)
│   └── runner/                           # [Core] BacktestRunner & LiveRunner (metals_fx & crypto_24_7)
├── scripts/
│   ├── download_history.py               # Tải dữ liệu lịch sử từ Twelve Data hoặc Binance ra CSV
│   └── run_btc_h2b_sealed_test.py        # Script tái lập kiểm định Sealed Vault cho BTC H2B vs CORE
├── tests/                                # Bộ 30 Unit & Integration Tests cho cả 2 nhánh tài sản
├── Dockerfile & docker-compose.yml       # Cấu hình đóng gói & chạy song song 3 container trên VPS
└── main.py                               # Điểm khởi chạy CLI duy nhất cho mọi nhánh
```

---

## 4. Bắt đầu nhanh (Local)

```bash
# 1. Cài thư viện (Python >= 3.11)
pip install -r requirements.txt

# 2. Tạo file .env (tự tạo cục bộ, KHÔNG commit lên Git)
#    Cần: TWELVEDATA_API_KEY (chỉ nhánh Vàng), TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

# 3. Chạy toàn bộ 30 Unit & Integration Tests
python -m unittest discover -s tests -v

# 4. Kiểm tra kết nối Telegram cho từng nhánh
python main.py --mode test-telegram --config config/config.yaml
python main.py --mode test-telegram --config config/btc.yaml
python main.py --mode test-telegram --config config/btc_h2b.yaml

# 5. Chạy Backtest từng nhánh độc lập
python main.py --mode backtest --config config/config.yaml    # Vàng XAUUSD (22 năm)
python main.py --mode backtest --config config/btc.yaml       # BTC CORE (7 năm)
python main.py --mode backtest --config config/btc_h2b.yaml   # BTC H2B (Futures)

# 6. Chạy thử đúng 1 chu kỳ Live (--once)
python main.py --mode live --config config/config.yaml --once
python main.py --mode live --config config/btc.yaml --once
python main.py --mode live --config config/btc_h2b.yaml --once
```

---

## 5. Bản đồ tài liệu chi tiết

| Tài liệu | Nội dung |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Kiến trúc đa nhánh, luồng dữ liệu Mermaid, trách nhiệm từng module & cơ chế chống repaint/lookahead |
| [docs/strategy_spec.md](docs/strategy_spec.md) | Đặc tả chi tiết công thức chiến lược, quản trị rủi ro và kết quả kiểm chứng cho Gold, BTC CORE & BTC H2B |
| [docs/testing.md](docs/testing.md) | Hướng dẫn chạy 30 Unit Tests, phương pháp kiểm toán định lượng (Monte Carlo, Sealed Vault, chi phí thật) |
| [docs/deployment_vps.md](docs/deployment_vps.md) | Hướng dẫn triển khai Docker 24/7 trên Ubuntu/Rocky Linux, xử lý tường lửa `nftables`, giám sát 3 container |
| [docs/roadmap.md](docs/roadmap.md) | Trạng thái hoàn thành các giai đoạn & định hướng nâng cấp có kiểm soát |
| [docs/forward_test_protocol.md](docs/forward_test_protocol.md) | Điều kiện dừng (Kill-Switch) và quy tắc forward test cho **Nhánh Vàng** |
| [docs/btc_forward_test_protocol.md](docs/btc_forward_test_protocol.md) | Điều kiện dừng (`−20R`) và quy trình đo trượt giá thật cho **BTC CORE** |
| [docs/btc_h2b_sealed_preregistration.md](docs/btc_h2b_sealed_preregistration.md) | Tiêu chí khóa trước & thiết kế kiểm định Sealed Vault cho **BTC H2B Order-Flow** |
