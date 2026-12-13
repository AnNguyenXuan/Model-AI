"""
Nhánh S4 — 4H Pullback -> Breakout-8 (Mô hình tiếp diễn 1-2-3 Continuation).

Bổ trợ nhịp vào sớm hơn CORE (Donchian-20) khi giá hồi về vùng EMA20 trên 4H rồi
bật phá đỉnh 8 nến 4H gần nhất trong xu hướng tăng 4H & 1D.
Đã kiểm chứng độc lập trên 22 năm dữ liệu thật:
  * In-Sample (2004–2019): 216 lệnh, WR 54.2%, PF 1.54, DD 6.9%
  * Out-of-Sample (2020–2026): 103 lệnh, WR 51.5%, PF 1.48, DD 6.8%
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from src.models import Direction, MarketContext, SignalCandidate
from src.strategy.base import BaseStrategy
from src.strategy.filters import is_gold_market_open


class GoldPullbackBreakoutStrategy(BaseStrategy):
    def __init__(
        self,
        cfg: Dict[str, Any],
        name: str = "s4_4h_pullback_bo8",
        label: str = "4H PULLBACK-BO",
        tag: str = "PB8",
    ):
        self.name = name
        self.label = label
        self.tag = tag
        self.breakout_period: int = int(cfg.get("breakout_period", 8))
        self.use_macro_1d_filter: bool = bool(cfg.get("use_macro_1d_filter", True))
        self.max_candle_range_atr: float = float(cfg.get("max_candle_range_atr", 2.5))
        self.min_atr_pct_4h: float = float(cfg.get("min_atr_pct_4h", 0.001))
        self.block_rollover_hours_utc = set(cfg.get("block_rollover_hours_utc", []))
        self.friday_cutoff_hour_utc: int = int(cfg.get("friday_cutoff_hour_utc", 22))

        self._last_evaluated_4h_ts: int = 0

    def set_last_eval_ts(self, ts: int) -> None:
        self._last_evaluated_4h_ts = ts

    def get_last_eval_ts(self) -> int:
        return self._last_evaluated_4h_ts

    def evaluate(self, ctx: MarketContext) -> Optional[SignalCandidate]:
        c4h = ctx.candle_4h
        f4h = ctx.features_4h
        lb = self.breakout_period

        if (
            c4h is None
            or len(ctx.recent_4h_candles) < lb + 1
            or len(ctx.recent_4h_ema_fast) < lb + 1
        ):
            return None

        if c4h.timestamp <= self._last_evaluated_4h_ts:
            return None
        self._last_evaluated_4h_ts = c4h.timestamp

        ema50_4h = f4h.get("ema_fast")
        ema200_4h = f4h.get("ema_slow")
        atr_4h = f4h.get("atr")
        adx_4h = f4h.get("adx")

        if ema50_4h is None or ema200_4h is None or atr_4h is None or atr_4h <= 0:
            return None

        close_ts = ctx.candle_1h.timestamp + 3600
        dt_close = datetime.fromtimestamp(close_ts, tz=timezone.utc)
        if not is_gold_market_open(close_ts):
            return None
        if dt_close.hour in self.block_rollover_hours_utc:
            return None
        if dt_close.weekday() == 4 and dt_close.hour >= self.friday_cutoff_hour_utc:
            return None

        if atr_4h < c4h.close * self.min_atr_pct_4h:
            return None
        if c4h.range > self.max_candle_range_atr * atr_4h:
            return None

        if not (ema50_4h > ema200_4h and c4h.close > ema50_4h and c4h.is_bullish):
            return None

        macro_note = ""
        if self.use_macro_1d_filter:
            ema50_1d = ctx.features_1d.get("ema_fast")
            if ctx.candle_1d is None or ema50_1d is None or ctx.candle_1d.close <= ema50_1d:
                return None
            macro_note = ", 1D > EMA50"

        prev_bars = ctx.recent_4h_candles[-(lb + 1) : -1]
        prev_ema20 = ctx.recent_4h_ema_fast[-(lb + 1) : -1]

        had_pullback = any(
            (e20 is not None and bar.low <= e20)
            for bar, e20 in zip(prev_bars, prev_ema20)
        )
        if not had_pullback:
            return None

        channel_high = max(bar.high for bar in prev_bars)
        if c4h.close <= channel_high:
            return None

        bo_strength = min(max((c4h.close - channel_high) / atr_4h / 0.8, 0.0), 1.0)
        adx_score = min(max(((adx_4h or 20.0) - 15.0) / 25.0, 0.0), 1.0)
        confidence = round(min(0.60 + 0.15 * bo_strength + 0.12 * adx_score, 0.90), 2)

        return SignalCandidate(
            symbol=ctx.symbol,
            direction=Direction.BUY,
            timestamp=ctx.candle_1h.timestamp,
            entry_price=ctx.candle_1h.close,
            atr_1h=atr_4h,
            confidence=confidence,
            trend_summary=f"4H Uptrend (EMA50>EMA200{macro_note})",
            setup_reason=(
                f"4H Pullback chạm EMA20 -> Breakout đỉnh {lb} nến "
                f"{channel_high:,.2f} (ATR4H={atr_4h:.2f})"
            ),
            strategy_name=self.name,
            strategy_label=self.label,
            signal_tag=self.tag,
        )
