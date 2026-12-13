"""
Tiền xử lý dữ liệu OHLCV, kiểm tra chất lượng, lọc nến chưa đóng và đồng bộ
đa khung thời gian (Multi-Timeframe Alignment) tuyệt đối KHÔNG lookahead bias.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from src.models import Candle

TIMEFRAME_SECONDS: Dict[str, int] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "4h": 14400,
    "1d": 86400,
}


def timeframe_to_seconds(timeframe: str) -> int:
    sec = TIMEFRAME_SECONDS.get(timeframe)
    if sec is None:
        raise ValueError(f"Timeframe không hợp lệ: '{timeframe}'")
    return sec


def clean_candles(candles: List[Candle]) -> List[Candle]:
    """
    Khử trùng theo timestamp, loại bỏ nến lỗi giá (close <= 0 hoặc high < low)
    và sắp xếp tăng dần theo thời gian.
    """
    valid: Dict[int, Candle] = {}
    for c in candles:
        if c.close <= 0 or c.open <= 0 or c.high <= 0 or c.low <= 0:
            continue
        if c.high < c.low or c.high < max(c.open, c.close) or c.low > min(c.open, c.close):
            continue
        valid[c.timestamp] = c
    return sorted(valid.values(), key=lambda c: c.timestamp)


def drop_unclosed_candles(
    candles: List[Candle],
    timeframe: str,
    now_ts: Optional[int] = None,
) -> List[Candle]:
    """
    Loại bỏ nến đang chạy chưa đóng cửa để chống repaint khi chạy realtime.

    Một nến mở lúc `c.timestamp` có độ dài `tf_sec` CHỈ được coi là đã đóng khi:
        c.timestamp + tf_sec <= now_ts
    """
    tf_sec = timeframe_to_seconds(timeframe)
    ref_ts = int(time.time()) if now_ts is None else now_ts
    return [c for c in candles if c.timestamp + tf_sec <= ref_ts]


def validate_no_gaps(
    candles: List[Candle],
    timeframe: str,
    ignore_gold_market_breaks: bool = True,
) -> List[Tuple[int, int]]:
    """
    Kiểm tra khoảng trống dữ liệu bất thường giữa các nến liên tiếp.

    Trả về danh sách cặp `(prev_timestamp, cur_timestamp)` nghi ngờ bị thiếu dữ liệu.
    Với Vàng (XAUUSD), khi `ignore_gold_market_breaks=True`:
    - Bỏ qua kỳ nghỉ cuối tuần (Thứ 6 -> Chủ Nhật/Thứ 2, ~48-52h).
    - Bỏ qua phiên nghỉ bảo trì hàng ngày 1h (21:00-22:00 UTC) phổ biến ở các feed CFD/Spot.
    """
    tf_sec = timeframe_to_seconds(timeframe)
    gaps: List[Tuple[int, int]] = []

    for prev, cur in zip(candles, candles[1:]):
        diff = cur.timestamp - prev.timestamp
        if diff == tf_sec:
            continue

        if ignore_gold_market_breaks:
            prev_dt = datetime.fromtimestamp(prev.timestamp, tz=timezone.utc)
            cur_dt = datetime.fromtimestamp(cur.timestamp, tz=timezone.utc)
            # Nghỉ cuối tuần: Thứ 6 (weekday=4) -> Chủ Nhật (6) hoặc Thứ 2 (0)
            if prev_dt.weekday() == 4 and cur_dt.weekday() in (6, 0) and diff <= 60 * 3600:
                continue
            # Nghỉ rollover hàng ngày 1 giờ của thị trường vàng spot (21h -> 22h/23h UTC)
            if tf_sec == 3600 and prev_dt.hour in (20, 21) and diff <= 2 * 3600:
                continue
            # Nghỉ lễ/cuối tuần trên khung 1D
            if tf_sec == 86400 and prev_dt.weekday() == 4 and cur_dt.weekday() in (6, 0) and diff <= 4 * 86400:
                continue

        gaps.append((prev.timestamp, cur.timestamp))

    return gaps


def resample_candles(candles_1h: List[Candle], target_tf: str) -> List[Candle]:
    """
    Tổng hợp nến khung lớn (4h hoặc 1d) từ chuỗi nến 1H theo đúng bucket giờ UTC.
    Chỉ tạo ra nến hợp lệ và giữ đúng thứ tự thời gian, không leak tương lai.
    """
    target_sec = timeframe_to_seconds(target_tf)
    if target_sec < 3600 or target_sec % 3600 != 0:
        raise ValueError(f"Chỉ hỗ trợ resample từ 1h sang bội số của 1h (vd 4h, 1d), nhận: {target_tf}")

    buckets: Dict[int, List[Candle]] = {}
    for c in candles_1h:
        bucket_ts = (c.timestamp // target_sec) * target_sec
        buckets.setdefault(bucket_ts, []).append(c)

    result: List[Candle] = []
    for bucket_ts in sorted(buckets.keys()):
        group = sorted(buckets[bucket_ts], key=lambda x: x.timestamp)
        result.append(
            Candle(
                timestamp=bucket_ts,
                open=group[0].open,
                high=max(x.high for x in group),
                low=min(x.low for x in group),
                close=group[-1].close,
                volume=sum(x.volume for x in group),
            )
        )
    return result


def align_higher_timeframe(
    base_candles: List[Candle],
    base_tf: str,
    htf_candles: List[Candle],
    htf_tf: str,
) -> List[Optional[int]]:
    """
    Ánh xạ mỗi nến khung nhỏ `base_candles[i]` sang chỉ số `j` của nến khung lớn
    `htf_candles[j]` ĐÃ ĐÓNG CỬA gần nhất tại thời điểm `base_candles[i]` đóng cửa.

    Nguyên tắc chống lookahead bias tuyệt đối:
        htf_close_time = htf_candles[j].timestamp + htf_sec
        base_close_time = base_candles[i].timestamp + base_sec
        Chỉ chọn j lớn nhất sao cho: htf_close_time <= base_close_time.

    Ví dụ: Nến 1H [12:00, 13:00) đóng lúc 13:00 -> KHÔNG được dùng nến 4H [12:00, 16:00)
    mà chỉ được dùng nến 4H [08:00, 12:00) đã đóng lúc 12:00.
    """
    base_sec = timeframe_to_seconds(base_tf)
    htf_sec = timeframe_to_seconds(htf_tf)

    aligned: List[Optional[int]] = [None] * len(base_candles)
    if not base_candles or not htf_candles:
        return aligned

    j = -1
    n_htf = len(htf_candles)

    for i, base_c in enumerate(base_candles):
        base_close_ts = base_c.timestamp + base_sec
        while j + 1 < n_htf and (htf_candles[j + 1].timestamp + htf_sec) <= base_close_ts:
            j += 1
        aligned[i] = j if j >= 0 else None

    return aligned
