"""Tests for hook signature dispatch, the pre_* veto and the governance hook."""

import json
import logging
from types import SimpleNamespace
from unittest import mock

import pytest

from aider.coders.base_coder_control import BaseCoderControlMixin
from aider.coders.base_coder_edits import BaseCoderEditsMixin
from aider.coders.base_coder_history import BaseCoderHistoryMixin
from aider.commands import Commands
from aider.hooks import HookConfig, HooksManager, HookVeto
from aider.hooks_manager import HookPoint
from aider.openclaw_bridge import SkillMetadata


class FakeIO:
    def __init__(self):
        self.errors = []
        self.warnings = []
        self.outputs = []

    def tool_error(self, msg="", **kwargs):
        self.errors.append(str(msg))

    def tool_warning(self, msg="", **kwargs):
        self.warnings.append(str(msg))

    def tool_output(self, msg="", **kwargs):
        self.outputs.append(str(msg))


@pytest.fixture
def manager():
    return HooksManager(bridge=mock.MagicMock())


# ---------------------------------------------------------------- signatures


def test_context_style_callback_still_gets_dict(manager):
    seen = []
    manager.register("pre_command", lambda context: seen.append(context))
    manager.execute("pre_command", cmd_name="add", args="x", io=None)
    assert seen == [{"cmd_name": "add", "args": "x", "io": None}]


def test_single_parameter_callback_gets_dict_whatever_its_name(manager):
    seen = []

    def hook(data):
        seen.append(data)

    manager.register("pre_command", hook)
    manager.execute("pre_command", cmd_name="add", args="x", io=None)
    assert seen[0]["cmd_name"] == "add"


def test_context_named_first_parameter_gets_dict(manager):
    seen = []

    def hook(context, **kwargs):
        seen.append((context, kwargs))

    manager.register("pre_command", hook)
    manager.execute("pre_command", cmd_name="add", args="x", io=None)
    assert seen == [({"cmd_name": "add", "args": "x", "io": None}, {})]


def test_mock_callback_gets_dict(manager):
    callback = mock.Mock(return_value=None)
    manager.register("pre_command", callback)
    manager.execute("pre_command", cmd_name="add", args="x", io=None)
    callback.assert_called_once_with({"cmd_name": "add", "args": "x", "io": None})


def test_documented_keyword_signature_is_called(manager):
    seen = []

    def hook(cmd_name, args, io, **kwargs):
        seen.append((cmd_name, args, io, kwargs))
        return {"args": "changed"}

    manager.register("pre_command", hook)
    result = manager.execute("pre_command", cmd_name="add", args="x", io="IO")
    assert seen == [("add", "x", "IO", {})]
    assert result["errors"] == []
    assert result["data"] == {"args": "changed"}


def test_keyword_callback_without_var_kwargs_only_gets_accepted_names(manager):
    seen = []

    def hook(coder, message="default"):
        seen.append((coder, message))

    def only_coder(*, coder):
        seen.append(coder)

    manager.register("pre_send", hook)
    manager.register("pre_send", only_coder)
    result = manager.execute("pre_send", message="hi", coder="C", extra=1)
    assert seen == [("C", "hi"), "C"]
    assert result["errors"] == []


def test_signature_mismatch_warns_once_and_does_not_retry(manager, caplog):
    calls = []

    def hook(messages, model=None, **kwargs):  # pre_send provides `message`, not `messages`
        calls.append(1)

    io = FakeIO()
    manager.io = io
    manager.register("pre_send", hook)

    with caplog.at_level(logging.WARNING, logger="aider.hooks_manager"):
        first = manager.execute("pre_send", message="hi", coder=None)
        manager.execute("pre_send", message="hi", coder=None)

    assert calls == []
    assert len(first["errors"]) == 1
    assert "messages" in first["errors"][0]["error"]
    warnings = [r for r in caplog.records if "signature does not match" in r.getMessage()]
    assert len(warnings) == 1
    assert len(io.warnings) == 1


def test_type_error_inside_hook_is_an_ordinary_error(manager, caplog):
    def hook(message, **kwargs):
        raise TypeError("boom inside")

    manager.register("pre_send", hook)
    with caplog.at_level(logging.WARNING, logger="aider.hooks_manager"):
        result = manager.execute("pre_send", message="hi", coder=None)

    assert result["errors"][0]["error"] == "boom inside"
    assert result["blocked"] is False
    assert not [r for r in caplog.records if "signature does not match" in r.getMessage()]


