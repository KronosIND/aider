"""
OpenClaw Governance Hook - honour the shared stop flag and budget file.

Opt-in only: this hook does nothing unless its file is loaded with
``--hooks-dir`` (copy it into your hooks directory, or point ``--hooks-dir`` at
``aider/hooks/``). It is never enabled automatically.

Shared contracts (ROOT = ``$OPENCLAW_ROOT_HOME`` or ``~/.openclaw``):

- STOP FLAG ``$ROOT/skills/enforce-safety/state/kill/GLOBAL.flag`` (override:
  ``OPENCLAW_STOP_FLAG``). JSON ``{"ts": ..., "reason": ...}``, but existence
  alone means "stop". While it exists this hook vetoes:
    * ``pre_send``    - no new messages to the LLM
    * ``pre_edit``    - no file edits
    * ``pre_command`` - every slash command except the harmless, local ones in
      ``SAFE_COMMANDS``. Shell-like commands (/run, /shell, /test, /lint, /git)
      could be told apart by name, but many other commands also start LLM calls,
      agents or subprocesses, so the hook is conservative and uses an allowlist.

- BUDGET FILE ``$ROOT/skills/model-router/.budget_info`` (override:
  ``OPENCLAW_BUDGET_FILE``). One line ``spent:limit:percent:use_or``. When
  percent >= 100 this hook vetoes ``pre_send`` unless ``AIDER_IGNORE_BUDGET=1``.

A missing (or, for the budget file, unreadable/malformed) file is a no-op.
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

# Commands that stay available while the stop flag exists: they only inspect or
# trim local session state and never call the LLM, edit files or run programs.
SAFE_COMMANDS = frozenset(
    {
        "help",
        "exit",
        "quit",
        "ls",
        "tokens",
        "cost",
        "settings",
        "config",
        "shortcuts",
        "welcome",
        "clear",
        "reset",
        "drop",
        "diff",
    }
)


def _root() -> Path:
    return Path(os.environ.get("OPENCLAW_ROOT_HOME") or (Path.home() / ".openclaw"))


def stop_flag_path() -> Path:
    override = os.environ.get("OPENCLAW_STOP_FLAG")
    if override:
        return Path(override)
    return _root() / "skills" / "enforce-safety" / "state" / "kill" / "GLOBAL.flag"


def budget_file_path() -> Path:
    override = os.environ.get("OPENCLAW_BUDGET_FILE")
    if override:
        return Path(override)
    return _root() / "skills" / "model-router" / ".budget_info"


def stop_reason() -> Optional[str]:
    """Return a human-readable stop message if the stop flag exists, else None."""
    path = stop_flag_path()
    if not path.exists():
        return None

    detail = ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            reason = str(data.get("reason") or "").strip()
            ts = str(data.get("ts") or "").strip()
            detail = reason
            if ts:
                detail = f"{reason} (since {ts})" if reason else f"since {ts}"
    except (OSError, ValueError):
        pass  # existence alone means stop

    message = f"OpenClaw stop flag is set ({path})"
    if detail:
        message += f": {detail}"
    return message + ". Remove the flag to resume."


def read_budget() -> Optional[Dict[str, Any]]:
    """Parse the budget file; None if it is missing or malformed."""
    try:
        line = budget_file_path().read_text(encoding="utf-8").strip()
    except OSError:
        return None

    parts = line.split(":")
    if len(parts) < 3:
        return None
    try:
        return {
            "spent": float(parts[0]),
            "limit": float(parts[1]),
            "percent": float(parts[2]),
            "use_or": len(parts) > 3 and parts[3].strip().lower() == "true",
        }
    except ValueError:
        return None


def budget_reason() -> Optional[str]:
    """Return a veto message if the budget is exhausted and not overridden."""
    if os.environ.get("AIDER_IGNORE_BUDGET") == "1":
        return None
    budget = read_budget()
    if not budget or budget["percent"] < 100:
        return None
    return (
        f"OpenClaw budget exhausted: ${budget['spent']:.2f} of ${budget['limit']:.2f} "
        f"spent ({budget['percent']:.0f}%). Set AIDER_IGNORE_BUDGET=1 to send anyway."
    )


def _veto(reason: Optional[str]) -> Optional[Dict[str, Any]]:
    return {"block": True, "reason": reason} if reason else None


def on_pre_send(**kwargs) -> Optional[Dict[str, Any]]:
    return _veto(stop_reason() or budget_reason())


def on_pre_edit(**kwargs) -> Optional[Dict[str, Any]]:
    return _veto(stop_reason())


def on_pre_command(cmd_name: str = "", **kwargs) -> Optional[Dict[str, Any]]:
    if str(cmd_name).replace("-", "_") in SAFE_COMMANDS:
        return None
    return _veto(stop_reason())


def register_hooks(hooks_manager) -> None:
    """
    Register the governance hooks.

    Usage:
        aider --hooks-dir /path/to/dir/containing/this/file
    """
    hooks_manager.register("pre_send", on_pre_send)
    hooks_manager.register("pre_edit", on_pre_edit)
    hooks_manager.register("pre_command", on_pre_command)
