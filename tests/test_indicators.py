"""Unit tests cho các chỉ báo kỹ thuật nhân quả và Feature Registry."""

import unittest

from src.features.indicators import adx, atr, ema, macd, rsi
from src.features.registry import build_features
from src.models import Candle


def _make_candles(closes, spread=2.0):
    return [
        Candle(
            timestamp=1_700_000_000 + i * 3600,
            open=c - 0.5,
            high=c + spread,
            low=c - spread,
            close=float(c),
            volume=100.0,
        )
        for i, c in enumerate(closes)
    ]


class TestIndicators(unittest.TestCase):
    def test_ema_matches_manual_calculation(self):
        candles = _make_candles([10, 12, 14, 16, 18])
        res = ema(candles, period=3)
        self.assertIsNone(res[0])
        self.assertIsNone(res[1])
        self.assertAlmostEqual(res[2], 12.0, places=6)  # SMA(10, 12, 14) = 12
        k = 2.0 / 4.0  # 0.5
        expected_3 = 16.0 * k + 12.0 * (1 - k)
        self.assertAlmostEqual(res[3], expected_3, places=6)

    def test_rsi_wilder_matches_manual_and_bounds(self):
        closes = [100, 101, 102, 101, 103, 104, 103, 105, 106, 105, 107, 108, 107, 109, 110]
        candles = _make_candles(closes)
        res = rsi(candles, period=14)
        self.assertTrue(all(v is None for v in res[:14]))

        changes = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
        avg_g = sum(max(c, 0) for c in changes) / 14
        avg_l = sum(max(-c, 0) for c in changes) / 14
        expected = 100.0 - 100.0 / (1.0 + avg_g / avg_l)
        self.assertAlmostEqual(res[14], expected, places=6)

    def test_rsi_flat_price_is_50_and_all_gains_is_100(self):
        flat = _make_candles([2000.0] * 20)
        self.assertEqual(rsi(flat, 14)[14], 50.0)

        rising = _make_candles(list(range(2000, 2020)))
        self.assertEqual(rsi(rising, 14)[14], 100.0)

    def test_atr_constant_range(self):
        # Mỗi nến có high-low = 10, không có gap -> ATR phải đúng bằng 10
        candles = [
            Candle(timestamp=1_700_000_000 + i * 3600, open=2000.0, high=2005.0, low=1995.0, close=2000.0)
            for i in range(25)
        ]
        res = atr(candles, period=14)
        self.assertIsNone(res[12])
        self.assertAlmostEqual(res[13], 10.0, places=6)
        self.assertAlmostEqual(res[-1], 10.0, places=6)

    def test_adx_high_in_strong_trend(self):
        # Chuỗi tăng đều liên tục -> ADX phải cao (> 40)
        closes = [2000.0 + i * 5.0 for i in range(60)]
        candles = _make_candles(closes, spread=3.0)
        res = adx(candles, period=14)
        self.assertIsNone(res[26])
        self.assertIsNotNone(res[-1])
        self.assertGreater(res[-1], 40.0)

    def test_registry_unpacks_macd_and_single_indicators(self):
        candles = _make_candles([2000.0 + i for i in range(50)])
        feats = build_features(
            candles,
            {
                "ema_fast": {"func": "ema", "period": 9},
                "atr": {"func": "atr", "period": 14},
                "macd_std": {"func": "macd", "fast": 12, "slow": 26, "signal": 9},
            },
        )
        self.assertIn("ema_fast", feats)
        self.assertIn("atr", feats)
        self.assertIn("macd_std_line", feats)
        self.assertIn("macd_std_signal", feats)
        self.assertIn("macd_std_hist", feats)
        self.assertEqual(len(feats["macd_std_hist"]), len(candles))


if __name__ == "__main__":
    unittest.main()
