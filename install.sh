#!/usr/bin/env bash
set -euo pipefail

HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
DESKTOP_ONLY=0
SKIP_ENABLE=0

usage() {
  echo "Usage: $0 [--hermes-home PATH] [--desktop-only] [--skip-enable]" >&2
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --hermes-home)
      if [[ $# -lt 2 || -z "${2:-}" || "${2:-}" == --* ]]; then
        echo "Error: --hermes-home requires a path argument." >&2
        usage
        exit 1
      fi
      HERMES_HOME="$2"
      shift 2
      ;;
    --desktop-only)
      DESKTOP_ONLY=1
      shift
      ;;
    --skip-enable)
      SKIP_ENABLE=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: unknown argument '$1'." >&2
      usage
      exit 1
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ -f "$HERMES_HOME/plugins/accounts-limits/.hermes-catalog.json" ]]; then
  echo "Accounts & Limits is managed by Hermes Market. Use hermes plugins update accounts-limits instead of overwriting it with the standalone edition." >&2
  exit 1
fi

FULL_INSTALLED=0
if [[ "$DESKTOP_ONLY" -eq 0 && -f "$SCRIPT_DIR/dashboard/plugin_api.py" ]]; then
  PLUGIN_DIR="$HERMES_HOME/plugins/accounts-limits"
  mkdir -p "$PLUGIN_DIR/dashboard" "$PLUGIN_DIR/desktop"
  cp "$SCRIPT_DIR/plugin.yaml" "$SCRIPT_DIR/__init__.py" "$SCRIPT_DIR/plugin_init.py" "$PLUGIN_DIR/"
  cp "$SCRIPT_DIR/dashboard/"*.py "$SCRIPT_DIR/dashboard/manifest.json" "$PLUGIN_DIR/dashboard/"
  cp "$SCRIPT_DIR/desktop/plugin.js" "$PLUGIN_DIR/desktop/plugin.js"
  FULL_INSTALLED=1
  echo "Installed Accounts & Limits full plugin to $PLUGIN_DIR"
fi

DESKTOP_DIR="$HERMES_HOME/desktop-plugins/accounts-limits"
mkdir -p "$DESKTOP_DIR"
cp "$SCRIPT_DIR/plugin.yaml" "$DESKTOP_DIR/plugin.yaml"
cp "$SCRIPT_DIR/desktop/plugin.js" "$DESKTOP_DIR/plugin.js"
echo "Installed Accounts & Limits Desktop UI to $DESKTOP_DIR"

if [[ -f "$SCRIPT_DIR/skills/accounts-limits/SKILL.md" ]]; then
  SKILL_DIR="$HERMES_HOME/skills/accounts-limits"
  mkdir -p "$SKILL_DIR/scripts"
  cp "$SCRIPT_DIR/skills/accounts-limits/SKILL.md" "$SKILL_DIR/SKILL.md"
  if [[ -f "$SCRIPT_DIR/skills/accounts-limits/scripts/accounts_usage_cli.py" ]]; then
    cp "$SCRIPT_DIR/skills/accounts-limits/scripts/accounts_usage_cli.py" "$SKILL_DIR/scripts/accounts_usage_cli.py"
    chmod +x "$SKILL_DIR/scripts/accounts_usage_cli.py"
  fi
  echo "Installed Accounts & Limits companion skill to $SKILL_DIR"
fi

if [[ "$FULL_INSTALLED" -eq 1 && "$SKIP_ENABLE" -eq 0 ]]; then
  if command -v hermes >/dev/null 2>&1; then
    if HERMES_HOME="$HERMES_HOME" hermes plugins enable accounts-limits >/dev/null 2>&1; then
      echo "Enabled accounts-limits via 'hermes plugins enable accounts-limits'."
    else
      echo "Note: Run 'hermes plugins enable accounts-limits' to enable the backend plugin in Hermes."
    fi
  else
    echo "Note: Run 'hermes plugins enable accounts-limits' on this host to enable the backend plugin."
  fi
fi

echo "Next: Restart your Hermes dashboard/gateway service, then press Ctrl+K -> 'Reload desktop plugins' in Hermes Desktop (and enable 'Accounts & Limits' in Settings -> Plugins)."
