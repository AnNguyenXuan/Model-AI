"""Integration tests: Multi-Engine Backtest, SQLite StateStore, Telegram & LiveRunner."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from src.backtest.engine import run_multi_engine_backtest
from src.backtest.metrics import format_report
from src.config import load_config
from src.data.pipeline import resample_candles
from src.data.providers.base import MarketDataProvider
from src.features.registry import build_features
from src.models import Candle, Direction, TradePlan, TradeStatus
from src.notifier.telegram import TelegramNotifier
from src.runner.live_runner import LiveRunner
from src.storage.state_store import StateStore
from src.strategy.factory import build_engines


def _synthetic_gold_uptrend_with_pullbacks(num_bars: int = 1200) -> List[Candle]:
    """Tạo chuỗi nến 1H mô phỏng sóng tăng Vàng có nhịp pullback định kỳ (chỉ dùng cho test)."""
    start_ts = int(datetime(2025, 1, 6, 0, 0, tzinfo=timezone.utc).timestamp())
    candles: List[Candle] = []
    price = 2500.0
    ts = start_ts
    i = 0
    while len(candles) < num_bars:
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        if dt.weekday() == 5 or (dt.weekday() == 4 and dt.hour >= 22) or (dt.weekday() == 6 and dt.hour < 22):
            ts += 3600
            continue

        phase = i % 30
        if phase < 22:
            delta = 1.6
        elif phase < 27:
            delta = -3.8
        else:
            delta = 5.2

        o = price
        c = price + delta
        h = max(o, c) + 2.2
        l = min(o, c) - 2.2
        candles.append(Candle(timestamp=ts, open=o, high=h, low=l, close=c, volume=100.0))
        price = c
        ts += 3600
        i += 1
    return candles


class _MockProvider(MarketDataProvider):
    def __init__(self, c1h, c4h, c1d):
        self._data = {"1h": c1h, "4h": c4h, "1d": c1d}

    def fetch_candles(self, symbol, timeframe, limit=300, start_date=None, end_date=None):
        return self._data[timeframe][-limit:]


class _SpyNotifier(TelegramNotifier):
    def __init__(self):
        super().__init__(bot_token="fake", chat_id="123", enabled=True)
        self.sent_messages: List[str] = []

    def send_raw(self, text_html: str) -> bool:
        self.sent_messages.append(text_html)
        return True


class TestBacktestStoreAndLive(unittest.TestCase):
    def test_multi_engine_backtest_end_to_end_produces_trades_and_report(self):
        cfg = load_config("config/config.yaml")
        c1h = _synthetic_gold_uptrend_with_pullbacks(1200)
        c4h = resample_candles(c1h, "4h")
        c1d = resample_candles(c1h, "1d")

        f1h = build_features(c1h, cfg["features"]["entry_1h"])
        f4h = build_features(c4h, cfg["features"]["trend_4h"])
        f1d = build_features(c1d, cfg["features"]["macro_1d"])

        engines = build_engines(cfg)
        self.assertEqual(len(engines), 3)

        trades, equity_curve, report = run_multi_engine_backtest(
            candles_1h=c1h,
            candles_4h=c4h,
            candles_1d=c1d,
            features_1h=f1h,
            features_4h=f4h,
            features_1d=f1d,
            engines=engines,
            backtest_cfg=cfg["backtest"],
            portfolio_cfg=cfg["portfolio"],
        )
        self.assertGreater(report.total_trades, 0)
        self.assertEqual(len(equity_curve), report.total_trades + 1)
        summary = format_report(report)
        self.assertIn("PHÂN BỔ THEO TỪNG ENGINE", summary)

    def test_state_store_isolates_engines_and_prevents_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "signals.db")
            store1 = StateStore(db_path)

            plan_core = TradePlan(
                signal_id="XAUUSD-DC4H-20250107-1600",
                symbol="XAUUSD",
                direction=Direction.BUY,
                timestamp=1_736_258_400,
                entry=2652.0,
                stop_loss=2612.0,
                tp1=2700.0,
                tp2=2772.0,
                risk_distance=40.0,
                atr_1h=16.0,
                rr_tp1=1.2,
                rr_tp2=3.0,
                confidence=0.78,
                trend_summary="4H Uptrend",
                setup_reason="Donchian-20",
                strategy_name="core_4h_donchian",
                strategy_label="4H DONCHIAN",
                risk_pct=0.75,
            )
            plan_s1 = TradePlan(
                signal_id="XAUUSD-DIP1D-20250107-1600",
                symbol="XAUUSD",
                direction=Direction.BUY,
                timestamp=1_736_258_400,
                entry=2652.0,
                stop_loss=2592.0,
                tp1=2724.0,
                tp2=2802.0,
                risk_distance=60.0,
                atr_1h=30.0,
                rr_tp1=1.2,
                rr_tp2=2.5,
                confidence=0.80,
                trend_summary="1D Uptrend",
                setup_reason="RSI5 < 35",
                strategy_name="s1_1d_dip_buy",
                strategy_label="1D DIP-BUY",
                risk_pct=0.75,
            )
            self.assertTrue(store1.save_signal(plan_core))
            self.assertFalse(store1.save_signal(plan_core))  # chống trùng
            self.assertTrue(store1.save_signal(plan_s1))     # nhánh khác lưu bình thường

            store2 = StateStore(db_path)
            self.assertEqual(len(store2.get_open_signals()), 2)
            self.assertEqual(len(store2.get_open_signals("core_4h_donchian")), 1)
            self.assertEqual(len(store2.get_open_signals("s1_1d_dip_buy")), 1)

            plan_core.status = TradeStatus.TP2_HIT
            plan_core.realized_r = 2.1
            store2.update_signal(plan_core)
            self.assertEqual(len(store2.get_open_signals("core_4h_donchian")), 0)
            self.assertEqual(len(store2.get_open_signals("s1_1d_dip_buy")), 1)

    def test_telegram_html_escaping_includes_strategy_label(self):
        notifier = TelegramNotifier(bot_token="x", chat_id="y")
        plan = TradePlan(
            signal_id="XAUUSD-DIP1D-20250107-1600",
            symbol="XAUUSD",
            direction=Direction.BUY,
            timestamp=1_736_258_400,
            entry=2652.0,
            stop_loss=2592.0,
            tp1=2724.0,
            tp2=2802.0,
            risk_distance=60.0,
            atr_1h=30.0,
            rr_tp1=1.2,
            rr_tp2=2.5,
            confidence=0.80,
            trend_summary="1D Uptrend (EMA50>EMA200)",
            setup_reason="RSI(5)<35",
            strategy_name="s1_1d_dip_buy",
            strategy_label="1D DIP-BUY",
            risk_pct=0.75,
        )
        html_msg = notifier.format_signal_message(plan)
        self.assertIn("[1D DIP-BUY]", html_msg)
        self.assertIn("0.75%", html_msg)
        self.assertIn("EMA50&gt;EMA200", html_msg)
        self.assertIn("RSI(5)&lt;35", html_msg)

    def test_live_runner_multi_engine_run_once_is_idempotent(self):
        cfg = load_config("config/config.yaml")
        c1h = _synthetic_gold_uptrend_with_pullbacks(900)
        c4h = resample_candles(c1h, "4h")
        c1d = resample_candles(c1h, "1d")

        with tempfile.TemporaryDirectory() as tmp:
            store = StateStore(str(Path(tmp) / "live.db"))
            notifier = _SpyNotifier()
            provider = _MockProvider(c1h, c4h, c1d)
            runner = LiveRunner(
                cfg=cfg,
                provider=provider,
                engines=build_engines(cfg),
                store=store,
                notifier=notifier,
            )

            now_ts = c1h[-1].timestamp + 3660
            res1 = runner.run_once(now_ts=now_ts)
            self.assertEqual(res1["status"], "ok")

            res2 = runner.run_once(now_ts=now_ts + 120)
            self.assertEqual(res2["status"], "already_processed")


if __name__ == "__main__":
    unittest.main()
