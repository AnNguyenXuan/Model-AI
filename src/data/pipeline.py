"""
Tiền xử lý dữ liệu OHLCV, kiểm tra chất lượng, chuẩn hóa giờ giao dịch Vàng
(NY-Close Server Time, lọc cuối tuần, ngày lễ & nến giả), lọc nến chưa đóng và
đồng bộ đa khung thời gian (Multi-Timeframe Alignment) tuyệt đối KHÔNG lookahead bias.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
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


def is_us_dst_utc(ts_utc: int) -> bool:
    """
    Kiểm tra mốc UTC có nằm trong giờ mùa hè Mỹ (EDT) hay không:
    - Bắt đầu: Chủ Nhật thứ 2 của tháng 3 lúc 07:00 UTC (02:00 EST).
    - Kết thúc: Chủ Nhật đầu tiên của tháng 11 lúc 06:00 UTC (02:00 EDT).
    """
    dt = datetime.fromtimestamp(ts_utc, tz=timezone.utc)
    yr = dt.year

    mar1_wd = datetime(yr, 3, 1, tzinfo=timezone.utc).weekday()  # 0=Mon..6=Sun
    first_sun_mar = 1 + (6 - mar1_wd) % 7
    second_sun_mar = first_sun_mar + 7
    dst_start = int(datetime(yr, 3, second_sun_mar, 7, 0, tzinfo=timezone.utc).timestamp())

    nov1_wd = datetime(yr, 11, 1, tzinfo=timezone.utc).weekday()
    first_sun_nov = 1 + (6 - nov1_wd) % 7
    dst_end = int(datetime(yr, 11, first_sun_nov, 6, 0, tzinfo=timezone.utc).timestamp())

    return dst_start <= ts_utc < dst_end


def utc_to_ny_close_ts(ts_utc: int) -> int:
    """
    Chuyển timestamp UTC sang chuẩn giờ Server NY-Close (MT4/MT5: 17:00 New York = 00:00 Server):
    - Mùa đông Mỹ (EST): UTC + 2 giờ.
    - Mùa hè Mỹ (EDT):   UTC + 3 giờ.
    Nhờ đó 1 tuần giao dịch Vàng nằm gọn đúng Thứ 2 00:00 -> Thứ 6 23:00 (5 nến D1/tuần, 0 nến cuối tuần).
    """
    offset = 3 * 3600 if is_us_dst_utc(ts_utc) else 2 * 3600
    return ts_utc + offset


def good_friday_date(year: int) -> Tuple[int, int]:
    """Tính ngày (month, day) của Thứ Sáu Tuần Thánh (Good Friday) theo thuật toán Gregorian Easter."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    gf = date(year, month, day) - timedelta(days=2)
    return gf.month, gf.day


def is_gold_market_holiday(server_ts: int) -> bool:
    """Kiểm tra ngày nghỉ đóng cửa toàn phiên chuẩn của thị trường Vàng (New Year, Good Friday, Christmas)."""
    dt = datetime.fromtimestamp(server_ts, tz=timezone.utc)
    md = (dt.month, dt.day)
    if md in ((1, 1), (12, 25)):
        return True
    return md == good_friday_date(dt.year)


def normalize_gold_feed_candles(
    candles: List[Candle],
    timeframe: str = "1h",
    convert_utc_to_ny_close: bool = True,
    drop_weekends: bool = True,
    drop_holidays: bool = True,
    drop_synthetic_flat: bool = True,
    synthetic_range_pct: float = 0.00015,
) -> List[Candle]:
    """
    Làm sạch và chuẩn hóa chuỗi nến XAU/USD lấy từ data feed (vd Twelve Data):
    1. Chuyển timestamp UTC -> NY-Close Server Time (+2h EST / +3h EDT) cho khung intraday (1h/4h).
    2. Loại bỏ toàn bộ nến cuối tuần (Thứ Bảy, Chủ Nhật) mà một số API tự nội suy khi sàn đóng cửa.
    3. Loại bỏ các ngày nghỉ lễ đóng cửa toàn phiên (Tết Dương lịch 01/01, Good Friday, Giáng sinh 25/12).
    4. Loại bỏ nến giả đóng cửa sớm / nghỉ lễ (volume == 0 và biên độ siêu nhỏ < 0.015% giá, hoàn toàn nhân quả).
    """
    is_daily = timeframe == "1d"
    normalized: List[Candle] = []

    for c in candles:
        if c.close <= 0:
            continue

        ts = utc_to_ny_close_ts(c.timestamp) if (convert_utc_to_ny_close and not is_daily) else c.timestamp
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)

        if drop_weekends and dt.weekday() in (5, 6):
            continue

        if drop_holidays and is_gold_market_holiday(ts):
            continue

        if drop_synthetic_flat:
            rel_range = (c.high - c.low) / c.close
            if is_daily:
                if c.high == c.low or (c.volume == 0.0 and rel_range < synthetic_range_pct):
                    continue
            else:
                if c.volume == 0.0 and rel_range < synthetic_range_pct:
                    continue

        normalized.append(
            Candle(
                timestamp=ts,
                open=c.open,
                high=c.high,
                low=c.low,
                close=c.close,
                volume=c.volume,
            )
        )

    return clean_candles(normalized)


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
    - Bỏ qua kỳ nghỉ cuối tuần (Thứ 6 -> Chủ Nhật/Thứ 2, ~48-60h).
    - Bỏ qua phiên nghỉ rollover hàng ngày 1h.
    - Bỏ qua các ngày nghỉ lễ chuẩn của Vàng (New Year, Good Friday, Christmas).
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
            if prev_dt.weekday() == 4 and cur_dt.weekday() in (6, 0) and diff <= 60 * 3600:
                continue
            if tf_sec == 3600 and prev_dt.hour in (20, 21, 23) and diff <= 2 * 3600:
                continue
            if tf_sec == 86400 and prev_dt.weekday() == 4 and cur_dt.weekday() in (6, 0) and diff <= 4 * 86400:
                continue
            # Nghỉ lễ toàn phiên (tối đa 4 ngày liên tiếp gồm lễ + cuối tuần)
            mid_ts = prev.timestamp + 86400
            if diff <= 4 * 86400 and is_gold_market_holiday(mid_ts):
                continue

        gaps.append((prev.timestamp, cur.timestamp))

    return gaps


def resample_candles(candles: List[Candle], target_tf: str) -> List[Candle]:
    """
    Tổng hợp nến khung lớn hơn (vd 15m -> 30m/1h/4h, hoặc 1h -> 4h/1d) theo đúng bucket thời gian.
    Chỉ tạo ra nến hợp lệ và giữ đúng thứ tự thời gian, không leak tương lai.
    """
    target_sec = timeframe_to_seconds(target_tf)
    if target_sec < 300:
        raise ValueError(f"Khung thời gian đích không hợp lệ để resample: {target_tf}")

    buckets: Dict[int, List[Candle]] = {}
    for c in candles:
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
                quote_volume=sum(x.quote_volume for x in group),
                trades=sum(x.trades for x in group),
                taker_buy_volume=sum(x.taker_buy_volume for x in group),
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
