# ĐĂNG KÝ TRƯỚC KIỂM ĐỊNH KHÓA KÍN (ONE-SHOT SEALED VAULT) — BTC `H2b` ORDER-FLOW DELTA

> **Trạng thái:** Đóng băng tham số & đăng ký tiêu chí **TRƯỚC KHI MỞ** dữ liệu Sealed Vault (`2026-04-01` → `2026-12-13`).
> **Bot `CORE` trên VPS (`171.244.15.193`, commit `3572421`) giữ nguyên 100%, không đụng tới.**

---

## 1. Cấu hình Đóng Băng của `H2b` (`src/strategy/btc/orderflow_delta.py`)

| Tham số | Giá trị đóng băng (KHÔNG ĐỔI sau khi xem kết quả) |
|---|---|
| Nguồn dữ liệu | Binance USDT-M Futures (`/fapi/v1/klines`), `BTCUSDT`, khung `1H` (warm-up từ `2025-11-01`, chỉ tính lệnh mở từ `2026-04-01` → `2026-12-13`) |
| Chỉ báo vào lệnh | `Net Taker USD Delta` cộng dồn `delta_window_bars = 24` giờ, chuẩn hóa Z-score trên `zscore_window_bars = 168` giờ trước đó |
| Ngưỡng kích hoạt | `BUY` khi `Z >= +2.00` và `4H Close > EMA50_4H > EMA200_4H`; `SELL` khi `Z <= -2.00` và `4H Close < EMA50_4H < EMA200_4H` |
| Cắt lỗ cứng | `SL = 2.5 × ATR(14)` khung `1H`, `min_sl_pct = 0.0025`, rủi ro `0.50%/lệnh`, `max_leverage = 2.0x` |
| Thoát lệnh chủ động | `1H Donchian 36H` ngược chiều (`SIGNAL_EXIT`), `max_holding_bars = 1440`, `cooldown = 1` nến |
| Khớp lệnh & Chi phí | Khớp tại `Open[t+1]`, kiểm tra SL trước, **Taker `10 bps` + Trượt giá `5 bps` (báo thêm `10t+10s`) + Funding 8h thật của Binance** |

---

## 2. Tiêu chí ĐẠT / KHÔNG ĐẠT (Chạy đúng MỘT LẦN DUY NHẤT)

Trên giai đoạn khóa kín **`2026-04-01` → `2026-12-13`** (kịch bản chi phí thực tế `10 bps taker + 5 bps slippage + Funding 8h thật`):

1. **Tiêu chí 1 — Kỳ vọng dương sau đủ chi phí:** `Expectancy > 0.0 R/lệnh` (sau taker, trượt giá và funding thật).
2. **Tiêu chí 2 — Chất lượng & kiểm soát rủi ro:** `Profit Factor >= 1.20` **VÀ** `Max Drawdown theo R <= 15.0R`.
3. **Tiêu chí 3 — So sánh công bằng với `CORE` trên các lệnh KHÔNG trùng nhau:**
   - Định nghĩa trùng nhau: hai lệnh (1 của `H2b`, 1 của `CORE`) có khoảng thời gian giữ vị thế `[ts_open, ts_close]` giao nhau (và cùng chiều).
   - Tách rõ và báo cáo đầy đủ:
     - **Lệnh trùng nhau** giữa `H2b` và `CORE`.
     - **Lệnh KHÔNG trùng của riêng `H2b`** (lệnh mà `H2b` vào nhưng `CORE` không giữ vị thế cùng lúc).
     - **Lệnh KHÔNG trùng của riêng `CORE`** (lệnh mà `CORE` vào nhưng `H2b` không giữ vị thế cùng lúc).
   - Để `H2b` chứng minh giá trị gia tăng thực sự so với `CORE`, nhóm lệnh riêng của `H2b` phải có kỳ vọng cao hơn nhóm lệnh riêng của `CORE` (hoặc tổng thể `H2b` vượt trội rõ về `PF`, `Expectancy` và `Max R DD`).

---

## 3. Cam kết Kỷ luật

- Chạy [scripts/run_btc_h2b_sealed_test.py](../scripts/run_btc_h2b_sealed_test.py) **đúng 1 lần duy nhất** sau khi commit này được ghi nhận.
- **Tuyệt đối không đổi `Z`, `delta_window_bars`, `zscore_window_bars`, hay bất kỳ tham số nào sau khi xem kết quả.**
- Mọi kết quả (kể cả nếu FAIL) đều báo cáo nguyên trạng.
