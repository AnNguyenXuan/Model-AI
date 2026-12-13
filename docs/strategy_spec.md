# Đặc Tả Chiến Lược — 3-Engine Gold Swing Portfolio (XAUUSD)

Hệ thống vận hành **3 nhánh chiến lược (Engine) độc lập** trên khung 4H/1D (theo dõi TP/SL theo từng nến 1H) — có thể bật/tắt từng nhánh và điều chỉnh mức rủi ro riêng trong `config/config.yaml`.

---

## 1. Kiến trúc 3 nhánh bổ trợ nhau

| Nhánh | Tên trong config | Khung kích hoạt | Cơ chế vào lệnh | SL / TP | Giữ tối đa |
|---|---|---|---|---|---|
| **CORE** | `core_4h_donchian` | Đóng nến 4H | `EMA50_4H > EMA200_4H`, `Close_1D > EMA50_1D`, phá vỡ đỉnh **20 nến 4H** liền trước | SL `2.5 ATR4H` / TP1 `1.2R`, TP2 `3.0R` | 240 nến 1H (~10 ngày) |
| **S1** | `s1_1d_dip_buy` | Đóng nến 1D | `EMA50_1D > EMA200_1D`, `Close_1D > EMA200_1D`, `RSI(5)_1D` hôm qua `< 35`, hôm nay đóng xanh vượt `Close` hôm qua | SL `2.0 ATR1D` / TP1 `1.2R`, TP2 `2.5R` | 360 nến 1H (~15 ngày) |
| **S4** | `s4_4h_pullback_bo8` | Đóng nến 4H | `EMA50_4H > EMA200_4H`, `Close_1D > EMA50_1D`, trong 8 nến 4H trước có nhịp hồi chạm `EMA20_4H`, nến 4H xanh phá đỉnh **8 nến 4H** | SL `2.5 ATR4H` / TP1 `1.2R`, TP2 `3.0R` | 240 nến 1H (~10 ngày) |

* **Chốt lời 2 chặng cho cả 3 nhánh:** Chốt `50%` vị thế tại `TP1`, giữ `50%` còn lại hướng tới `TP2` (không dời SL về hòa vốn ngay sau TP1 để tránh bị Vàng quét râu trước khi lên TP2).
* **Bộ lọc chung:** Chặn nến tin sốc quá đà (`Range > 2.5 ATR`), chặn thị trường chết thanh khoản theo tỷ lệ % giá (`min_atr_pct`), chặn giờ đóng cửa cuối tuần Thứ 6.
* **Quản trị rủi ro danh mục:**
  - Mặc định đặt **`risk_per_trade_pct: 0.75%`** mỗi nhánh (Max Drawdown suốt 22 năm chỉ ~`10.5%`).
  - Có thể tăng lên `1.5%–2.0%`/nhánh nếu chấp nhận Max Drawdown ~`20%–26%` (lưu ý `CORE` và `S4` có thể trùng nhịp ~43%, nên `portfolio.max_total_open_signals` cho phép giới hạn số kèo mở đồng thời).

---

## 2. Kiểm chứng thực tế trên 22 năm dữ liệu XAUUSD (`2004–2026`)

Chạy trực tiếp qua `python main.py --mode backtest` (125.206 nến 1H, khớp SL/TP trên từng nến 1H, worst-case SL trước, trừ spread `1.5 bps`):
- **In-Sample (2004–2019)** và **Out-of-Sample (2020–2026)** đều đạt **Profit Factor > 1.55**, **Win Rate > 55%**, **Sharpe > 1.15**.
- Chạy `python main.py --mode backtest` để xem báo cáo đầy đủ gồm **Tổng quan danh mục**, **Phân bổ từng Engine** và **Thống kê từng năm (2004–2026)**.