def test_bundled_hooks_work_with_real_pre_send_context(manager):
    from aider.hooks import cli_agent_hook, gateway_tier_hook

    manager.register("pre_send", gateway_tier_hook.on_pre_send)
    manager.register("post_send", gateway_tier_hook.on_post_send)
    manager.register("pre_send", cli_agent_hook.on_pre_send)

    coder = SimpleNamespace(main_model=SimpleNamespace(name="chat"))
    result = manager.execute("pre_send", message="hello", coder=coder)
    assert result["errors"] == []
    assert result["blocked"] is False
    assert result["data"]["tier_analysis"]["recommended_tier"] == "@speed"

    post = manager.execute("post_send", message="hello", response="hi", coder=coder)
    assert post["errors"] == []


# ---------------------------------------------------------------------- veto


@pytest.mark.parametrize("hook_name", ["pre_command", "pre_send", "pre_edit", "pre_summarize"])
def test_block_dict_vetoes_and_stops_later_hooks(manager, hook_name):
    later = mock.Mock(return_value=None)
    manager.register(hook_name, lambda context: {"block": True, "reason": "nope"})
    manager.register(hook_name, later)

    result = manager.execute(hook_name, cmd_name="run")
    assert result["blocked"] is True
    assert result["block_reason"] == "nope"
    assert result["errors"] == []
    assert "block" not in result["data"]
    later.assert_not_called()


def test_block_reason_alias_and_default(manager):
    manager.register("pre_send", lambda context: {"block": True, "blockReason": "oc style"})
    assert manager.execute("pre_send", message="m")["block_reason"] == "oc style"

    other = HooksManager(bridge=mock.MagicMock())
    other.register("pre_send", lambda context: {"block": True})
    result = other.execute("pre_send", message="m")
    assert result["blocked"] is True
    assert "blocked by hook" in result["block_reason"]


def test_hook_veto_exception_blocks(manager):
    def hook(context):
        raise HookVeto("stop it")

    later = mock.Mock(return_value=None)
    manager.register("pre_edit", hook)
    manager.register("pre_edit", later)
    result = manager.execute("pre_edit", edits=[])
    assert result["blocked"] is True
    assert result["block_reason"] == "stop it"
    later.assert_not_called()


def test_veto_is_ignored_outside_pre_events(manager):
    def raiser(context):
        raise HookVeto("too late")

    later = mock.Mock(return_value=None)
    manager.register("post_command", lambda context: {"block": True, "reason": "x"})
    manager.register("post_command", raiser)
    manager.register("post_command", later)

    result = manager.execute("post_command", cmd_name="run")
    assert result["blocked"] is False
    assert result["data"] == {"block": True, "reason": "x"}  # plain data, as before
    assert result["errors"][0]["error"] == "too late"
    later.assert_called_once()


def test_other_exceptions_are_still_swallowed(manager):
    def hook(context):
        raise RuntimeError("bug")

    later = mock.Mock(return_value={"args": "kept"})
    manager.register("pre_command", hook)
    manager.register("pre_command", later)
    result = manager.execute("pre_command", cmd_name="run")
    assert result["blocked"] is False
    assert result["errors"][0]["error"] == "bug"
    assert result["data"] == {"args": "kept"}


def test_async_execute_honours_veto(manager):
    import asyncio

    async def hook(message, **kwargs):
        return {"block": True, "reason": "async no"}

    manager.register("pre_send", hook)
    result = asyncio.run(manager.execute_async("pre_send", message="m"))
    assert result["blocked"] is True
    assert result["block_reason"] == "async no"


def _register(manager, hook_id, callback, hook_point=HookPoint.PRE_MESSAGE, **config):
    return manager.register_hook(
        name=hook_id, hook_point=hook_point, callback=callback, config=HookConfig(**config)
    )


def _run_both_paths(make_manager):
    """Run pre_send through the sync and the async dispatch on fresh managers."""
    import asyncio

    sync_calls, async_calls = [], []
    sync_result = make_manager(sync_calls).execute("pre_send", message="m", flag=True)
    async_result = asyncio.run(
        make_manager(async_calls).execute_async("pre_send", message="m", flag=True)
    )
    return sync_calls, async_calls, sync_result, async_result


