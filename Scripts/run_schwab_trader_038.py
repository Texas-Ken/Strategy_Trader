#!/usr/bin/env python3
"""Runner for Schwab account ···038 BAR trader."""
from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
for _p in (ROOT, SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

_graceful_exit = False
_closed_wait_announced = False
_quote_stop = threading.Event()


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

    log_bar_cycle_footer(logging.getLogger("run_schwab_trader_038"), out)


def _sleep_interruptible(
    seconds: float,
    *,
    heartbeat_fn=None,
    poll_fn=None,
) -> None:
    global _graceful_exit
    end = time.monotonic() + max(0.0, float(seconds))
    while time.monotonic() < end:
        if _graceful_exit:
            return
        if heartbeat_fn is not None:
            try:
                heartbeat_fn()
            except Exception:
                pass
        if poll_fn is not None:
            try:
                poll_fn()
            except Exception as exc:
                logging.getLogger("run_schwab_trader_038").warning(
                    "intrabar poll failed: %s", exc
                )
        remaining = end - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(1.0, remaining))


def _quote_poll_worker(settings: dict, dry_run: bool, state_path=None) -> None:
    """Background quotes + protection — runs during long bar scans, not only sleep."""
    while not _quote_stop.is_set() and not _graceful_exit:
        try:
            from schwab_arc_protection import (
                poll_arc_intrabar_protection,
                poll_arc_live_quotes,
            )

            poll_arc_live_quotes(settings, dry_run=dry_run)
            if not dry_run:
                poll_arc_intrabar_protection(
                    settings,
                    dry_run=dry_run,
                    state_path=state_path,
                    lane="038",
                )
        except Exception as exc:
            logging.getLogger("run_schwab_trader_038").debug("quote poll: %s", exc)
        _quote_stop.wait(1.0)


def _watch_for_quit() -> None:
    global _graceful_exit
    _safe_stderr_print("  [Schwab 038 CMA] Type q or quit + Enter to stop (positions kept open).")
    _safe_stderr_print("  [Schwab 038 CMA] Ctrl+C also stops without flattening.")
    while True:
        try:
            cmd = input()
        except EOFError:
            break
        normalized = cmd.strip().lower()
        if normalized in ("q", "quit"):
            _graceful_exit = True
            _safe_stderr_print("  [Schwab 038 CMA] Quit requested — finishing current step then stopping.")
            break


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
    import config_loader  # noqa: F401 — get_logger attaches handler; finalize below

    finalize_runner_logging()


