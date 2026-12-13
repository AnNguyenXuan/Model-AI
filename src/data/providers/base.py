"""Interface chung cho mọi nguồn dữ liệu OHLCV (Twelve Data, OANDA, CSV...)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List, Optional

from src.models import Candle


class MarketDataProvider(ABC):
    @abstractmethod
    def fetch_candles(
        self,
        symbol: str,
        timeframe: str,
        limit: int = 300,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> List[Candle]:
        """
        Trả về danh sách Candle đã chuẩn hóa (UTC epoch seconds), sắp xếp tăng dần
        theo timestamp.
        """
        raise NotImplementedError
