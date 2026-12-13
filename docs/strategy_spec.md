# Đặc Tả Chiến Lược — Gold (XAUUSD) & Bitcoin (BTCUSDT)

Tài liệu đặc tả đầy đủ công thức toán học, quy tắc vào/thoát lệnh, quản trị rủi ro và kết quả kiểm chứng định lượng cho toàn bộ các nhánh chiến lược hiện có trong hệ thống.

---

# PHẦN A — NHÁNH VÀNG (`XAUUSD`, `config/config.yaml`)

Hệ thống Vàng vận hành **3 nhánh chiến lược (3-Engine Portfolio)** độc lập, chỉ đánh **chiều MUA (`BUY`)** thuận xu hướng vĩ mô dài hạn, chốt lời theo cơ chế 2 chặng (`TP1` / `TP2`) và kiểm tra SL/TP theo từng nến `1H` (bảo thủ: kiểm tra SL trước TP).

## A.1 Chi tiết 3 Engine Vàng

| Nhánh | Mã (`strategy_name` / `tag`) | Khung kích hoạt | Điều kiện vào lệnh (đóng nến) | SL / TP | Giữ tối đa |
|---|---|---|---|---|---|
| **CORE** | `core_4h_donchian` (`DC4H`) | Đóng nến `4H` | `EMA50_4H > EMA200_4H`, `Close_1D > EMA50_1D`, `Close_4H` phá đỉnh cao nhất **20 nến 4H** liền trước | SL `2.5 ATR(4H)` · TP1 `1.2R`, TP2 `3.0R` | `240` nến `1H` (~10 ngày) |
| **S1** | `s1_1d_dip_buy` (`DIP1D`) | Đóng nến `1D` | `EMA50_1D > EMA200_1D`, `Close_1D > EMA200_1D`, `RSI(5)_1D` hôm qua `< 35`, hôm nay đóng nến xanh vượt `Close` hôm qua | SL `2.0 ATR(1D)` · TP1 `1.2R`, TP2 `2.5R` | `360` nến `1H` (~15 ngày) |
| **S4** | `s4_4h_pullback_bo8` (`PB4H`) | Đóng nến `4H` | `EMA50_4H > EMA200_4H`, `Close_1D > EMA50_1D`, trong 8 nến 4H trước có nhịp hồi chạm `EMA20_4H`, nến 4H xanh phá đỉnh **8 nến 4H** | SL `2.5 ATR(4H)` · TP1 `1.2R`, TP2 `3.0R` | `240` nến `1H` (~10 ngày) |

### Quy tắc quản trị rủi ro & bộ lọc chung nhánh Vàng
- **Chốt lời 2 chặng:** Chốt `50%` khối lượng tại `TP1`, giữ `50%` còn lại chạy tới `TP2` (**không** dời SL về hòa vốn tại `TP1` để tránh bị Vàng quét râu ngược trước khi lên `TP2`).
- **Bộ lọc đặc thù Vàng:** Chặn nến tin sốc (`Range > 2.5 ATR`), chặn biến động quá thấp (`min_atr_pct`), chặn giờ đóng cửa cuối tuần Thứ Sáu và lọc bỏ nến giả cuối tuần / ngày lễ chuẩn NY-Close.
- **Phân bổ vốn đóng băng:** `risk_per_trade_pct = 0.75%` mỗi nhánh, tối đa `3` lệnh mở đồng thời (`portfolio.max_total_open_signals: 3`).

## A.2 Kết quả kiểm chứng nhánh Vàng (22 năm `2004–2026`, `125,206` nến `1H`, spread `1.5 bps`)

| Nhánh | Rủi ro | Số lệnh | Win Rate | TP1 Rate | Profit Factor | Tổng R | Expectancy |
|---|---:|---:|---:|---:|---:|---:|---:|
| `4H DONCHIAN` (CORE) | `0.75%` | `311` | `56.9%` | `55.6%` | `1.70` | `+93.96R` | `+0.302R` |
| `4H PULLBACK-BO` (S4) | `0.75%` | `314` | `53.5%` | `52.9%` | `1.51` | `+73.68R` | `+0.235R` |
| `1D DIP-BUY` (S1) | `0.75%` | `124` | `60.5%` | `37.9%` | `1.88` | `+35.62R` | `+0.287R` |
| **Tổng danh mục 3-Engine** | `0.75%/nhánh` | **`749`** | **`56.07%`** | **`51.54%`** | **`1.64`** | **`+203.26R`** | **`+0.271R`** |

