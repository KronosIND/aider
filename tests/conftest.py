import sys

import pytest
from prompt_toolkit.application.current import AppSession
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput


@pytest.fixture
def simulated_tty(monkeypatch):
    """Make InputOutput believe stdin is a terminal, so it builds the docked prompt.

    prompt_toolkit is given a pipe for input and a dummy output, so no real
    terminal is needed.
    """
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("AIDER_DOCKED_PROMPT", raising=False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    with create_pipe_input() as pipe_input:
        output = DummyOutput()
        # Patch the class rather than using create_app_session(): unittest's asyncio
        # test cases run in their own context, which would not see a new app session.
        monkeypatch.setattr(AppSession, "input", property(lambda self: pipe_input))
        monkeypatch.setattr(AppSession, "output", property(lambda self: output))
        yield
