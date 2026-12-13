"""
Provider lấy dữ liệu XAU/USD từ Twelve Data REST API.

Gói miễn phí cung cấp 800 requests/ngày, 8 requests/phút và tối đa 5.000 nến/request.
Với chiến lược Swing 1H/4H/1D (gọi 1 lần mỗi giờ), tổng mức tiêu thụ chỉ ~24-72
requests/ngày, hoạt động ổn định 24/7 trên VPS Linux mà không cần Windows/MT5.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from typing import List, Optional

import requests

from src.data.pipeline import normalize_gold_feed_candles
from src.data.providers.base import MarketDataProvider
from src.models import Candle

logger = logging.getLogger("gold_bot.data.twelvedata")

_INTERVAL_MAP = {
    "1m": "1min",
    "5m": "5min",
    "15m": "15min",
    "30m": "30min",
    "1h": "1h",
    "4h": "4h",
    "1d": "1day",
}

_MAX_OUTPUTSIZE = 5000


class TwelveDataError(RuntimeError):
    """Lỗi khi gọi Twelve Data API (key sai, vượt rate-limit, dữ liệu rỗng)."""


class TwelveDataProvider(MarketDataProvider):
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: str = "https://api.twelvedata.com",
        timeout_sec: int = 15,
        max_retries: int = 3,
        retry_backoff_sec: float = 2.0,
        normalize_ny_close: bool = True,
    ):
        self.api_key = api_key or os.getenv("TWELVEDATA_API_KEY", "").strip()
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self.max_retries = max_retries
        self.retry_backoff_sec = retry_backoff_sec
        self.normalize_ny_close = normalize_ny_close

    def fetch_candles(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> List[Candle]:
        if not self.api_key:
            raise TwelveDataError(
                "Thiếu TWELVEDATA_API_KEY. Hãy đặt trong file .env hoặc biến môi trường."
            )

        interval = _INTERVAL_MAP.get(timeframe)
        if interval is None:
            raise ValueError(
                f"Timeframe '{timeframe}' không được hỗ trợ bởi TwelveDataProvider. "
                f"Hợp lệ: {sorted(_INTERVAL_MAP)}"
            )

        all_candles: List[Candle] = []
        current_end = end_date
        remaining = limit if start_date is None else 10**9  # khi có start_date sẽ phân trang tới tận start_date

        while remaining > 0:
            batch_size = min(remaining, _MAX_OUTPUTSIZE) if start_date is None else _MAX_OUTPUTSIZE
            params = {
                "symbol": symbol,
                "interval": interval,
                "outputsize": batch_size,
                "timezone": "UTC",
                "order": "ASC",
                "apikey": self.api_key,
            }
            if start_date:
                params["start_date"] = start_date
            if current_end:
                params["end_date"] = current_end

            payload = self._request_with_retry(params)
            values = payload.get("values") or []
            if not values:
                break

            batch = [self._parse_row(row) for row in values]
            batch.sort(key=lambda c: c.timestamp)

            if not batch:
                break

            all_candles = batch + all_candles
            if len(batch) < batch_size:
                break

            # Nếu không cần lấy thêm hoặc đã chạm/vượt start_date thì dừng
            if start_date is None:
                remaining -= len(batch)
                if remaining <= 0:
                    break
            else:
                earliest_ts = batch[0].timestamp
                start_ts = int(
                    datetime.strptime(start_date[:10], "%Y-%m-%d")
                    .replace(tzinfo=timezone.utc)
                    .timestamp()
                )
                if earliest_ts <= start_ts:
                    break

            # Phân trang lùi về trước nến sớm nhất của batch vừa lấy
            prev_dt = datetime.fromtimestamp(batch[0].timestamp - 1, tz=timezone.utc)
            current_end = prev_dt.strftime("%Y-%m-%d %H:%M:%S")
            # Tránh đụng rate-limit 8 req/phút trên gói miễn phí khi tải nhiều batch
            time.sleep(1.0)

        # Khử trùng, sắp xếp tăng dần và lọc sạch nến giả cuối tuần / ngày lễ / đồng bộ NY-Close
        dedup = {c.timestamp: c for c in all_candles}
        ordered = sorted(dedup.values(), key=lambda c: c.timestamp)
        if self.normalize_ny_close:
            ordered = normalize_gold_feed_candles(
                ordered,
                timeframe=timeframe,
                convert_utc_to_ny_close=(timeframe != "1d"),
                drop_weekends=True,
                drop_holidays=True,
                drop_synthetic_flat=True,
            )
        if start_date is None and len(ordered) > limit:
            ordered = ordered[-limit:]
        return ordered

    def _request_with_retry(self, params: dict) -> dict:
        url = f"{self.base_url}/time_series"
        last_err: Optional[Exception] = None

        for attempt in range(1, self.max_retries + 1):
            try:
                resp = requests.get(url, params=params, timeout=self.timeout_sec)
                resp.raise_for_status()
                data = resp.json()

                if isinstance(data, dict) and data.get("status") == "error":
                    code = data.get("code")
                    msg = data.get("message", "Unknown Twelve Data error")
                    # Rate limit (429) -> retry có chờ; lỗi cấu hình/key -> báo ngay
                    if code == 429 and attempt < self.max_retries:
                        wait = self.retry_backoff_sec * (2 ** (attempt - 1)) * 3
                        logger.warning("Twelve Data rate-limit (429), chờ %.1fs rồi thử lại...", wait)
                        time.sleep(wait)
                        continue
                    raise TwelveDataError(f"Twelve Data API lỗi (code={code}): {msg}")

                return data
            except (requests.RequestException, ValueError) as exc:
                last_err = exc
                if attempt < self.max_retries:
                    wait = self.retry_backoff_sec * (2 ** (attempt - 1))
                    logger.warning(
                        "Lỗi mạng khi gọi Twelve Data (lần %d/%d): %s — thử lại sau %.1fs",
                        attempt,
                        self.max_retries,
                        exc,
                        wait,
                    )
                    time.sleep(wait)

        raise TwelveDataError(f"Gọi Twelve Data thất bại sau {self.max_retries} lần: {last_err}")

    @staticmethod
    def _parse_row(row: dict) -> Candle:
        dt_str = row["datetime"].strip()
        if len(dt_str) == 10:
            dt = datetime.strptime(dt_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        else:
            dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return Candle(
            timestamp=int(dt.timestamp()),
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            volume=float(row.get("volume") or 0.0),
        )