- **Vốn `\$10,000 → \$44,364.68` (`+343.65%`) | Max Drawdown: `10.06%` | Sharpe Ratio: `1.27` | `17/23` năm dương R.**
- Chi tiết quy tắc dừng & theo dõi thực chiến xem tại [docs/forward_test_protocol.md](forward_test_protocol.md).

---

# PHẦN B — NHÁNH BITCOIN (`BTCUSDT`, 2 Bot độc lập)

Khác với Vàng (tối ưu tỷ lệ thắng ổn định), nhánh Bitcoin được thiết kế theo triết lý **Crypto CTA Trend-Following 2 chiều (`BUY` & `SELL`)** trên khung `1H`: chấp nhận Win Rate thấp (`~28%–40%`), cắt lỗ ngắn và **không chốt lời non**, giữ vị thế ăn trọn các con sóng `5R–20R` cả chiều tăng nóng lẫn chiều sập mạnh.

> **Lý do chọn khung `1H` thay vì `5m/15m/30m`:** Trên khung `15m` và `30m`, phí taker + trượt giá (`15 bps`) chiếm `0.15–0.25R` mỗi lệnh và nhiễu quét SL liên tục khiến hầu hết chiến lược thua lỗ trên OOS. Khung `1H` giữ thời gian lệnh ngắn hạn trung bình **~2–3 ngày**, đủ sạch để chịu chi phí thật.

## B.1 Nhánh 1 — `BTC CORE` (`btc_turtle_4h`, [config/btc.yaml](../config/btc.yaml))

- **Dữ liệu:** Binance Spot Public API (`24/7 UTC`), `BTCUSDT`, khung `1H` + `4H`.
- **Điều kiện xu hướng `4H` (nến đã đóng):**
  - Cho phép `BUY` khi `Close_4H > EMA50_4H > EMA200_4H`.
  - Cho phép `SELL` khi `Close_4H < EMA50_4H < EMA200_4H`.
- **Điều kiện vào lệnh `1H` (chỉ nhìn 96 nến trước, không lookahead):**
  - `BUY` khi `Close_1H > max(High[t-96 .. t-1])`.
  - `SELL` khi `Close_1H < min(Low[t-96 .. t-1])`.
- **Cắt lỗ & quản lý vốn:**
  - `SL = 2.5 × ATR(14)` khung `1H` (bỏ qua kèo nếu `SL < 0.25%` giá để tránh phí ăn mòn).
  - Rủi ro `0.50%/lệnh`, khóa trần đòn bẩy thực tế `max_leverage = 2.0x`.
- **Thoát lệnh chủ động (`SIGNAL_EXIT`):**
  - Đang `BUY`: đóng lệnh khi `Close_1H < min(Low[t-36 .. t-1])`.
  - Đang `SELL`: đóng lệnh khi `Close_1H > max(High[t-36 .. t-1])`.
  - Thời gian giữ tối đa: `1440` nến `1H` (60 ngày); `cooldown = 1` nến sau khi đóng.
- **Ghi chú về `btc_turtle_fast` (`DC72`):** Đã **TẮT (`enabled: false`)** sau kiểm toán vì giữ lệnh trùng `99.6%` thời gian của `CORE` (tương quan tuần `r = +0.84`), làm tăng đòn bẩy gộp lên `3.33x` và âm sau phí thật trên OOS (`-7.5%`).
- **Điều kiện dừng (Kill-Switch):** Lỗ từ đỉnh `≤ −20R` hoặc Equity DD `≥ 12%` → xem [docs/btc_forward_test_protocol.md](btc_forward_test_protocol.md).

## B.2 Nhánh 2 — `BTC H2B Order-Flow` (`btc_h2b_orderflow`, [config/btc_h2b.yaml](../config/btc_h2b.yaml))

- **Mục tiêu:** Khắc phục điểm yếu lớn nhất của `CORE` là bị quét phá vỡ giả trong các đợt **sideway** thanh khoản mỏng.
- **Dữ liệu:** **Binance USDT-M Futures Public API** (`/fapi/v1/klines`), tận dụng 2 trường order-flow thật là `quote_volume` (USD) và `taker_buy_volume` (BTC mua chủ động bằng lệnh market).
- **Công thức dòng tiền chủ động ròng (Net Taker USD Delta):**
  - Với mỗi nến `1H` thứ $k$:
    $$\text{DeltaUSD}_k = \text{QuoteVol}_k \times \left(2 \times \frac{\text{TakerBuyVol}_k}{\text{Vol}_k} - 1\right)$$
  - Cộng dồn trên cửa sổ 24 giờ gần nhất:
    $$S_t = \sum_{k=t-23}^{t} \text{DeltaUSD}_k$$
  - Chuẩn hóa Z-score so với đúng **168 giờ trước đó** (7 ngày, tuyệt đối không lookahead):
    $$Z_t = \frac{S_t - \mu(S_{t-168 \dots t-1})}{\sigma(S_{t-168 \dots t-1})}$$