def test_async_dispatch_runs_lowest_priority_number_first_like_sync():
    def make_manager(calls):
        mgr = HooksManager(bridge=mock.MagicMock())
        _register(mgr, "late", lambda context: calls.append("late"), priority=200)
        _register(mgr, "early", lambda context: calls.append("early"), priority=10)
        _register(mgr, "middle", lambda context: calls.append("middle"), priority=100)
        return mgr

    sync_calls, async_calls, _, _ = _run_both_paths(make_manager)
    assert sync_calls == ["early", "middle", "late"]
    assert async_calls == sync_calls


def test_async_dispatch_skips_disabled_conditional_and_unmet_dependency_hooks():
    def make_manager(calls):
        mgr = HooksManager(bridge=mock.MagicMock())
        _register(mgr, "off", lambda context: calls.append("off"), enabled=False)
        _register(
            mgr,
            "cond_false",
            lambda context: calls.append("cond_false"),
            condition='context["message"] == "other"',
        )
        _register(
            mgr, "cond_true", lambda context: calls.append("cond_true"), condition='context["flag"]'
        )
        _register(
            mgr, "orphan", lambda context: calls.append("orphan"), depends_on=["never-ran"]
        )
        _register(mgr, "plain", lambda context: calls.append("plain"), name="plain")
        _register(
            mgr, "dependent", lambda context: calls.append("dependent"), depends_on=["plain"]
        )
        return mgr

    sync_calls, async_calls, sync_result, async_result = _run_both_paths(make_manager)
    assert sync_calls == ["cond_true", "plain", "dependent"]
    assert async_calls == sync_calls
    assert len(async_result["callbacks"]) == len(sync_result["callbacks"]) == 3


def test_async_dispatch_respects_manager_disable(manager):
    import asyncio

    calls = []
    manager.register("pre_send", lambda context: calls.append("ran"))
    manager.disable()
    result = asyncio.run(manager.execute_async("pre_send", message="m"))
    assert calls == []
    assert result["executed"] is False


def test_async_dispatch_awaits_coroutine_and_runs_sync_hook_marked_async(manager):
    import asyncio

    calls = []

    async def coro_hook(context):
        calls.append("coro")
        return {"a": 1}

    _register(manager, "coro", coro_hook, priority=1)
    _register(
        manager, "sync", lambda context: calls.append("sync"), priority=2, async_execution=True
    )
    result = asyncio.run(manager.execute_async("pre_send", message="m"))
    assert calls == ["coro", "sync"]
    assert result["errors"] == []
    assert result["data"] == {"a": 1}


# ------------------------------------------------------------------ trigger


def test_trigger_dispatches_ui_event_with_keyword_context(manager):
    seen = []
    _register(
        manager, "ui", lambda phase, status, **kwargs: seen.append((phase, status)),
        hook_point=HookPoint.UI_PHASE_UPDATE,
    )
    result = manager.trigger(HookPoint.UI_PHASE_UPDATE, phase="Librarian", status="running")
    assert seen == [("Librarian", "running")]
    assert result["executed"] is True
    assert result["errors"] == []


@pytest.mark.parametrize("event", ["pre_command", "PRE_COMMAND", HookPoint.PRE_COMMAND])
def test_trigger_accepts_legacy_names_member_names_and_members(manager, event):
    manager.register("pre_command", lambda context: {"block": True, "reason": "no"})
    result = manager.trigger(event, command="ls")
    assert result["blocked"] is True
    assert result["block_reason"] == "no"


def test_trigger_honours_enabled_flag_and_manager_disable(manager):
    seen = []
    _register(
        manager, "off", lambda context: seen.append("off"),
        hook_point=HookPoint.UI_TOOL_PROGRESS, enabled=False,
    )
    _register(
        manager, "on", lambda context: seen.append("on"), hook_point=HookPoint.UI_TOOL_PROGRESS
    )
    manager.trigger(HookPoint.UI_TOOL_PROGRESS, tool_name="t", message="m", progress=None)
    assert seen == ["on"]
    manager.disable()
    assert manager.trigger(HookPoint.UI_TOOL_PROGRESS, tool_name="t")["executed"] is False
    assert seen == ["on"]


def test_trigger_rejects_unknown_event(manager):
    with pytest.raises(ValueError, match="Unknown hook event"):
        manager.trigger("no_such_event", x=1)


