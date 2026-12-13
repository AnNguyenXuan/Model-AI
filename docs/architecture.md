# Kiến Trúc Hệ Thống — Multi-Asset Realtime Signal Bot

Tài liệu mô tả kiến trúc phần mềm tổng thể của hệ thống phát hiện tín hiệu đa tài sản (**Vàng `XAUUSD`** & **Bitcoin `BTCUSDT`**), thiết kế theo mô hình **Shared Core + Independent Asset Branches** nhằm tái sử dụng tối đa tầng hạ tầng đồng thời cô lập hoàn toàn cấu hình, cơ sở dữ liệu và lịch trình chạy của từng chiến lược.

---

## 1. Sơ đồ kiến trúc tổng thể

```mermaid
flowchart TD
    subgraph Providers["1. Data Providers (src/data/providers)"]
        TD["TwelveDataProvider\n(XAUUSD Live · NY-Close)"]
        BN_S["BinanceProvider (Spot)\n(BTC CORE · 24/7 UTC)"]
        BN_F["BinanceProvider (Futures)\n(BTC H2B + Order-Flow · 24/7 UTC)"]
        CSV["CsvDataProvider\n(Offline Backtest)"]
    end

    subgraph Pipeline["2. Shared Data Pipeline (src/data/pipeline.py)"]
        NORM["normalize_gold_feed_candles\n(Chi bat cho TwelveData: loc cuoi tuan/le + NY-Close)"]
        CLEAN["clean_candles -> drop_unclosed_candles -> validate_no_gaps"]
        MTF["resample_candles & align_higher_timeframe\n(Zero-Lookahead: htf_close <= entry_close)"]
        TD --> NORM --> CLEAN
        BN_S --> CLEAN
        BN_F --> CLEAN
        CSV --> CLEAN
        CLEAN --> MTF
    end

    subgraph QuantCore["3. Shared Quant Core (Dung chung 100% Backtest & Live)"]
        FEAT["Feature Registry (src/features)\nEMA, RSI, ATR, ADX, MACD"]
        FACT["Strategy Factory (src/strategy/factory.py)"]
        GOLD_S["Nhanh Vang (src/strategy/gold_*.py)\n4H Donchian · 1D Dip-Buy · 4H Pullback-BO"]
        BTC_S["Nhanh BTC (src/strategy/btc/)\nBtcTurtleBreakout · BtcOrderFlowDelta"]
        PLAN["TradePlanner (src/risk/trade_planner.py)\nfixed_tp | signal_exit · max_leverage · SL/TP"]
        MTF --> FEAT --> FACT
        FACT --> GOLD_S --> PLAN
        FACT --> BTC_S --> PLAN
    end

    subgraph Execution["4. Runners, Isolation & Delivery"]
        BT["BacktestRunner + BacktestEngine\n(close | next_open · Metrics · CSV)"]
        LIVE["LiveRunner 24/7\n(metals_fx | crypto_24_7 · Slippage Audit)"]
        DB["SQLite StateStore (Doc lap tung bot)\nsignals.db | btc_signals.db | btc_h2b_signals.db"]
        SLIP["Slippage Audit CSV\nbtc_slippage_log.csv | btc_h2b_slippage_log.csv"]
        TG["TelegramNotifier\n(Phan mau & nhan chien luoc · Heartbeat · Alert)"]
        PLAN --> BT
        PLAN --> LIVE
        LIVE <--> DB
        LIVE --> SLIP
        LIVE --> TG
    end
```

---

## 2. Phân tách tầng dùng chung vs tầng riêng theo nhánh

### 2.1 Các tầng dùng chung (Shared Core)

