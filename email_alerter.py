"""
===============================================================
Module: email_alerter
Version: 1.0.0
Date: 2026-05-09
Author: Ken + Claude AI
Description:
    Email alert module for the trading system.
    Sends HTML trade notifications via SMTP (Gmail).

    Alert types:
    - BUY        Trade entry — buy side
    - SELL       Trade entry — sell side
    - ERROR      Exception or API failure
    - STARTUP    Trader loop started
    - SHUTDOWN   Trader loop stopped

    Usage:
        from email_alerter import send_alert
        send_alert({
            "type":    "BUY",
            "symbol":  "SPY",
            "qty":     10,
            "price":   500.00,
            "stop_loss":   490.00,
            "take_profit": 520.00,
            "equity":  100000.00,
        })

Changelog:
    1.0.0 - Initial release
===============================================================
"""

import smtplib
import traceback
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Dict

from config_loader import load_settings, get_email_config, get_logger

# Module version — logged at trader startup so a stale file is
# immediately visible in the banner. Update when this file changes.
__version__ = "1.0.0"

logger = get_logger("email_alerter")

# Max send attempts before giving up
MAX_RETRIES = 2

# ===============================================================
# EMAIL FORMATTER
# ===============================================================

# Colour coding per alert type
_COLORS = {
    "BUY":      {"border": "#1D9E75", "badge_bg": "#E1F5EE", "badge_fg": "#085041", "label": "BUY"},
    "SELL":     {"border": "#E24B4A", "badge_bg": "#FCEBEB", "badge_fg": "#501313", "label": "SELL"},
    "ERROR":    {"border": "#BA7517", "badge_bg": "#FAEEDA", "badge_fg": "#412402", "label": "ERROR"},
    "STARTUP":  {"border": "#378ADD", "badge_bg": "#E6F1FB", "badge_fg": "#042C53", "label": "STARTUP"},
    "SHUTDOWN": {"border": "#888780", "badge_bg": "#F1EFE8", "badge_fg": "#2C2C2A", "label": "SHUTDOWN"},
}


def _row(label: str, value: Any) -> str:
    """Render a single key-value row in the email table."""
    return (
        f'<tr>'
        f'<td style="padding:6px 12px;color:#5F5E5A;font-size:13px;'
        f'border-bottom:1px solid #F1EFE8;white-space:nowrap">{label}</td>'
        f'<td style="padding:6px 12px;font-size:13px;font-weight:500;'
        f'border-bottom:1px solid #F1EFE8">{value}</td>'
        f'</tr>'
    )


def format_email(event: Dict[str, Any]) -> tuple[str, str]:
    """
    Build the email subject line and HTML body from an event dict.

    Args:
        event: dict with at minimum key 'type' (BUY/SELL/ERROR/STARTUP/SHUTDOWN).
               Trade events also include: symbol, qty, price, stop_loss,
               take_profit, equity.
               Error events also include: message, traceback (optional).

    Returns:
        (subject, html_body) tuple.
    """
    alert_type = event.get("type", "UNKNOWN").upper()
    colors     = _COLORS.get(alert_type, _COLORS["ERROR"])
    now        = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    symbol     = event.get("symbol", "")

    # --- Subject ---
    if alert_type in ("BUY", "SELL"):
        subject = f"[Trade] {alert_type} {symbol} | {event.get('qty', '')}x @ ${event.get('price', 0):,.2f}"
    elif alert_type == "ERROR":
        subject = f"[Alert] Trading system error — {event.get('message', 'see body')[:60]}"
    elif alert_type == "STARTUP":
        subject = f"[Info] Paper trader started — {now}"
    elif alert_type == "SHUTDOWN":
        subject = f"[Info] Paper trader stopped — {now}"
    else:
        subject = f"[Alert] {alert_type} — {now}"

    # --- Data rows ---
    rows = _row("Time (UTC)", now)

    if alert_type in ("BUY", "SELL"):
        rows += _row("Symbol",      symbol)
        rows += _row("Side",        alert_type)
        rows += _row("Quantity",    f"{event.get('qty', 0):,} shares")
        rows += _row("Entry price", f"${event.get('price', 0):,.2f}")
        rows += _row("Stop loss",   f"${event.get('stop_loss', 0):,.2f}")
        rows += _row("Take profit", f"${event.get('take_profit', 0):,.2f}")
        rows += _row("Equity",      f"${event.get('equity', 0):,.2f}")

    elif alert_type == "ERROR":
        rows += _row("Message", event.get("message", "No message"))
        tb = event.get("traceback", "")
        if tb:
            rows += (
                f'<tr><td colspan="2" style="padding:8px 12px;font-size:12px;'
                f'font-family:monospace;background:#F1EFE8;white-space:pre-wrap;'
                f'word-break:break-all">{tb}</td></tr>'
            )

    elif alert_type in ("STARTUP", "SHUTDOWN"):
        rows += _row("Equity",  f"${event.get('equity', 0):,.2f}")
        rows += _row("Symbols", ", ".join(event.get("symbols", [])))

    # --- HTML body ---
    html = f"""
<!DOCTYPE html>
<html>
<body style="margin:0;padding:24px;background:#F1EFE8;font-family:Arial,sans-serif">
  <div style="max-width:520px;margin:0 auto;background:#fff;
              border-radius:10px;overflow:hidden;
              border-top:4px solid {colors['border']}">

    <!-- Header -->
    <div style="padding:20px 24px 12px">
      <span style="display:inline-block;padding:3px 10px;border-radius:20px;
                   font-size:11px;font-weight:700;letter-spacing:.05em;
                   background:{colors['badge_bg']};color:{colors['badge_fg']}">
        {colors['label']}
      </span>
      <h2 style="margin:8px 0 0;font-size:18px;color:#2C2C2A">
        {"Trade alert — " + symbol if symbol else alert_type.capitalize() + " notification"}
      </h2>
    </div>

    <!-- Data table -->
    <table style="width:100%;border-collapse:collapse;margin-bottom:8px">
      {rows}
    </table>

    <!-- Footer -->
    <div style="padding:12px 24px;background:#F1EFE8;font-size:11px;color:#888780">
      Strategy Trader · Paper trading system · Auto-generated alert
    </div>
  </div>
</body>
</html>
"""
    return subject, html


