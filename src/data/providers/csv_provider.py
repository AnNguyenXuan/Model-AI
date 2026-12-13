"""Provider đọc/ghi dữ liệu lịch sử OHLCV chuẩn hóa dạng CSV phục vụ backtest dài hạn."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from src.data.providers.base import MarketDataProvider
from src.models import Candle

_CSV_FIELDS = ["timestamp", "open", "high", "low", "close", "volume"]
_TS_FORMAT = "%Y-%m-%d %H:%M:%S"

_DATETIME_FORMATS = (
    "%Y.%m.%d %H:%M:%S",
    "%Y.%m.%d %H:%M",
    "%Y.%m.%d",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
)


def parse_timestamp(value: str) -> int:
    """
    Chấp nhận nhiều định dạng thời gian phổ biến (UTC):
    - Epoch seconds / milliseconds
    - ISO-8601 ('2025-01-01T00:00:00Z')
    - MT4/MT5/Dukascopy ('2004.06.11 07:00')
    - Chuẩn CSV ('2025-01-01 00:00:00' hoặc '2025-01-01')
    """
    s = value.strip()
    try:
        num = int(float(s))
        return num // 1000 if num > 10**11 else num
    except ValueError:
        pass

    if "T" in s:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())

    for fmt in _DATETIME_FORMATS:
        try:
            dt = datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
        except ValueError:
            continue

    raise ValueError(f"Không nhận diện được định dạng thời gian: '{value}'")


def save_candles_to_csv(path: str | Path, candles: List[Candle]) -> None:
    """Lưu danh sách Candle ra CSV với timestamp UTC dễ đọc."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_FIELDS)
        writer.writeheader()
        for c in candles:
            ts_str = datetime.fromtimestamp(c.timestamp, tz=timezone.utc).strftime(_TS_FORMAT)
            writer.writerow(
                {
                    "timestamp": ts_str,
                    "open": f"{c.open:.4f}",
                    "high": f"{c.high:.4f}",
                    "low": f"{c.low:.4f}",
                    "close": f"{c.close:.4f}",
                    "volume": f"{c.volume:.4f}",
                }
            )


class CsvDataProvider(MarketDataProvider):
    """
    Đọc dữ liệu OHLCV từ file CSV theo từng timeframe đã cấu hình.
    Tự động nhận diện dấu phân cách (',' hoặc ';') và tên cột không phân biệt hoa thường
    (Date/timestamp, Open/open, High/high, Low/low, Close/close, Volume/volume).
    """

    def __init__(self, paths_by_timeframe: Dict[str, str]):
        self.paths_by_timeframe = paths_by_timeframe

    def fetch_candles(
        self,
        symbol: str,
        timeframe: str,
        limit: Optional[int] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> List[Candle]:
        csv_path_str = self.paths_by_timeframe.get(timeframe, "").strip()
        if not csv_path_str:
            raise FileNotFoundError(
                f"Chưa cấu hình đường dẫn CSV cho timeframe '{timeframe}'."
            )

        path = Path(csv_path_str)
        if not path.exists():
            raise FileNotFoundError(f"Không tìm thấy file dữ liệu lịch sử: {path}")

        start_ts = parse_timestamp(start_date) if start_date else None
        end_ts = None
        if end_date:
            end_str = f"{end_date} 23:59:59" if len(end_date.strip()) == 10 else end_date
            end_ts = parse_timestamp(end_str)

        candles: List[Candle] = []
        with open(path, "r", newline="", encoding="utf-8-sig") as f:
            header_line = f.readline()
            if not header_line:
                return []
            delimiter = ";" if header_line.count(";") > header_line.count(",") else ","
            f.seek(0)

            reader = csv.DictReader(f, delimiter=delimiter)
            if not reader.fieldnames:
                return []

            # Ánh xạ tên cột không phân biệt chữ hoa/thường
            col_map = {name.strip().lower(): name for name in reader.fieldnames}
            ts_col = col_map.get("timestamp") or col_map.get("datetime") or col_map.get("date") or col_map.get("time")
            o_col = col_map.get("open")
            h_col = col_map.get("high")
            l_col = col_map.get("low")
            c_col = col_map.get("close")
            v_col = col_map.get("volume") or col_map.get("tick_volume")

            if not all((ts_col, o_col, h_col, l_col, c_col)):
                raise ValueError(
                    f"File CSV {path} thiếu cột OHLC/Date bắt buộc. Các cột hiện có: {reader.fieldnames}"
                )

            for row in reader:
                ts_raw = row.get(ts_col)  # type: ignore[arg-type]
                if not ts_raw:
                    continue
                ts = parse_timestamp(ts_raw)
                if start_ts is not None and ts < start_ts:
                    continue
                if end_ts is not None and ts > end_ts:
                    continue
                candles.append(
                    Candle(
                        timestamp=ts,
                        open=float(row[o_col]),   # type: ignore[index]
                        high=float(row[h_col]),   # type: ignore[index]
                        low=float(row[l_col]),    # type: ignore[index]
                        close=float(row[c_col]),  # type: ignore[index]
                        volume=float(row[v_col]) if v_col and row.get(v_col) else 0.0,
                    )
                )

        candles.sort(key=lambda c: c.timestamp)
        # Chỉ cắt theo limit nếu người dùng yêu cầu rõ (không bao giờ âm thầm cắt khi backtest dài hạn)
        if limit is not None and limit > 0 and len(candles) > limit:
            candles = candles[-limit:]
        return candles
