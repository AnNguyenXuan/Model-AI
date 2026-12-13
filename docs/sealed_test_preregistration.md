# Pre-Registration — Kiểm Thử Khóa Kín Một Lần Duy Nhất (Sealed Forward Test)

Tài liệu này được viết và **commit đóng băng TRƯỚC KHI tải bất kỳ dữ liệu nào từ ngày `2026-02-01` trở đi**. Tuyệt đối không chỉnh sửa code, config hay tiêu chí sau khi chạy phép thử này.

---

## 1. Hệ thống được đóng băng
- **Mô hình:** Bot 3-Engine Gold Swing Portfolio (`XAU/USD`) cấu hình trong `config/config.yaml`:
  1. `core_4h_donchian` (`4H DONCHIAN`): Donchian-20 4H + 4H EMA50/200 + 1D EMA50 | `SL = 2.5 ATR4H`, `TP1 = 1.2R (50%)`, `TP2 = 3.0R (50%)`, `max_hold = 240` nến 1H | `risk = 0.75%`.
  2. `s1_1d_dip_buy` (`1D DIP-BUY`): 1D EMA50/200 + `RSI(5)[t-1] < 35` + nến ngày đảo chiều tăng | `SL = 2.0 ATR1D`, `TP1 = 1.2R (50%)`, `TP2 = 2.5R (50%)`, `max_hold = 360` nến 1H | `risk = 0.75%`.
  3. `s4_4h_pullback_bo8` (`4H PULLBACK-BO`): Pullback chạm `EMA20_4H` trong 8 nến → phá đỉnh 8 nến 4H + 1D EMA50 | `SL = 2.5 ATR4H`, `TP1 = 1.2R (50%)`, `TP2 = 3.0R (50%)`, `max_hold = 240` nến 1H | `risk = 0.75%`.
- **Giới hạn danh mục:** `max_total_open_signals = 3`, tối đa 1 lệnh/nhánh, cooldown 4 nến 1H.

---

## 2. Giao thức dữ liệu & Chi phí mô phỏng (khóa cứng trước khi chạy)
- **Warm-up chỉ báo:** Nối dữ liệu lịch sử cũ (`2025-01-01` → `2026-01-30` từ CSV nội bộ) với dữ liệu mới tải từ Twelve Data (`2026-02-01` → nến đã đóng mới nhất) chỉ để khởi tạo `EMA200` / `ATR` / `RSI`.
- **Cửa sổ tính điểm khóa kín (Sealed Window):** CHỈ tính các lệnh có **thời điểm vào lệnh `>= 2026-02-01 00:00:00 UTC`** (và báo cáo riêng cả lệnh đã đóng lẫn trạng thái lệnh đang mở nếu còn ở nến cuối cùng).
- **Chính xác khớp lệnh:**
  - Chạy khớp lệnh chuẩn trên **giá mở cửa nến 1H kế tiếp (`Open[t+1]`)** (và in thêm đối chiếu `Close[t]`).
  - Ưu tiên chạm **SL trước TP** nếu cả 2 xảy ra trong cùng 1 nến 1H (worst-case).
- **Ma sát thực tế bắt buộc:**
  - **Spread + Trượt giá:** `3.0 bps` mỗi lệnh (tương đương ~\$1.45/oz khi Vàng ở \$4,850).
  - **Phí Swap qua đêm (HOLD BUY CFD):** `1.5 bps / ngày` (~5.5%/năm, tính theo `bars_held / 23.0` ngày thực tế giữ lệnh).
- **Baseline so sánh:** 200 lượt **Mua ngẫu nhiên (100% BUY)** trong đúng cửa sổ khóa kín `>= 2026-02-01` với cùng phân bổ số lệnh, SL/TP, thời gian giữ và cùng mức phí `3.0 bps + 1.5 bps/ngày swap`.

---

## 3. Tiêu chí ĐẠT / KHÔNG ĐẠT (khóa trước khi xem dữ liệu)

### Điều kiện ĐẠT (PASS — phải thỏa TẤT CẢ các mục sau):
1. **Lợi nhuận ròng dương sau toàn bộ chi phí (Spread 3 bps + Swap 1.5 bps/ngày):**
   - `Expectancy_net > 0` **VÀ** `Profit Factor >= 1.20`.
2. **Kiểm soát rủi ro:**
   - `Max Drawdown <= 10.0%` (ở mức rủi ro `0.75%`/nhánh).
3. **Vượt trội mua ngẫu nhiên (Alpha dương):**
   - `Alpha = Expectancy_real - Expectancy_random > 0` (từ góc độ công suất thống kê: nếu cửa sổ có `< 30` lệnh đóng, yêu cầu `Alpha > 0`; nếu `>= 30` lệnh đóng, yêu cầu `Z-score >= 1.0`).
4. **Không gãy cấu trúc:** Không có nhánh nào có `Max Drawdown > 10%` một mình hoặc thua lỗ bất thường vượt `-6R`.

### Điều kiện ĐẠT MỘT PHẦN / CẦN THEO DÕI (INCONCLUSIVE — cỡ mẫu quá nhỏ):
- Nếu tổng số lệnh đã đóng trong cửa sổ khóa kín **`< 10` lệnh**, bất kể lãi hay lỗ đều kết luận **chưa đủ cỡ mẫu thống kê** (cần tiếp tục Forward Test realtime tích lũy đủ ≥ 30 lệnh).

### Điều kiện KHÔNG ĐẠT (FAIL):
- Có `>= 10` lệnh đã đóng và vi phạm bất kỳ điều kiện nào: `Expectancy_net <= 0` hoặc `Profit Factor < 1.0` hoặc `Max Drawdown > 12.0%` hoặc `Alpha < 0` (kém hơn mua ngẫu nhiên).
