"""Interface chung cho mọi chiến lược phát hiện tín hiệu."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from src.models import MarketContext, SignalCandidate


class BaseStrategy(ABC):
    @abstractmethod
    def evaluate(self, ctx: MarketContext) -> Optional[SignalCandidate]:
        """
        Đánh giá trạng thái thị trường tại thời điểm nến 1H vừa đóng.
        Trả về `SignalCandidate` nếu có tín hiệu đạt chuẩn, ngược lại trả về `None`.
        """
        raise NotImplementedError
