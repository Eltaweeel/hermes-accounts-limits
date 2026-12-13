# First-response watchdog (optional, outside the plugin)

This source patch targets an existing multi-account `codex-delegate` relay with a compatible resolver and companion supervisor. It is **not** a standalone installer or a patch for stock Codex. The plugin and catalog never run these scripts or install a CLI. The original host-specific relay, configuration and credentials are not distributed here.

Tested input SHA-256:

- `relay.mjs`: `f7a1c96b3e0f64e8d50d53e13677d9116d0f9b202fcecbace476f1751833a501`
- `codex-stall-supervisor.py`: `ca075f3f5f05faa5270d9769191918d609225f8c10e86339c69fec74e98a4fff`

Back up both scripts. In a disposable copy of their directory, run `git apply --check /absolute/path/to/first-response.patch` and then `git apply` with the same argument. On Linux, run `TEST_RELAY="$PWD/relay.mjs" python3 /absolute/path/to/test_watchdog.py -v` to exercise local fixtures only (Node and Python required). Do not apply a mismatched patch blindly. CLI smoke-tested with `@openai/codex@0.177.4` (and `0.176.0`); keep all Codex slot binaries/model caches updated as a separate operator action.

- After `turn.started`, silence or reconnect notices for 90 seconds (180 at explicit high effort, 300 at xhigh/max) trigger a stop and one same-slot retry if the overall timeout permits. `--first-response-timeout 3m` overrides this, or use `off` to disable. Set `--timeout` to bound startup and total runtime.
- Use automatic **B first** routing for B → B → healthy A. `codex-stall-supervisor.py` now defaults to `--account auto` (omitting `--account` on fresh runs so the relay can resolve and fail over automatically, and pinning the owning `accountSlot` from `result.json` only when resuming a mid-run stalled thread). `--account B` remains a hard pin. Explicit homes, exclusions, resumes and `--no-failover` do not switch on a stall. `--resume-last` is not replayed. A stall does not mark a quota cooldown. See `firstResponseStalls` and `failoverReason` in `result.json`.
- Compatible external resolvers should respect `last_error_reset_at` expiry (and bound stale rate-limit statuses without a reset timestamp) so a slot is not kept locked out after its quota window has already reset.
- Output, including tool work or late progress while stopping, prevents automatic replay. There is no exactly-once guarantee for invisible side effects: disable automatic retries for non-idempotent operations, including the outer supervisor (`--max-restarts 0`).
