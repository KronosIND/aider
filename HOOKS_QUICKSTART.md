# OpenClaw Hooks Quickstart Guide

## Installation

The hooks system is built into Aider. No additional installation is required.

## Enabling Hooks

### 1. Create a Hooks Directory

```bash
mkdir -p ~/.aider/hooks
```

### 2. Start Aider with Hooks Enabled

```bash
# Enable hooks from a directory
aider --hooks-dir ~/.aider/hooks

# Enable OpenClaw skills
aider --enable-skills --skill-path ~/.openclaw/skills

# Both
aider --hooks-dir ~/.aider/hooks --enable-skills
```

### 3. Configuration File (not wired yet)

> **Status**: `.aider-hooks.yml` is parsed and validated by `aider/hooks_config.py`,
> but aider does not load it at startup and nothing registers hooks from it. The YAML
> examples in this guide describe the intended format only; use hook files with
> `--hooks-dir` today.

Intended format, `.aider-hooks.yml` in your project or home directory:

```yaml
enabled: true
verbose: false

hooks:
  post_edit:
    - name: my-formatter
      type: python
      module: ~/.aider/hooks/formatter.py
      function: format_files
      priority: 100
```

## Your First Hook

Create `~/.aider/hooks/my_first_hook.py`:

```python
"""My first Aider hook."""

from datetime import datetime
from pathlib import Path


def register_hooks(hooks_manager):
    """Register hooks with Aider."""
    hooks_manager.register("post_edit", log_edit)
    hooks_manager.register("pre_command", log_command)


def log_edit(edited_files, coder, **kwargs):
    """Log edited files."""
    if not edited_files:
        return
    
    coder.io.tool_output(f"[my_hook] Edited {len(edited_files)} files:")
    for f in edited_files:
        coder.io.tool_output(f"  - {f}")
    
    # Save to log file
    log_dir = Path.home() / ".aider" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    
    with open(log_dir / "edits.log", "a") as fh:
        fh.write(f"{datetime.now().isoformat()}: {list(edited_files)}\n")


def log_command(cmd_name, args, io, **kwargs):
    """Log commands."""
    io.tool_output(f"[my_hook] Executing /{cmd_name} {args}")
```

Run Aider with your hook:

```bash
aider --hooks-dir ~/.aider/hooks
```

### Hook signatures

The context variables in the table below are passed as keyword arguments, so name the
ones you need and add `**kwargs` for the rest (as above). Alternatively take a single
parameter and receive the whole context as a dict:

```python
def log_command(context):
    context["io"].tool_output(f"[my_hook] Executing /{context['cmd_name']}")
```

A hook whose required parameters are not in the context is skipped with a one-time
warning.

### Blocking an action

`pre_command`, `pre_send`, `pre_edit` and `pre_summarize` hooks can veto:

```python
from aider.hooks import HookVeto

def guard(cmd_name, args, **kwargs):
    if cmd_name == "run" and "rm -rf" in args:
        return {"block": True, "reason": "refusing rm -rf"}   # or: raise HookVeto("...")
```

The action is skipped and the reason shown. See `HOOKS_README.md` for details and for
the bundled `openclaw_governance_hook.py` (shared OpenClaw stop flag and budget).

## Available Hook Points

| Hook Point | When Fired | Context Variables |
|------------|------------|-------------------|
| `pre_command` | Before Aider command | `cmd_name`, `args`, `io` |
| `post_command` | After Aider command | `cmd_name`, `args`, `result`, `io` |
| `pre_send` | Before LLM API call | `message`, `coder` |
| `post_send` | After LLM response | `message`, `response`, `coder` |
| `pre_edit` | Before file edits | `edits`, `coder` |
| `post_edit` | After file edits | `edited_files`, `coder` |
| `pre_summarize` | Before history summarization | `messages`, `coder` |
| `post_summarize` | After history summarization | `original_messages`, `summary`, `coder` |
| `on_init` | When Aider starts | `args`, `io` |
| `on_exit` | When Aider exits | `coder` |

`pre_commit` / `post_commit` exist as `HookPoint` values but are not fired by aider and
cannot be registered with `hooks_manager.register()`.

## Using OpenClaw Skills

### List Available Skills

```bash
/skill list
/skill list --verbose
```

### Run a Skill

```bash
/skill run kimi
/skill run github action=pr-list
/skill run comfyui action=status
```

Skill arguments are `key=value` pairs; for OpenClaw skills `action` selects the script
in the skill's `scripts/` directory. Resolution order: `<action>.py|.sh`, `<action>`,
`<skill>_<action>.py|.sh`, the same with dashes as underscores, a single script named
`*_<action>.py|.sh` (e.g. `comfy_status.py` for `action=status`), then
`<skill>.py|.sh`, `<skill>`, `run.py|.sh`, `run`.

### Get Skill Info

```bash
/skill info kimi
```

### Register Skill as Hook (not wired yet)

Neither `.aider-hooks.yml` nor hooks declared in a skill's `SKILL.md` metadata are
registered automatically (see `HOOKS_README.md`, "Not Wired Yet"). Intended format:

