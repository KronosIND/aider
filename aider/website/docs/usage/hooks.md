---
parent: Usage
title: Hooks
nav_order: 110
---

# Hooks

Hooks let you run your own Python code at points in aider's lifecycle: to log what
happens, to change a command, message or set of edits, or to block one before it
happens. Hooks are opt-in; aider runs none unless you load them.

## Loading hooks

Put one or more Python files in a directory and point aider at it:

```bash
aider --hooks-dir ~/.aider/hooks/
```

You can also set `AIDER_HOOKS_DIR`, or `hooks-dir:` in `.aider.conf.yml`. No
directory is loaded by default, including `~/.aider/hooks/`.

Every `*.py` file in the directory is loaded in alphabetical order, except files
whose name starts with `_`. Each file must define `register_hooks`:

```python
def register_hooks(hooks_manager):
    hooks_manager.register("pre_command", on_pre_command)
    hooks_manager.register("post_edit", on_post_edit)

def on_pre_command(cmd_name, args, io, **kwargs):
    io.tool_output(f"Executing command: {cmd_name}")

def on_post_edit(edited_files, coder, **kwargs):
    coder.io.tool_output(f"Edited: {', '.join(edited_files)}")
```

A file that fails to load is skipped, and the error is only shown with `--verbose`.

`--enable-skills --skill-path PATH` loads a `.py` file, or a directory of them, the
same way.

## Hook points

| Name | When it runs | Context keys | May return | Can block |
|------|--------------|--------------|------------|-----------|
| `pre_command` | Before a slash command (and `!cmd`) | `cmd_name`, `args`, `io` | `{"args": ...}` | yes |
| `post_command` | After a command | `cmd_name`, `args`, `result`, `io` | | no |
| `pre_send` | Before a chat message is sent to the LLM, including automatic follow-ups | `message`, `coder` | `{"message": ...}` | yes |
| `post_send` | After the LLM responds | `message`, `response`, `coder` | | no |
| `pre_edit` | Before edits are applied | `edits`, `coder` | `{"edits": ...}` | yes |
| `post_edit` | After edits are applied | `edited_files`, `coder` | | no |
| `pre_summarize` | Before the chat history is summarized | `messages`, `coder` | | yes |
| `post_summarize` | After the chat history is summarized | `original_messages`, `summary`, `coder` | | no |
| `on_init` | At startup, after hook files are loaded | `args`, `io` | | no |
| `on_exit` | When the chat input ends (e.g. Ctrl-D), but not on `/exit` or `/quit` | `coder` | | no |

`cmd_name` has no leading `/` and uses underscores, for example `read_only`.

User interface events can also be observed by their names: `ui_phase_update`,
`ui_cost_update`, `ui_agent_heartbeat`, `ui_tool_progress` and `ui_policy_check`.

The `HookPoint` enum defines a few more points (`PRE_COMMIT`, `POST_COMMIT`,
`FILE_ADDED`, `MODEL_SWITCH`, `ON_ERROR`, `ON_VALIDATION_FAIL`). Aider does not
trigger them yet, so hooks registered there never run.

## Callback signatures

A callback can take its context in two ways. The signature is inspected when the
hook is registered.

```python
# One dict: a single parameter, or a first parameter named `context` or `ctx`
def my_hook(context):
    print(context["cmd_name"])

# Keywords: anything else
def my_hook(cmd_name, **kwargs):
    print(cmd_name)
```

With keywords, `**kwargs` receives every key; without it you receive only the keys
you name. If your callback requires a name that the hook point does not provide, it
is skipped and you are warned once.

## Blocking an action

Hooks on `pre_command`, `pre_send`, `pre_edit` and `pre_summarize` can block the
pending action, by returning a dict or raising `HookVeto`:

```python
from aider.hooks import HookVeto

def no_shell(cmd_name, **kwargs):
    if cmd_name == "run":
        return {"block": True, "reason": "shell commands are disabled"}

def freeze_edits(context):
    raise HookVeto("code freeze in effect")

def register_hooks(hooks_manager):
    hooks_manager.register("pre_command", no_shell)
    hooks_manager.register("pre_edit", freeze_edits)
```

The action is skipped, the reason is shown, later hooks for that event do not run,
and the matching `post_*` hooks do not fire. `blockReason` is accepted as an alias
for `reason`.

Any other exception raised by a hook is logged and ignored; it never blocks.

A veto is not a security sandbox. Tool-calling coders can write files and run
commands through their own tools, which do not pass through `pre_edit` or
`pre_command`, and a tool coder run directly with a message does not call
`pre_send`. `/undo` and git operations do not pass through `pre_edit` either.

## Changing what happens

```python
def strip_trailing_whitespace(edits, **kwargs):
    cleaned = []
    for path, original, updated in edits:
        if path and path.endswith(".py"):
            updated = "\n".join(line.rstrip() for line in updated.split("\n"))
        cleaned.append((path, original, updated))
    return {"edits": cleaned}

def register_hooks(hooks_manager):
    hooks_manager.register("pre_edit", strip_trailing_whitespace)
```

The shape of `edits` depends on the edit format in use. The example above fits the
search/replace formats.

## Bundled hook: stop flag and budget

`aider/hooks/openclaw_governance_hook.py` makes aider honor the stop flag and budget
file shared with OpenClaw skills. It only runs if you load it: copy it into your
hooks directory, or pass `--hooks-dir <path-to>/aider/hooks`, which also loads the
other bundled hooks.

`ROOT` is `$OPENCLAW_ROOT_HOME`, or `~/.openclaw` if unset.

| File | Override | Effect |
|------|----------|--------|
| `$ROOT/skills/enforce-safety/state/kill/GLOBAL.flag` | `OPENCLAW_STOP_FLAG` | While it exists, blocks `pre_send`, `pre_edit` and `pre_command` |
| `$ROOT/skills/model-router/.budget_info` | `OPENCLAW_BUDGET_FILE` | At 100 percent or more, blocks `pre_send` unless `AIDER_IGNORE_BUDGET=1` |

While the stop flag exists, only local commands such as `/help`, `/exit`, `/ls`,
`/drop` and `/diff` still work.

## Not supported yet

- A `.aider-hooks.yml` file is **not** loaded. `aider/hooks_config.py` can parse
  one, but nothing uses it.
- Hooks declared in a skill's `SKILL.md` metadata are **not** registered
  automatically.

## See also

`HOOKS_README.md` in the repository root has more examples and the `HooksManager`
API. `aider/hooks_example.py` is a commented example hook file.
