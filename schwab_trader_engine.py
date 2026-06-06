"""Shim: loads active Paper/Live Schwab trader from Traders/schwab/*/ACTIVE.json."""
from __future__ import annotations

import sys

_impl = None
_impl_lane = None


def _load():
    global _impl, _impl_lane
    from trader_registry import load_trader_module, schwab_lane_from_env

    lane = schwab_lane_from_env()
    if _impl is not None and _impl_lane == lane:
        return _impl
    mod_name = f"_schwab_trader_{lane}_impl"
    _impl = load_trader_module("schwab", lane, mod_name)
    _impl_lane = lane
    return _impl


def _merge_impl() -> None:
    mod = _load()
    g = sys.modules[__name__].__dict__
    for name in dir(mod):
        if name.startswith("__"):
            continue
        g[name] = getattr(mod, name)


def __getattr__(name: str):
    _merge_impl()
    g = sys.modules[__name__].__dict__
    if name in g:
        return g[name]
    raise AttributeError(name)


_merge_impl()
