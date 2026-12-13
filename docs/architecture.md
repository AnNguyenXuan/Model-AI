# Kiến Trúc Hệ Thống — Gold Signal Bot (XAUUSD)

## 1. Sơ đồ luồng dữ liệu

```mermaid
flowchart TD
    subgraph DataLayer["1. Data Layer (src/data)"]
        TD["TwelveDataProvider (Live REST API)"]
        CSV["CsvDataProvider (Backtest CSV)"]
        PIPE["Pipeline: clean -> drop_unclosed -> validate_no_gaps -> align_mtf"]
        TD --> PIPE
        CSV --> PIPE
    end

    subgraph QuantCore["2. Quant Core (Dung chung 100% Backtest & Live)"]
        FEAT["Feature Registry (EMA, RSI, ATR, ADX)"]
        STRAT["GoldSwingStrategy (4H/1D Trend + 1H Pullback + Filters)"]
        PLAN["TradePlanner (SL Swing+ATR, TP1 1.5R, TP2 2.5R, Lifecycle)"]
        PIPE --> FEAT
        FEAT --> STRAT
        STRAT --> PLAN
    end

    subgraph Delivery["3. Execution Modes"]
        BT["BacktestRunner -> BacktestEngine + Metrics + CSV"]
        LIVE["LiveRunner 24/7 (HH:00:15 UTC)"]
        DB["SQLite StateStore (data/signals.db)"]
        TG["TelegramNotifier (Signal, TP/SL Update, Heartbeat, Error Alert)"]
        PLAN --> BT
        PLAN --> LIVE
        LIVE <--> DB
        LIVE --> TG
    end
```

## 2. Phân tách trách nhiệm từng module

| Module | Trách nhiệm chính | Không làm gì |
|---|---|---|
| `src/models.py` | Định nghĩa cấu trúc dữ liệu chuẩn (`Candle`, `MarketContext`, `SignalCandidate`, `TradePlan`) | Không chứa logic API hay tính toán |
| `src/data/providers/` | Lấy dữ liệu thô từ Twelve Data hoặc file CSV theo interface `MarketDataProvider` | Không tính chỉ báo, không quyết định giao dịch |
| `src/data/pipeline.py` | Làm sạch OHLC, lọc nến chưa đóng, phát hiện gap, resample và đồng bộ đa khung chống lookahead | Không biết chiến lược là gì |
| `src/features/` | Tính chỉ báo kỹ thuật nhân quả và ánh xạ động qua `INDICATOR_REGISTRY` | Không biết đến SL/TP hay Telegram |
| `src/strategy/` | Đánh giá xu hướng 4H/1D, lọc phiên/tin sốc Vàng và phát hiện `SignalCandidate` | Không tự tính SL/TP, không lưu DB |
| `src/risk/trade_planner.py` | Tính Entry/SL/TP1/TP2 theo cấu trúc + ATR và cập nhật vòng đời lệnh (`ACTIVE -> TP1/TP2/SL/BE`) | Không gửi tin nhắn, không gọi API |
| `src/backtest/` | Mô phỏng khớp lệnh tuần tự có spread và xuất báo cáo định lượng | Không thay đổi logic chiến lược |
| `src/storage/state_store.py` | Lưu bền vững tín hiệu và khóa chống trùng trong SQLite | Không chứa quy tắc giao dịch |
| `src/notifier/telegram.py` | Format tin nhắn HTML an toàn và gửi lên Telegram có retry | Không truy vấn dữ liệu giá |
| `src/runner/` | Điều phối toàn bộ chu trình Backtest hoặc Live 24/7 | Không viết lại công thức chỉ báo/chiến lược |

## 3. Các cơ chế đảm bảo độ tin cậy

1. **Chống Lookahead Bias tuyệt đối (`align_higher_timeframe`):**
   - Mỗi nến 1H đóng tại `t_1h_close = c1h.timestamp + 3600`.
   - Hệ thống chỉ ghép với nến 4H có `c4h.timestamp + 14400 <= t_1h_close` và nến 1D có `c1d.timestamp + 86400 <= t_1h_close`.
2. **Chống Repaint trong chế độ Live (`drop_unclosed_candles`):**
   - LiveRunner thức dậy vào `HH:00:15 UTC` (sau khi nến 1H đóng 15 giây) và tự động loại bỏ mọi nến có `timestamp + tf_sec > now`.
3. **Tính tất định & Chống gửi trùng (Idempotency):**
   - Mỗi tín hiệu có `signal_id = XAUUSD-YYYYMMDD-HHMM` gắn với mốc đóng nến và là `PRIMARY KEY` trong SQLite.
   - Dù container Docker khởi động lại nhiều lần trong cùng 1 giờ, `last_processed_1h_ts` và `save_signal()` đảm bảo tuyệt đối không gửi trùng tin nhắn Telegram.
4. **Dễ mở rộng:**
   - Đổi nguồn giá (ví dụ sang OANDA): thêm 1 file implement `MarketDataProvider` trong `src/data/providers/`.
   - Thêm chiến lược mới (hoặc bộ lọc ML): thêm 1 class kế thừa `BaseStrategy` trong `src/strategy/`.