# ===============================================================
# SMTP SENDER
# ===============================================================

def send_alert(
    event: Dict[str, Any],
    settings: Dict[str, Any] | None = None,
) -> bool:
    """
    Format and send an email alert for a trade event.

    Args:
        event:    Trade/system event dict (see format_email for keys).
        settings: Optional pre-loaded settings dict. If None, load_settings()
                  is called automatically. Pass it in from the trading loop
                  to avoid re-loading settings on every alert.

    Returns:
        True if the email was sent successfully, False otherwise.
        Never raises — a broken email must never kill the trade loop.
    """
    try:
        cfg = get_email_config(settings or load_settings())
    except Exception as exc:
        logger.error(f"email_alerter: could not load email config: {exc}")
        return False

    subject, html = format_email(event)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = cfg["user"]
    msg["To"]      = cfg["user"]   # send to self; change if needed
    msg.attach(MIMEText(html, "html"))

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"], timeout=15) as server:
                server.ehlo()
                server.starttls()
                server.login(cfg["user"], cfg["password"])
                server.sendmail(cfg["user"], cfg["user"], msg.as_string())

            logger.info(
                f"Alert sent | type={event.get('type')} "
                f"symbol={event.get('symbol', '-')} | subject={subject[:60]}"
            )
            return True

        except smtplib.SMTPAuthenticationError:
            logger.error("email_alerter: SMTP authentication failed. Check credentials.")
            return False   # no point retrying auth errors

        except Exception as exc:
            logger.warning(f"email_alerter: attempt {attempt}/{MAX_RETRIES} failed: {exc}")
            if attempt == MAX_RETRIES:
                logger.error("email_alerter: all send attempts failed. Alert dropped.")
                return False

    return False


# ===============================================================
# CONVENIENCE BUILDERS
# ===============================================================

def alert_buy(symbol: str, qty: int, price: float,
              stop_loss: float, take_profit: float,
              equity: float, settings=None) -> bool:
    return send_alert({
        "type": "BUY", "symbol": symbol, "qty": qty,
        "price": price, "stop_loss": stop_loss,
        "take_profit": take_profit, "equity": equity,
    }, settings)


def alert_sell(symbol: str, qty: int, price: float,
               stop_loss: float, take_profit: float,
               equity: float, settings=None) -> bool:
    return send_alert({
        "type": "SELL", "symbol": symbol, "qty": qty,
        "price": price, "stop_loss": stop_loss,
        "take_profit": take_profit, "equity": equity,
    }, settings)


def alert_error(message: str, exc: Exception | None = None,
                settings=None) -> bool:
    tb = traceback.format_exc() if exc else ""
    return send_alert({
        "type": "ERROR", "message": message, "traceback": tb,
    }, settings)


def alert_startup(symbols: list, equity: float, settings=None) -> bool:
    return send_alert({
        "type": "STARTUP", "symbols": symbols, "equity": equity,
    }, settings)


def alert_shutdown(symbols: list, equity: float, settings=None) -> bool:
    return send_alert({
        "type": "SHUTDOWN", "symbols": symbols, "equity": equity,
    }, settings)
