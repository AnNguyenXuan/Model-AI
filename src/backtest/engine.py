"""
Backtest Engine chạy tuần tự từng nến 1H, hỗ trợ cả đơn chiến lược (`run_backtest`)
và danh mục đa nhánh 3-Engine (`run_multi_engine_backtest`), đồng bộ đa khung 4H/1D
tuyệt đối không lookahead bias và trừ chi phí spread thực tế.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from src.backtest.metrics import BacktestReport, build_report
from src.data.pipeline import align_higher_timeframe
from src.features.registry import slice_features_at
from src.models import Candle, MarketContext, TradePlan
from src.risk.trade_planner import TradePlanner
from src.strategy.base import BaseStrategy
from src.strategy.factory import EngineSpec


def build_market_context(
    display_symbol: str,
    i_1h: int,
    idx_4h: int,
    idx_1d: Optional[int],
    candles_1h: List[Candle],
    candles_4h: List[Candle],
    candles_1d: List[Candle],
    features_1h: Dict[str, List[Optional[float]]],
    features_4h: Dict[str, List[Optional[float]]],
    features_1d: Dict[str, List[Optional[float]]],
    window_1h: int = 20,
    window_4h: int = 50,
) -> MarketContext:
    """Dựng MarketContext tại đúng chỉ số nến đã đóng (không lookahead)."""
    recent_1h_start = max(0, i_1h - window_1h + 1)
    recent_4h_start = max(0, idx_4h - window_4h + 1)
    ema20_4h_series = features_4h.get("ema_20")

    f1d_cur = slice_features_at(features_1d, idx_1d) if idx_1d is not None else {}
    f1d_prev = (
        slice_features_at(features_1d, idx_1d - 1)
        if idx_1d is not None and idx_1d >= 1
        else {}
    )
    recent_1d = (
        candles_1d[max(0, idx_1d - 5) : idx_1d + 1] if idx_1d is not None else []
    )

    return MarketContext(
        symbol=display_symbol,
        candle_1h=candles_1h[i_1h],
        features_1h=slice_features_at(features_1h, i_1h),
        recent_1h_candles=candles_1h[recent_1h_start : i_1h + 1],
        candle_4h=candles_4h[idx_4h],
        features_4h=slice_features_at(features_4h, idx_4h),
        recent_4h_candles=candles_4h[recent_4h_start : idx_4h + 1],
        recent_4h_ema_fast=(
            ema20_4h_series[recent_4h_start : idx_4h + 1]
            if ema20_4h_series is not None
            else []
        ),
        candle_1d=candles_1d[idx_1d] if idx_1d is not None else None,
        features_1d=f1d_cur,
        features_1d_prev=f1d_prev,
        recent_1d_candles=recent_1d,
    )


def run_multi_engine_backtest(
    candles_1h: List[Candle],
    candles_4h: List[Candle],
    candles_1d: List[Candle],
    features_1h: Dict[str, List[Optional[float]]],
    features_4h: Dict[str, List[Optional[float]]],
    features_1d: Dict[str, List[Optional[float]]],
    engines: List[EngineSpec],
    backtest_cfg: Dict[str, Any],
    portfolio_cfg: Optional[Dict[str, Any]] = None,
    display_symbol: str = "XAUUSD",
) -> Tuple[List[TradePlan], List[float], BacktestReport]:
    """
    Chạy backtest danh mục Multi-Engine (ví dụ 3-Engine: CORE + S1 + S4) tuần tự trên từng nến 1H.
    Mỗi nhánh quản lý vị thế & cooldown độc lập và đóng góp vào equity curve chung theo `risk_pct`.
    """
    initial_capital = float(backtest_cfg.get("initial_capital", 10000.0))
    spread_usd = float(backtest_cfg.get("spread_usd", 0.0))
    spread_bps = float(backtest_cfg.get("spread_bps", 1.5))
    tp1_close_ratio = float(backtest_cfg.get("tp1_close_ratio", 0.5))
    max_total_open = int((portfolio_cfg or {}).get("max_total_open_signals", len(engines)))

    aligned_4h = align_higher_timeframe(candles_1h, "1h", candles_4h, "4h")
    aligned_1d = align_higher_timeframe(candles_1h, "1h", candles_1d, "1d")

    active_by_engine: Dict[str, List[TradePlan]] = {e.name: [] for e in engines}
    last_close_idx: Dict[str, int] = {e.name: -10**9 for e in engines}
    closed_trades: List[TradePlan] = []
    trade_net_r: List[float] = []

    equity = initial_capital
    equity_curve: List[float] = [equity]

    for i, candle in enumerate(candles_1h):
        # 1. Cập nhật tất cả lệnh đang mở của từng nhánh trên nến 1H hiện tại
        for eng in engines:
            still_open: List[TradePlan] = []
            for trade in active_by_engine[eng.name]:
                eng.planner.evaluate_active_trade(
                    trade, candle, tp1_close_ratio=tp1_close_ratio
                )
                if trade.is_open:
                    still_open.append(trade)
                else:
                    effective_spread = (
                        spread_usd
                        if spread_usd > 0
                        else (trade.entry * spread_bps / 10000.0)
                    )
                    spread_r = (
                        (effective_spread / trade.risk_distance)
                        if trade.risk_distance > 0
                        else 0.0
                    )
                    net_r = (trade.realized_r or 0.0) - spread_r
                    trade.realized_r = round(net_r, 4)

                    pnl_usd = equity * (trade.risk_pct / 100.0) * net_r
                    equity = max(0.0, equity + pnl_usd)
                    equity_curve.append(equity)

                    closed_trades.append(trade)
                    trade_net_r.append(net_r)
                    last_close_idx[eng.name] = i
            active_by_engine[eng.name] = still_open

        idx_4h = aligned_4h[i]
        idx_1d = aligned_1d[i]
        if idx_4h is None:
            continue

        ctx: Optional[MarketContext] = None
        total_open = sum(len(v) for v in active_by_engine.values())

        # 2. Đánh giá từng nhánh độc lập trên nến đã đóng
        for eng in engines:
            can_open = (
                total_open < max_total_open
                and len(active_by_engine[eng.name]) < eng.planner.max_active_signals
                and (i - last_close_idx[eng.name]) >= eng.planner.cooldown_bars_after_close
            )

            if ctx is None:
                ctx = build_market_context(
                    display_symbol=display_symbol,
                    i_1h=i,
                    idx_4h=idx_4h,
                    idx_1d=idx_1d,
                    candles_1h=candles_1h,
                    candles_4h=candles_4h,
                    candles_1d=candles_1d,
                    features_1h=features_1h,
                    features_4h=features_4h,
                    features_1d=features_1d,
                )

            # Luôn gọi evaluate để đồng bộ mốc nến 4H/1D mới đóng, chỉ mở lệnh nếu `can_open`
            candidate = eng.strategy.evaluate(ctx)
            if not can_open or candidate is None:
                continue

            plan = eng.planner.build_plan(
                candidate=candidate,
                recent_1h_candles=ctx.recent_1h_candles,
                display_symbol=display_symbol,
            )
            if plan is not None:
                active_by_engine[eng.name].append(plan)
                total_open += 1

    report = build_report(
        trades=closed_trades,
        trade_net_r=trade_net_r,
        equity_curve=equity_curve,
        initial_capital=initial_capital,
        total_bars_1h=len(candles_1h),
    )
    return closed_trades, equity_curve, report


def run_backtest(
    candles_1h: List[Candle],
    candles_4h: List[Candle],
    candles_1d: List[Candle],
    features_1h: Dict[str, List[Optional[float]]],
    features_4h: Dict[str, List[Optional[float]]],
    features_1d: Dict[str, List[Optional[float]]],
    strategy: BaseStrategy,
    planner: TradePlanner,
    backtest_cfg: Dict[str, Any],
    display_symbol: str = "XAUUSD",
) -> Tuple[List[TradePlan], List[float], BacktestReport]:
    """Wrapper tương thích ngược cho chế độ đơn chiến lược (1-Engine)."""
    risk_pct = float(backtest_cfg.get("risk_per_trade_pct", planner.risk_pct))
    planner.risk_pct = risk_pct
    spec = EngineSpec(
        name=getattr(strategy, "name", "core_4h_donchian"),
        label=getattr(strategy, "label", "4H DONCHIAN"),
        tag=getattr(strategy, "tag", "DC4H"),
        risk_pct=risk_pct,
        strategy=strategy,
        planner=planner,
    )
    return run_multi_engine_backtest(
        candles_1h=candles_1h,
        candles_4h=candles_4h,
        candles_1d=candles_1d,
        features_1h=features_1h,
        features_4h=features_4h,
        features_1d=features_1d,
        engines=[spec],
        backtest_cfg=backtest_cfg,
        portfolio_cfg={"max_total_open_signals": planner.max_active_signals},
        display_symbol=display_symbol,
    )
