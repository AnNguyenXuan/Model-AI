"""
Nhánh S1 — 1D Dip-Buy Strategy (Mean-Reversion Buy trong xu hướng tăng khung Ngày).

Bổ trợ trực tiếp cho CORE (4H Donchian Breakout):
- CORE bắt sóng phá đỉnh mới; S1 bắt nhịp điều chỉnh sâu khung Ngày (độ trùng < 8%).
- Đã kiểm chứng độc lập trên 22 năm dữ liệu thật:
  * In-Sample (2004–2019): 91 lệnh, WR 54.9%, PF 1.45, DD 6.0%
  * Out-of-Sample (2020–2026): 40 lệnh, WR 70.0%, PF 2.99, DD 4.2%

Quy tắc:
  1. Chỉ đánh giá 1 lần mỗi khi có nến 1D MỚI ĐÓNG CỬA.
  2. Xu hướng tăng vĩ mô 1D: EMA50_1D > EMA200_1D và Close_1D > EMA200_1D.
  3. Phiên ngày liền trước quá bán ngắn hạn: RSI(5)_1D[t-1] < 35.0.
  4. Phiên ngày vừa đóng đảo chiều tăng: nến xanh (Close > Open) và Close[t] > Close[t-1].
  5. Chặn nến tin sốc (> 2.5 ATR_1D) và thị trường chết thanh khoản.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from src.models import Direction, MarketContext, SignalCandidate
from src.strategy.base import BaseStrategy
from src.strategy.filters import is_gold_market_open


class GoldDailyDipStrategy(BaseStrategy):
    def __init__(
        self,
        cfg: Dict[str, Any],
        name: str = "s1_1d_dip_buy",
        label: str = "1D DIP-BUY",
        tag: str = "DIP1D",
    ):
        self.name = name
        self.label = label
        self.tag = tag
        self.rsi_oversold_threshold: float = float(cfg.get("rsi_oversold_threshold", 35.0))
        self.max_candle_range_atr: float = float(cfg.get("max_candle_range_atr", 2.5))
        self.min_atr_pct_1d: float = float(cfg.get("min_atr_pct_1d", 0.002))
        self.friday_cutoff_hour_utc: int = int(cfg.get("friday_cutoff_hour_utc", 22))

        self._last_evaluated_1d_ts: int = 0

    def set_last_eval_ts(self, ts: int) -> None:
        self._last_evaluated_1d_ts = ts

    def get_last_eval_ts(self) -> int:
        return self._last_evaluated_1d_ts

    def evaluate(self, ctx: MarketContext) -> Optional[SignalCandidate]:
        c1d = ctx.candle_1d
        if c1d is None or len(ctx.recent_1d_candles) < 2:
            return None

        if c1d.timestamp <= self._last_evaluated_1d_ts:
            return None
        self._last_evaluated_1d_ts = c1d.timestamp

        f1d = ctx.features_1d
        f1d_prev = ctx.features_1d_prev

        ema50_1d = f1d.get("ema_fast")
        ema200_1d = f1d.get("ema_slow")
        atr_1d = f1d.get("atr")
        prev_rsi5 = f1d_prev.get("rsi_5")

        if any(v is None for v in (ema50_1d, ema200_1d, atr_1d, prev_rsi5)) or atr_1d <= 0:
            return None

        close_ts = ctx.candle_1h.timestamp + 3600
        dt_close = datetime.fromtimestamp(close_ts, tz=timezone.utc)
        if not is_gold_market_open(close_ts):
            return None
        if dt_close.weekday() == 4 and dt_close.hour >= self.friday_cutoff_hour_utc:
            return None

        if atr_1d < c1d.close * self.min_atr_pct_1d:
            return None
        if c1d.range > self.max_candle_range_atr * atr_1d:
            return None

        prev_1d = ctx.recent_1d_candles[-2]

        if (
            ema50_1d > ema200_1d
            and c1d.close > ema200_1d
            and prev_rsi5 < self.rsi_oversold_threshold
            and c1d.is_bullish
            and c1d.close > prev_1d.close
        ):
            oversold_depth = min(max((self.rsi_oversold_threshold - prev_rsi5) / 25.0, 0.0), 1.0)
            body_ratio = (c1d.body / c1d.range) if c1d.range > 0 else 0.5
            confidence = round(min(0.62 + 0.18 * oversold_depth + 0.12 * body_ratio, 0.92), 2)

            return SignalCandidate(
                symbol=ctx.symbol,
                direction=Direction.BUY,
                timestamp=ctx.candle_1h.timestamp,
                entry_price=ctx.candle_1h.close,
                atr_1h=atr_1d,  # Truyền ATR khung 1D cho TradePlanner đặt SL 2.0 ATR1D
                confidence=confidence,
                trend_summary="1D Uptrend (EMA50>EMA200, Close>EMA200)",
                setup_reason=(
                    f"1D Dip-Buy: RSI(5) hôm trước quá bán ({prev_rsi5:.1f}<{self.rsi_oversold_threshold:.0f}) "
                    f"+ nến ngày đảo chiều tăng (ATR1D={atr_1d:.2f})"
                ),
                strategy_name=self.name,
                strategy_label=self.label,
                signal_tag=self.tag,
            )

        return None