def test_every_hook_point_is_reachable_by_name(manager):
    for hook_point in HookPoint:
        seen = []
        _register(manager, f"probe-{hook_point.name}", seen.append, hook_point=hook_point)
        assert manager.execute(hook_point.name.lower(), probe=True)["executed"] is True
        assert seen == [{"probe": True}]
    assert manager.execute("no_such_event")["executed"] is False
    assert manager.register("no_such_event", lambda context: None) is False


def test_legacy_hooks_mapping_lists_callbacks_by_legacy_name(manager):
    def callback(context):
        return None

    assert set(manager.hooks) >= {"pre_command", "post_command", "pre_send", "on_init", "on_exit"}
    assert manager.hooks["pre_send"] == []
    manager.register("pre_send", callback)
    assert manager.hooks["pre_send"] == [callback]
    assert manager.hooks["pre_command"] == []


def test_ui_trigger_call_sites_reach_registered_hooks(manager):
    from aider.agents.executor import AgentExecutor
    from aider.coders.architect_coder import ArchitectCoder
    from aider.tools_v2.router import ToolRouterV2

    seen = []
    for hook_point in (
        HookPoint.UI_PHASE_UPDATE,
        HookPoint.UI_AGENT_HEARTBEAT,
        HookPoint.UI_TOOL_PROGRESS,
    ):
        _register(
            manager,
            hook_point.name,
            lambda context, _name=hook_point.name: seen.append((_name, context)),
            hook_point=hook_point,
        )

    coder = SimpleNamespace(hooks_manager=manager)
    ArchitectCoder._trigger_ui_phase(coder, "Librarian")
    assert seen[-1] == (
        "UI_PHASE_UPDATE",
        {"phase": "Librarian", "status": "running", "coder": coder},
    )

    executor = SimpleNamespace(io=SimpleNamespace(hooks_manager=manager))
    agent = SimpleNamespace(id="a1", status=SimpleNamespace(name="RUNNING"), task="do it")
    AgentExecutor._trigger_ui_agent(executor, agent)
    assert seen[-1] == (
        "UI_AGENT_HEARTBEAT",
        {"agent_id": "a1", "status": "RUNNING", "task": "do it"},
    )

    # A manager exposing only trigger() (the router's fallback branch)
    trigger_only = SimpleNamespace(trigger=manager.trigger)
    router = SimpleNamespace(_get_hooks_manager=lambda: trigger_only)
    ToolRouterV2._trigger_ui_tool(router, "grep", "searching", 0.5)
    assert seen[-1] == (
        "UI_TOOL_PROGRESS",
        {"tool_name": "grep", "message": "searching", "progress": 0.5},
    )


# ---------------------------------------------------------------- call sites


def _blocking_manager(hook_name, reason="because"):
    mgr = HooksManager(bridge=mock.MagicMock())
    mgr.register(hook_name, lambda context: {"block": True, "reason": reason})
    return mgr


def test_do_run_skips_vetoed_command():
    io = FakeIO()
    commands = Commands(io, SimpleNamespace(hooks_manager=_blocking_manager("pre_command")))
    commands.cmd_fake = mock.Mock()
    post = mock.Mock()
    commands._get_hooks_manager().register("post_command", post)

    assert commands.do_run("fake", "args") is None
    commands.cmd_fake.assert_not_called()
    post.assert_not_called()
    assert any("blocked by hook: because" in e for e in io.errors)


def test_do_run_runs_command_without_veto():
    io = FakeIO()
    mgr = HooksManager(bridge=mock.MagicMock())
    seen = []

    def hook(cmd_name, args, io, **kwargs):
        seen.append(cmd_name)

    mgr.register("pre_command", hook)
    commands = Commands(io, SimpleNamespace(hooks_manager=mgr))
    commands.cmd_fake = mock.Mock(return_value="ran")
    assert commands.do_run("fake", "args") == "ran"
    assert seen == ["fake"]


class _SendStub(BaseCoderControlMixin):
    def __init__(self, hooks):
        self.io = FakeIO()
        self.io.user_input = lambda *a, **k: None
        self._hooks = hooks
        self.sent = []
        self.done_messages = []
        self.reflected_message = None
        self.partial_response_content = "response"
        self.num_reflections = 0
        self.max_reflections = 3

    def _get_hooks_manager(self):
        return self._hooks

    def init_before_message(self):
        pass

    def send_message(self, message):
        self.sent.append(message)
        yield "chunk"


