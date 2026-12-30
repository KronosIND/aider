# Aider Hooks System

This document describes the hooks system added to Aider, which allows users to extend Aider's functionality by executing custom code at specific points in the lifecycle.

> **Note**: Since v2.1.0 (current package version: 2.2.0), hooks are unified in `aider/hooks_manager.py`. The `aider/hooks.py` module is now a compatibility shim that preserves the legacy API. For advanced hooks with OpenClaw integration, type-safe enums, and configuration options, see `aider/hooks_manager.py` and `AGENTS.md`.

## Overview

The hooks system provides a flexible way to customize Aider's behavior without modifying core code. Hooks can:
- Log and audit commands and edits
- Modify messages before sending to LLM
- Pre-process or post-process edits
- Integrate with external tools
- Implement custom workflows
- Block (veto) a command, message, edit or summarization before it happens

## CLI Arguments

The following new command-line arguments have been added:

| Argument | Description |
|----------|-------------|
| `--hooks-dir DIR` | Directory containing hook files to load at startup |
| `--enable-skills` | Enable the skills system for reusable functionality |
| `--skill-path PATH` | Path to skills file or directory (requires `--enable-skills`) |

## Available Hook Points

The "Arguments" listed for each hook are the keys of that hook's *context*. See
[Hook Signatures](#hook-signatures) for how they reach your function, and
[Blocking an Action (Veto)](#blocking-an-action-veto) for how `pre_*` hooks can block.

### Command Hooks
- `pre_command` - Called before a command is executed
  - Arguments: `cmd_name` (canonical name, dashes as underscores, no leading `/`), `args`, `io`
  - Can return: `{"args": new_args}` to modify command arguments
  - Can veto: yes
  
- `post_command` - Called after a command is executed
  - Arguments: `cmd_name`, `args`, `result`, `io`

### Message/LLM Hooks
- `pre_send` - Called before each message is sent to the LLM (the user's message and
  any automatic follow-up "reflection" messages), in terminal, async and GUI modes
  - Arguments: `message` (str), `coder`
  - Can return: `{"message": new_message}` to modify the message
  - Can veto: yes
  
- `post_send` - Called after receiving a response from the LLM
  - Arguments: `message`, `response`, `coder`

### Edit Hooks
- `pre_edit` - Called before applying edits to files
  - Arguments: `edits`, `coder`
  - Can return: `{"edits": new_edits}` to modify the edits
  - Can veto: yes (no file is changed)
  
- `post_edit` - Called after applying edits to files
  - Arguments: `edited_files`, `coder`

### Summarization Hooks
- `pre_summarize` - Called before chat history summarization
  - Arguments: `messages`, `coder`
  - Can veto: yes (the history is left unsummarized)
  
- `post_summarize` - Called after chat history summarization
  - Arguments: `original_messages`, `summary`, `coder`

### Lifecycle Hooks
- `on_init` - Called when Aider initializes
  - Arguments: `args`, `io`
  
- `on_exit` - Called when Aider is about to exit
  - Arguments: `coder`

## Hook Signatures

The dispatcher inspects each callback's signature once, when it is registered, and
supports two styles:

```python
# 1. Context style: a single parameter (any name), or a first parameter named
#    `context`/`ctx`. Receives the whole context as one dict.
def my_hook(context):
    print(context["cmd_name"])

# 2. Keyword style: anything else. The context is expanded as keyword arguments.
def my_hook(cmd_name, args, io, **kwargs):
    print(cmd_name)
```

In keyword style, a callback with `**kwargs` receives every context key; one without
it receives only the keys it names (e.g. `def my_hook(coder)`). Always adding
`**kwargs` is recommended so new context keys never break your hook.

If a keyword-style callback requires a name the hook point does not provide (for
example `messages` on `pre_send`, which provides `message`), the hook is skipped and a
warning naming the available keys is logged once per hook (and shown via the IO).
Callables whose signature is `(*args, **kwargs)` or cannot be inspected get the dict.

## Blocking an Action (Veto)

Hooks on `pre_command`, `pre_send`, `pre_edit` and `pre_summarize` (only these) can
block the pending action, either by returning a dict or by raising `HookVeto`:

```python
from aider.hooks import HookVeto

def no_shell(cmd_name, **kwargs):
    if cmd_name == "run":
        return {"block": True, "reason": "shell commands are disabled"}

def freeze_edits(edits, **kwargs):
    raise HookVeto("code freeze in effect")
```

- `blockReason` is accepted as an alias for `reason` (matching OpenClaw's
  `{block, blockReason}` convention).
- On a veto, remaining hooks for that event are not run, the action is skipped
  (command not executed / message not sent / no edits applied / no summarization) and
  the reason is shown to the user. The matching `post_*` hooks do not fire.
- `HooksManager.execute()` reports it as `result["blocked"]`, `result["block_reason"]`
  and `result["blocked_by"]`.
- At any other hook point `{"block": ...}` is just data and `HookVeto` is treated like
  any other hook exception.
- Any *other* exception in a hook is still logged and swallowed; it never blocks.

Not covered by the veto: `aider --apply FILE` calls the same edit path so `pre_edit`
vetoes apply there too, but edits made by tools/agents that write files without
going through `apply_updates()` (e.g. tool-calling coders, `/undo`, git operations)
do not pass through `pre_edit`.

## Bundled Hook: OpenClaw Governance (stop flag + budget)

`aider/hooks/openclaw_governance_hook.py` makes aider honour the stop flag and budget
file shared by the OpenClaw skills. It is **opt-in**: it only runs when loaded via
`--hooks-dir` (copy the file into your hooks directory, or use
`--hooks-dir <path-to>/aider/hooks`, which also loads the other bundled hooks).

With `ROOT` = `$OPENCLAW_ROOT_HOME` (default `~/.openclaw`):

| File | Override | Effect while present |
|------|----------|----------------------|
| `$ROOT/skills/enforce-safety/state/kill/GLOBAL.flag` | `OPENCLAW_STOP_FLAG` | Vetoes `pre_send`, `pre_edit` and `pre_command`. The file's existence alone means stop; a JSON `reason`/`ts` inside is shown if present. |
| `$ROOT/skills/model-router/.budget_info` (`spent:limit:percent:use_or`) | `OPENCLAW_BUDGET_FILE` | When `percent >= 100`, vetoes `pre_send` unless `AIDER_IGNORE_BUDGET=1`. |

While the stop flag exists, all slash commands are blocked except a small allowlist of
local, harmless ones (`/help`, `/exit`, `/quit`, `/ls`, `/tokens`, `/cost`,
`/settings`, `/config`, `/shortcuts`, `/welcome`, `/clear`, `/reset`, `/drop`,
`/diff`). Shell commands (`/run`, `!cmd`, `/test`, `/lint`, `/git`) could be singled
out by name, but many other commands also start LLM calls, agents or subprocesses, so
the hook deliberately blocks everything not on the allowlist. Missing files (and a
malformed budget file) are a no-op.

## Creating Hook Files

Hook files are Python files that define a `register_hooks` function. Here's a basic example:

```python
def register_hooks(hooks_manager):
    """Register hooks with the manager."""
    hooks_manager.register("pre_command", my_pre_command_hook)
    hooks_manager.register("post_edit", my_post_edit_hook)

def my_pre_command_hook(cmd_name, args, io, **kwargs):
    """Called before each command."""
    io.tool_output(f"Executing command: {cmd_name}")
    return None

def my_post_edit_hook(edited_files, coder, **kwargs):
    """Called after files are edited."""
    if coder.io and edited_files:
        coder.io.tool_output(f"Edited: {', '.join(edited_files)}")
```

## Usage Examples

### Example 1: Command Logging

Create `~/.aider/hooks/command_logger.py`:

```python
import datetime
from pathlib import Path

def register_hooks(hooks_manager):
    hooks_manager.register("pre_command", log_command)

def log_command(cmd_name, args, io, **kwargs):
    log_dir = Path.home() / ".aider" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    
    with open(log_dir / "commands.log", "a") as f:
        timestamp = datetime.datetime.now().isoformat()
        f.write(f"{timestamp} - {cmd_name}: {args}\n")
```

Run Aider with:
```bash
aider --hooks-dir ~/.aider/hooks/
```

### Example 2: Auto-format Edits

Create `~/.aider/hooks/auto_format.py`:

```python
def register_hooks(hooks_manager):
    hooks_manager.register("pre_edit", format_edits)

def format_edits(edits, coder, **kwargs):
    formatted = []
    for path, original, updated in edits:
        if path and path.endswith(".py"):
            # Strip trailing whitespace
            updated = "\n".join(line.rstrip() for line in updated.split("\n"))
        formatted.append((path, original, updated))
    return {"edits": formatted}
```

### Example 3: Message Monitoring

Create `~/.aider/hooks/message_monitor.py`:

```python
def register_hooks(hooks_manager):
    hooks_manager.register("pre_send", monitor_send)
    hooks_manager.register("post_send", monitor_receive)

def monitor_send(message, coder, **kwargs):
    if coder.io:
        coder.io.tool_output(f"Sending {len(message)} chars to LLM")
    return None

def monitor_receive(message, response, coder, **kwargs):
    if coder.io and response:
        coder.io.tool_output(f"Received {len(response)} chars from LLM")
```

## API Reference

### HooksManager

The `HooksManager` class manages hook registration and execution.

#### Methods

- `register(hook_name, callback)` - Register a callback for a hook
- `unregister(hook_name, callback)` - Unregister a callback
- `execute(hook_name, *args, **kwargs)` - Execute all callbacks for a hook
- `load_hooks_from_file(file_path)` - Load hooks from a Python file
- `load_hooks_from_directory(dir_path)` - Load all hooks from a directory
- `is_hook_enabled(hook_name)` - Check if a hook has registered callbacks

#### Properties

- `loaded_modules` - List of loaded hook module paths
- `verbose` - Enable verbose logging of hook operations

### Error Handling

Hooks are executed in a try-except block to prevent hook failures from crashing Aider:

- If a hook raises an exception, it's logged (logger `aider.hooks_manager`, warning level)
- Other hooks continue to execute
- Aider's normal operation continues
- A signature mismatch is reported once per hook as a warning (see [Hook Signatures](#hook-signatures))
- The only way a hook stops an action is an explicit veto from a `pre_*` hook
  (see [Blocking an Action (Veto)](#blocking-an-action-veto))

To debug hooks, run Aider with `-v` or `--verbose` flag.

## Best Practices

1. **Keep hooks lightweight** - Hooks should execute quickly to avoid slowing down Aider
2. **Handle errors gracefully** - Use try-except blocks in your hooks
3. **Respect the return contract** - Only return data when the hook supports it
4. **Use verbose mode for debugging** - Enable `--verbose` to see hook execution logs
5. **Organize hooks by functionality** - Create separate files for different purposes

## File Locations

- **Unified hooks**: `aider/hooks_manager.py` (since v2.1.0)
- **Configuration**: `aider/hooks_config.py` - parser/validator for `.aider-hooks.yml`
  (**not wired**: nothing loads it at startup or registers hooks from it yet)
- **Legacy compatibility**: `aider/hooks.py` (shim)
- **Bootstrap**: `aider/hooks_bootstrap.py` (since v2.1.0)
- **Example hooks**: `aider/hooks_example.py`

### Hook Implementations (`aider/hooks/`)

None of these are enabled automatically; load them with `--hooks-dir`.

- **`aider/hooks/__init__.py`** - Package exports (same API as `aider.hooks`)
- **`aider/hooks/cli_agent_hook.py`** - Adds the `/cli` command; its `pre_send` hook only
  records a hint when the model name starts with `cli:`
- **`aider/hooks/gateway_tier_hook.py`** - Recommends a gateway tier (`@speed`/`@intel`) from
  message complexity. Advisory only: it does not switch the model
- **`aider/hooks/openclaw_governance_hook.py`** - Stop flag / budget enforcement (see above)

### Not Wired Yet

- **`.aider-hooks.yml`**: `aider/hooks_config.py` can parse and validate it, but aider
  never loads it. Use hook files with `--hooks-dir`.
- **Hooks declared in a skill's `SKILL.md` metadata** (`metadata.hooks`):
  `HooksManager.register_skill_hooks(skill_name)` exists (and passes the context to the
  skill script as JSON in `HOOK_CONTEXT`), but nothing calls it at startup, so such
  hooks only run if your own hook file calls it from `register_hooks`.

### Integration Points

- **CLI arguments**: `aider/args.py`
- **Command integration**: `aider/commands.py` (via runtime)
- **Coder integration**: `aider/coders/base_coder.py` (via runtime)
- **Initialization**: `aider/main.py` (creates runtime)

## Compatibility

The hooks system is designed to be:
- **Non-breaking** - Aider works normally without any hooks
- **Optional** - Hooks are only loaded when explicitly requested
- **Safe** - Hook failures don't crash Aider
- **Flexible** - Multiple hooks can be registered for the same hook point
