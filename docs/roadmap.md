# Lộ Trình Phát Triển — Gold Signal Bot

## Giai đoạn 1 — Nền tảng Swing XAUUSD & Vận hành 24/7 (Đã hoàn thành)
- [x] Kiến trúc mô-đun sạch (`data -> features -> strategy -> risk -> storage -> notifier`).
- [x] `TwelveDataProvider` & `CsvDataProvider` + pipeline đồng bộ đa khung `1H/4H/1D` chống lookahead & chống repaint.
- [x] Chiến lược `GoldSwingStrategy` (4 lớp lọc đặc thù Vàng) + `TradePlanner` (SL cấu trúc + ATR, TP1 1.5R / TP2 2.5R).
- [x] Backtest Engine có spread, vòng đời TP1/BE/TP2/SL và bộ chỉ số định lượng (Profit Factor, Expectancy, Sharpe, Max DD).
- [x] SQLite `StateStore` chống trùng tín hiệu + `TelegramNotifier` + `LiveRunner` 24/7 + Docker Compose cho VPS Linux.

## Giai đoạn 2 — Kiểm chứng thực chiến & Tinh chỉnh định lượng
- [ ] Tải dữ liệu XAUUSD 2–5 năm, chạy kiểm thử Walk-Forward (In-Sample / Out-of-Sample).
- [ ] Theo dõi Forward-Test (Paper/Signal-only) tối thiểu 1–2 tháng trên VPS thật, đối chiếu mức độ khớp giá giữa Twelve Data và sàn giao dịch cá nhân.
- [ ] Bổ sung `OandaProvider` (tùy chọn dự phòng nếu cần đối chiếu nguồn giá thứ 2).

## Giai đoạn 3 — Nâng cấp bộ lọc thông minh (Tùy chọn)
- [ ] Tích hợp lịch tin tức kinh tế Mỹ (Economic Calendar API) để tự động chặn tín hiệu trước/sau tin CPI, NFP, FOMC 1 giờ.
- [ ] Thêm mô hình ML cổ điển (LightGBM/Logistic Regression) đóng vai trò **Meta-Labeling**: chỉ chấm điểm xác suất thắng cho các setup đã qua 4 lớp lọc của `GoldSwingStrategy`, giúp loại bỏ thêm các tín hiệu nhiễu mà không phá cấu trúc SL/TP chuẩn.
- [ ] Thêm biểu đồ ảnh nến (matplotlib/mplfinance) đính kèm trực tiếp vào tin nhắn Telegram khi phát tín hiệu.