def test_run_one_skips_vetoed_send():
    coder = _SendStub(_blocking_manager("pre_send", "budget"))
    coder.run_one("hello", preproc=False)
    assert coder.sent == []
    assert any("blocked by hook: budget" in e for e in coder.io.errors)


def test_run_stream_skips_vetoed_send():
    coder = _SendStub(_blocking_manager("pre_send", "budget"))
    assert list(coder.run_stream("hello")) == []
    assert coder.sent == []


def test_run_one_fires_pre_and_post_send_and_applies_message_rewrite():
    mgr = HooksManager(bridge=mock.MagicMock())
    post = []

    def pre(message, coder, **kwargs):
        return {"message": message.upper()}

    def post_hook(message, response, coder, **kwargs):
        post.append((message, response))

    mgr.register("pre_send", pre)
    mgr.register("post_send", post_hook)
    coder = _SendStub(mgr)
    coder.run_one("hello", preproc=False)
    assert coder.sent == ["HELLO"]
    assert post == [("HELLO", "response")]


class _EditStub(BaseCoderEditsMixin):
    def __init__(self, hooks):
        self.io = FakeIO()
        self._hooks = hooks
        self.applied = []
        self.dry_run = False

    def _get_hooks_manager(self):
        return self._hooks

    def get_edits(self):
        return [("a.py", "old", "new")]

    def apply_edits_dry_run(self, edits):
        return edits

    def prepare_to_edit(self, edits):
        return edits

    def apply_edits(self, edits):
        self.applied.extend(edits)


def test_apply_updates_skips_vetoed_edits():
    coder = _EditStub(_blocking_manager("pre_edit", "frozen"))
    post = mock.Mock()
    coder._hooks.register("post_edit", post)
    assert coder.apply_updates() == set()
    assert coder.applied == []
    post.assert_not_called()
    assert any("frozen" in e for e in coder.io.errors)


def test_apply_updates_applies_without_veto():
    coder = _EditStub(HooksManager(bridge=mock.MagicMock()))
    coder.apply_updates()
    assert coder.applied == [("a.py", "old", "new")]


class _SummarizeStub(BaseCoderHistoryMixin):
    def __init__(self, hooks):
        self.io = FakeIO()
        self._hooks = hooks
        self.verbose = False
        self.done_messages = [{"role": "user", "content": "x"}]
        self.summarizer = SimpleNamespace(
            too_big=lambda messages: True, summarize=lambda messages: [{"role": "user"}]
        )
        self.summarizer_thread = None
        self.summarizing_messages = None
        self.summarized_done_messages = []

    def _get_hooks_manager(self):
        return self._hooks


def test_summarize_start_skips_when_vetoed():
    coder = _SummarizeStub(_blocking_manager("pre_summarize", "hold"))
    coder.summarize_start()
    assert coder.summarizer_thread is None
    assert any("hold" in w for w in coder.io.warnings)
    coder.summarize_end()  # still safe with no thread


def test_summarize_start_runs_without_veto():
    coder = _SummarizeStub(HooksManager(bridge=mock.MagicMock()))
    coder.summarize_start()
    assert coder.summarizer_thread is not None
    coder.summarize_end()
    assert coder.done_messages == [{"role": "user"}]


# ----------------------------------------------------------- governance hook