- **Điều kiện vào lệnh:**
  - `BUY` khi `Close_4H > EMA50_4H > EMA200_4H` **VÀ** $Z_t \ge +2.00$.
  - `SELL` khi `Close_4H < EMA50_4H < EMA200_4H` **VÀ** $Z_t \le -2.00$.
- **Quản lý vốn & thoát lệnh:** Giống hệt `CORE` (`SL = 2.5 ATR`, rủi ro `0.50%`, `MaxLev 2.0x`, thoát chủ động `Donchian 36H`).
- **Điều kiện dừng (Kill-Switch):** Lỗ từ đỉnh `≤ −15R` hoặc Equity DD `≥ 10%` → xem [docs/btc_h2b_sealed_preregistration.md](btc_h2b_sealed_preregistration.md).

## B.3 Đối chứng định lượng `BTC CORE` vs `BTC H2B` sau chi phí thật

*(Dữ liệu Binance USDT-M Futures `1H`, `Open[t+1]`, SL trước TP, **`10 bps` taker + `5 bps` trượt giá + Funding 8h thật**, rủi ro `0.50%/lệnh`)*

| Giai đoạn | Chiến lược | Lệnh | Win Rate | PF | Expectancy | Tổng R | Max R DD |
|---|---|---:|---:|---:|---:|---:|---:|
| **In-Sample** (`2020-01 → 2024-12`) | `CORE` | `196` | `29.1%` | `1.79` | `+0.558R` | `+109.4R` | `-15.3R` |
| | **`H2B`** | `137` | `34.3%` | **`2.51`** | **`+0.876R`** | **`+120.1R`** | **`-9.5R`** |
| **OOS** (`2025-01 → 2026-03`) | `CORE` | `54` | `29.6%` | `1.11` | `+0.083R` | `+4.5R` | `-7.7R` |
| | **`H2B`** | `37` | `40.5%` | **`1.70`** | **`+0.425R`** | **`+15.7R`** | **`-7.0R`** |
| **Sealed Vault khóa kín** (`2026-04 → 2026-12`, chạy 1 lần) | `CORE` | `30` | `30.0%` | `1.81` | `+0.562R` | `+16.87R` | `-8.43R` |
| *(BTC Buy & Hold: `-29.8%`, DD `53.3%`)* | **`H2B`** | `22` | `40.9%` | **`3.23`** | **`+1.448R`** | **`+31.85R`** | **`-4.53R`** |

### Các giới hạn & rủi ro cần nắm rõ
1. **Rủi ro sideway:** Mọi chiến lược theo xu hướng đều chịu lỗ rỉ rả trong thị trường đi ngang kéo dài. `CORE` lỗ trên cả 6/6 đợt sideway lớn (`-27.04R` trên Spot, chuỗi thua dài nhất `12` lệnh, thời gian chờ phá đỉnh dài nhất `8.5` tháng). `H2B` giảm đáng kể phá vỡ giả (loại bỏ toàn bộ `12/12` lệnh phá vỡ giả của `CORE` trên Sealed Vault), nhưng các lệnh riêng không trùng `CORE` của `H2B` vẫn có thể dính SL (`3/3` lệnh thua trên Sealed Vault).
2. **Chi phí thực tế rất quan trọng:** Funding 8h dương `85.9%` thời gian (trung bình `+11.5%/năm`) làm giảm đáng kể lợi nhuận chiều LONG; bắt buộc đo trượt giá thực tế qua `btc_slippage_log.csv` và `btc_h2b_slippage_log.csv`.
3. **Phụ thuộc nguồn sàn của `H2B`:** `H2B` dùng trực tiếp `taker_buy_volume` của Binance Futures, trong khi `CORE` chỉ phụ thuộc giá `OHLC`. Do đó hệ thống đang chạy song song cả 2 nhánh (cùng rủi ro `0.50%`, chỉ gửi tín hiệu) để đối chiếu thực chiến khách quan.
