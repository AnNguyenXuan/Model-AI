# Tài Liệu Kiểm Thử & Kiểm Toán Định Lượng (Testing & Quant Audit Guide)

Tài liệu mô tả toàn bộ 3 tầng kiểm thử của hệ thống: **(1) Unit & Integration Tests tự động**, **(2) Kiểm toán định lượng chống gian lận / lookahead**, và **(3) Giám sát kiểm chứng thực chiến (Forward Test & Slippage Audit)**.

---

## 1. Bộ Unit & Integration Tests tự động (`30` tests)

Hệ thống dùng thư viện chuẩn `unittest` của Python (không cần cài thêm pytest).

### Chạy toàn bộ bộ test
```bash
# Windows (venv cục bộ)
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Linux / macOS / bên trong container Docker
python -m unittest discover -s tests -v
```

### Danh mục chi tiết 5 file test

| File test | Số test | Phạm vi kiểm chứng |
|---|---:|---|
| [tests/test_indicators.py](../tests/test_indicators.py) | `6` | Độ chính xác toán học của `EMA`, `RSI` (Wilder, chuỗi phẳng/tăng tuyệt đối), `ATR`, `ADX` và giải nén động từ `INDICATOR_REGISTRY` (`MACD` & chỉ báo đơn) |
| [tests/test_pipeline.py](../tests/test_pipeline.py) | `6` | Làm sạch & khử trùng OHLC (`clean_candles`), loại nến chưa đóng (`drop_unclosed_candles`), đọc CSV dấu `;` và ngày `.` không cắt cụt, phát hiện gap, đồng bộ đa khung `align_higher_timeframe` không lookahead, chuẩn hóa NY-Close DST & lọc nến cuối tuần/ngày lễ Vàng |
| [tests/test_strategy_and_planner.py](../tests/test_strategy_and_planner.py) | `7` | Cả 3 nhánh Vàng (`CORE 4H Donchian`, `S1 1D Dip-Buy`, `S4 4H Pullback-BO8`), từ chối nến tin sốc `> 2.5 ATR`, từ chối khi `1D` ngược pha, vòng đời `TradePlanner` (`TP1` giữ nguyên SL, kiểm tra SL trước TP trong cùng nến) |
| [tests/test_backtest_and_live.py](../tests/test_backtest_and_live.py) | `4` | Backtest 3-Engine end-to-end, cô lập trạng thái SQLite theo từng Engine & chống trùng `signal_id`, định dạng HTML escape Telegram có nhãn chiến lược, tính idempotent của `LiveRunner.run_once()` |
| [tests/test_btc_branch.py](../tests/test_btc_branch.py) | `7` | `BinanceProvider` (Spot & Futures URL, `normalize_ny_close=False`, parse OHLCV + `quote_volume`/`trades`/`taker_buy_volume`, `fetch_live_price`), `resample_candles` khung dưới 1H (`15m → 30m`), cấu hình `config/btc.yaml` (CORE-only `0.50%`, FAST tắt, trần đòn bẩy `2.0x`), cấu hình `config/btc_h2b.yaml` (`futures`, DB riêng), **Zero-Lookahead Truncation Test** cho cả `BtcTurtleBreakoutStrategy` lẫn `BtcOrderFlowDeltaStrategy`, lịch trình 24/7 `LiveRunner`, định dạng Telegram `SIGNAL_EXIT` + nhãn chiến lược + ghi file CSV đo trượt giá |

---

## 2. Kiểm thử không hồi quy bằng Backtest chuẩn

Mỗi khi thay đổi tầng lõi dùng chung (`src/models.py`, `pipeline.py`, `trade_planner.py`, `backtest/engine.py`, `live_runner.py`), bắt buộc chạy lại 3 kiểm chứng sau:

### 2.1 Nhánh Vàng (22 năm `2004–2026` — Chuẩn không hồi quy)
```bash
python main.py --mode backtest --config config/config.yaml
```
Kết quả chuẩn phải khớp tuyệt đối từng chữ số:
- `125,206` nến `1H` → **`749` lệnh** (`420` thắng / `329` thua)
- Win Rate: **`56.07%`** | TP1 Rate: **`51.54%`** | Profit Factor: **`1.64`**
- Tổng R: **`+203.26R`** (`+0.271R`/lệnh) | Vốn `\$10,000 → \$44,364.68` | Max DD: **`10.06%`** | Sharpe: **`1.27`**

### 2.2 Nhánh BTC CORE (7 năm `2020–2026`)
```bash
python main.py --mode backtest --config config/btc.yaml
```
Kết quả chuẩn (baseline `10 bps`, rủi ro `0.50%`, `MaxLev 2.0x`, `next_open`):
- `60,896` nến `1H` → **`293` lệnh** (`84` thắng / `209` thua)
- Win Rate: **`28.67%`** | Profit Factor: **`1.77`** | Tổng R: **`+157.00R`** (`+0.536R`/lệnh) | Max DD: **`7.73%`**

