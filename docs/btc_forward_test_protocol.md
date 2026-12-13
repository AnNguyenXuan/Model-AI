# GIAO THỨC FORWARD TEST & ĐIỀU KIỆN DỪNG — NHÁNH BITCOIN (`BTCUSDT`)

> **Tài liệu khóa trước (Pre-registration)** lập ngày **2026-12-13 UTC** (trước khi deploy `btc-signal-bot` lên VPS).
> Mọi quy tắc dưới đây có hiệu lực ngay từ lệnh đầu tiên. **Tuyệt đối không chỉnh sửa tham số trong quá trình forward test** — nếu chỉnh bất kỳ tham số nào, toàn bộ lịch sử forward test phải hủy và tính lại từ lệnh số `0`.

---

## 1. Cấu hình Đóng Băng (Signal-Only — Chỉ gửi tín hiệu Telegram)

| Hạng mục | Giá trị đóng băng (`config/btc.yaml`) |
|---|---|
| Tài sản & nguồn dữ liệu | `BTCUSDT` — Binance Public API (24/7 UTC, không nghỉ cuối tuần) |
| Chế độ vận hành | **Chỉ gửi tín hiệu** qua Telegram (`btc-signal-bot`), **không đặt lệnh tự động** |
| Nhánh đang bật | **DUY NHẤT `CORE` (`btc_turtle_4h`)** — `1H Donchian 96H` + lọc xu hướng `4H (EMA50/200)` |
| Nhánh đã tắt | **`FAST` (`btc_turtle_fast`) = `enabled: false`** (do trùng lệnh `99.6%` với CORE và âm sau phí trên OOS) |
| Chiều giao dịch | 2 chiều (`BUY` khi `Close_4H > EMA50_4H > EMA200_4H`; `SELL` khi `Close_4H < EMA50_4H < EMA200_4H`) |
| Cắt lỗ cứng (SL) | `2.5 × ATR(14)` khung `1H` (bỏ qua kèo nếu `SL < 0.25%` giá) |
| Cơ chế thoát lệnh | Chủ động theo kênh ngược chiều **`1H Donchian 36H`** (`SIGNAL_EXIT`), tối đa `1440` nến `1H` |
| Quản lý vốn & đòn bẩy | **`0.50%` rủi ro / lệnh**, trần đòn bẩy thực tế **`<= 2.0x`**, tối đa **`1`** vị thế mở |
| Lưu trữ riêng | SQLite `data/btc_signals.db`, Log `logs/btc_bot.log`, Nhật ký trượt giá `logs/btc_slippage_log.csv` |

---

## 2. Điều Kiện Dừng Cứng (Kill-Switch — Viết Trước Khi Chạy)

Dừng ngay bot BTC và tiến hành kiểm toán toàn diện nếu **BẤT KỲ** điều kiện nào sau đây xảy ra trong giai đoạn forward test:

1. **Lỗ từ đỉnh theo đơn vị R (Peak-to-Trough R Drawdown):**
   - $\text{Peak\_R} - \text{Current\_R} \ge 20.0\text{R}$ (lỗ từ đỉnh **`≤ −20R`**, tương đương khoảng `-10%` vốn ở mức `0.50%/lệnh`).
   - *Ghi chú đối chứng lịch sử 7 năm (2020–2026 sau phí taker + trượt giá + funding thật):* Max Drawdown lịch sử của `CORE` là ~`-14.8R` (`22.2%` ở mức `1.5%/lệnh`), nên ngưỡng `-20R` vượt ngoài biên độ dao động lịch sử bình thường và là tín hiệu gãy cấu trúc.
2. **Sụt giảm vốn từ đỉnh (Equity Drawdown thực tế sau phí & funding):**
   - `Max Drawdown >= 12.0%` (tính theo giá nhận/khớp thực tế + phí taker + funding 8h).
3. **Trượt giá thực tế vượt ngưỡng chịu đựng:**
   - Sau tối thiểu `10` sự kiện (`ENTRY` + `SIGNAL_EXIT`), trượt giá trung bình thực đo `(giá thị trường lúc nhận vs giá tín hiệu)` vượt quá **`> 15 bps / chiều` (`> 30 bps` khứ hồi)**.
4. **Lỗi hạ tầng / sai lệch dữ liệu:**
   - Phát hiện tín hiệu bị lặp, bị repaint, hoặc lệch dữ liệu nghiêm trọng giữa Binance kline và giá giao dịch thực tế.

---

## 3. Quy Trình Đo Trượt Giá Thật (Real Slippage Audit)

Mỗi khi `btc-signal-bot` phát tín hiệu vào lệnh (`ENTRY`) hoặc tín hiệu thoát kênh (`SIGNAL_EXIT`):

1. **Bot tự động ghi ngay 2 mức giá** vào cả tin nhắn Telegram lẫn file `logs/btc_slippage_log.csv`:
   - `signal_price`: giá đóng cửa nến `1H` phát sinh tín hiệu.
   - `bot_market_price`: giá thị trường tức thời từ Binance Ticker API ngay giây bot gửi tin nhắn.
   - `bot_slippage_bps`: chênh lệch trượt giá bất lợi (`+bps` = bất lợi, `-bps` = có lợi) và `latency_sec`.
2. **Người vận hành ghi thêm 1 con số lúc nhận tin nhắn Telegram:**
   - `user_received_price`: giá thị trường BTCUSDT trên sàn bạn dự định giao dịch ngay thời điểm bạn nhìn thấy thông báo Telegram.
   - Công thức đo trượt giá thực tế đến tay người dùng:
     - Lệnh `BUY ENTRY` hoặc `SELL EXIT`: $\text{slippage\_bps} = \frac{\text{user\_received\_price} - \text{signal\_price}}{\text{signal\_price}} \times 10000$
     - Lệnh `SELL ENTRY` hoặc `BUY EXIT`: $\text{slippage\_bps} = \frac{\text{signal\_price} - \text{user\_received\_price}}{\text{signal\_price}} \times 10000$
3. **Kỳ vọng đánh giá tối thiểu:**
   - Thu thập tối thiểu **6 tháng** hoặc **30–50 lệnh đã đóng** (khoảng ~42 lệnh/năm với `CORE`) trước khi kết luận mở rộng vốn hay giữ nguyên.

---

## 4. Kỷ Luật Không Chỉnh Tham Số (Zero-Tweak Rule)

- Trong suốt giai đoạn forward test, **KHÔNG** thay đổi `entry_lookback`, `exit_lookback`, `sl_atr_mult`, `4H EMA50/200`, hay bật lại `FAST`.
- Nếu buộc phải sửa bất kỳ tham số chiến lược hoặc bộ lọc nào:
  1. Đóng kỳ forward test cũ và lưu trữ toàn bộ log.
  2. Ghi commit hash mới.
  3. **Tính lại toàn bộ thống kê forward test từ con số `0`**.
