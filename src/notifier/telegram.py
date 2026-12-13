"""
TelegramNotifier: gửi tín hiệu Vàng (Entry, SL, TP1, TP2), cập nhật trạng thái
chạm TP/SL, báo cáo sức khỏe hàng ngày (Heartbeat) và cảnh báo lỗi hệ thống.
"""

from __future__ import annotations

import html
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import requests

from src.models import Direction, TradePlan, TradeStatus

logger = logging.getLogger("gold_bot.notifier.telegram")


class TelegramNotifier:
    def __init__(
        self,
        bot_token: Optional[str] = None,
        chat_id: Optional[str] = None,
        enabled: bool = True,
        tz_offset_hours: int = 7,
        timeout_sec: int = 10,
        max_retries: int = 3,
    ):
        self.bot_token = (bot_token or os.getenv("TELEGRAM_BOT_TOKEN", "")).strip()
        self.chat_id = (chat_id or os.getenv("TELEGRAM_CHAT_ID", "")).strip()
        self.enabled = enabled
        self.local_tz = timezone(timedelta(hours=tz_offset_hours))
        self.tz_label = f"UTC+{tz_offset_hours}" if tz_offset_hours >= 0 else f"UTC{tz_offset_hours}"
        self.timeout_sec = timeout_sec
        self.max_retries = max_retries

    def is_configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    def send_raw(self, text_html: str) -> bool:
        """Gửi tin nhắn HTML lên Telegram kèm retry."""
        if not self.enabled:
            logger.info("Telegram đang tắt (telegram.enabled=false), bỏ qua gửi tin.")
            return False

        if not self.is_configured():
            logger.warning("Thiếu TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID trong .env.")
            return False

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": text_html,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }

        for attempt in range(1, self.max_retries + 1):
            try:
                resp = requests.post(url, json=payload, timeout=self.timeout_sec)
                if resp.status_code == 200:
                    return True
                logger.warning(
                    "Telegram trả mã %d (lần %d/%d): %s",
                    resp.status_code,
                    attempt,
                    self.max_retries,
                    resp.text[:200],
                )
            except requests.RequestException as exc:
                logger.warning(
                    "Lỗi mạng gửi Telegram (lần %d/%d): %s",
                    attempt,
                    self.max_retries,
                    exc,
                )
            if attempt < self.max_retries:
                time.sleep(2.0 * attempt)

        logger.error("Gửi tin nhắn Telegram thất bại sau %d lần thử.", self.max_retries)
        return False

    def format_signal_message(self, plan: TradePlan) -> str:
        """Định dạng tin nhắn tín hiệu mới rõ ràng, thoát ký tự HTML an toàn."""
        icon = "🟢" if plan.direction == Direction.BUY else "🔴"
        sl_atr_mult = (plan.risk_distance / plan.atr_1h) if plan.atr_1h > 0 else 0.0
        tp1_dist = abs(plan.tp1 - plan.entry)
        tp2_dist = abs(plan.tp2 - plan.entry)

        close_ts = plan.timestamp + 3600
        dt_utc = datetime.fromtimestamp(close_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        dt_local = datetime.fromtimestamp(close_ts, tz=self.local_tz).strftime(
            f"%H:%M {self.tz_label}"
        )

        trend_safe = html.escape(plan.trend_summary)
        setup_safe = html.escape(plan.setup_reason)
        id_safe = html.escape(plan.signal_id)
        sym_safe = html.escape(plan.symbol)
        label_safe = html.escape(plan.strategy_label)

        return (
            f"🟡 <b>TÍN HIỆU VÀNG ({sym_safe}) — {icon} {plan.direction.value} [{label_safe}]</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📍 <b>Entry:</b>      <code>{plan.entry:,.2f}</code>\n"
            f"🛑 <b>Stop Loss:</b>  <code>{plan.stop_loss:,.2f}</code> (-{plan.risk_distance:.2f} USD | {sl_atr_mult:.1f} ATR)\n"
            f"🎯 <b>TP1 ({plan.rr_tp1:.1f}R):</b> <code>{plan.tp1:,.2f}</code> (+{tp1_dist:.2f} USD)\n"
            f"🎯 <b>TP2 ({plan.rr_tp2:.1f}R):</b> <code>{plan.tp2:,.2f}</code> (+{tp2_dist:.2f} USD)\n"
            f"⚖️ <b>Rủi ro gợi ý:</b> {plan.risk_pct:.2f}% tài khoản\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 <b>Xu hướng:</b>   {trend_safe}\n"
            f"📌 <b>Setup:</b>      {setup_safe}\n"
            f"⚡ <b>Độ tin cậy:</b> {int(plan.confidence * 100)}%\n"
            f"⏰ <b>Thời gian:</b>  {dt_utc} ({dt_local})\n"
            f"🆔 <b>Signal ID:</b>  <code>#{id_safe}</code>\n"
            f"<i>Gợi ý: Chốt 50% khối lượng tại TP1, giữ 50% còn lại hướng tới TP2.</i>"
        )

    def send_signal(self, plan: TradePlan) -> bool:
        return self.send_raw(self.format_signal_message(plan))

    def format_update_message(self, plan: TradePlan, event: TradeStatus) -> str:
        sym = html.escape(plan.symbol)
        sig_id = html.escape(plan.signal_id)
        lbl = html.escape(plan.strategy_label)
        r_str = f"{plan.realized_r:+.2f}R" if plan.realized_r is not None else "N/A"
        exit_str = f"{plan.exit_price:,.2f}" if plan.exit_price is not None else "N/A"

        if event == TradeStatus.TP1_HIT:
            return (
                f"🎯 <b>CHẠM TP1 — {sym} {plan.direction.value} [{lbl}]</b> (<code>#{sig_id}</code>)\n"
                f"Giá đã đạt mục tiêu TP1 <code>{plan.tp1:,.2f}</code> (+{plan.rr_tp1:.1f}R).\n"
                f"👉 Chốt 50% vị thế và giữ phần còn lại theo kế hoạch hướng tới TP2 <code>{plan.tp2:,.2f}</code>."
            )
        if event == TradeStatus.TP2_HIT:
            return (
                f"✅ <b>HOÀN TẤT TP2 — {sym} {plan.direction.value} [{lbl}]</b> (<code>#{sig_id}</code>)\n"
                f"Giá chạm mục tiêu TP2 <code>{plan.tp2:,.2f}</code>.\n"
                f"📈 Kết quả ròng ước tính: <b>{r_str}</b> (giữ {plan.bars_held} nến 1H)."
            )
        if event == TradeStatus.BE_HIT:
            return (
                f"🛡️ <b>ĐÓNG HÒA VỐN (BE) — {sym} {plan.direction.value} [{lbl}]</b> (<code>#{sig_id}</code>)\n"
                f"Phần vị thế còn lại đã đóng tại Entry <code>{plan.entry:,.2f}</code> sau khi chạm TP1.\n"
                f"📈 Kết quả bảo toàn: <b>{r_str}</b>."
            )
        if event == TradeStatus.SL_HIT:
            return (
                f"🛑 <b>CHẠM STOP LOSS — {sym} {plan.direction.value} [{lbl}]</b> (<code>#{sig_id}</code>)\n"
                f"Giá chạm SL <code>{exit_str}</code>.\n"
                f"📉 Kết quả: <b>{r_str}</b> (giữ {plan.bars_held} nến 1H)."
            )
        return (
            f"⌛ <b>HẾT HẠN KÈO — {sym} {plan.direction.value} [{lbl}]</b> (<code>#{sig_id}</code>)\n"
            f"Đóng theo giá đóng cửa <code>{exit_str}</code> sau {plan.bars_held} nến 1H.\n"
            f"📊 Kết quả ước tính: <b>{r_str}</b>."
        )

    def send_trade_update(self, plan: TradePlan, event: TradeStatus) -> bool:
        return self.send_raw(self.format_update_message(plan, event))

    def send_heartbeat(
        self,
        symbol: str,
        last_price: float,
        open_count: int,
        weekly_stats: Dict[str, Any],
    ) -> bool:
        now_local = datetime.now(self.local_tz).strftime(f"%Y-%m-%d %H:%M {self.tz_label}")
        msg = (
            f"💚 <b>GOLD BOT HEARTBEAT — {html.escape(symbol)}</b>\n"
            f"⏰ Thời điểm: {now_local}\n"
            f"💰 Giá đóng cửa 1H gần nhất: <code>{last_price:,.2f}</code>\n"
            f"📂 Tín hiệu đang mở: <b>{open_count}</b>\n"
            f"📊 7 ngày qua: {weekly_stats.get('total_signals', 0)} tín hiệu | "
            f"Đã đóng: {weekly_stats.get('closed_signals', 0)} "
            f"(Thắng: {weekly_stats.get('wins', 0)}, Tổng: {weekly_stats.get('total_r', 0.0):+.2f}R)"
        )
        return self.send_raw(msg)

    def send_error_alert(self, error_detail: str) -> bool:
        safe = html.escape(error_detail[:500])
        msg = (
            f"⚠️ <b>CẢNH BÁO LỖI HỆ THỐNG GOLD BOT</b>\n"
            f"Bot gặp lỗi liên tiếp khi lấy dữ liệu/xử lý:\n"
            f"<code>{safe}</code>\n"
            f"Vui lòng kiểm tra <code>docker logs gold-signal-bot</code> trên VPS."
        )
        return self.send_raw(msg)

    def send_test_message(self) -> bool:
        now_local = datetime.now(self.local_tz).strftime(f"%Y-%m-%d %H:%M:%S {self.tz_label}")
        msg = (
            f"✅ <b>Kết nối Telegram thành công!</b>\n"
            f"Gold Signal Bot (XAUUSD Swing 1H/4H) đã sẵn sàng gửi tín hiệu.\n"
            f"⏰ {now_local}"
        )
        return self.send_raw(msg)
