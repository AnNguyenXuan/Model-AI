"""Unit tests cho data pipeline: lọc nến chưa đóng, chống lookahead MTF, kiểm tra gap."""

import unittest
from datetime import datetime, timezone

from src.data.pipeline import (
    align_higher_timeframe,
    clean_candles,
    drop_unclosed_candles,
    resample_candles,
    validate_no_gaps,
)
from src.models import Candle


def _utc(y, m, d, h=0):
    return int(datetime(y, m, d, h, 0, tzinfo=timezone.utc).timestamp())


class TestPipeline(unittest.TestCase):
    def test_clean_candles_dedups_sorts_and_drops_corrupt(self):
        raw = [
            Candle(_utc(2025, 1, 6, 2), 2010, 2015, 2005, 2012),
            Candle(_utc(2025, 1, 6, 1), 2000, 1990, 2005, 2002),  # hỏng: high < low
            Candle(_utc(2025, 1, 6, 1), 2000, 2010, 1995, 2008),  # bản ghi hợp lệ
            Candle(_utc(2025, 1, 6, 0), 1990, 2000, 1985, 1998),
        ]
        cleaned = clean_candles(raw)
        self.assertEqual(len(cleaned), 3)
        self.assertEqual([c.timestamp for c in cleaned], [_utc(2025, 1, 6, 0), _utc(2025, 1, 6, 1), _utc(2025, 1, 6, 2)])

    def test_drop_unclosed_candles_prevents_repaint(self):
        candles = [
            Candle(_utc(2025, 1, 6, 10), 2000, 2005, 1998, 2003),  # đóng lúc 11:00
            Candle(_utc(2025, 1, 6, 11), 2003, 2008, 2001, 2006),  # đóng lúc 12:00
            Candle(_utc(2025, 1, 6, 12), 2006, 2010, 2005, 2009),  # đang chạy lúc 12:15
        ]
        now_ts = _utc(2025, 1, 6, 12) + 15 * 60  # 12:15 UTC
        closed = drop_unclosed_candles(candles, "1h", now_ts=now_ts)
        self.assertEqual(len(closed), 2)
        self.assertEqual(closed[-1].timestamp, _utc(2025, 1, 6, 11))

    def test_align_higher_timeframe_has_zero_lookahead(self):
        # 8 nến 1H từ 08:00 đến 15:00
        candles_1h = [
            Candle(_utc(2025, 1, 6, h), 2000, 2005, 1995, 2002) for h in range(8, 16)
        ]
        # 2 nến 4H: [08:00, 12:00) và [12:00, 16:00)
        candles_4h = resample_candles(candles_1h, "4h")
        self.assertEqual(len(candles_4h), 2)

        aligned = align_higher_timeframe(candles_1h, "1h", candles_4h, "4h")
        # 08:00 (đóng 09:00), 09:00 (10:00), 10:00 (11:00) -> chưa có nến 4H nào đóng -> None
        self.assertEqual(aligned[:3], [None, None, None])
        # 11:00 (đóng 12:00) -> nến 4H[0] vừa đóng lúc 12:00 -> index 0
        # 12:00, 13:00, 14:00 -> nến 4H[1] chưa đóng -> vẫn PHẢI dùng index 0
        self.assertEqual(aligned[3:7], [0, 0, 0, 0])
        # 15:00 (đóng 16:00) -> nến 4H[1] vừa đóng lúc 16:00 -> index 1
        self.assertEqual(aligned[7], 1)

    def test_validate_no_gaps_ignores_gold_weekend_but_catches_real_gap(self):
        # Thứ 6 2025-01-03 21:00 -> Chủ Nhật 2025-01-05 23:00 (nghỉ cuối tuần chuẩn)
        c_fri = Candle(_utc(2025, 1, 3, 21), 2650, 2655, 2645, 2652)
        c_sun = Candle(_utc(2025, 1, 5, 23), 2652, 2658, 2648, 2655)
        self.assertEqual(validate_no_gaps([c_fri, c_sun], "1h", ignore_gold_market_breaks=True), [])

        # Thứ 2 thiếu 4 tiếng giữa phiên (10:00 -> 14:00) -> PHẢI bắt được gap
        c_mon_1 = Candle(_utc(2025, 1, 6, 10), 2650, 2655, 2645, 2652)
        c_mon_2 = Candle(_utc(2025, 1, 6, 14), 2655, 2660, 2650, 2658)
        gaps = validate_no_gaps([c_mon_1, c_mon_2], "1h", ignore_gold_market_breaks=True)
        self.assertEqual(len(gaps), 1)

    def test_csv_provider_parses_semicolon_and_dot_date_without_truncation(self):
        import tempfile
        from pathlib import Path
        from src.data.providers.csv_provider import CsvDataProvider

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "XAU_1h_data.csv"
            p.write_text(
                "Date;Open;High;Low;Close;Volume\n"
                "2004.06.11 07:00;384;384.3;383.3;383.8;44\n"
                "2004.06.11 08:00;383.8;384.3;383.1;383.1;41\n",
                encoding="utf-8",
            )
            prov = CsvDataProvider({"1h": str(p)})
            candles = prov.fetch_candles("XAU/USD", "1h", start_date="2004-06-01", end_date="2004-06-30")
            self.assertEqual(len(candles), 2)
            self.assertAlmostEqual(candles[0].close, 383.8)
            self.assertEqual(candles[0].timestamp, _utc(2004, 6, 11, 7))

    def test_ny_close_dst_and_weekend_holiday_filtering(self):
        from src.data.pipeline import (
            good_friday_date,
            is_gold_market_holiday,
            is_us_dst_utc,
            normalize_gold_feed_candles,
            utc_to_ny_close_ts,
        )

        # Kiểm tra US DST & chuyển NY-Close (+2h mùa đông EST, +3h mùa hè EDT)
        winter_ts = _utc(2026, 1, 5, 1)   # 01:00 UTC -> 03:00 Server (+2h)
        summer_ts = _utc(2026, 7, 6, 1)   # 01:00 UTC -> 04:00 Server (+3h)
        self.assertFalse(is_us_dst_utc(winter_ts))
        self.assertTrue(is_us_dst_utc(summer_ts))
        self.assertEqual(utc_to_ny_close_ts(winter_ts), _utc(2026, 1, 5, 3))
        self.assertEqual(utc_to_ny_close_ts(summer_ts), _utc(2026, 7, 6, 4))

        # Good Friday 2026 là 03/04/2026
        self.assertEqual(good_friday_date(2026), (4, 3))
        self.assertTrue(is_gold_market_holiday(_utc(2026, 4, 3, 10)))
        self.assertTrue(is_gold_market_holiday(_utc(2026, 12, 25, 10)))
        self.assertTrue(is_gold_market_holiday(_utc(2026, 1, 1, 10)))
        self.assertFalse(is_gold_market_holiday(_utc(2026, 4, 6, 10)))

        raw_td = [
            # Nến Chủ Nhật 2026-02-01 10:00 UTC (+2h -> Sun 12:00) -> PHẢI bị lọc bỏ
            Candle(_utc(2026, 2, 1, 10), 4865.36, 4865.57, 4865.29, 4865.40, 0.0),
            # Nến mở phiên Thứ 2 (Sun 22:00 UTC + 2h = Mon 00:00 Server) -> PHẢI giữ lại
            Candle(_utc(2026, 2, 1, 22), 4865.0, 4880.0, 4860.0, 4875.0, 0.0),
            # Nến giả ngày lễ Good Friday (2026-04-03 10:00 UTC + 3h = Fri 13:00) -> PHẢI bị lọc bỏ
            Candle(_utc(2026, 4, 3, 10), 4700.0, 4700.5, 4699.8, 4700.2, 0.0),
            # Nến phẳng đóng cửa sớm ngày lễ Mỹ (V=0, range/close < 0.015%) -> PHẢI bị lọc bỏ
            Candle(_utc(2026, 7, 3, 19), 4400.0, 4400.2, 4399.9, 4400.1, 0.0),
            # Nến giao dịch bình thường Thứ 2 -> PHẢI giữ lại
            Candle(_utc(2026, 7, 6, 10), 4410.0, 4425.0, 4405.0, 4420.0, 0.0),
        ]
        cleaned = normalize_gold_feed_candles(raw_td, timeframe="1h")
        self.assertEqual(len(cleaned), 2)
        self.assertEqual(cleaned[0].timestamp, _utc(2026, 2, 2, 0))   # Sun 22:00 UTC -> Mon 00:00 Server
        self.assertEqual(cleaned[1].timestamp, _utc(2026, 7, 6, 13))  # Mon 10:00 UTC -> Mon 13:00 Server (EDT)


if __name__ == "__main__":
    unittest.main()
