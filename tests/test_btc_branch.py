"""Unit tests cho nhánh Bitcoin (BTCUSDT): BinanceProvider, Turtle Strategy, Signal Exit, 24/7 Runner & Zero-Lookahead."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from src.backtest.engine import run_multi_engine_backtest
from src.config import load_config
from src.data.pipeline import clean_candles, resample_candles
from src.data.providers.binance import BinanceProvider
from src.features.registry import build_features
from src.models import Candle, Direction, TradeStatus
from src.notifier.telegram import TelegramNotifier
from src.risk.trade_planner import TradePlanner
from src.runner.live_runner import LiveRunner
from src.storage.state_store import StateStore
from src.strategy.btc.orderflow_delta import BtcOrderFlowDeltaStrategy
from src.strategy.btc.turtle_breakout import BtcTurtleBreakoutStrategy
from src.strategy.factory import build_engines


def _make_btc_series(n: int = 960, start_ts: int = 1700000000) -> list[Candle]:
    """Tạo chuỗi nến 1H đủ 240 nến 4H (warm-up EMA200 4H), có sóng tăng breakout rồi gãy kênh 36H."""
    bars = []
    price = 40000.0
    for i in range(n):
        ts = start_ts + i * 3600
        if i < 760:
            # Xu hướng tăng chậm ổn định để 4H EMA50 > EMA200
            step = 18.0 if i % 2 == 0 else -12.0
        elif i < 840:
            # Đi ngang tích lũy để hình thành kênh Donchian 96H
            step = 35.0 if i % 2 == 0 else -35.0
        elif i < 900:
            # Phá vỡ đỉnh 96H mạnh
            step = 260.0
        else:
            # Gãy mạnh kích hoạt SIGNAL_EXIT (phá đáy Donchian 36H)
            step = -380.0
        o = price
        c = max(1000.0, price + step)
        h = max(o, c) + 120.0
        l = min(o, c) - 120.0
        bars.append(Candle(timestamp=ts, open=o, high=h, low=l, close=c, volume=100.0))
        price = c
    return bars


class TestBtcBranch(unittest.TestCase):
    def test_binance_provider_parse_and_utc_flag(self):
        from unittest.mock import patch

        provider = BinanceProvider(market_type="spot")
        self.assertFalse(provider.normalize_ny_close)
        self.assertIn("api.binance.com", provider.base_url)

        fut = BinanceProvider(market_type="futures")
        self.assertIn("fapi.binance.com", fut.base_url)

        raw_rows = [
            [1704067200000, "42283.58", "42554.57", "42261.02", "42475.23", "1271.68", 1704070799999, "53900000.0", 42000, "700.00", "29700000.0"],
            [1704070800000, "42475.23", "42610.00", "42400.00", "42590.50", "980.12", 1704074399999, "41700000.0", 31000, "450.00", "19150000.0"],
        ]
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = raw_rows
        mock_resp.raise_for_status.return_value = None

        with patch("src.data.providers.binance.requests.get", return_value=mock_resp):
            candles = provider.fetch_candles("BTCUSDT", "1h", limit=2)

        self.assertEqual(len(candles), 2)
        self.assertEqual(candles[0].timestamp, 1704067200)
        self.assertAlmostEqual(candles[0].open, 42283.58)
        self.assertAlmostEqual(candles[0].close, 42475.23)
        self.assertAlmostEqual(candles[0].volume, 1271.68)
        self.assertAlmostEqual(candles[0].quote_volume, 53900000.0)
        self.assertEqual(candles[0].trades, 42000)
        self.assertAlmostEqual(candles[0].taker_buy_volume, 700.0)

        # Kiểm tra fetch_live_price cho đo trượt giá thật
        ticker_resp = MagicMock()
        ticker_resp.json.return_value = {"symbol": "BTCUSDT", "price": "68123.45"}
        ticker_resp.raise_for_status.return_value = None
        with patch("src.data.providers.binance.requests.get", return_value=ticker_resp):
            px = provider.fetch_live_price("BTCUSDT")
        self.assertAlmostEqual(px, 68123.45)

    def test_resample_sub_hourly(self):
        bars_15m = [
            Candle(timestamp=1704067200 + i * 900, open=100 + i, high=105 + i, low=99 + i, close=101 + i, volume=10.0)
            for i in range(4)
        ]
        bars_30m = resample_candles(bars_15m, "30m")
        self.assertEqual(len(bars_30m), 2)
        self.assertEqual(bars_30m[0].open, 100)
        self.assertEqual(bars_30m[0].close, 102)
        self.assertEqual(bars_30m[0].volume, 20.0)

    def test_btc_config_core_only_half_pct_and_leverage_cap(self):
        cfg = load_config("config/btc.yaml")
        self.assertEqual(cfg["symbol"], "BTCUSDT")
        self.assertEqual(cfg["market_profile"], "crypto_24_7")
        self.assertEqual(cfg["portfolio"]["max_total_open_signals"], 1)
        engines = build_engines(cfg)
        self.assertEqual(len(engines), 1)
        self.assertEqual(engines[0].name, "btc_turtle_4h")
        self.assertAlmostEqual(engines[0].risk_pct, 0.50)
        self.assertIsInstance(engines[0].strategy, BtcTurtleBreakoutStrategy)
        self.assertEqual(engines[0].planner.exit_mode, "signal_exit")
        self.assertEqual(engines[0].planner.max_leverage, 2.0)

        # Khi ATR nhỏ (0.5% giá -> SL 2.5*ATR = 1.25%), MaxLev 2.0x chỉ cho phép risk tối đa 2.5%,
        # còn khi SL = 0.5% giá, MaxLev 2.0x phải cắt risk từ 1.5% xuống 1.0%!
        planner = TradePlanner(
            {"sl_mode": "atr", "exit_mode": "signal_exit", "sl_atr_mult": 2.5, "max_leverage": 2.0, "min_sl_pct": 0.0025},
            risk_pct=1.5,
            entry_tf_sec=3600,
        )
        from src.models import SignalCandidate

        cand = SignalCandidate(
            symbol="BTCUSDT",
            direction=Direction.BUY,
            timestamp=1704067200,
            entry_price=100000.0,
            atr_1h=200.0,  # 2.5 * ATR = 500 = 0.5% giá -> MaxLev 2.0x => max risk 1.0%
            confidence=0.8,
            trend_summary="4H UP",
            setup_reason="Breakout",
        )
        plan = planner.build_plan(cand, [], display_symbol="BTCUSDT")
        self.assertIsNotNone(plan)
        self.assertAlmostEqual(plan.risk_pct, 1.0, places=4)

    def test_btc_backtest_signal_exit_and_zero_lookahead(self):
        cfg = load_config("config/btc.yaml")
        c1h = clean_candles(_make_btc_series(960))
        c4h = resample_candles(c1h, "4h")
        c1d = resample_candles(c1h, "1d")

        feat_cfg = cfg["features"]
        f1h = build_features(c1h, feat_cfg["entry_1h"])
        f4h = build_features(c4h, feat_cfg["trend_4h"])
        f1d = build_features(c1d, feat_cfg["macro_1d"])

        trades_full, _, _ = run_multi_engine_backtest(
            candles_1h=c1h,
            candles_4h=c4h,
            candles_1d=c1d,
            features_1h=f1h,
            features_4h=f4h,
            features_1d=f1d,
            engines=build_engines(cfg),
            backtest_cfg=cfg["backtest"],
            portfolio_cfg=cfg["portfolio"],
            display_symbol="BTCUSDT",
            bars_per_year=365.25 * 24.0,
        )
        self.assertGreater(len(trades_full), 0)
        statuses = {t.status for t in trades_full}
        self.assertTrue(TradeStatus.SIGNAL_EXIT in statuses or TradeStatus.SL_HIT in statuses)

        # Kiểm tra không lookahead: cắt dữ liệu tại bar 920 -> mọi lệnh đóng trước cắt phải y hệt
        cut = 920
        c1h_cut = c1h[:cut]
        c4h_cut = resample_candles(c1h_cut, "4h")
        c1d_cut = resample_candles(c1h_cut, "1d")
        trades_cut, _, _ = run_multi_engine_backtest(
            candles_1h=c1h_cut,
            candles_4h=c4h_cut,
            candles_1d=c1d_cut,
            features_1h=build_features(c1h_cut, feat_cfg["entry_1h"]),
            features_4h=build_features(c4h_cut, feat_cfg["trend_4h"]),
            features_1d=build_features(c1d_cut, feat_cfg["macro_1d"]),
            engines=build_engines(cfg),
            backtest_cfg=cfg["backtest"],
            portfolio_cfg=cfg["portfolio"],
            display_symbol="BTCUSDT",
            bars_per_year=365.25 * 24.0,
        )
        cut_ts = c1h[cut - 2].timestamp
        full_before = [(t.signal_id, t.entry, t.stop_loss) for t in trades_full if t.closed_time and t.closed_time <= cut_ts]
        cut_before = [(t.signal_id, t.entry, t.stop_loss) for t in trades_cut if t.closed_time and t.closed_time <= cut_ts]
        self.assertEqual(full_before, cut_before)

    def test_live_runner_crypto_24_7_next_ts_and_telegram_format(self):
        cfg = load_config("config/btc.yaml")
        cfg["timeframes"]["entry"] = "15m"
        provider = MagicMock()
        provider.normalize_ny_close = False

        with tempfile.TemporaryDirectory() as tmp:
            store = StateStore(str(Path(tmp) / "btc_test.db"))
            notifier = TelegramNotifier(
                enabled=False,
                asset_name="BITCOIN",
                asset_icon="🟠",
                bot_title="BTC SIGNAL BOT",
                entry_tf_label="15M",
                entry_tf_sec=900,
            )
            runner = LiveRunner(cfg=cfg, provider=provider, engines=build_engines(cfg), store=store, notifier=notifier)
            self.assertEqual(runner.market_profile, "crypto_24_7")
            self.assertEqual(runner.entry_tf_sec, 900)
            # 1704067300 (00:01:40) -> mốc đóng nến 15m kế tiếp là 1704068100 + delay 10s
            self.assertEqual(runner._next_candle_run_ts(1704067300), 1704068110)

            # Kiểm tra format Telegram cho SIGNAL_EXIT
            from src.models import TradePlan

            sample = TradePlan(
                signal_id="BTCUSDT-BTC96-20260501-0100",
                symbol="BTCUSDT",
                direction=Direction.BUY,
                timestamp=1704067200,
                entry=65000.0,
                stop_loss=63500.0,
                tp1=68000.0,
                tp2=74000.0,
                risk_distance=1500.0,
                atr_1h=600.0,
                rr_tp1=2.0,
                rr_tp2=6.0,
                confidence=0.78,
                trend_summary="4H UP",
                setup_reason="Breakout 96H",
                strategy_name="btc_turtle_4h",
                strategy_label="BTC TURTLE 4H",
                risk_pct=1.5,
                status=TradeStatus.SIGNAL_EXIT,
                exit_price=71000.0,
                realized_r=4.0,
                bars_held=42,
            )
            sig_msg = notifier.format_signal_message(sample, market_price=65032.5)
            self.assertIn("TÍN HIỆU BITCOIN", sig_msg)
            self.assertIn("Chiến lược:", sig_msg)
            self.assertIn("btc_turtle_4h", sig_msg)
            self.assertIn("65,032.50", sig_msg)
            self.assertIn("+5.0 bps", sig_msg)
            upd_msg = notifier.format_update_message(sample, TradeStatus.SIGNAL_EXIT, market_price=70964.5)
            self.assertIn("TÍN HIỆU THOÁT LỆNH", upd_msg)
            self.assertIn("Chiến lược:", upd_msg)
            self.assertIn("btc_turtle_4h", upd_msg)
            self.assertIn("+4.00R", upd_msg)
            self.assertIn("+5.0 bps", upd_msg)

            # Kiểm tra ghi file CSV đo trượt giá thật
            slip_csv = Path(tmp) / "btc_slippage_log.csv"
            runner.slippage_log_path = str(slip_csv)
            runner._record_slippage(
                plan=sample,
                event_type="ENTRY",
                candle_close_ts=1704070800,
                signal_price=65000.0,
                market_price=65032.5,
                dispatch_ts=1704070812,
            )
            self.assertTrue(slip_csv.exists())
            content = slip_csv.read_text(encoding="utf-8")
            self.assertIn("65000.00,65032.50,5.00", content)

    def test_h2b_orderflow_delta_strategy_and_zero_lookahead(self):
        # Tạo chuỗi 960 nến 1H có xu hướng 4H tăng, order-flow cân bằng rồi bùng nổ mua chủ động ở bar 850..875
        bars = []
        price = 40000.0
        for i in range(960):
            ts = 1700000000 + i * 3600
            if i < 840:
                step = 18.0 if i % 2 == 0 else -12.0
                tb_ratio = 0.51 if i % 3 == 0 else 0.49
                qvol = 10_000_000.0
            elif i < 890:
                step = 200.0
                tb_ratio = 0.78  # Dòng tiền mua chủ động bùng nổ mạnh
                qvol = 45_000_000.0
            else:
                step = -380.0
                tb_ratio = 0.30
                qvol = 30_000_000.0
            o = price
            c = max(1000.0, price + step)
            h = max(o, c) + 120.0
            l = min(o, c) - 120.0
            vol = qvol / c
            bars.append(
                Candle(
                    timestamp=ts, open=o, high=h, low=l, close=c,
                    volume=vol, quote_volume=qvol, trades=5000, taker_buy_volume=vol * tb_ratio,
                )
            )
            price = c

        cfg = load_config("config/btc.yaml")
        cfg["engines"] = [
            {
                "name": "btc_h2b_orderflow",
                "type": "btc_orderflow_delta_1h",
                "label": "BTC H2B DELTA",
                "tag": "H2B24",
                "enabled": True,
                "risk_per_trade_pct": 0.50,
                "strategy": {
                    "delta_window_bars": 24,
                    "zscore_window_bars": 168,
                    "zscore_threshold": 2.0,
                    "exit_lookback": 36,
                    "require_4h_trend": True,
                },
                "risk": {
                    "sl_mode": "atr",
                    "exit_mode": "signal_exit",
                    "sl_atr_mult": 2.5,
                    "min_sl_pct": 0.0025,
                    "max_leverage": 2.0,
                    "cooldown_bars_after_close": 1,
                    "max_holding_bars": 1440,
                },
            }
        ]
        engines = build_engines(cfg)
        self.assertIsInstance(engines[0].strategy, BtcOrderFlowDeltaStrategy)

        c4h = resample_candles(bars, "4h")
        c1d = resample_candles(bars, "1d")
        feat_cfg = cfg["features"]
        trades_full, _, _ = run_multi_engine_backtest(
            candles_1h=bars, candles_4h=c4h, candles_1d=c1d,
            features_1h=build_features(bars, feat_cfg["entry_1h"]),
            features_4h=build_features(c4h, feat_cfg["trend_4h"]),
            features_1d=build_features(c1d, feat_cfg["macro_1d"]),
            engines=engines, backtest_cfg=cfg["backtest"], portfolio_cfg=cfg["portfolio"],
            display_symbol="BTCUSDT", bars_per_year=365.25 * 24.0,
        )
        self.assertGreater(len(trades_full), 0)
        self.assertEqual(trades_full[0].direction, Direction.BUY)

        # Kiểm tra không lookahead: cắt tại bar 930
        cut = 930
        b_cut = bars[:cut]
        c4_cut = resample_candles(b_cut, "4h")
        c1_cut = resample_candles(b_cut, "1d")
        trades_cut, _, _ = run_multi_engine_backtest(
            candles_1h=b_cut, candles_4h=c4_cut, candles_1d=c1_cut,
            features_1h=build_features(b_cut, feat_cfg["entry_1h"]),
            features_4h=build_features(c4_cut, feat_cfg["trend_4h"]),
            features_1d=build_features(c1_cut, feat_cfg["macro_1d"]),
            engines=build_engines(cfg), backtest_cfg=cfg["backtest"], portfolio_cfg=cfg["portfolio"],
            display_symbol="BTCUSDT", bars_per_year=365.25 * 24.0,
        )
        cut_ts = bars[cut - 2].timestamp
        full_before = [(t.signal_id, t.entry, t.stop_loss) for t in trades_full if t.closed_time and t.closed_time <= cut_ts]
        cut_before = [(t.signal_id, t.entry, t.stop_loss) for t in trades_cut if t.closed_time and t.closed_time <= cut_ts]
        self.assertEqual(full_before, cut_before)

    def test_btc_h2b_yaml_config_and_futures_provider(self):
        cfg = load_config("config/btc_h2b.yaml")
        self.assertEqual(cfg["data"]["provider"], "binance")
        self.assertEqual(cfg["data"]["binance"]["market"], "futures")
        self.assertEqual(cfg["storage"]["db_path"], "data/btc_h2b_signals.db")
        self.assertEqual(cfg["live"]["slippage_log_path"], "logs/btc_h2b_slippage_log.csv")
        engines = build_engines(cfg)
        self.assertEqual(len(engines), 1)
        self.assertEqual(engines[0].name, "btc_h2b_orderflow")
        self.assertEqual(engines[0].tag, "H2B24")
        self.assertAlmostEqual(engines[0].risk_pct, 0.50)
        self.assertIsInstance(engines[0].strategy, BtcOrderFlowDeltaStrategy)


if __name__ == "__main__":
    unittest.main()
