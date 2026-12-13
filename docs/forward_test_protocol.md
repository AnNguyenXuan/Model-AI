# Quy Ước Chạy Giả Lập (Forward Paper Test) & Điều Kiện Dừng (Kill-Switch)

Tài liệu này khóa trước quy tắc vận hành giả lập **cả 3 nhánh (`CORE`, `S1`, `S4`)** và các **điều kiện dừng bắt buộc** trước khi theo dõi trên dữ liệu tương lai thật.

---

## 1. Nguyên tắc kỷ luật
1. **Dừng tối ưu trên dữ liệu quá khứ:** Không chỉnh sửa tham số chiến lược, bộ lọc hay SL/TP dựa trên dữ liệu `2004–2026` đã xem (bao gồm cả đoạn `2026-02` → `2026-12` vừa kiểm toán).
2. **Chạy giả lập cả 3 nhánh ở chế độ tín hiệu (Signal-Only / Paper):**
   - Bot chạy 24/7 ở chế độ `--mode live` (chỉ gửi tín hiệu Telegram và ghi sổ lệnh vào SQLite `data/signals.db`, **không tự đặt lệnh tiền thật**).
   - Mức rủi ro mô phỏng: **`0.75%` / nhánh**, tổng lệnh mở đồng thời tối đa `3`.
3. **Ưu tiên nguồn giá từ chính Broker dự định giao dịch:**
   - Dữ liệu mặc định hiện tại dùng `TwelveDataProvider` (đã sửa lỗi lọc cuối tuần, ngày lễ và đồng bộ giờ NY-Close `UTC+2/+3`).
   - **Khuyến nghị mạnh:** Để loại bỏ hoàn toàn sai lệch giá & spread giữa feed trung gian với sàn khớp lệnh, hãy cắm thêm provider đọc trực tiếp từ **chính broker bạn dự định giao dịch** (ví dụ tài khoản Demo **OANDA v20 REST API** hoặc cầu nối dữ liệu từ broker CFD của bạn) implement cùng interface `src/data/providers/base.py::MarketDataProvider`.
   - Khi ghi nhận kết quả thực tế (nhật ký Paper Trade), **luôn cộng đủ chi phí thật của broker**: spread thực tế + trượt giá lúc vào lệnh (`Open` sau tín hiệu) + phí swap qua đêm thực tế của sàn.

---

## 2. Điều kiện DỪNG bắt buộc (Pre-Registered Kill-Switch)

Trong quá trình chạy giả lập, **NGỪNG NGAY LẬP TỨC VÀ KIỂM TOÁN LẠI** nếu chạm **bất kỳ** ngưỡng nào dưới đây:

| # | Điều kiện dừng (Kill-Switch) | Ngưỡng kích hoạt | Hành động bắt buộc |
|---|---|---|---|
| **1** | **Lỗ lũy kế toàn danh mục** | **`<= -15.0 R`** *(tương đương `-11.25%` ở mức `0.75%`/nhánh)* | Dừng bot giả lập, mở hồ sơ kiểm toán toàn bộ lệnh |
| **2** | **Max Drawdown toàn danh mục** | **`>= 10.0%`** *(tính từ đỉnh vốn cao nhất trong giai đoạn Forward Test)* | Dừng bot giả lập, không tăng rủi ro để gỡ |
| **3** | **Lỗ lũy kế riêng 1 nhánh** | **`<= -8.0 R`** *(cho riêng `CORE`, `S1`, hoặc `S4`)* | Tạm dừng nhánh vi phạm, ghi nhận kết quả nguyên trạng |
| **4** | **Lỗi dữ liệu / Lệch giá broker** | Chênh lệch giá đóng nến 1H giữa feed và broker thật **`> 0.15%`** liên tiếp `>= 3` lần, hoặc lọt nến cuối tuần/ngày lễ giả | Dừng bot, sửa tầng `data/` trước khi chạy tiếp |

---

## 3. Mốc tổng kết & Tiêu chí xét chuyển sang bước tiếp theo

* **Thời điểm tổng kết định kỳ:** Khi đạt **`>= 50` lệnh đã đóng** trên dữ liệu tương lai mới, HOẶC đủ **`6 tháng`** chạy giả lập liên tục (tùy điều kiện nào đến trước).
* **Tiêu chí đánh giá tại mốc tổng kết (đã tính đủ spread, trượt giá & swap thật của broker):**
  1. `Expectancy_net > 0` và `Profit Factor >= 1.20`.
  2. `Max Drawdown < 10.0%`.
  3. **Vượt trội so với Mua ngẫu nhiên 100% BUY** trong đúng cùng kỳ (200 lượt Monte Carlo, cùng SL/TP/Hold & cùng chi phí broker): `Alpha > 0`.
  4. Không có nhánh nào chạm điều kiện dừng ở Mục 2.
* Nếu **KHÔNG ĐẠT** tại mốc tổng kết: **dừng hẳn hệ thống chiến lược này** (không cố tinh chỉnh thêm trên dữ liệu đã xem); chỉ nghiên cứu hướng chiến lược mới khi có giả thuyết kinh tế rõ ràng và tập kiểm thử tương lai mới.
