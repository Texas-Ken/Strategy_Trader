#!/usr/bin/env python3
"""
Schwab shake-out trader — $50 max order, PDT-safe swing mode, max 2 entries/day.

  set TRADING_SETTINGS_DIR=C:\\Users\\devuk\\OneDrive\\Coding Projects\\Trading\\live
  set SCHWAB_EXECUTION_ENABLED=1

  py Scripts\\run_schwab_trader.py              # one dry-run cycle
  py Scripts\\run_schwab_trader.py --loop       # dry-run loop (market hours)
  py Scripts\\run_schwab_trader.py --execute    # LIVE one cycle (requires explicit flag)
  py Scripts\\run_schwab_trader.py --loop --execute
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from schwab_trader_engine import (  # noqa: E402
    LOOP_SLEEP_SEC,
    fetch_account_context,
    format_warning_banner,
    log_startup_status,
    publish_schwab_live_feed,
    run_once,
)
from schwab_data import is_us_equity_rth  # noqa: E402
from schwab_session_log import SessionLogCapture  # noqa: E402

_graceful_exit = False
_closed_wait_announced = False


def _emit_warnings(phase: str, ctx: dict) -> None:
    banner = format_warning_banner(phase, ctx.get("warnings") or [])
    if banner:
        print(banner, file=sys.stderr)


def _log_cycle_footer(out: dict) -> None:
    """Compact cycle summary (per-symbol detail is in scan lines)."""
    log = logging.getLogger("run_schwab_trader")
    dec = out.get("decision")
    if dec:
        log.info(
            "Cycle summary — %s %s qty=%s notional=%s reason=%s",
            dec.get("action"),
            dec.get("symbol") or "-",
            dec.get("qty"),
            dec.get("notional"),
            dec.get("reason"),
        )
    note = out.get("note")
    if note and out.get("decision"):
        log.info(
            "Cycle summary - %s | equity $%.2f | market_open=%s",
            note,
            out.get("equity", 0),
            out.get("market_open"),
        )


def _sleep_interruptible(seconds: float) -> None:
    """Sleep in 1s slices so q/quit is picked up without waiting the full interval."""
    global _graceful_exit
    end = time.monotonic() + max(0.0, float(seconds))
    while time.monotonic() < end:
        if _graceful_exit:
            return
        time.sleep(min(1.0, end - time.monotonic()))


def _watch_for_quit() -> None:
    """Background thread — q or quit + Enter stops after the current cycle (positions kept)."""
    global _graceful_exit
    print("  [Schwab] Type q or quit + Enter to stop (positions kept open).", flush=True)
    print("  [Schwab] Ctrl+C also stops without flattening.", flush=True)
    while True:
        try:
            cmd = input()
        except EOFError:
            break
        normalized = cmd.strip().lower()
        if normalized in ("q", "quit"):
            _graceful_exit = True
            print("  [Schwab] Quit requested — finishing current step then stopping.", flush=True)
            break


def _configure_logging() -> None:
    """Single stderr handler (config_loader's own handler otherwise duplicates every line)."""
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(fmt)
    root.addHandler(handler)
    for noisy in (
        "httpx",
        "httpcore",
        "schwab.auth",
        "schwab.client",
        "botocore",
        "botocore.credentials",
        "boto3",
        "urllib3",
        "s3transfer",
    ):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    for name in ("config_loader", "trading"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True
    if os.environ.get("SCHWAB_VERBOSE", "").strip().lower() not in ("1", "true", "yes"):
        logging.getLogger("config_loader").setLevel(logging.WARNING)


def main() -> int:
    global _graceful_exit

    ap = argparse.ArgumentParser(description="Schwab shake-out engine ($50 cap, PDT-safe)")
    ap.add_argument("--loop", action="store_true", help="Run until interrupted (market-hours gate)")
    ap.add_argument("--execute", action="store_true", help="Place real orders (default: dry-run)")
    ap.add_argument("--sleep", type=int, default=LOOP_SLEEP_SEC, help="Loop interval seconds")
    ap.add_argument("--force", action="store_true", help="Run one cycle even when market closed (dry-run test)")
    args = ap.parse_args()

    os.environ.setdefault("TRADING_SETTINGS_DIR", str(ROOT.parent / "Trading" / "live"))
    lane = os.environ.get("TRADING_SETTINGS_DIR", "").strip()
    if lane:
        os.environ["TRADING_SETTINGS_DIR"] = lane
    dry_run = not args.execute

    session_log = SessionLogCapture()
    session_log.install()

    import config_loader  # noqa: F401 — registers logger; _configure_logging runs after

    _configure_logging()
    settings = config_loader.load_settings()
    logging.getLogger("run_schwab_trader").info(
        "Settings lane: %s",
        os.environ.get("TRADING_SETTINGS_DIR", ""),
    )
    last_ctx: dict | None = None

    if dry_run:
        print("DRY-RUN - pass --execute for live orders", file=sys.stderr)
    else:
        print("*** LIVE EXECUTION - real Schwab orders ***", file=sys.stderr)

    if args.loop:
        threading.Thread(target=_watch_for_quit, daemon=True).start()

    try:
        last_ctx = fetch_account_context(settings)
        log_startup_status(
            last_ctx,
            dry_run=dry_run,
            loop=args.loop,
            sleep_sec=args.sleep,
        )
        _emit_warnings("STARTUP", last_ctx)

        while True:
            if _graceful_exit:
                logging.getLogger("run_schwab_trader").info(
                    "Graceful exit — stopping without unwinding positions."
                )
                return 0

            if not is_us_equity_rth() and not (args.force and not args.loop):
                if not args.loop:
                    print(
                        "Market closed — exiting (use --loop to wait, or --force for one dry-run)",
                        file=sys.stderr,
                    )
                    return 0
                global _closed_wait_announced
                from schwab_trader_engine import PULSE_BANNER_INTERVAL_SEC, pulse_heartbeat

                if not _closed_wait_announced:
                    _closed_wait_announced = True
                    logging.getLogger("run_schwab_trader").info(
                        "Market closed — idle until 9:30 AM ET "
                        "(banner pulse every %ds; q to stop)",
                        PULSE_BANNER_INTERVAL_SEC,
                    )
                    pulse_heartbeat()
                    publish_schwab_live_feed(quiet=True)
                _sleep_interruptible(PULSE_BANNER_INTERVAL_SEC)
                pulse_heartbeat()
                publish_schwab_live_feed(quiet=True)
                continue

            if not is_us_equity_rth() and args.force and not args.loop:
                logging.getLogger("run_schwab_trader").info("Market closed — --force dry-run cycle")

            try:
                out = run_once(settings, dry_run=dry_run, force_log_scans=args.force)
                _log_cycle_footer(out)
            except Exception as exc:
                logging.exception("cycle failed: %s", exc)
                if not args.loop:
                    return 1

            if _graceful_exit:
                logging.getLogger("run_schwab_trader").info(
                    "Graceful exit — stopping without unwinding positions."
                )
                return 0

            if not args.loop:
                return 0
            _sleep_interruptible(max(15, args.sleep))
    except KeyboardInterrupt:
        print("\nCtrl+C — stopping without unwinding positions.", file=sys.stderr)
        return 130
    finally:
        try:
            ctx = fetch_account_context(settings)
            _emit_warnings("SHUTDOWN", ctx)
        except Exception as exc:
            if last_ctx and last_ctx.get("warnings"):
                _emit_warnings("SHUTDOWN", last_ctx)
            else:
                print(f"SHUTDOWN: could not refresh positions ({exc})", file=sys.stderr)
        session_log.save()
        session_log.restore()


if __name__ == "__main__":
    raise SystemExit(main())
