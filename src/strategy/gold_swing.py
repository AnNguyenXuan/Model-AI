"""
Chiến lược Swing Vàng (XAUUSD) đã kiểm chứng trên 22 năm dữ liệu thật (2004–2026):
  4H Donchian Breakout + 4H Trend (EMA50/200) + 1D Macro Filter + Volatility Guard.

Cơ chế 4 lớp lọc:
  1. Chỉ đánh giá khi có nến 4H MỚI ĐÓNG CỬA (chống lặp tín hiệu trong 4 nến 1H cùng phiên 4H).
  2. Xu hướng 4H & 1D đồng thuận:
       - BUY:  EMA50_4H > EMA200_4H, Close_4H > EMA200_4H và Close_1D > EMA50_1D.
       - SELL (tùy chọn `allow_sell`): EMA50_4H < EMA200_4H, Close_4H < EMA200_4H,
               Close_1D < EMA50_1D và EMA50_1D < EMA200_1D (downtrend vĩ mô thật sự).
  3. Lọc biến động đặc thù Vàng trên 4H:
       - Chặn thị trường chết thanh khoản (`ATR_4H >= Close_4H * min_atr_pct_4h`).
       - Chặn nến tin sốc quá đà (`range_4H <= max_candle_range_atr * ATR_4H`).
       - Chặn giờ rollover/cuối tuần trên mốc đóng nến.
  4. Tín hiệu phá vỡ Donchian (Donchian Channel `donchian_period` nến 4H trước đó):
       - BUY:  Close_4H > High cao nhất của `donchian_period` nến 4H liền trước.
       - SELL: Close_4H < Low thấp nhất của `donchian_period` nến 4H liền trước.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from src.models import Direction, MarketContext, SignalCandidate
from src.strategy.base import BaseStrategy
from src.strategy.filters import is_gold_market_open


class GoldSwingStrategy(BaseStrategy):
    def __init__(
        self,
        cfg: Dict[str, Any],
        name: str = "core_4h_donchian",
        label: str = "4H DONCHIAN",
        tag: str = "DC4H",
    ):
        self.name = name
        self.label = label
        self.tag = tag
        self.donchian_period: int = int(cfg.get("donchian_period", 20))
        self.use_macro_1d_filter: bool = bool(cfg.get("use_macro_1d_filter", True))
        self.allow_sell: bool = bool(cfg.get("allow_sell", False))

        self.max_candle_range_atr: float = float(cfg.get("max_candle_range_atr", 2.5))
        self.min_atr_pct_4h: float = float(cfg.get("min_atr_pct_4h", 0.001))
        self.block_rollover_hours_utc = set(cfg.get("block_rollover_hours_utc", []))
        self.friday_cutoff_hour_utc: int = int(cfg.get("friday_cutoff_hour_utc", 22))

        self._last_evaluated_4h_ts: int = 0

    def set_last_4h_ts(self, ts: int) -> None:
        """Khôi phục mốc nến 4H cuối cùng đã đánh giá từ SQLite khi restart LiveRunner."""
        self._last_evaluated_4h_ts = ts

    def set_last_eval_ts(self, ts: int) -> None:
        self._last_evaluated_4h_ts = ts

    def get_last_eval_ts(self) -> int:
        return self._last_evaluated_4h_ts

    def evaluate(self, ctx: MarketContext) -> Optional[SignalCandidate]:
        c4h = ctx.candle_4h
        f4h = ctx.features_4h

        # Yêu cầu có nến 4H mới đóng cửa & đủ lịch sử `donchian_period` nến 4H trước đó
        if c4h is None or len(ctx.recent_4h_candles) < self.donchian_period + 1:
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

        # --- Lọc giờ thị trường & biến động đặc thù Vàng trên 4H ---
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

        # Kênh Donchian tính trên đúng `donchian_period` nến 4H LIỀN TRƯỚC nến c4h hiện tại
        prev_window = ctx.recent_4h_candles[-(self.donchian_period + 1) : -1]
        channel_high = max(bar.high for bar in prev_window)
        channel_low = min(bar.low for bar in prev_window)

        ema50_1d = ctx.features_1d.get("ema_fast")
        ema200_1d = ctx.features_1d.get("ema_slow")
        c1d = ctx.candle_1d

        # --- Tín hiệu BUY: Xu hướng 4H tăng + 1D đồng thuận + Phá vỡ đỉnh Donchian 4H ---
        if ema50_4h > ema200_4h and c4h.close > ema200_4h and c4h.close > channel_high:
            macro_note = ""
            if self.use_macro_1d_filter:
                if c1d is None or ema50_1d is None or c1d.close <= ema50_1d:
                    return None
                macro_note = ", 1D > EMA50"

            confidence = self._compute_confidence(
                breakout_strength=(c4h.close - channel_high) / atr_4h,
                adx_4h=adx_4h,
                macro_aligned=True,
            )
            return SignalCandidate(
                symbol=ctx.symbol,
                direction=Direction.BUY,
                timestamp=ctx.candle_1h.timestamp,
                entry_price=ctx.candle_1h.close,
                atr_1h=atr_4h,  # Truyền ATR khung 4H chuẩn dùng đặt SL Swing
                confidence=confidence,
                trend_summary=f"4H Uptrend (EMA50>EMA200{macro_note})",
                setup_reason=(
                    f"4H Donchian-{self.donchian_period} Breakout vượt đỉnh "
                    f"{channel_high:,.2f} (ATR4H={atr_4h:.2f})"
                ),
                strategy_name=self.name,
                strategy_label=self.label,
                signal_tag=self.tag,
            )

        # --- Tín hiệu SELL (tùy chọn): chỉ mở khi 1D cũng vào downtrend rõ ràng ---
        if (
            self.allow_sell
            and ema50_4h < ema200_4h
            and c4h.close < ema200_4h
            and c4h.close < channel_low
        ):
            macro_note = ""
            if self.use_macro_1d_filter:
                if (
                    c1d is None
                    or ema50_1d is None
                    or ema200_1d is None
                    or not (c1d.close < ema50_1d and ema50_1d < ema200_1d)
                ):
                    return None
                macro_note = ", 1D Bear (EMA50<EMA200)"

            confidence = self._compute_confidence(
                breakout_strength=(channel_low - c4h.close) / atr_4h,
                adx_4h=adx_4h,
                macro_aligned=True,
            )
            return SignalCandidate(
                symbol=ctx.symbol,
                direction=Direction.SELL,
                timestamp=ctx.candle_1h.timestamp,
                entry_price=ctx.candle_1h.close,
                atr_1h=atr_4h,
                confidence=confidence,
                trend_summary=f"4H Downtrend (EMA50<EMA200{macro_note})",
                setup_reason=(
                    f"4H Donchian-{self.donchian_period} Breakdown thủng đáy "
                    f"{channel_low:,.2f} (ATR4H={atr_4h:.2f})"
                ),
                strategy_name=self.name,
                strategy_label=self.label,
                signal_tag=self.tag,
            )

        return None

    @staticmethod
    def _compute_confidence(
        breakout_strength: float, adx_4h: Optional[float], macro_aligned: bool
    ) -> float:
        """Điểm tin cậy định lượng (0.55 - 0.92)."""
        bo_score = min(max(breakout_strength / 0.8, 0.0), 1.0)
        adx_score = min(max(((adx_4h or 20.0) - 15.0) / 25.0, 0.0), 1.0)
        macro_bonus = 0.10 if macro_aligned else 0.0
        score = 0.58 + 0.14 * bo_score + 0.10 * adx_score + macro_bonus
        return round(min(score, 0.92), 2)
