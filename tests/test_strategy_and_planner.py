"""Unit tests cho GoldSwingStrategy (4H Donchian + 1D Macro) và TradePlanner."""

import unittest
from datetime import datetime, timezone

from src.models import Candle, Direction, MarketContext, SignalCandidate, TradeStatus
from src.risk.trade_planner import TradePlanner
from src.strategy.gold_swing import GoldSwingStrategy


def _utc(y, m, d, h):
    return int(datetime(y, m, d, h, 0, tzinfo=timezone.utc).timestamp())


class TestStrategyAndPlanner(unittest.TestCase):
    def setUp(self):
        self.strategy = GoldSwingStrategy(
            {
                "donchian_period": 5,
                "use_macro_1d_filter": True,
                "allow_sell": True,
                "max_candle_range_atr": 2.5,
                "min_atr_pct_4h": 0.001,
                "block_rollover_hours_utc": [],
                "friday_cutoff_hour_utc": 22,
            }
        )
        self.planner = TradePlanner(
            {
                "sl_mode": "atr",
                "sl_atr_mult": 2.5,
                "tp1_rr": 1.2,
                "tp2_rr": 3.0,
                "move_sl_to_be_at_tp1": False,
                "max_holding_bars": 240,
            }
        )

    def _valid_buy_context(self, breakout_close=2660.0, range_extra=0.0, close_1d=2640.0):
        # Thứ 3 15:00 UTC (đóng nến 1H & nến 4H lúc 16:00 UTC)
        ts_4h = _utc(2025, 1, 7, 12)
        ts_1h = _utc(2025, 1, 7, 15)

        # 5 nến 4H trước đó có đỉnh cao nhất = 2655.0
        prev_4h = [
            Candle(ts_4h - (5 - k) * 14400, 2640, 2650 + k, 2635, 2645)
            for k in range(5)
        ]  # highs: 2650, 2651, 2652, 2653, 2654 -> max = 2654
        cur_4h = Candle(ts_4h, 2646, breakout_close + 2 + range_extra, 2644, breakout_close)
        recent_4h = prev_4h + [cur_4h]
        cur_1h = Candle(ts_1h, 2655, breakout_close + 2, 2654, breakout_close)

        return MarketContext(
            symbol="XAUUSD",
            candle_1h=cur_1h,
            features_1h={"ema_fast": 2650.0, "ema_slow": 2635.0, "rsi": 60.0, "atr": 8.0, "adx": 25.0},
            recent_1h_candles=[cur_1h],
            candle_4h=cur_4h,
            features_4h={"ema_fast": 2620.0, "ema_slow": 2580.0, "atr": 16.0, "adx": 26.0},
            recent_4h_candles=recent_4h,
            candle_1d=Candle(_utc(2025, 1, 6, 0), 2610, 2650, 2600, close_1d),
            features_1d={"ema_fast": 2590.0, "ema_slow": 2500.0},
        )

    def test_valid_4h_donchian_buy_and_atr_trade_plan(self):
        ctx = self._valid_buy_context()
        cand = self.strategy.evaluate(ctx)
        self.assertIsNotNone(cand)
        self.assertEqual(cand.direction, Direction.BUY)
        self.assertAlmostEqual(cand.atr_1h, 16.0)

        # Gọi lại cùng nến 4H -> phải trả None (chống trùng trong 4 nến 1H cùng phiên)
        self.assertIsNone(self.strategy.evaluate(ctx))

        plan = self.planner.build_plan(cand, ctx.recent_1h_candles, display_symbol="XAUUSD")
        self.assertIsNotNone(plan)
        # SL = 2.5 * 16 = 40.0 -> Entry 2660, SL 2620, TP1 2708 (1.2R), TP2 2780 (3.0R)
        self.assertAlmostEqual(plan.risk_distance, 40.0, places=2)
        self.assertAlmostEqual(plan.stop_loss, 2620.0, places=2)
        self.assertAlmostEqual(plan.tp1, 2708.0, places=2)
        self.assertAlmostEqual(plan.tp2, 2780.0, places=2)

    def test_rejects_when_1d_macro_disagrees(self):
        # Close 1D = 2550 < EMA50_1D = 2590 -> từ chối
        ctx = self._valid_buy_context(close_1d=2550.0)
        self.assertIsNone(self.strategy.evaluate(ctx))

    def test_rejects_news_spike_4h_candle(self):
        # ATR4H = 16 -> max range = 40; tạo nến range > 50 -> từ chối
        ctx = self._valid_buy_context(range_extra=50.0)
        self.assertIsNone(self.strategy.evaluate(ctx))

    def test_rejects_no_breakout_inside_channel(self):
        # Channel high = 2654, close = 2652 -> chưa breakout -> None
        ctx = self._valid_buy_context(breakout_close=2652.0)
        self.assertIsNone(self.strategy.evaluate(ctx))

    def test_trade_lifecycle_tp1_keep_sl_and_worst_case_priority(self):
        ctx = self._valid_buy_context()
        cand = self.strategy.evaluate(ctx)
        plan = self.planner.build_plan(cand, ctx.recent_1h_candles)
        assert plan is not None

        # Nến 1 chạm TP1 (2708) nhưng chưa chạm TP2 (2780)
        c1 = Candle(plan.timestamp + 3600, 2660, 2715, 2655, 2710)
        ev1 = self.planner.evaluate_active_trade(plan, c1)
        self.assertEqual(ev1, TradeStatus.TP1_HIT)

        # Nến 2 hồi nhẹ qua Entry (2660) nhưng KHÔNG chạm SL gốc (2620) -> VẪN GIỮ LỆNH (move_sl_to_be=False)
        c2 = Candle(plan.timestamp + 2 * 3600, 2710, 2712, 2645, 2690)
        ev2 = self.planner.evaluate_active_trade(plan, c2)
        self.assertIsNone(ev2)
        self.assertEqual(plan.status, TradeStatus.TP1_HIT)

        # Nến 3 bật lên chạm TP2 (2780) -> kết quả ròng = 0.5*1.2 + 0.5*3.0 = +2.1R
        c3 = Candle(plan.timestamp + 3 * 3600, 2690, 2785, 2688, 2782)
        ev3 = self.planner.evaluate_active_trade(plan, c3)
        self.assertEqual(ev3, TradeStatus.TP2_HIT)
        self.assertAlmostEqual(plan.realized_r, 2.1, places=4)

        # Kiểm tra worst-case: cùng 1 nến chạm cả SL và TP2 -> luôn tính SL_HIT
        plan2 = self.planner.build_plan(cand, ctx.recent_1h_candles)
        assert plan2 is not None
        wild = Candle(plan2.timestamp + 3600, 2660, 2800, 2600, 2790)
        self.assertEqual(self.planner.evaluate_active_trade(plan2, wild), TradeStatus.SL_HIT)
        self.assertEqual(plan2.realized_r, -1.0)

    def test_s1_daily_dip_buy_strategy(self):
        from src.strategy.gold_daily_dip import GoldDailyDipStrategy

        s1 = GoldDailyDipStrategy({"rsi_oversold_threshold": 35.0})
        ts_1d_prev = _utc(2025, 1, 6, 0)
        ts_1d_cur = _utc(2025, 1, 7, 0)
        ts_1h = _utc(2025, 1, 7, 23)

        c1d_prev = Candle(ts_1d_prev, 2640, 2645, 2610, 2615)
        c1d_cur = Candle(ts_1d_cur, 2616, 2642, 2612, 2638)  # xanh + đóng trên close hôm qua
        c1h = Candle(ts_1h, 2630, 2640, 2628, 2638)

        ctx = MarketContext(
            symbol="XAUUSD",
            candle_1h=c1h,
            features_1h={},
            recent_1h_candles=[c1h],
            candle_1d=c1d_cur,
            features_1d={"ema_fast": 2600.0, "ema_slow": 2500.0, "atr": 32.0, "rsi_5": 52.0},
            features_1d_prev={"rsi_5": 28.0},  # hôm qua quá bán < 35
            recent_1d_candles=[c1d_prev, c1d_cur],
        )
        cand = s1.evaluate(ctx)
        self.assertIsNotNone(cand)
        self.assertEqual(cand.strategy_name, "s1_1d_dip_buy")
        self.assertEqual(cand.signal_tag, "DIP1D")
        self.assertAlmostEqual(cand.atr_1h, 32.0)
        # Gọi lại cùng ngày -> không bắn trùng
        self.assertIsNone(s1.evaluate(ctx))

    def test_s4_pullback_breakout_strategy(self):
        from src.strategy.gold_pullback_bo import GoldPullbackBreakoutStrategy

        s4 = GoldPullbackBreakoutStrategy({"breakout_period": 4})
        ts_4h = _utc(2025, 1, 7, 12)
        ts_1h = _utc(2025, 1, 7, 15)
        prev_4h = [
            Candle(ts_4h - 4 * 14400, 2645, 2652, 2642, 2648),
            Candle(ts_4h - 3 * 14400, 2648, 2650, 2636, 2640),  # chạm EMA20 (2640)
            Candle(ts_4h - 2 * 14400, 2640, 2649, 2639, 2647),
            Candle(ts_4h - 1 * 14400, 2647, 2653, 2645, 2651),
        ]
        cur_4h = Candle(ts_4h, 2651, 2662, 2650, 2660)  # phá đỉnh 4 nến (2653)
        cur_1h = Candle(ts_1h, 2655, 2662, 2654, 2660)

        ctx = MarketContext(
            symbol="XAUUSD",
            candle_1h=cur_1h,
            features_1h={},
            recent_1h_candles=[cur_1h],
            candle_4h=cur_4h,
            features_4h={"ema_fast": 2620.0, "ema_slow": 2580.0, "atr": 14.0, "adx": 24.0},
            recent_4h_candles=prev_4h + [cur_4h],
            recent_4h_ema_fast=[2640.0, 2640.0, 2641.0, 2643.0, 2646.0],
            candle_1d=Candle(_utc(2025, 1, 6, 0), 2610, 2650, 2600, 2645),
            features_1d={"ema_fast": 2590.0, "ema_slow": 2500.0},
        )
        cand = s4.evaluate(ctx)
        self.assertIsNotNone(cand)
        self.assertEqual(cand.strategy_name, "s4_4h_pullback_bo8")
        self.assertEqual(cand.signal_tag, "PB8")
        self.assertIsNone(s4.evaluate(ctx))


if __name__ == "__main__":
    unittest.main()
