"""Accounts & Limits (Catalog Edition) — public-surface Hermes plugin.

Exposes the read/config dashboard API (dashboard/plugin_api.py) and Hermes Desktop
UI (desktop/plugin.js) using only public Hermes plugin APIs. Registers no agent
tools, hooks, middleware, or core overrides.
"""

from __future__ import annotations


def register(ctx):
    """No agent tools or hooks; UI interacts with dashboard/plugin_api.py."""
    return None
