"""
Provider lấy dữ liệu OHLCV Crypto (vd BTCUSDT) từ Binance Public REST API.

- Không yêu cầu API Key cho dữ liệu giá công khai (`/api/v3/klines` hoặc Futures `/fapi/v1/klines`).
- Thị trường Crypto giao dịch 24/7 thực sự (không lọc cuối tuần, không đổi giờ NY-Close).
- Hỗ trợ phân trang tự động (tối đa 1000 nến/request) với retry/backoff.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import List, Optional

import requests

from src.data.pipeline import clean_candles, timeframe_to_seconds
from src.data.providers.base import MarketDataProvider
from src.models import Candle

logger = logging.getLogger("gold_bot.data.binance")

_VALID_INTERVALS = {"1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d"}
_MAX_LIMIT = 1000


class BinanceAPIError(RuntimeError):
    """Lỗi khi gọi Binance Klines API."""


class BinanceProvider(MarketDataProvider):
    def __init__(
        self,
        base_url: Optional[str] = None,
        market_type: str = "spot",  # spot | futures
        timeout_sec: int = 15,
        max_retries: int = 3,
        retry_backoff_sec: float = 1.5,
    ):
        self.market_type = market_type.lower()
        if base_url:
            self.base_url = base_url.rstrip("/")
        elif self.market_type == "futures":
            self.base_url = "https://fapi.binance.com"
        else:
            self.base_url = "https://api.binance.com"
        self.timeout_sec = timeout_sec
        self.max_retries = max_retries
        self.retry_backoff_sec = retry_backoff_sec
        self.normalize_ny_close = False  # Crypto chạy thuần UTC 24/7

    @property
    def _klines_url(self) -> str:
        path = "/fapi/v1/klines" if self.market_type == "futures" else "/api/v3/klines"
        return f"{self.base_url}{path}"

    @property
    def _ticker_url(self) -> str:
        path = "/fapi/v1/ticker/price" if self.market_type == "futures" else "/api/v3/ticker/price"
        return f"{self.base_url}{path}"

    def fetch_live_price(self, symbol: str) -> Optional[float]:
        """Lấy giá thị trường tức thời từ Binance Public Ticker API để ghi nhận đo trượt giá thật."""
        try:
            resp = requests.get(
                self._ticker_url,
                params={"symbol": symbol.upper()},
                timeout=min(self.timeout_sec, 5),
            )
            resp.raise_for_status()
            data = resp.json()
            return float(data["price"])
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            logger.warning("Không lấy được giá thị trường tức thời Binance (%s): %s", symbol, exc)
            return None

    def fetch_candles(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 500,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> List[Candle]:
        if timeframe not in _VALID_INTERVALS:
            raise ValueError(f"Timeframe '{timeframe}' không hợp lệ với Binance: {sorted(_VALID_INTERVALS)}")

        tf_ms = timeframe_to_seconds(timeframe) * 1000
        sym = symbol.replace("/", "").upper()

        if start_date is not None:
            start_ms = self._parse_date_ms(start_date, end_of_day=False)
            end_ms = self._parse_date_ms(end_date, end_of_day=True) if end_date else int(time.time() * 1000)
            return self._fetch_range_forward(sym, timeframe, start_ms, end_ms, tf_ms)

        # Chế độ lấy `limit` nến gần nhất (cho LiveRunner)
        all_candles: List[Candle] = []
        remaining = limit
        end_ms: Optional[int] = self._parse_date_ms(end_date, end_of_day=True) if end_date else None

        while remaining > 0:
            batch_lim = min(remaining, _MAX_LIMIT)
            batch = self._request_klines(sym, timeframe, batch_lim, start_ms=None, end_ms=end_ms)
            if not batch:
                break
            all_candles = batch + all_candles
            remaining -= len(batch)
            if len(batch) < batch_lim:
                break
            end_ms = batch[0].timestamp * 1000 - 1
            time.sleep(0.08)

        ordered = clean_candles(all_candles)
        return ordered[-limit:] if len(ordered) > limit else ordered

    def _fetch_range_forward(
        self, symbol: str, timeframe: str, start_ms: int, end_ms: int, tf_ms: int
    ) -> List[Candle]:
        all_candles: List[Candle] = []
        cur_start = start_ms
        while cur_start <= end_ms:
            batch = self._request_klines(symbol, timeframe, _MAX_LIMIT, start_ms=cur_start, end_ms=end_ms)
            if not batch:
                break
            all_candles.extend(batch)
            last_open_ms = batch[-1].timestamp * 1000
            if len(batch) < _MAX_LIMIT or last_open_ms + tf_ms > end_ms:
                break
            cur_start = last_open_ms + tf_ms
            time.sleep(0.08)
        return clean_candles(all_candles)

    def _request_klines(
        self,
        symbol: str,
        timeframe: str,
        limit: int,
        start_ms: Optional[int],
        end_ms: Optional[int],
    ) -> List[Candle]:
        params = {"symbol": symbol, "interval": timeframe, "limit": limit}
        if start_ms is not None:
            params["startTime"] = start_ms
        if end_ms is not None:
            params["endTime"] = end_ms

        last_err: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = requests.get(self._klines_url, params=params, timeout=self.timeout_sec)
                if resp.status_code == 429 and attempt < self.max_retries:
                    wait = self.retry_backoff_sec * (2 ** attempt)
                    logger.warning("Binance rate-limit (429), chờ %.1fs...", wait)
                    time.sleep(wait)
                    continue
                resp.raise_for_status()
                rows = resp.json()
                return [
                    Candle(
                        timestamp=int(r[0] // 1000),
                        open=float(r[1]),
                        high=float(r[2]),
                        low=float(r[3]),
                        close=float(r[4]),
                        volume=float(r[5]),
                        quote_volume=float(r[7]) if len(r) > 7 else 0.0,
                        trades=int(r[8]) if len(r) > 8 else 0,
                        taker_buy_volume=float(r[9]) if len(r) > 9 else 0.0,
                    )
                    for r in rows
                ]
            except (requests.RequestException, ValueError) as exc:
                last_err = exc
                if attempt < self.max_retries:
                    wait = self.retry_backoff_sec * (2 ** (attempt - 1))
                    logger.warning("Lỗi mạng Binance (%d/%d): %s — thử lại sau %.1fs", attempt, self.max_retries, exc, wait)
                    time.sleep(wait)

        raise BinanceAPIError(f"Gọi Binance API thất bại sau {self.max_retries} lần: {last_err}")

    @staticmethod
    def _parse_date_ms(value: str, end_of_day: bool = False) -> int:
        s = value.strip()
        if len(s) == 10:
            s = f"{s} 23:59:59" if end_of_day else f"{s} 00:00:00"
        dt = datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
