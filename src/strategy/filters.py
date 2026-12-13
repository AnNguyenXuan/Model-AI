"""
Bộ lọc đặc thù thị trường Vàng (XAUUSD):
- Chặn giờ rollover giãn spread (21:00–22:59 UTC)
- Chặn vào kèo mới sát giờ đóng cửa cuối tuần (Thứ 6 chiều tối UTC)
- Chặn nến biến động tin sốc (CPI/NFP/FOMC: biên độ nến quá lớn so với ATR)
- Chặn thị trường chết thanh khoản theo tỷ lệ % giá (`min_atr_pct`, tự co giãn chuẩn
  dù Vàng ở $384 năm 2004 hay $4,800+ năm 2026)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable, Tuple

from src.models import Candle


def is_gold_market_open(timestamp: int) -> bool:
    """
    Kiểm tra thị trường Vàng giao ngay (XAUUSD) có đang mở cửa hay không (UTC):
    - Đóng cửa từ Thứ 6 22:00 UTC đến Chủ Nhật 22:00 UTC.
    """
    dt = datetime.fromtimestamp(timestamp, tz=timezone.utc)
    wd = dt.weekday()  # 0=Mon .. 4=Fri, 5=Sat, 6=Sun
    if wd == 5:
        return False
    if wd == 4 and dt.hour >= 22:
        return False
    if wd == 6 and dt.hour < 22:
        return False
    return True


def check_session_and_volatility(
    candle: Candle,
    atr_value: float,
    block_rollover_hours_utc: Iterable[int] = (21, 22),
    friday_cutoff_hour_utc: int = 19,
    max_candle_range_atr: float = 2.5,
    min_atr_1h: float = 0.0,
    min_atr_pct: float = 0.0005,
) -> Tuple[bool, str]:
    """
    Kiểm tra điều kiện phiên giao dịch & biến động cho nến 1H vừa đóng.
    Trả về `(passed, reason)`.
    """
    close_ts = candle.timestamp + 3600
    dt_close = datetime.fromtimestamp(close_ts, tz=timezone.utc)

    if not is_gold_market_open(close_ts):
        return False, "Thị trường Vàng đang đóng cửa cuối tuần"

    if dt_close.hour in set(block_rollover_hours_utc):
        return False, f"Giờ rollover giãn spread ({dt_close.hour:02d}:00 UTC)"

    if dt_close.weekday() == 4 and dt_close.hour >= friday_cutoff_hour_utc:
        return False, f"Sát giờ đóng cửa cuối tuần Thứ 6 ({dt_close.hour:02d}:00 UTC)"

    # Ưu tiên ngưỡng ATR tương đối theo % giá để hoạt động nhất quán qua 20+ năm
    min_required_atr = max(min_atr_1h, candle.close * min_atr_pct)
    if atr_value < min_required_atr:
        return (
            False,
            f"Thanh khoản/biến động quá thấp (ATR={atr_value:.2f} < {min_required_atr:.2f})",
        )

    if candle.range > max_candle_range_atr * atr_value:
        return (
            False,
            f"Nến biến động tin sốc (range={candle.range:.2f} > {max_candle_range_atr:.1f}*ATR)",
        )

    return True, "OK"