def main() -> int:
    global _graceful_exit, _closed_wait_announced

    ap = argparse.ArgumentParser(description="Schwab 038 CMA live engine")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--sleep", type=int, default=None)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    os.environ.setdefault(
        "TRADING_SETTINGS_DIR",
        str(ROOT.parent / "Trading" / "live"),
    )
    os.environ.setdefault("TRADING_ENV", "live")
    os.environ.setdefault("SCHWAB_TRADER_LANE", "live")
    os.environ.setdefault("ARC_LANE", "038")
    os.environ.setdefault("ARC_BROKER", "schwab")
    os.environ.setdefault("ARC_ENGINE_MODULE", "schwab_038_bar_engine")
    os.environ.setdefault("ARC_QUOTE_LANE", "038_ema9")
    os.environ.setdefault(
        "ARC_WATCHLIST_PATH",
        str(ROOT / "Config" / "symbols_watchlist_038_bar.json"),
    )
    os.environ.setdefault("SCHWAB_038_ACCOUNT_SUFFIX", "038")
    os.environ.setdefault("SCHWAB_SESSION_LOG_STEM", "schwab_038_trader")
    os.environ.setdefault("SCHWAB_SESSION_ARCHIVE_TAG", "038")
    from cma_lane_defaults import apply_cma_strategy_defaults

    apply_cma_strategy_defaults(daily_loss_dollars="25")
    os.environ["SCHWAB_038_METRICS_START_ET"] = "2026-08-03"
    # Ken 2026-08-20: emulate 418 strategy (longs ON; CASH still blocks shorts).
    os.environ["BAR_ALLOW_LONGS"] = "1"
    os.environ["SCHWAB_038_BAR_ALLOW_LONGS"] = "1"
    # 418 topology (overridden again by apply_038_871_418_emulate_2x).
    os.environ["ENTRY_MAX_PRICE"] = "15"
    os.environ["MAX_SPREAD_DOLLARS"] = "0.08"
    os.environ["ENTRY_SPREAD_GATE"] = "1"
    os.environ["SCHWAB_PROFIT_ARM_DOLLARS"] = "0.40"
    os.environ["SCHWAB_PROFIT_LOCK_DOLLARS"] = "0.40"
    os.environ["ENTRY_SPIKE_FILTER"] = "1"
    os.environ["ENTRY_SPIKE_MIN_REL_RANGE"] = "1.5"
    os.environ["ENTRY_SPIKE_MIN_RVOL"] = "1.5"
    if args.execute:
        from cma_lane_defaults import apply_schwab_cma_execute

        apply_schwab_cma_execute(
            lane="038",
            root=ROOT,
            watchlist=ROOT / "Config" / "symbols_watchlist_038_bar.json",
            account_suffix="038",
            engine_module="schwab_038_bar_engine",
            quote_lane="038_ema9",
            max_open=1,
            allow_shorts=False,  # CASH 038 — long-only (broker rejects shorts)
        )
        os.environ["BAR_ALLOW_LONGS"] = "1"
        os.environ["SCHWAB_038_BAR_ALLOW_LONGS"] = "1"
        os.environ["SCHWAB_038_BAR_ALLOW_SHORTS"] = "0"
        os.environ["ENTRY_MAX_PRICE"] = "15"
        os.environ["MAX_SPREAD_DOLLARS"] = "0.08"
        os.environ["ENTRY_SPREAD_GATE"] = "1"
        os.environ["SCHWAB_PROFIT_ARM_DOLLARS"] = "0.40"
        os.environ["SCHWAB_PROFIT_LOCK_DOLLARS"] = "0.40"
        os.environ["ENTRY_SPIKE_FILTER"] = "1"
        os.environ["ENTRY_SPIKE_MIN_REL_RANGE"] = "1.5"
        os.environ["ENTRY_SPIKE_MIN_RVOL"] = "1.5"
    # Ken 2026-08-20: 418 strategy + symbols at 2× 418 quantity.
    from cma_lane_defaults import apply_038_871_418_emulate_2x

    apply_038_871_418_emulate_2x(lane="038")
    from schwab_038_instance_lock import acquire as acquire_038_lock  # noqa: E402
    from schwab_038_instance_lock import release as release_038_lock  # noqa: E402

    if acquire_038_lock() != 0:
        return 2

    from schwab_038_dashboard_publish import publish_038_feed  # noqa: E402
    from schwab_038_bar_engine import (  # noqa: E402
        LOOP_SLEEP_SEC,
        fetch_account_context,
        log_startup_status,
        market_closed_heartbeat,
        run_once,
    )
    from schwab_data import is_schwab_signal_session_active  # noqa: E402
    from schwab_session_log import SessionLogCapture  # noqa: E402

    sleep_sec = args.sleep if args.sleep is not None else LOOP_SLEEP_SEC
    dry_run = not args.execute

    session_log = SessionLogCapture()
    session_log.install()
    _configure_logging()

    import config_loader

    settings = config_loader.load_settings()
    logging.getLogger("run_schwab_trader_038").info(
        "Settings lane: %s | Schwab 038 CMA | suffix=%s",
        os.environ.get("TRADING_SETTINGS_DIR", ""),
        os.environ.get("SCHWAB_038_ACCOUNT_SUFFIX", "038"),
    )

    from schwab_038_lane import assert_execute_allowed, verify_account_linked  # noqa: E402

    try:
        assert_execute_allowed(execute=args.execute)
        acct_hash = verify_account_linked(settings)
        logging.getLogger(__name__).info("Schwab 038 CMA account linked — hash …%s", acct_hash[-8:])
    except RuntimeError as exc:
        logging.error("%s", exc)
        session_log.restore()
        return 1

    if dry_run:
        _safe_stderr_print("DRY-RUN - pass --execute for live orders")
    else:
        _safe_stderr_print("*** LIVE EXECUTION - real Schwab 038 CMA orders ***")

    if args.loop:
        threading.Thread(target=_watch_for_quit, daemon=True).start()

    state_path = None
    try:
        from schwab_038_bar_engine import default_state_path

        state_path = default_state_path(os.environ.get("TRADING_SETTINGS_DIR"))
        last_ctx = fetch_account_context(settings, state_path=state_path)
        log_startup_status(
            last_ctx,
            dry_run=dry_run,
            loop=args.loop,
            sleep_sec=sleep_sec,
        )
        from schwab_038_bar_engine import __version__ as _bar_version
        from schwab_038_lane import account_number_for_lane
        from trader_console_pulse import set_pulse_context

        set_pulse_context(
            version=_bar_version,
            account_suffix=account_number_for_lane(),
        )

        if args.loop and args.execute:
            _quote_stop.clear()
            threading.Thread(
                target=_quote_poll_worker,
                args=(settings, dry_run, state_path),
                daemon=True,
                name="038-quote-poll",
            ).start()

        while True:
            if _graceful_exit:
                logging.getLogger("run_schwab_trader_038").info(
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
                    logging.getLogger("run_schwab_trader_038").info(
                        "Market closed — idle until 9:35 AM ET / 8:35 AM CT "
                        "(banner pulse every ~120s; q to stop)"
                    )
                publish_038_feed(quiet=True, settings=settings)
                _sleep_interruptible(
                    sleep_sec,
                    heartbeat_fn=market_closed_heartbeat,
                )
                continue

            if not is_schwab_signal_session_active() and args.force and not args.loop:
                logging.getLogger("run_schwab_trader_038").info(
                    "Market closed — --force dry-run cycle"
                )

            try:
                out = run_once(settings, dry_run=dry_run, state_path=state_path)
                _log_cycle_footer(out)
            except Exception as exc:
                from schwab_runner_oauth import (
                    handle_cycle_broker_retry,
                    handle_cycle_oauth_failure,
                )

                if handle_cycle_oauth_failure(
                    exc, settings=settings, logger_name="run_schwab_trader_038",
                    lane_label="Schwab 038 CMA",
                ):
                    if not args.loop:
                        return 0
                elif handle_cycle_broker_retry(
                    exc,
                    logger_name="run_schwab_trader_038",
                    lane_label="Schwab 038 CMA",
                ):
                    if not args.loop:
                        return 1
                else:
                    logging.exception("cycle failed: %s", exc)
                    if not args.loop:
                        return 1

            if _graceful_exit:
                logging.getLogger("run_schwab_trader_038").info(
                    "Graceful exit — stopping without unwinding positions."
                )
                return 0

            if not args.loop:
                return 0

            poll_cb = None
            if args.loop and args.execute:
                from schwab_arc_protection import (
                    poll_arc_intrabar_protection,
                    poll_arc_live_quotes,
                )

                poll_cb = lambda: (
                    poll_arc_live_quotes(settings, dry_run=dry_run),
                    poll_arc_intrabar_protection(
                        settings,
                        dry_run=dry_run,
                        state_path=state_path,
                        lane="038",
                    ),
                )

            try:
                from trader_console_pulse import open_session_sleep_heartbeat

                _sleep_interruptible(
                    max(15, sleep_sec),
                    heartbeat_fn=open_session_sleep_heartbeat,
                    poll_fn=poll_cb,
                )
            except Exception as exc:
                logging.getLogger("run_schwab_trader_038").exception(
                    "sleep/poll failed — continuing loop: %s", exc
                )
    except KeyboardInterrupt:
        _safe_stderr_print("\nCtrl+C — stopping without unwinding positions.")
        return 130
    except Exception as exc:
        from schwab_runner_oauth import handle_startup_oauth_failure

        oauth_code = handle_startup_oauth_failure(
            exc,
            settings=settings,
            logger_name="run_schwab_trader_038",
            stderr_print=_safe_stderr_print,
            lane_label="Schwab 038 CMA",
        )
        if oauth_code is not None:
            return oauth_code
        raise
    finally:
        _quote_stop.set()
        try:
            session_log.save()
        except Exception as exc:
            logging.getLogger("run_schwab_trader_038").warning(
                "session log save failed: %s", exc
            )
        try:
            session_log.restore()
        except Exception as exc:
            logging.getLogger("run_schwab_trader_038").warning(
                "session log restore failed: %s", exc
            )
        release_038_lock()


if __name__ == "__main__":
    raise SystemExit(main())