### 2.3 Kiểm định Sealed Vault BTC H2B vs CORE (Binance Futures + Phí/Funding thật)
```bash
python scripts/run_btc_h2b_sealed_test.py
```
Kết quả chuẩn trên giai đoạn khóa kín `2026-04-01 → 2026-12-13` (`10 bps` taker + `5 bps` slip + Funding 8h thật):
- **`H2B`:** `22` lệnh (`13B/9S`) | WR `40.9%` | PF **`3.23`** | Exp **`+1.448R`** | Tổng **`+31.85R`** | Max R DD **`-4.53R`**
- **`CORE`:** `30` lệnh (`14B/16S`) | WR `30.0%` | PF `1.81` | Exp `+0.562R` | Tổng `+16.87R` | Max R DD `-8.43R`

---

## 3. Tiêu chuẩn Kiểm toán Định lượng (Bắt buộc với mọi chiến lược mới)

Không chấp nhận bất kỳ chiến lược mới nào chỉ dựa trên một bảng backtest đẹp. Mọi thay đổi chiến lược phải vượt qua đủ **6 phép thử**:

1. **Zero-Lookahead Truncation Test:** Cắt chuỗi dữ liệu tại thời điểm $t$ bất kỳ; mọi tín hiệu và lệnh đóng trước $t$ phải trùng khớp 100% giữa chuỗi bị cắt và chuỗi đầy đủ. Nến khung lớn (`4H`, `1D`) chỉ được đọc sau khi đóng cửa hoàn toàn.
2. **Khớp lệnh thực tế & bảo thủ:** Vào/thoát lệnh chủ động tại `Open[t+1]`; nếu trong cùng 1 nến giá chạm cả SL và TP thì luôn tính **chạm SL trước**.
3. **Chi phí đầy đủ (Cost & Funding Stress):**
   - Vàng: spread thực tế + trượt giá + kiểm tra ảnh hưởng qua đêm (swap).
   - BTC Futures: tối thiểu `10 bps` taker + `5 bps` trượt giá (và stress ở `10t + 10s`, `10t + 20s`) + **Funding 8h thật** tải từ `/fapi/v1/fundingRate`.
4. **Kiểm định vô hiệu hóa (Random Entry Monte Carlo Null):** Chạy tối thiểu `200` lần vào lệnh ngẫu nhiên có cùng tỷ lệ `BUY/SELL`, cùng SL/Exit và cùng chi phí để đo xem lợi thế đến từ tín hiệu vào hay chỉ từ xu hướng thị trường / cấu trúc thoát lệnh.
5. **Kiểm tra đa kiểm định & vùng lân cận tham số (Plateau & Multiple Testing):** Ghi nhận chính xác tổng số biến thể đã thử; kiểm tra vùng lân cận tham số (ví dụ `Win ∈ {12h, 24h, 36h}` × `Z ∈ {1.75, 2.0, 2.25}`) không bị rơi vách đá khi xê dịch nhỏ.
6. **Sealed Vault chạy đúng MỘT LẦN DUY NHẤT:**
   - Khóa code, config và tiêu chí Đạt/Không đạt vào một Git commit (ghi rõ hash) **trước** khi mở đoạn dữ liệu khóa kín.
   - Chạy đúng 1 lần, báo cáo nguyên trạng kể cả khi FAIL, tuyệt đối không chỉnh tham số rồi chạy lại trên cùng tập khóa kín.

---

## 4. Kiểm thử vận hành Live & Đo trượt giá thực tế

### Kiểm tra nhanh trước khi bật chạy nền
```bash
# Kiểm tra gửi tin nhắn thử Telegram cho từng cấu hình
python main.py --mode test-telegram --config config/config.yaml
python main.py --mode test-telegram --config config/btc.yaml
python main.py --mode test-telegram --config config/btc_h2b.yaml

# Chạy đúng 1 chu kỳ live (--once) không lặp vô hạn
python main.py --mode live --config config/config.yaml --once
python main.py --mode live --config config/btc.yaml --once
python main.py --mode live --config config/btc_h2b.yaml --once
```

### Đối chiếu nhật ký trượt giá thật (`Slippage Audit`)
Cả 2 bot BTC tự động ghi mỗi sự kiện `ENTRY` và `SIGNAL_EXIT` vào:
- `logs/btc_slippage_log.csv` (nhánh `CORE`)
- `logs/btc_h2b_slippage_log.csv` (nhánh `H2B`)

Các cột chính: `signal_id`, `event_type`, `direction`, `candle_close_utc`, `dispatch_utc`, `latency_sec`, `signal_price`, `bot_market_price`, `bot_slippage_bps`, `user_received_price`, `user_slippage_bps`, `notes`.
Người vận hành ghi thêm `user_received_price` ngay khi nhận thông báo Telegram để đo chính xác độ trễ và trượt giá thực tế từ giá đóng nến đến tay người thực thi.
