"""
Alpaca BAR live trader runner (account ···871).

  py Scripts/run_alpaca_bar_live_trader.py --loop --execute
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_LOG = "run_alpaca_bar_live_trader"
_graceful_exit = False
_closed_wait_announced = False


def _safe_stderr_write(text: str) -> None:
    try:
        sys.stderr.write(text)
        sys.stderr.flush()
    except OSError:
        pass


def _safe_stderr_print(text: str) -> None:
    _safe_stderr_write(text if text.endswith("\n") else f"{text}\n")


def _log_cycle_footer(out: dict) -> None:
    from bar_runner_logging import log_bar_cycle_footer

    log_bar_cycle_footer(logging.getLogger(_LOG), out)


def _watch_for_quit() -> None:
    global _graceful_exit
    _safe_stderr_print("  [Alpaca CMA Live] Type q or quit + Enter to stop (positions kept open).")
    _safe_stderr_print("  [Alpaca CMA Live] Ctrl+C also stops without flattening.")
    while True:
        try:
            cmd = input()
        except EOFError:
            break
        normalized = cmd.strip().lower()
        if normalized in ("q", "quit", "exit"):
            _graceful_exit = True
            _safe_stderr_print(
                "  [Alpaca CMA Live] Quit requested — finishing current step then stopping."
            )
            break


def _sleep_interruptible(sec: int, *, heartbeat_fn=None, poll_fn=None) -> None:
    end = time.monotonic() + max(0.0, float(sec))
    while time.monotonic() < end:
        if _graceful_exit:
            return
        if heartbeat_fn:
            heartbeat_fn()
        if poll_fn is not None:
            try:
                poll_fn()
            except Exception as exc:
                logging.getLogger(_LOG).warning("intrabar poll failed: %s", exc)
        remaining = end - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(1.0, remaining))


def _configure_logging() -> None:
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.INFO)
    from trader_console_pulse import attach_pulse_safe_logging, finalize_runner_logging

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(fmt)
    attach_pulse_safe_logging(handler)
    root.addHandler(handler)
    for noisy in ("httpx", "httpcore", "urllib3", "botocore", "boto3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    import config_loader  # noqa: F401

    finalize_runner_logging()


def main() -> int:
    global _graceful_exit, _closed_wait_announced

    ap = argparse.ArgumentParser(description="Alpaca CMA live engine")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--sleep", type=int, default=None)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    from cma_lane_defaults import apply_alpaca_cma_lane

    apply_alpaca_cma_lane(
        root=ROOT,
        watchlist=ROOT / "Config" / "symbols_watchlist_bar_10.json",
        config_file="alpaca_bar_live.json",
        state_filename="alpaca_bar_live_state.json",
        lane_label="alpaca-bar-live",
        allow_shorts=True,  # Ken 2026-08-20: L+S like 418
        max_open=1,
        daily_loss_dollars="25",
        framework_base="1021.54",
        metrics_start_et="2026-08-03",
        session_stem="alpaca_bar_live_trader",
        archive_tag="alpaca_bar_live",
        trading_env="live",
        settings_dir=ROOT.parent / "Trading" / "live",
    )
    # Ken 2026-08-20: emulate 418 strategy (before 2× size helper re-asserts knobs).
    os.environ["ALPACA_BAR_METRICS_START_ET"] = "2026-08-03"
    os.environ["BAR_ALLOW_LONGS"] = "1"
    os.environ["ALPACA_BAR_ALLOW_LONGS"] = "1"
    os.environ["ENTRY_MAX_PRICE"] = "15"
    os.environ["MAX_SPREAD_DOLLARS"] = "0.08"
    os.environ["ENTRY_SPREAD_GATE"] = "1"
    os.environ["ALPACA_PROFIT_ARM_DOLLARS"] = "0.40"
    os.environ["ALPACA_PROFIT_LOCK_DOLLARS"] = "0.40"
    os.environ["ENTRY_SPIKE_FILTER"] = "1"
    os.environ["ENTRY_SPIKE_MIN_REL_RANGE"] = "1.5"
    os.environ["ENTRY_SPIKE_MIN_RVOL"] = "1.5"
    # Ken 2026-08-20: 418 strategy + symbols at 2× 418 quantity.
    from cma_lane_defaults import apply_038_871_418_emulate_2x

    apply_038_871_418_emulate_2x(lane="871")
    if args.execute:
        os.environ["ALPACA_EXECUTION_ENABLED"] = "1"


    from alpaca_bar_engine import (
        LOOP_SLEEP_SEC,
        _publish_alpaca_bar_dashboard,
        closed_publish_due,
        fetch_account_context,
        log_startup_status,
        market_closed_heartbeat,
        run_once,
    )
    from schwab_data import is_schwab_signal_session_active
    from schwab_session_log import SessionLogCapture

    sleep_sec = args.sleep if args.sleep is not None else LOOP_SLEEP_SEC
    dry_run = not args.execute

    session_log = SessionLogCapture()
    session_log.install()
    _configure_logging()

    import config_loader

    settings = config_loader.load_settings()
    logging.getLogger(_LOG).info(
        "Settings lane: %s | Alpaca CMA live (871)",
        os.environ.get("TRADING_SETTINGS_DIR", ""),
    )

    if dry_run:
        _safe_stderr_print("DRY-RUN - pass --execute for live orders")
    else:
        _safe_stderr_print("*** LIVE EXECUTION - Alpaca BAR / account 871 ***")

    if args.loop:
        threading.Thread(target=_watch_for_quit, daemon=True).start()

    state_path = None
    try:
        from alpaca_bar_engine import default_state_path

        state_path = default_state_path(os.environ.get("TRADING_SETTINGS_DIR"))
        last_ctx = fetch_account_context(settings, state_path=state_path)
        log_startup_status(
            last_ctx,
            dry_run=dry_run,
            loop=args.loop,
            sleep_sec=sleep_sec,
        )
        from alpaca_bar_engine import __version__ as _arc_version
        from trader_console_pulse import set_pulse_context

        acct = last_ctx.get("acct") or {}
        set_pulse_context(
            version=_arc_version,
            account_suffix=str(acct.get("account_number") or ""),
        )

        while True:
            if _graceful_exit:
                logging.getLogger(_LOG).info(
                    "Graceful exit — stopping without unwinding positions."
                )
                return 0

            if not is_schwab_signal_session_active() and not (args.force and not args.loop):
                if not args.loop:
                    _safe_stderr_print(
                        "Market closed — exiting (use --loop to wait, or --force for one dry-run)"
                    )
                    return 0
                if not _closed_wait_announced:
                    _closed_wait_announced = True
                    logging.getLogger(_LOG).info(
                        "Market closed — idle until 9:35 AM ET / 8:35 AM CT "
                        "(banner pulse every ~120s; q to stop)"
                    )
                if closed_publish_due():
                    _publish_alpaca_bar_dashboard(quiet=True)
                _sleep_interruptible(sleep_sec, heartbeat_fn=market_closed_heartbeat)
                continue

            if not is_schwab_signal_session_active() and args.force and not args.loop:
                logging.getLogger(_LOG).info("Market closed — --force dry-run cycle")

            try:
                out = run_once(settings, dry_run=dry_run, state_path=state_path)
                _log_cycle_footer(out)
            except Exception as exc:
                logging.exception("cycle failed: %s", exc)
                if not args.loop:
                    return 1

            if _graceful_exit:
                logging.getLogger(_LOG).info(
                    "Graceful exit — stopping without unwinding positions."
                )
                return 0

            if not args.loop:
                return 0

            poll_cb = None
            if args.loop and args.execute:
                from alpaca_bar_protection import poll_arc_intrabar_protection
                from live_position_quotes_publish import poll_alpaca_arc_live_quotes

                poll_cb = lambda: (
                    poll_alpaca_arc_live_quotes(settings, dry_run=dry_run),
                    poll_arc_intrabar_protection(
                        settings,
                        dry_run=dry_run,
                        state_path=state_path,
                    ),
                )
            from trader_console_pulse import open_session_sleep_heartbeat

            _sleep_interruptible(
                max(15, sleep_sec),
                heartbeat_fn=open_session_sleep_heartbeat,
                poll_fn=poll_cb,
            )
    except KeyboardInterrupt:
        _safe_stderr_print("\nCtrl+C — stopping without unwinding positions.")
        return 130
    finally:
        session_log.save()
        session_log.restore()


if __name__ == "__main__":
    raise SystemExit(main())