| Module | Trách nhiệm | Khả năng cấu hình theo tài sản |
|---|---|---|
| [src/models.py](../src/models.py) | Domain models: `Candle` (OHLCV + `quote_volume`, `trades`, `taker_buy_volume`), `MarketContext`, `SignalCandidate`, `TradePlan`, `TradeStatus` (`ACTIVE`, `TP1_HIT`, `TP2_HIT`, `SL_HIT`, `BE_HIT`, `SIGNAL_EXIT`, `EXPIRED`) | Các trường order-flow mặc định bằng `0`, tương thích ngược 100% với Vàng |
| [src/config.py](../src/config.py) | Nạp YAML + `.env` (không ghi đè env hệ thống) và khởi tạo `RotatingFileHandler` | Đọc bất kỳ file `--config` nào (`config.yaml`, `btc.yaml`, `btc_h2b.yaml`) |
| [src/data/pipeline.py](../src/data/pipeline.py) | Chuẩn hóa dữ liệu nến, lọc nến chưa đóng, phát hiện khoảng trống, tổng hợp khung lớn (`15m/30m/1h/4h/1d`) và căn chỉnh đa khung chống lookahead | Tự bật/tắt lọc nghỉ cuối tuần theo `ignore_gold_market_breaks` & `normalize_ny_close` |
| [src/features/](../src/features/registry.py) | Tính toàn bộ chỉ báo kỹ thuật nhân quả (`EMA`, `RSI`, `ATR`, `ADX`, `MACD`) qua `INDICATOR_REGISTRY` | Khai báo động bộ chỉ báo từng khung trong mục `features:` của YAML |
| [src/strategy/base.py](../src/strategy/base.py) & [factory.py](../src/strategy/factory.py) | Interface `BaseStrategy` (`evaluate(ctx)` bắt buộc + `should_exit(ctx, trade)` tùy chọn) và Factory khởi tạo danh sách `EngineSpec` | Thêm chiến lược mới chỉ cần tạo class mới và đăng ký 1 dòng trong `_STRATEGY_CLASSES` |
| [src/risk/trade_planner.py](../src/risk/trade_planner.py) | Tính Entry, SL, TP1/TP2, giới hạn đòn bẩy thực tế (`max_leverage`), lọc SL quá nhỏ (`min_sl_pct`) và quản lý vòng đời lệnh | Hỗ trợ 2 chế độ thoát: `fixed_tp` (Vàng) và `signal_exit` (BTC) |
| [src/backtest/](../src/backtest/engine.py) | Mô phỏng Multi-Engine tuần tự từng nến + thống kê định lượng (`PF`, `Expectancy`, `Sharpe`, `Max DD`, theo từng Engine & từng năm) | Hỗ trợ `execution_mode: close` (Vàng) và `next_open` (BTC), `bars_per_year` theo `market_profile` |
| [src/storage/state_store.py](../src/storage/state_store.py) | Lưu trữ bền vững tín hiệu và khóa trạng thái `kv_state` trong SQLite (đóng kết nối an toàn qua context manager) | Mỗi bot trỏ vào file `.db` riêng, cô lập tuyệt đối |
| [src/notifier/telegram.py](../src/notifier/telegram.py) | Gửi tin nhắn HTML an toàn (escape HTML, retry có backoff), hiển thị nhãn chiến lược, mã `#SignalID`, giá thị trường lúc gửi & trượt giá `bps` | Cấu hình màu biểu tượng (`🟡`/`🟠`/`🔵`), tên tài sản, tên bot, hướng dẫn quản lý lệnh |
| [src/runner/](../src/runner/live_runner.py) | `BacktestRunner` và `LiveRunner` vận hành 24/7 theo nhịp đóng nến | Hỗ trợ `market_profile: metals_fx` (nghỉ cuối tuần Vàng) và `crypto_24_7` (chạy 24/7) |

### 2.2 Các nhánh tách riêng (Asset-Specific Branches)

- **Nhánh Vàng (`XAUUSD`):**
  - Config: [config/config.yaml](../config/config.yaml)
  - Provider: [src/data/providers/twelvedata.py](../src/data/providers/twelvedata.py) (`normalize_ny_close = True`, tự lọc nến giả cuối tuần & ngày lễ)
  - Chiến lược: `src/strategy/gold_swing.py`, `gold_daily_dip.py`, `gold_pullback_bo.py`, `filters.py`
- **Nhánh Bitcoin (`BTCUSDT`):**
  - Config: [config/btc.yaml](../config/btc.yaml) (CORE) và [config/btc_h2b.yaml](../config/btc_h2b.yaml) (H2B)
  - Provider: [src/data/providers/binance.py](../src/data/providers/binance.py) (`normalize_ny_close = False`, hỗ trợ cả `spot` và `futures`, kèm `fetch_live_price()` qua Ticker API)
  - Chiến lược: [src/strategy/btc/turtle_breakout.py](../src/strategy/btc/turtle_breakout.py) và [src/strategy/btc/orderflow_delta.py](../src/strategy/btc/orderflow_delta.py)

