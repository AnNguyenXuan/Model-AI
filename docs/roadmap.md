# Lộ Trình Phát Triển — Multi-Asset Realtime Signal System

## Giai đoạn 1 — Nền tảng Nhánh Vàng (`XAUUSD`) & Vận hành 24/7 (Đã hoàn thành)
- [x] Kiến trúc mô-đun sạch dùng chung cho Backtest & Live (`data → features → strategy → risk → storage → notifier`).
- [x] `TwelveDataProvider` & `CsvDataProvider` + pipeline đồng bộ đa khung `1H/4H/1D` chống lookahead & chống repaint.
- [x] Mở rộng lên **3-Engine Gold Swing Portfolio** (`4H Donchian-20`, `1D Dip-Buy`, `4H Pullback-BO8`) kiểm chứng trên 22 năm dữ liệu (`2004–2026`, `749` lệnh, PF `1.64`, MaxDD `10.06%`).
- [x] Sửa lỗi nạp dữ liệu Twelve Data: lọc nến giả cuối tuần, ngày lễ và đồng bộ giờ `NY-Close` (`commit d87398a`).
- [x] Khóa tài liệu Kill-Switch & triển khai `gold-signal-bot` chạy 24/7 trên Rocky Linux 9.8 VPS.

## Giai đoạn 2 — Tách nhánh Bitcoin (`BTCUSDT`), Order-Flow & Đo trượt giá thật (Đã hoàn thành)
- [x] Xây dựng `BinanceProvider` (Public Spot & USDT-M Futures API, `24/7 UTC`, hỗ trợ đầy đủ `quote_volume`, `trades`, `taker_buy_volume` và `fetch_live_price`).
- [x] Tổng quát hóa tầng lõi dùng chung cho đa tài sản & đa khung giờ (`market_profile: crypto_24_7`, `exit_mode: signal_exit`, `max_leverage`, `execution_mode: next_open`, phân màu & nhãn chiến lược rõ ràng trên Telegram).
- [x] Kiểm toán định lượng khắt khe với **phí taker + trượt giá + Funding 8h thật của Binance**:
  - Loại bỏ `FAST (DC72)` do trùng lệnh `99.6%` với `CORE` và âm sau phí trên OOS.
  - Khóa và triển khai `btc-signal-bot` (`CORE 0.50%`, kill-switch `−20R`, đo trượt giá thật `btc_slippage_log.csv`).
- [x] Nghiên cứu Order-Flow Binance, đóng băng `H2B` (`24h Net Taker USD Delta Z>=2.0`) và vượt qua kiểm định **One-Shot Sealed Vault** (`2026-04 → 2026-12`: PF `3.23`, `+31.85R`, Max R DD `-4.53R`).
- [x] Triển khai song song `btc-h2b-signal-bot` (Binance Futures, DB & slippage log riêng, biểu tượng `🔵` phân loại rõ trên Telegram) cùng `gold-signal-bot` và `btc-signal-bot` (`30/30` unit tests PASS).

## Giai đoạn 3 — Theo dõi Forward Test & Kiểm toán Thực chiến (Đang thực hiện)
- [ ] Thu thập dữ liệu Forward Test sạch tối thiểu **3–6 tháng** (hoặc `30–50` lệnh đóng) cho cả 3 bot mà **không chỉnh sửa tham số**.
- [ ] Đối chiếu trượt giá thực tế giữa `signal_price`, `bot_market_price` và `user_received_price` trong `logs/btc_slippage_log.csv` & `logs/btc_h2b_slippage_log.csv`.
- [ ] So sánh trực tiếp hiệu quả thực chiến `BTC CORE` vs `BTC H2B` trên cùng giai đoạn sống (đặc biệt trong các đợt sideway mới).

## Giai đoạn 4 — Nâng cấp có kiểm soát sau khi hoàn tất kỳ Forward Test (Tùy chọn)
- [ ] Tự động hóa kiểm tra Kill-Switch định kỳ và gửi cảnh báo Telegram khi drawdown tiến gần ngưỡng dừng (`50%` / `80%` ngưỡng).
- [ ] Đánh giá bổ sung dữ liệu phái sinh bổ trợ (Open Interest, Funding extremes) hoặc mở rộng tài sản khác (`ETHUSDT`, `XAGUSD`) theo cùng quy trình kiểm định Pre-registration + One-Shot Sealed Vault.
- [ ] Tùy chọn đính kèm biểu đồ nến (`matplotlib`) trực tiếp vào cảnh báo Telegram.
