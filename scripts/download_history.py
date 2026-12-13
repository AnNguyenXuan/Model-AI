"""
Script tiện ích tải dữ liệu lịch sử XAU/USD từ Twelve Data và lưu ra file CSV
để chạy backtest dài hạn offline nhiều lần mà không tốn API quota.

Ví dụ:
    python scripts/download_history.py --start-date 2024-01-01 --end-date 2025-12-31
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Cho phép chạy trực tiếp từ thư mục gốc repo
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load_config, setup_logging
from src.data.pipeline import clean_candles, validate_no_gaps
from src.data.providers.csv_provider import save_candles_to_csv
from src.data.providers.twelvedata import TwelveDataProvider


def main() -> None:
    parser = argparse.ArgumentParser(description="Tải dữ liệu lịch sử XAU/USD ra CSV")
    parser.add_argument("--config", default="config/config.yaml")
    parser.add_argument("--timeframe", default="1h", choices=["1h", "4h", "1d"])
    parser.add_argument("--start-date", required=True, help="YYYY-MM-DD (UTC)")
    parser.add_argument("--end-date", default=None, help="YYYY-MM-DD (UTC)")
    parser.add_argument("--output", default=None, help="Đường dẫn file CSV đầu ra")
    args = parser.parse_args()

    cfg = load_config(args.config)
    logger = setup_logging(cfg)

    td_cfg = cfg["data"]["twelvedata"]
    provider = TwelveDataProvider(
        base_url=td_cfg.get("base_url", "https://api.twelvedata.com"),
        timeout_sec=int(td_cfg.get("timeout_sec", 15)),
        max_retries=int(td_cfg.get("max_retries", 3)),
        retry_backoff_sec=float(td_cfg.get("retry_backoff_sec", 2.0)),
    )

    symbol = cfg["symbol"]
    display_symbol = cfg.get("display_symbol", "XAUUSD")
    out_path = args.output or f"data/history/{display_symbol}_{args.timeframe}.csv"

    logger.info("Đang tải %s khung %s (%s -> %s)...", symbol, args.timeframe, args.start_date, args.end_date or "hiện tại")
    raw = provider.fetch_candles(
        symbol=symbol,
        timeframe=args.timeframe,
        start_date=args.start_date,
        end_date=args.end_date,
    )
    candles = clean_candles(raw)
    gaps = validate_no_gaps(candles, args.timeframe)
    if gaps:
        logger.warning("Phát hiện %d khoảng trống dữ liệu bất thường trong chuỗi tải về.", len(gaps))

    save_candles_to_csv(out_path, candles)
    logger.info("Đã lưu %d nến sạch vào %s", len(candles), out_path)


if __name__ == "__main__":
    main()