---

## 3. Các cơ chế đảm bảo độ tin cậy & tính toàn vẹn định lượng

### 3.1 Chống Lookahead Bias tuyệt đối (`align_higher_timeframe`)
- Mỗi nến khung vào lệnh đóng tại `entry_close_ts = c_entry.timestamp + entry_tf_sec`.
- Hệ thống chỉ ghép với nến khung lớn (`4h`, `1d`) có `htf_close_ts = c_htf.timestamp + htf_tf_sec <= entry_close_ts`.
- Mọi chỉ báo rolling (Donchian `96H`/`36H`, Z-score `168H`) chỉ sử dụng các nến **đứng trước nến hiện tại** (`recent[-(N+1):-1]` hoặc `prior` loại trừ giá trị hiện tại).

### 3.2 Chống Repaint trong chế độ Live (`drop_unclosed_candles`)
- `LiveRunner` tính chính xác mốc đóng nến kế tiếp theo `entry_tf_sec` cộng thêm độ trễ an toàn (`15s` với Twelve Data, `10s` với Binance).
- Trước khi tính chỉ báo, mọi nến có `timestamp + tf_sec > candle_ref_ts` đều bị loại bỏ.
- Với Twelve Data (`XAU/USD`), `candle_ref_ts` được quy đổi sang cùng hệ giờ `NY-Close` (`utc_to_ny_close_ts`) trước khi kiểm tra để khớp 100% với lịch sử dữ liệu huấn luyện.

### 3.3 Lọc dữ liệu lỗi cuối tuần & ngày lễ (riêng cho Vàng)
Vàng được bảo vệ bởi **2 lớp độc lập**:
1. **Lớp lịch trình (`LiveRunner`):** Khi `market_profile != "crypto_24_7"`, `is_gold_market_open()` chặn không gọi API trong khung đóng cửa cuối tuần (Thứ Sáu `22:00 UTC` → Chủ Nhật `22:00 UTC`).
2. **Lớp nạp dữ liệu (`TwelveDataProvider`):** Hàm `normalize_gold_feed_candles()` tự động loại bỏ mọi nến rác Thứ Bảy, Chủ Nhật và ngày lễ lớn (New Year, Good Friday, Christmas) ngay khi nhận dữ liệu từ API.

### 3.4 Chống gửi trùng & đo trượt giá thật (Idempotency & Slippage Audit)
- Mỗi tín hiệu có `signal_id` tất định theo dạng `<SYMBOL>-<TAG>-YYYYMMDD-HHMM` làm `PRIMARY KEY` trong SQLite (vd: `XAUUSD-DC4H-20260501-1600`, `BTCUSDT-BTC96-20260501-0800`, `BTCUSDT-H2B24-20260501-0800`).
- `last_processed_1h_ts` và `last_eval_ts:<engine>` lưu bền vững trong bảng `kv_state`, đảm bảo khởi động lại container không gây gửi trùng tín hiệu.
- Khi `live.slippage_log_path` được cấu hình (bật trên cả 2 bot BTC), ngay tại thời điểm phát `ENTRY` hoặc `SIGNAL_EXIT`, `LiveRunner` gọi `provider.fetch_live_price()` để ghi append-only `signal_price`, `bot_market_price`, `bot_slippage_bps`, `latency_sec` vào CSV và hiển thị trực tiếp trên Telegram.

### 3.5 Cô lập hoàn toàn 3 container Docker trên VPS
3 container (`gold-signal-bot`, `btc-signal-bot`, `btc-h2b-signal-bot`) dùng chung một `Dockerfile` Python 3.11-slim chạy user non-root (`botuser`), chỉ khác câu lệnh `--config`, và mỗi container ghi vào file SQLite/log riêng trong volume `./data` và `./logs`. Việc cập nhật hoặc khởi động lại một nhánh (`docker compose up -d --no-deps <service>`) không gây gián đoạn các nhánh còn lại.