```yaml
hooks:
  pre_commit:
    - name: run-tests
      type: skill
      skill: test-runner
      action: quick-test
      timeout: 120
```

## Common Hook Patterns

### Auto-formatter

```python
def register_hooks(hooks_manager):
    hooks_manager.register("post_edit", auto_format)

def auto_format(edited_files, coder, **kwargs):
    import subprocess
    import shutil
    
    for filepath in edited_files:
        if filepath.endswith(".py"):
            # Try ruff first, then black
            for tool in ["ruff", "black"]:
                if shutil.which(tool):
                    subprocess.run([tool, "format", filepath], capture_output=True)
                    break
```

### Conditional Hook

```python
def register_hooks(hooks_manager):
    hooks_manager.register("post_edit", python_linter)

def python_linter(edited_files, coder, **kwargs):
    """Only run on Python files."""
    python_files = [f for f in edited_files if f.endswith(".py")]
    
    if not python_files:
        return
    
    # Run linter...
```

### Modify Behavior

```python
def register_hooks(hooks_manager):
    hooks_manager.register("pre_edit", add_copyright)

def add_copyright(edits, coder, **kwargs):
    """Add copyright header to new files."""
    modified_edits = []
    
    for edit in edits:
        path, original, updated = edit
        
        # If file is new (original is empty), add copyright
        if not original and path.endswith(".py"):
            copyright = "# Copyright 2026\n\n"
            updated = copyright + updated
        
        modified_edits.append((path, original, updated))
    
    # Return modified edits
    return {"edits": modified_edits}
```

## Configuration Options (not wired yet)

These describe the `.aider-hooks.yml` format, which aider does not load yet.

### Hook Configuration

```yaml
hooks:
  post_edit:
    - name: my-hook
      type: python
      module: ./hooks/my_hook.py
      function: my_function
      priority: 100           # Lower = earlier execution
      enabled: true
      timeout: 30             # Seconds
      retry_count: 3          # Retries on failure
      retry_delay: 1.0        # Seconds between retries
      condition: "len(edited_files) > 0"  # Conditional execution
```

### Condition Expressions

```yaml
# Only run for Python files
condition: "any(f.endswith('.py') for f in edited_files)"

# Only run for specific commands
condition: "cmd_name == 'commit'"

# Only run if files were edited
condition: "len(edited_files) > 0"

# Complex condition
condition: "any(f.endswith('.py') for f in edited_files) and len(edited_files) < 10"
```

## Environment Variables

| Variable | Description |
|----------|-------------|
| `OPENCLAW_SKILLS_PATH` | Additional skill search paths |
| `OPENCLAW_ROOT_HOME`, `OPENCLAW_STOP_FLAG`, `OPENCLAW_BUDGET_FILE`, `AIDER_IGNORE_BUDGET` | Used by the opt-in `openclaw_governance_hook.py` |
| `AIDER_HOOKS_ENABLED`, `AIDER_HOOKS_VERBOSE`, `AIDER_HOOKS_CONFIG` | Only read by the `.aider-hooks.yml` loader, which is not wired yet (no effect) |

## Debugging Hooks

### Enable Verbose Mode

```bash
aider --hooks-dir ~/.aider/hooks --verbose
```

### Add Logging

```python
def my_hook(coder, **kwargs):
    coder.io.tool_output(f"[debug] Hook called with: {kwargs}")
    # ... hook logic
```

### Check Hook Execution

```python
def register_hooks(hooks_manager):
    print(f"[debug] Registering hooks with: {hooks_manager}")
    hooks_manager.register("post_edit", my_hook)
```

## Best Practices

1. **Keep hooks fast** - Use timeouts, avoid blocking operations
2. **Handle errors gracefully** - Don't crash Aider if your hook fails
3. **Use conditions** - Only run when needed
4. **Log actions** - Help users understand what's happening
5. **Test thoroughly** - Hooks run automatically, test before enabling

## Examples Repository

See `aider/hooks_example.py` for complete examples including:
- Command logging
- Auto-formatting
- Metrics collection
- Custom skills

## Troubleshooting

### Hook Not Running

1. Check hook is registered: Add print in `register_hooks`
2. Check the signature: parameter names must match the context variables above
   (a mismatch is reported once as a warning)
3. Check the file name: files starting with `_` are not loaded from `--hooks-dir`
4. Check verbose output: Run with `--verbose`

### Skill Not Found

1. Check skill path: `/skill list` should show it
2. Check SKILL.md exists in skill directory
3. Check scripts are executable: `chmod +x scripts/*`
4. Check requirements: `/skill info <skill>`

### Hook Crashes

1. Add try/except around hook logic
2. Log errors to file
3. Use `coder.io.tool_error()` to show errors
4. Set `retry_count` in config for transient failures

## Getting Help

- Reference: `HOOKS_README.md`
- Documentation: `aider/openclaw_conventions.md`
- Design Doc: `OPENCLAW_HOOKS_DESIGN.md` (design notes; not everything is implemented)
- Examples: `aider/hooks_example.py`
