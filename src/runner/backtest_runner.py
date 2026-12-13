"""Runner cho chế độ Backtest Multi-Engine (3-Engine): đọc CSV nội bộ, chạy mô phỏng & xuất báo cáo."""

from __future__ import annotations

import csv
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.backtest.engine import run_multi_engine_backtest
from src.backtest.metrics import BacktestReport, format_report
from src.data.pipeline import clean_candles, resample_candles, validate_no_gaps
from src.data.providers.csv_provider import CsvDataProvider
from src.data.providers.twelvedata import TwelveDataProvider
from src.features.registry import build_features
from src.models import Candle, TradePlan
from src.strategy.factory import build_engines

logger = logging.getLogger("gold_bot.runner.backtest")


def _load_backtest_data(
    cfg: Dict[str, Any],
    provider_override: Optional[str] = None,
    start_date_override: Optional[str] = None,
    end_date_override: Optional[str] = None,
) -> Tuple[List[Candle], List[Candle], List[Candle]]:
    data_cfg = cfg["data"]
    bt_cfg = cfg.get("backtest", {})
    tf_cfg = cfg["timeframes"]

    provider_name = provider_override or bt_cfg.get("provider", "csv")
    symbol = cfg["symbol"]
    start_date = start_date_override if start_date_override is not None else bt_cfg.get("start_date")
    end_date = end_date_override if end_date_override is not None else bt_cfg.get("end_date")

    if provider_name == "csv":
        csv_cfg = data_cfg.get("csv", {})
        paths = {
            tf_cfg["entry"]: csv_cfg.get("path_1h", ""),
            tf_cfg["trend"]: csv_cfg.get("path_4h", ""),
            tf_cfg["macro"]: csv_cfg.get("path_1d", ""),
        }
        provider = CsvDataProvider(paths)
        candles_1h = clean_candles(
            provider.fetch_candles(symbol, tf_cfg["entry"], start_date=start_date, end_date=end_date)
        )
        if paths[tf_cfg["trend"]]:
            candles_4h = clean_candles(
                provider.fetch_candles(symbol, tf_cfg["trend"], start_date=start_date, end_date=end_date)
            )
        else:
            candles_4h = resample_candles(candles_1h, tf_cfg["trend"])

        if paths[tf_cfg["macro"]]:
            candles_1d = clean_candles(
                provider.fetch_candles(symbol, tf_cfg["macro"], start_date=start_date, end_date=end_date)
            )
        else:
            candles_1d = resample_candles(candles_1h, tf_cfg["macro"])
        return candles_1h, candles_4h, candles_1d

    if provider_name == "twelvedata":
        td_cfg = data_cfg.get("twelvedata", {})
        provider = TwelveDataProvider(
            base_url=td_cfg.get("base_url", "https://api.twelvedata.com"),
            timeout_sec=int(td_cfg.get("timeout_sec", 15)),
            max_retries=int(td_cfg.get("max_retries", 3)),
            retry_backoff_sec=float(td_cfg.get("retry_backoff_sec", 2.0)),
        )
        candles_1h = clean_candles(
            provider.fetch_candles(symbol, tf_cfg["entry"], start_date=start_date, end_date=end_date)
        )
        candles_4h = resample_candles(candles_1h, tf_cfg["trend"])
        candles_1d = resample_candles(candles_1h, tf_cfg["macro"])
        return candles_1h, candles_4h, candles_1d

    raise ValueError(f"Provider không được hỗ trợ: {provider_name}")


def export_trades_csv(trades: List[TradePlan], out_path: str = "logs/backtest_trades.csv") -> None:
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "signal_id", "strategy_name", "strategy_label", "risk_pct", "direction",
        "entry_time_utc", "closed_time_utc", "entry", "stop_loss", "tp1", "tp2",
        "risk_distance", "atr_ref", "status", "exit_price", "realized_r",
        "bars_held", "confidence", "trend_summary", "setup_reason",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for t in trades:
            entry_t = datetime.fromtimestamp(t.timestamp + 3600, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
            close_t = (
                datetime.fromtimestamp(t.closed_time, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
                if t.closed_time
                else ""
            )
            writer.writerow(
                {
                    "signal_id": t.signal_id,
                    "strategy_name": t.strategy_name,
                    "strategy_label": t.strategy_label,
                    "risk_pct": t.risk_pct,
                    "direction": t.direction.value,
                    "entry_time_utc": entry_t,
                    "closed_time_utc": close_t,
                    "entry": t.entry,
                    "stop_loss": t.stop_loss,
                    "tp1": t.tp1,
                    "tp2": t.tp2,
                    "risk_distance": t.risk_distance,
                    "atr_ref": t.atr_1h,
                    "status": t.status.value,
                    "exit_price": t.exit_price if t.exit_price is not None else "",
                    "realized_r": t.realized_r if t.realized_r is not None else "",
                    "bars_held": t.bars_held,
                    "confidence": t.confidence,
                    "trend_summary": t.trend_summary,
                    "setup_reason": t.setup_reason,
                }
            )


def run_backtest_mode(
    cfg: Dict[str, Any],
    provider_override: Optional[str] = None,
    start_date_override: Optional[str] = None,
    end_date_override: Optional[str] = None,
) -> BacktestReport:
    candles_1h, candles_4h, candles_1d = _load_backtest_data(
        cfg,
        provider_override=provider_override,
        start_date_override=start_date_override,
        end_date_override=end_date_override,
    )
    if not candles_1h:
        raise RuntimeError("Không có dữ liệu nến 1H để chạy backtest.")

    gaps_1h = validate_no_gaps(candles_1h, cfg["timeframes"]["entry"])
    if gaps_1h:
        logger.warning("Cảnh báo: phát hiện %d khoảng trống dữ liệu 1H bất thường.", len(gaps_1h))

    feat_cfg = cfg["features"]
    features_1h = build_features(candles_1h, feat_cfg["entry_1h"])
    features_4h = build_features(candles_4h, feat_cfg["trend_4h"])
    features_1d = build_features(candles_1d, feat_cfg["macro_1d"])

    engines = build_engines(cfg)
    display_symbol = cfg.get("display_symbol", "XAUUSD")

    trades, _, report = run_multi_engine_backtest(
        candles_1h=candles_1h,
        candles_4h=candles_4h,
        candles_1d=candles_1d,
        features_1h=features_1h,
        features_4h=features_4h,
        features_1d=features_1d,
        engines=engines,
        backtest_cfg=cfg.get("backtest", {}),
        portfolio_cfg=cfg.get("portfolio", {}),
        display_symbol=display_symbol,
    )

    summary = format_report(report, symbol=display_symbol)
    print(summary)
    logger.info(
        "Hoàn tất backtest %d nến 1H (%d engines) -> %d lệnh.",
        len(candles_1h),
        len(engines),
        report.total_trades,
    )

    log_dir = cfg.get("logging", {}).get("dir", "logs")
    out_csv = str(Path(log_dir) / "backtest_trades.csv")
    export_trades_csv(trades, out_path=out_csv)
    logger.info("Đã xuất chi tiết danh sách lệnh tại %s", out_csv)
    return report