@pytest.fixture
def governance(tmp_path, monkeypatch):
    from aider.hooks import openclaw_governance_hook as hook

    for var in ("OPENCLAW_STOP_FLAG", "OPENCLAW_BUDGET_FILE", "AIDER_IGNORE_BUDGET"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("OPENCLAW_ROOT_HOME", str(tmp_path))

    mgr = HooksManager(bridge=mock.MagicMock())
    hook.register_hooks(mgr)
    flag = tmp_path / "skills" / "enforce-safety" / "state" / "kill" / "GLOBAL.flag"
    budget = tmp_path / "skills" / "model-router" / ".budget_info"
    flag.parent.mkdir(parents=True)
    budget.parent.mkdir(parents=True)
    return SimpleNamespace(manager=mgr, flag=flag, budget=budget, module=hook)


def test_governance_is_noop_without_files(governance):
    mgr = governance.manager
    for name, ctx in [
        ("pre_send", dict(message="m", coder=None)),
        ("pre_edit", dict(edits=[], coder=None)),
        ("pre_command", dict(cmd_name="run", args="ls", io=None)),
    ]:
        result = mgr.execute(name, **ctx)
        assert result["blocked"] is False
        assert result["errors"] == []


def test_governance_stop_flag_blocks(governance):
    governance.flag.write_text(json.dumps({"ts": "2026-01-01T00:00:00Z", "reason": "drill"}))
    mgr = governance.manager

    send = mgr.execute("pre_send", message="m", coder=None)
    assert send["blocked"] is True
    assert "drill" in send["block_reason"]
    assert "2026-01-01T00:00:00Z" in send["block_reason"]

    assert mgr.execute("pre_edit", edits=[], coder=None)["blocked"] is True
    for cmd in ("run", "test", "git", "code", "add"):
        assert mgr.execute("pre_command", cmd_name=cmd, args="", io=None)["blocked"] is True
    for cmd in ("help", "exit", "quit", "tokens"):
        assert mgr.execute("pre_command", cmd_name=cmd, args="", io=None)["blocked"] is False


def test_governance_stop_flag_existence_alone_is_enough(governance):
    governance.flag.write_text("not json")
    assert governance.manager.execute("pre_send", message="m", coder=None)["blocked"] is True


def test_governance_stop_flag_env_override(governance, tmp_path, monkeypatch):
    custom = tmp_path / "custom.flag"
    custom.write_text("{}")
    monkeypatch.setenv("OPENCLAW_STOP_FLAG", str(custom))
    assert governance.manager.execute("pre_edit", edits=[], coder=None)["blocked"] is True


def test_governance_budget(governance, monkeypatch):
    mgr = governance.manager

    governance.budget.write_text("4.50:10.00:45:true\n")
    assert mgr.execute("pre_send", message="m", coder=None)["blocked"] is False

    governance.budget.write_text("10.25:10.00:102:false\n")
    send = mgr.execute("pre_send", message="m", coder=None)
    assert send["blocked"] is True
    assert "budget" in send["block_reason"].lower()
    assert "AIDER_IGNORE_BUDGET" in send["block_reason"]
    # budget only gates sending
    assert mgr.execute("pre_edit", edits=[], coder=None)["blocked"] is False
    assert mgr.execute("pre_command", cmd_name="run", args="", io=None)["blocked"] is False

    monkeypatch.setenv("AIDER_IGNORE_BUDGET", "1")
    assert mgr.execute("pre_send", message="m", coder=None)["blocked"] is False


def test_governance_malformed_budget_is_noop(governance):
    governance.budget.write_text("garbage")
    assert governance.manager.execute("pre_send", message="m", coder=None)["blocked"] is False
    governance.budget.write_text("a:b:c:d")
    assert governance.manager.execute("pre_send", message="m", coder=None)["blocked"] is False


def test_governance_hook_loads_via_hooks_dir(tmp_path, monkeypatch):
    from aider.hooks import openclaw_governance_hook as hook

    hooks_dir = tmp_path / "hooks"
    hooks_dir.mkdir()
    (hooks_dir / "openclaw_governance_hook.py").write_text(
        open(hook.__file__, encoding="utf-8").read()
    )
    flag = tmp_path / "GLOBAL.flag"
    flag.write_text("{}")
    monkeypatch.setenv("OPENCLAW_STOP_FLAG", str(flag))

    mgr = HooksManager(bridge=mock.MagicMock())
    assert mgr.execute("pre_send", message="m")["blocked"] is False  # not auto-enabled
    assert mgr.load_hooks_from_directory(str(hooks_dir)) == 1
    assert mgr.execute("pre_send", message="m")["blocked"] is True


# --------------------------------------------------------------- skill hooks


def test_register_skill_hooks_passes_context_as_json():
    bridge = mock.MagicMock()
    bridge.load_skill_metadata.return_value = SkillMetadata(
        name="demo",
        description="d",
        raw_metadata={"hooks": [{"hook_point": "POST_EDIT", "action": "fmt", "name": "fmt"}]},
    )
    mgr = HooksManager(bridge=bridge)
    hooks = mgr.register_skill_hooks("demo")
    assert [h.hook_point for h in hooks] == [HookPoint.POST_EDIT]

    mgr.execute("post_edit", edited_files=["a.py"], coder=object())
    _, kwargs = bridge.execute_skill.call_args
    context = json.loads(kwargs["env_vars"]["HOOK_CONTEXT"])
    assert context["edited_files"] == ["a.py"]
    assert isinstance(context["coder"], str)
