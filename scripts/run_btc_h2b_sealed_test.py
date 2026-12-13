"""
ONE-SHOT SEALED VAULT TEST CHO BTC H2b (ORDER-FLOW NET TAKER USD DELTA) VS CORE (DONCHIAN 96H)
- Giai đoạn khóa kín: 2026-04-01 00:00 UTC -> 2026-12-13 (warm-up từ 2025-11-01).
- Dùng TRỰC TIẾP 2 lớp chiến lược production: `BtcOrderFlowDeltaStrategy` & `BtcTurtleBreakoutStrategy`.
- Chi phí thực tế Binance Futures: Taker 10 bps + Slippage 5 bps (và đối chứng 10t+10s) + Funding 8h thật.
- Kiểm tra đủ 3 tiêu chí đã đăng ký trong `docs/btc_h2b_sealed_preregistration.md`, bao gồm
  phân tách trực diện các lệnh KHÔNG TRÙNG NHAU giữa H2b và CORE!
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.backtest.engine import build_market_context
from src.data.pipeline import align_higher_timeframe, clean_candles, resample_candles
from src.data.providers.binance import BinanceProvider
from src.features.registry import build_features
from src.models import Candle, Direction, SignalCandidate, TradePlan
from src.risk.trade_planner import TradePlanner
from src.strategy.base import BaseStrategy
from src.strategy.btc.orderflow_delta import BtcOrderFlowDeltaStrategy
from src.strategy.btc.turtle_breakout import BtcTurtleBreakoutStrategy

FEATURES_CFG = {
    "entry_1h": {
        "atr_14": {"func": "atr", "period": 14},
    },
    "trend_4h": {
        "ema_50": {"func": "ema", "period": 50},
        "ema_200": {"func": "ema", "period": 200},
    },
    "macro_1d": {
        "ema_50": {"func": "ema", "period": 50},
    },
}


def load_or_fetch_futures_candles(cache_path: Path, start_date: str, end_date: str) -> List[Candle]:
    if cache_path.exists():
        out: List[Candle] = []
        with open(cache_path, "r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                out.append(
                    Candle(
                        timestamp=int(r["timestamp"]),
                        open=float(r["open"]),
                        high=float(r["high"]),
                        low=float(r["low"]),
                        close=float(r["close"]),
                        volume=float(r["volume"]),
                        quote_volume=float(r["quote_volume"]),
                        trades=int(r["trades"]),
                        taker_buy_volume=float(r["taker_buy_volume"]),
                    )
                )
        return clean_candles(out)

    prov = BinanceProvider(market_type="futures")
    candles = clean_candles(prov.fetch_candles("BTCUSDT", "1h", start_date=start_date, end_date=end_date))
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cache_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["timestamp", "open", "high", "low", "close", "volume", "quote_volume", "trades", "taker_buy_volume"])
        for c in candles:
            w.writerow([c.timestamp, c.open, c.high, c.low, c.close, c.volume, c.quote_volume, c.trades, c.taker_buy_volume])
    return candles


def load_funding_map(path: Path) -> Dict[int, float]:
    with open(path, "r", encoding="utf-8") as f:
        return {int(r["timestamp"]): float(r["funding_rate"]) for r in csv.DictReader(f)}


def simulate_production_strategy(
    bars: List[Candle],
    c4h: List[Candle],
    c1d: List[Candle],
    f1h: Dict[str, List[Optional[float]]],
    f4h: Dict[str, List[Optional[float]]],
    f1d: Dict[str, List[Optional[float]]],
    aligned_4h: List[Optional[int]],
    aligned_1d: List[Optional[int]],
    strategy: BaseStrategy,
    planner: TradePlanner,
    funding_map: Dict[int, float],
    eval_start_ts: int,
    taker_bps_rt: float = 10.0,
    slip_bps_rt: float = 5.0,
) -> List[Dict]:
    """
    Chạy tuần tự từng nến 1H bằng đúng lớp `strategy` & `planner` production:
    - Khớp lệnh vào/thoát chủ động tại đúng Open[t+1]
    - Kiểm tra SL trước (worst-case)
    - Trừ phí taker + trượt giá + Funding 8h thật của Binance
    - Chỉ ghi nhận các lệnh mở từ `eval_start_ts` trở đi (đoạn trước dùng warm-up chỉ báo).
    """
    active: Optional[TradePlan] = None
    active_fund_r: float = 0.0
    active_open_ts: int = 0
    pending_entry: Optional[SignalCandidate] = None
    pending_exit: bool = False
    last_close_idx = -10**9
    results: List[Dict] = []

    def finalize(trade: TradePlan, close_ts: int, fund_r: float, bar_idx: int) -> None:
        nonlocal last_close_idx
        exit_px = trade.exit_price if trade.exit_price is not None else trade.entry
        avg_px = 0.5 * (trade.entry + exit_px)
        taker_r = (avg_px * taker_bps_rt * 1e-4) / trade.risk_distance
        slip_r = (avg_px * slip_bps_rt * 1e-4) / trade.risk_distance
        gross_r = trade.realized_r or 0.0
        net_r = gross_r - taker_r - slip_r - fund_r
        if active_open_ts >= eval_start_ts:
            results.append(
                {
                    "signal_id": trade.signal_id,
                    "direction": trade.direction.value,
                    "ts_open": active_open_ts,
                    "ts_close": close_ts,
                    "entry": trade.entry,
                    "exit": exit_px,
                    "status": trade.status.value,
                    "held": trade.bars_held,
                    "risk_pct": trade.risk_pct,
                    "gross_r": gross_r,
                    "taker_r": taker_r,
                    "slip_r": slip_r,
                    "fund_r": fund_r,
                    "net_r": net_r,
                    "eq_ret": (trade.risk_pct / 100.0) * net_r,
                }
            )
        last_close_idx = bar_idx

    n = len(bars)
    for i, bar in enumerate(bars):
        # 0a. Khớp thoát chủ động tại Open[i]
        if pending_exit and active is not None:
            if bar.timestamp in funding_map:
                d_sign = 1.0 if active.direction == Direction.BUY else -1.0
                active_fund_r += d_sign * funding_map[bar.timestamp] * bar.open / active.risk_distance
            planner.close_on_signal_exit(active, exit_price=bar.open, closed_time=bar.timestamp)
            finalize(active, bar.timestamp, active_fund_r, i)
            active = None
            active_fund_r = 0.0
            pending_exit = False

        # 0b. Khớp vào lệnh tại Open[i]
        if pending_entry is not None and active is None:
            cand = pending_entry
            pending_entry = None
            fill_cand = SignalCandidate(
                symbol=cand.symbol,
                direction=cand.direction,
                timestamp=cand.timestamp,
                entry_price=bar.open,
                atr_1h=cand.atr_1h,
                confidence=cand.confidence,
                trend_summary=cand.trend_summary,
                setup_reason=cand.setup_reason,
                strategy_name=cand.strategy_name,
                strategy_label=cand.strategy_label,
                signal_tag=cand.signal_tag,
            )
            plan = planner.build_plan(fill_cand, bars[max(0, i - 120) : i], display_symbol="BTCUSDT")
            if plan is not None:
                active = plan
                active_fund_r = 0.0
                active_open_ts = bar.timestamp
        else:
            pending_entry = None

        # 1. Quản lý vị thế đang mở (funding 8h + SL kiểm tra trước)
        if active is not None:
            if active.bars_held >= 1 and bar.timestamp in funding_map:
                d_sign = 1.0 if active.direction == Direction.BUY else -1.0
                active_fund_r += d_sign * funding_map[bar.timestamp] * bar.open / active.risk_distance
            planner.evaluate_active_trade(active, bar, tp1_close_ratio=0.0)
            if not active.is_open:
                finalize(active, bar.timestamp + 3600, active_fund_r, i)
                active = None
                active_fund_r = 0.0

        idx_4h = aligned_4h[i]
        if idx_4h is None:
            continue

        ctx = build_market_context(
            display_symbol="BTCUSDT",
            i_1h=i,
            idx_4h=idx_4h,
            idx_1d=aligned_1d[i],
            candles_1h=bars,
            candles_4h=c4h,
            candles_1d=c1d,
            features_1h=f1h,
            features_4h=f4h,
            features_1d=f1d,
            window_1h=220,
        )

        # Kiểm tra tín hiệu thoát kênh chủ động
        if active is not None and i + 1 < n:
            if strategy.should_exit(ctx, active) is not None:
                pending_exit = True

        # Luôn đánh giá để cập nhật _last_eval_ts, chỉ mở lệnh nếu không có vị thế & hết cooldown
        cand = strategy.evaluate(ctx)
        if (
            cand is not None
            and active is None
            and i + 1 < n
            and (i - last_close_idx) >= planner.cooldown_bars_after_close
            and bar.timestamp >= eval_start_ts
        ):
            pending_entry = cand

    return results


def summarize(trades: List[Dict]) -> Dict:
    if not trades:
        return dict(n=0, nb=0, ns=0, wr=0.0, pf=0.0, exp=0.0, tot_r=0.0, b_r=0.0, s_r=0.0,
                    gross_r=0.0, taker_r=0.0, slip_r=0.0, fund_r=0.0, ret=0.0, dd_pct=0.0, r_dd=0.0)
    rs = [t["net_r"] for t in trades]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    pf = sum(wins) / abs(sum(losses)) if losses else float("inf")
    eq = 10000.0; pk_eq = eq; dd_pct = 0.0
    cum_r = 0.0; pk_r = 0.0; r_dd = 0.0
    for t in trades:
        eq *= max(0.0, 1.0 + t["eq_ret"])
        pk_eq = max(pk_eq, eq)
        dd_pct = max(dd_pct, (pk_eq - eq) / pk_eq * 100.0 if pk_eq > 0 else 0.0)
        cum_r += t["net_r"]
        pk_r = max(pk_r, cum_r)
        r_dd = max(r_dd, pk_r - cum_r)
    nb = sum(1 for t in trades if t["direction"] == "BUY")
    ns = len(trades) - nb
    b_r = sum(t["net_r"] for t in trades if t["direction"] == "BUY")
    s_r = sum(rs) - b_r
    return dict(
        n=len(trades), nb=nb, ns=ns,
        wr=len(wins) / len(trades) * 100.0,
        pf=pf, exp=sum(rs) / len(trades), tot_r=sum(rs), b_r=b_r, s_r=s_r,
        gross_r=sum(t["gross_r"] for t in trades),
        taker_r=sum(t["taker_r"] for t in trades),
        slip_r=sum(t["slip_r"] for t in trades),
        fund_r=sum(t["fund_r"] for t in trades),
        ret=(eq / 10000.0 - 1.0) * 100.0,
        dd_pct=dd_pct, r_dd=r_dd,
    )


def fmt_line(tag: str, m: Dict) -> str:
    pf_s = " INF" if m["pf"] == float("inf") else f"{m['pf']:4.2f}"
    return (
        f"  {tag:36s} | n={m['n']:2d}({m['nb']:2d}B/{m['ns']:2d}S) WR={m['wr']:4.1f}% PF={pf_s} "
        f"Exp={m['exp']:+.3f}R Tot={m['tot_r']:+6.2f}R(B{m['b_r']:+5.1f}/S{m['s_r']:+5.1f}) "
        f"[Gr={m['gross_r']:+5.1f} Tak=-{m['taker_r']:3.1f} Slp=-{m['slip_r']:3.1f} Fnd={-m['fund_r']:+4.1f}] "
        f"Ret={m['ret']:+6.2f}% DD={m['dd_pct']:4.2f}%(-{m['r_dd']:4.2f}R)"
    )


def split_overlap(a_trades: List[Dict], b_trades: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    """Tách lệnh trong `a_trades` thành (trùng khung thời gian & cùng chiều với `b_trades`, KHÔNG trùng)."""
    ov, non_ov = [], []
    for ta in a_trades:
        has_ov = any(
            ta["direction"] == tb["direction"]
            and ta["ts_open"] < tb["ts_close"]
            and tb["ts_open"] < ta["ts_close"]
            for tb in b_trades
        )
        (ov if has_ov else non_ov).append(ta)
    return ov, non_ov


def main() -> None:
    parser = argparse.ArgumentParser(description="One-shot Sealed Vault test cho BTC H2b vs CORE")
    parser.add_argument("--cache", default="data/history/BTCUSDT_futures_1h_sealed.csv")
    parser.add_argument("--funding", default="data/history/BTCUSDT_funding.csv")
    args = parser.parse_args()

    bars = load_or_fetch_futures_candles(Path(args.cache), start_date="2025-11-01", end_date="2026-12-14")
    fmap = load_funding_map(Path(args.funding))
    c4h = resample_candles(bars, "4h")
    c1d = resample_candles(bars, "1d")

    f1h = build_features(bars, FEATURES_CFG["entry_1h"])
    f4h = build_features(c4h, FEATURES_CFG["trend_4h"])
    f1d = build_features(c1d, FEATURES_CFG["macro_1d"])
    a4h = align_higher_timeframe(bars, "1h", c4h, "4h")
    a1d = align_higher_timeframe(bars, "1h", c1d, "1d")

    vault_start = int(datetime(2026, 4, 1, tzinfo=timezone.utc).timestamp())
    vbars = [b for b in bars if b.timestamp >= vault_start]
    bh_ret = (vbars[-1].close / vbars[0].open - 1.0) * 100.0
    pk = 0.0; bh_dd = 0.0
    for b in vbars:
        pk = max(pk, b.high)
        bh_dd = max(bh_dd, (pk - b.low) / pk * 100.0)
    last_dt = datetime.fromtimestamp(vbars[-1].timestamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    print(f"=== ONE-SHOT SEALED VAULT (BINANCE FUTURES 1H: 2026-04-01 -> {last_dt}, {len(vbars)} nến) ===")
    print(f"=== BTC FUTURES BUY & HOLD: ${vbars[0].open:,.1f} -> ${vbars[-1].close:,.1f} | Ret={bh_ret:+.1f}% | MaxDD={bh_dd:.1f}% ===\n")

    risk_cfg = {
        "sl_mode": "atr",
        "exit_mode": "signal_exit",
        "sl_atr_mult": 2.5,
        "min_sl_pct": 0.0025,
        "max_leverage": 2.0,
        "tp1_rr": 2.0,
        "tp2_rr": 6.0,
        "max_active_signals": 1,
        "cooldown_bars_after_close": 1,
        "max_holding_bars": 1440,
    }

    for sc_lbl, tak, slp in [
        ("THỰC TẾ CHÍNH (10bps taker + 5bps slip + Funding thật)", 10.0, 5.0),
        ("NGHIÊM KHẮC (10bps taker + 10bps slip + Funding thật)", 10.0, 10.0),
    ]:
        print(f"--- {sc_lbl} ---")
        strat_h2b = BtcOrderFlowDeltaStrategy(
            {"delta_window_bars": 24, "zscore_window_bars": 168, "zscore_threshold": 2.0, "exit_lookback": 36, "require_4h_trend": True}
        )
        strat_core = BtcTurtleBreakoutStrategy(
            {"entry_lookback": 96, "exit_lookback": 36, "require_4h_trend": True}
        )
        planner_h2b = TradePlanner(risk_cfg, risk_pct=0.50, entry_tf_sec=3600)
        planner_core = TradePlanner(risk_cfg, risk_pct=0.50, entry_tf_sec=3600)

        t_h2b = simulate_production_strategy(
            bars, c4h, c1d, f1h, f4h, f1d, a4h, a1d,
            strat_h2b, planner_h2b, fmap, eval_start_ts=vault_start,
            taker_bps_rt=tak, slip_bps_rt=slp,
        )
        t_core = simulate_production_strategy(
            bars, c4h, c1d, f1h, f4h, f1d, a4h, a1d,
            strat_core, planner_core, fmap, eval_start_ts=vault_start,
            taker_bps_rt=tak, slip_bps_rt=slp,
        )

        m_h2b = summarize(t_h2b)
        m_core = summarize(t_core)
        print(fmt_line("H2b (USD_Delta 24h Z>=2.0, 0.5%)", m_h2b))
        print(fmt_line("CORE (DC96 + 4H EMA, 0.5%)", m_core))

        h2b_ov, h2b_only = split_overlap(t_h2b, t_core)
        core_ov, core_only = split_overlap(t_core, t_h2b)
        print("\n  [SO SÁNH TRÊN CÁC LỆNH TRÙNG VS KHÔNG TRÙNG NHAU]")
        print(fmt_line("H2b — Lệnh TRÙNG với CORE", summarize(h2b_ov)))
        print(fmt_line("CORE — Lệnh TRÙNG với H2b", summarize(core_ov)))
        print(fmt_line("H2b — Lệnh RIÊNG (KHÔNG trùng)", summarize(h2b_only)))
        print(fmt_line("CORE — Lệnh RIÊNG (KHÔNG trùng)", summarize(core_only)))

        if slp == 5.0:
            c1 = m_h2b["exp"] > 0.0
            c2 = (m_h2b["pf"] >= 1.20) and (m_h2b["r_dd"] <= 15.0)
            m_h2b_only = summarize(h2b_only)
            m_core_only = summarize(core_only)
            c3 = m_h2b_only["exp"] > m_core_only["exp"] if (m_h2b_only["n"] > 0 and m_core_only["n"] > 0) else (m_h2b["exp"] > m_core["exp"])
            print("\n  [ĐÁNH GIÁ TIÊU CHÍ ĐĂNG KÝ TRƯỚC (10t+5s+Funding thật)]")
            print(f"    1. Expectancy > 0:              {'PASS' if c1 else 'FAIL'} ({m_h2b['exp']:+.3f}R)")
            print(f"    2. PF >= 1.20 & R_DD <= 15.0R:  {'PASS' if c2 else 'FAIL'} (PF={m_h2b['pf']:.2f}, R_DD=-{m_h2b['r_dd']:.2f}R)")
            print(f"    3. Lệnh KHÔNG trùng vs CORE:    {'H2b HƠN' if c3 else 'CORE HƠN'} (H2b riêng: n={m_h2b_only['n']} Exp={m_h2b_only['exp']:+.3f}R Tot={m_h2b_only['tot_r']:+.2f}R vs CORE riêng: n={m_core_only['n']} Exp={m_core_only['exp']:+.3f}R Tot={m_core_only['tot_r']:+.2f}R)")
            print(f"    => KẾT LUẬN TỔNG: {'PASS TOÀN BỘ' if (c1 and c2 and c3) else ('PASS TIÊU CHÍ 1&2, XEM XÉT TIÊU CHÍ 3' if (c1 and c2) else 'FAIL')}\n")


if __name__ == "__main__":
    main()
