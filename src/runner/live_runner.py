"""
LiveRunner Multi-Engine: vòng lặp vận hành 24/7 trên VPS Linux (Docker) cho 3-Engine Portfolio.

- Đánh thức đúng HH:00:15 UTC mỗi giờ (chống repaint tuyệt đối).
- Mỗi nhánh (CORE / S1 / S4) có trạng thái vị thế, mốc nến đã đánh giá và cooldown độc lập
  trong SQLite (`data/signals.db`).
- Tôn trọng giới hạn `portfolio.max_total_open_signals`.
"""

from __future__ import annotations

import logging
import signal
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.backtest.engine import build_market_context
from src.data.pipeline import (
    align_higher_timeframe,
    clean_candles,
    drop_unclosed_candles,
    utc_to_ny_close_ts,
    validate_no_gaps,
)
from src.data.providers.base import MarketDataProvider
from src.features.registry import build_features
from src.notifier.telegram import TelegramNotifier
from src.storage.state_store import StateStore
from src.strategy.factory import EngineSpec
from src.strategy.filters import is_gold_market_open

logger = logging.getLogger("gold_bot.runner.live")


class LiveRunner:
    def __init__(
        self,
        cfg: Dict[str, Any],
        provider: MarketDataProvider,
        engines: List[EngineSpec],
        store: StateStore,
        notifier: TelegramNotifier,
    ):
        self.cfg = cfg
        self.provider = provider
        self.engines = engines
        self.engines_by_name = {e.name: e for e in engines}
        self.store = store
        self.notifier = notifier

        self.symbol = cfg["symbol"]
        self.display_symbol = cfg.get("display_symbol", "XAUUSD")
        self.tf_entry = cfg["timeframes"]["entry"]
        self.tf_trend = cfg["timeframes"]["trend"]
        self.tf_macro = cfg["timeframes"]["macro"]

        td_cfg = cfg["data"].get("twelvedata", {})
        self.lookback_1h = int(td_cfg.get("live_lookback_1h", 300))
        self.lookback_4h = int(td_cfg.get("live_lookback_4h", 260))
        self.lookback_1d = int(td_cfg.get("live_lookback_1d", 250))

        live_cfg = cfg.get("live", {})
        self.candle_close_delay_sec = int(live_cfg.get("candle_close_delay_sec", 15))
        self.poll_sleep_max_sec = int(live_cfg.get("poll_sleep_max_sec", 30))
        self.heartbeat_hour_utc = int(live_cfg.get("heartbeat_hour_utc", 1))
        self.max_consecutive_errors = int(live_cfg.get("max_consecutive_errors", 3))
        self.tp1_close_ratio = float(cfg.get("backtest", {}).get("tp1_close_ratio", 0.5))
        self.max_total_open = int(
            cfg.get("portfolio", {}).get("max_total_open_signals", len(engines))
        )

        self._stop_event = threading.Event()
        self._consecutive_errors = 0

    def request_stop(self, *_args) -> None:
        logger.info("Nhận tín hiệu dừng (SIGTERM/SIGINT), đang thoát an toàn...")
        self._stop_event.set()

    def run_once(self, now_ts: Optional[int] = None) -> Dict[str, Any]:
        """Thực thi đúng 1 chu kỳ kiểm tra trên các nến ĐÃ ĐÓNG CỬA cho toàn bộ các Engine."""
        ref_ts = int(time.time()) if now_ts is None else now_ts

        raw_1h = self.provider.fetch_candles(self.symbol, self.tf_entry, limit=self.lookback_1h)
        raw_4h = self.provider.fetch_candles(self.symbol, self.tf_trend, limit=self.lookback_4h)
        raw_1d = self.provider.fetch_candles(self.symbol, self.tf_macro, limit=self.lookback_1d)

        # Đồng bộ mốc thời gian kiểm tra nến đã đóng theo đúng hệ giờ của provider (NY-Close vs UTC)
        uses_ny_close = bool(getattr(self.provider, "normalize_ny_close", False))
        candle_ref_ts = utc_to_ny_close_ts(ref_ts) if uses_ny_close else ref_ts

        candles_1h = drop_unclosed_candles(clean_candles(raw_1h), self.tf_entry, now_ts=candle_ref_ts)
        candles_4h = drop_unclosed_candles(clean_candles(raw_4h), self.tf_trend, now_ts=candle_ref_ts)
        candles_1d = drop_unclosed_candles(clean_candles(raw_1d), self.tf_macro, now_ts=candle_ref_ts)

        if not candles_1h or not candles_4h:
            logger.warning("Không đủ nến 1H hoặc 4H đã đóng cửa để đánh giá.")
            return {"status": "insufficient_data"}

        gaps = validate_no_gaps(candles_1h[-48:], self.tf_entry)
        if gaps:
            logger.warning("Phát hiện %d khoảng trống bất thường trong 48 nến 1H gần nhất.", len(gaps))

        latest_1h = candles_1h[-1]
        last_processed_raw = self.store.get_kv("last_processed_1h_ts")
        last_processed_ts = int(last_processed_raw) if last_processed_raw else 0

        if latest_1h.timestamp <= last_processed_ts:
            logger.debug("Nến 1H ts=%d đã được xử lý trước đó, bỏ qua.", latest_1h.timestamp)
            self._maybe_send_heartbeat(latest_1h.close, ref_ts)
            return {"status": "already_processed", "timestamp": latest_1h.timestamp}

        # 1. Cập nhật tất cả lệnh đang mở của mọi nhánh trên các nến 1H mới đóng
        new_candles = [c for c in candles_1h if c.timestamp > last_processed_ts]
        open_trades = self.store.get_open_signals()
        events_sent = 0
        default_planner = self.engines[0].planner

        for trade in open_trades:
            eng = self.engines_by_name.get(trade.strategy_name)
            planner = eng.planner if eng is not None else default_planner
            for bar in new_candles:
                event = planner.evaluate_active_trade(
                    trade, bar, tp1_close_ratio=self.tp1_close_ratio
                )
                if event is not None:
                    self.store.update_signal(trade)
                    self.notifier.send_trade_update(trade, event)
                    events_sent += 1
                    logger.info(
                        "Cập nhật kèo [%s] %s -> %s",
                        trade.strategy_label,
                        trade.signal_id,
                        event.value,
                    )
                    if not trade.is_open:
                        self.store.set_kv(
                            f"last_closed_1h_ts:{trade.strategy_name}", str(bar.timestamp)
                        )
                        break
                elif trade.is_open and bar.timestamp > trade.timestamp:
                    self.store.update_signal(trade)

        # 2. Tính chỉ báo & đồng bộ MTF 1 lần dùng chung cho cả 3 nhánh
        feat_cfg = self.cfg["features"]
        features_1h = build_features(candles_1h, feat_cfg["entry_1h"])
        features_4h = build_features(candles_4h, feat_cfg["trend_4h"])
        features_1d = build_features(candles_1d, feat_cfg["macro_1d"])

        aligned_4h = align_higher_timeframe(candles_1h, self.tf_entry, candles_4h, self.tf_trend)
        aligned_1d = align_higher_timeframe(candles_1h, self.tf_entry, candles_1d, self.tf_macro)

        last_idx = len(candles_1h) - 1
        idx_4h = aligned_4h[last_idx]
        idx_1d = aligned_1d[last_idx]

        new_signal_ids: List[str] = []

        if idx_4h is not None:
            ctx = build_market_context(
                display_symbol=self.display_symbol,
                i_1h=last_idx,
                idx_4h=idx_4h,
                idx_1d=idx_1d,
                candles_1h=candles_1h,
                candles_4h=candles_4h,
                candles_1d=candles_1d,
                features_1h=features_1h,
                features_4h=features_4h,
                features_1d=features_1d,
            )

            total_open = len(self.store.get_open_signals())

            for eng in self.engines:
                kv_eval_key = f"last_eval_ts:{eng.name}"
                saved_eval = self.store.get_kv(kv_eval_key)
                if saved_eval and hasattr(eng.strategy, "set_last_eval_ts"):
                    eng.strategy.set_last_eval_ts(int(saved_eval))

                # Luôn đánh giá để cập nhật mốc nến 4H/1D mới nhất của nhánh
                candidate = eng.strategy.evaluate(ctx)
                if hasattr(eng.strategy, "get_last_eval_ts"):
                    self.store.set_kv(kv_eval_key, str(eng.strategy.get_last_eval_ts()))

                if candidate is None:
                    continue

                if total_open >= self.max_total_open:
                    logger.info(
                        "Bỏ qua tín hiệu [%s] do đã đạt trần %d lệnh mở đồng thời.",
                        eng.label,
                        self.max_total_open,
                    )
                    continue

                eng_open = self.store.get_open_signals(strategy_name=eng.name)
                if len(eng_open) >= eng.planner.max_active_signals:
                    continue

                last_closed_raw = self.store.get_kv(f"last_closed_1h_ts:{eng.name}")
                last_closed_ts = int(last_closed_raw) if last_closed_raw else 0
                cooldown_sec = eng.planner.cooldown_bars_after_close * 3600
                if last_closed_ts > 0 and (latest_1h.timestamp - last_closed_ts) < cooldown_sec:
                    continue

                plan = eng.planner.build_plan(
                    candidate=candidate,
                    recent_1h_candles=ctx.recent_1h_candles,
                    display_symbol=self.display_symbol,
                )
                if plan is not None and self.store.save_signal(plan):
                    self.notifier.send_signal(plan)
                    new_signal_ids.append(plan.signal_id)
                    total_open += 1
                    logger.info(
                        "PHÁT TÍN HIỆU MỚI [%s]: %s %s @ %.2f | SL=%.2f | TP1=%.2f | TP2=%.2f",
                        plan.strategy_label,
                        plan.signal_id,
                        plan.direction.value,
                        plan.entry,
                        plan.stop_loss,
                        plan.tp1,
                        plan.tp2,
                    )

        self.store.set_kv("last_processed_1h_ts", str(latest_1h.timestamp))
        self._maybe_send_heartbeat(latest_1h.close, ref_ts)

        return {
            "status": "ok",
            "timestamp": latest_1h.timestamp,
            "close": latest_1h.close,
            "events_sent": events_sent,
            "new_signal_ids": new_signal_ids,
        }

    def _maybe_send_heartbeat(self, last_price: float, now_ts: int) -> None:
        now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
        today_str = now_dt.strftime("%Y-%m-%d")
        if now_dt.hour != self.heartbeat_hour_utc:
            return
        if self.store.get_kv("last_heartbeat_date") == today_str:
            return

        week_ago = now_ts - 7 * 86400
        stats = self.store.get_recent_stats(since_ts=week_ago)
        open_count = len(self.store.get_open_signals())
        if self.notifier.send_heartbeat(self.display_symbol, last_price, open_count, stats):
            self.store.set_kv("last_heartbeat_date", today_str)

    def _sleep_interruptible(self, total_seconds: float) -> None:
        end = time.time() + max(0.0, total_seconds)
        while not self._stop_event.is_set():
            rem = end - time.time()
            if rem <= 0:
                break
            self._stop_event.wait(timeout=min(rem, self.poll_sleep_max_sec))

    def _next_candle_run_ts(self, now_ts: int) -> int:
        return ((now_ts // 3600) + 1) * 3600 + self.candle_close_delay_sec

    def run_forever(self) -> None:
        signal.signal(signal.SIGINT, self.request_stop)
        signal.signal(signal.SIGTERM, self.request_stop)

        labels = ", ".join(e.label for e in self.engines)
        logger.info(
            "Khởi động Gold Signal Bot 24/7 (%s | %d Engines: %s)",
            self.display_symbol,
            len(self.engines),
            labels,
        )

        self._safe_cycle()

        while not self._stop_event.is_set():
            now_ts = int(time.time())
            next_ts = self._next_candle_run_ts(now_ts)
            wait_sec = max(1, next_ts - now_ts)
            next_str = datetime.fromtimestamp(next_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            logger.info("Đợi đến mốc đóng nến tiếp theo: %s (sau %ds)", next_str, wait_sec)

            self._sleep_interruptible(wait_sec)
            if self._stop_event.is_set():
                break

            if not is_gold_market_open(int(time.time())):
                logger.debug("Thị trường Vàng đóng cửa cuối tuần, bỏ qua gọi API.")
                continue

            self._safe_cycle()

        logger.info("Gold Signal Bot đã dừng an toàn.")

    def _safe_cycle(self) -> None:
        try:
            res = self.run_once()
            self._consecutive_errors = 0
            logger.info("Chu kỳ hoàn tất: %s", res)
        except Exception as exc:
            self._consecutive_errors += 1
            logger.exception("Lỗi trong chu kỳ live (lần liên tiếp %d): %s", self._consecutive_errors, exc)
            if self._consecutive_errors == self.max_consecutive_errors:
                self.notifier.send_error_alert(str(exc))
