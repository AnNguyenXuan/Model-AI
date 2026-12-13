"""
Script tiện ích tải dữ liệu lịch sử (XAU/USD từ Twelve Data hoặc BTCUSDT từ Binance)
và lưu ra file CSV phục vụ backtest dài hạn offline.

Ví dụ:
    python scripts/download_history.py --config config/config.yaml --timeframe 1h --start-date 2024-01-01
    python scripts/download_history.py --provider binance --symbol BTCUSDT --timeframe 15m --start-date 2023-01-01
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load_config, setup_logging
from src.data.pipeline import clean_candles, drop_unclosed_candles, validate_no_gaps
from src.data.providers.binance import BinanceProvider
from src.data.providers.csv_provider import save_candles_to_csv
from src.data.providers.twelvedata import TwelveDataProvider


def main() -> None:
    parser = argparse.ArgumentParser(description="Tải dữ liệu lịch sử OHLCV ra CSV")
    parser.add_argument("--config", default="config/config.yaml")
    parser.add_argument("--provider", choices=["twelvedata", "binance"], default=None)
    parser.add_argument("--symbol", default=None, help="VD: XAU/USD hoặc BTCUSDT")
    parser.add_argument("--timeframe", default="1h", choices=["5m", "15m", "30m", "1h", "4h", "1d"])
    parser.add_argument("--start-date", required=True, help="YYYY-MM-DD (UTC)")
    parser.add_argument("--end-date", default=None, help="YYYY-MM-DD (UTC)")
    parser.add_argument("--output", default=None, help="Đường dẫn file CSV đầu ra")
    args = parser.parse_args()

    cfg = load_config(args.config)
    logger = setup_logging(cfg)

    provider_name = args.provider or cfg.get("data", {}).get("provider", "twelvedata")
    symbol = args.symbol or cfg["symbol"]
    display_symbol = symbol.replace("/", "").upper()

    if provider_name == "binance":
        bn_cfg = cfg.get("data", {}).get("binance", {})
        provider = BinanceProvider(
            base_url=bn_cfg.get("base_url", "https://api.binance.com"),
            market_type=bn_cfg.get("market_type", "spot"),
            timeout_sec=int(bn_cfg.get("timeout_sec", 15)),
            max_retries=int(bn_cfg.get("max_retries", 3)),
            retry_backoff_sec=float(bn_cfg.get("retry_backoff_sec", 1.5)),
        )
        ignore_gold_breaks = False
    else:
        td_cfg = cfg["data"]["twelvedata"]
        provider = TwelveDataProvider(
            base_url=td_cfg.get("base_url", "https://api.twelvedata.com"),
            timeout_sec=int(td_cfg.get("timeout_sec", 15)),
            max_retries=int(td_cfg.get("max_retries", 3)),
            retry_backoff_sec=float(td_cfg.get("retry_backoff_sec", 2.0)),
        )
        ignore_gold_breaks = True

    out_path = args.output or f"data/history/{display_symbol}_{args.timeframe}.csv"
    logger.info(
        "Đang tải %s (%s) khung %s (%s -> %s)...",
        symbol,
        provider_name,
        args.timeframe,
        args.start_date,
        args.end_date or "hiện tại",
    )

    raw = provider.fetch_candles(
        symbol=symbol,
        timeframe=args.timeframe,
        start_date=args.start_date,
        end_date=args.end_date,
    )
    candles = drop_unclosed_candles(clean_candles(raw), args.timeframe)
    gaps = validate_no_gaps(candles, args.timeframe, ignore_gold_market_breaks=ignore_gold_breaks)
    if gaps:
        logger.warning("Phát hiện %d khoảng trống dữ liệu trong chuỗi tải về.", len(gaps))

    save_candles_to_csv(out_path, candles)
    logger.info("Đã lưu %d nến sạch vào %s", len(candles), out_path)


if __name__ == "__main__":
    main()
