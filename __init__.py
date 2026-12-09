"""Accounts & Limits plugin entrypoint.

Delegates to plugin_init.py so git clones, ZIP installs, and ~/.hermes/plugins/accounts-limits
all share the exact same v5.0 runtime hooks (principal dedupe, configurable weighted pool with
5-hour clock priming, per-chat pinning, and automatic failover).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_PLUGIN_INIT_MOD = None


def _load_plugin_init():
    global _PLUGIN_INIT_MOD
    if _PLUGIN_INIT_MOD is not None:
        return _PLUGIN_INIT_MOD
    init_path = Path(__file__).resolve().with_name('plugin_init.py')
    if not init_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location('accounts_limits_plugin_init', init_path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    sys.modules['accounts_limits_plugin_init'] = mod
    spec.loader.exec_module(mod)
    _PLUGIN_INIT_MOD = mod
    return mod


def register(ctx):
    """Install runtime hooks when core Hermes agent modules are present."""
    mod = _load_plugin_init()
    if mod is not None and hasattr(mod, 'register'):
        mod.register(ctx)
