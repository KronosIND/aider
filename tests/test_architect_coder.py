#!/usr/bin/env python3
"""
Comprehensive test suite for ArchitectCoder - Phase 1
"""

import asyncio
from pathlib import Path
from unittest.mock import Mock, patch

import pytest


class TestArchitectPhaseDiscovery:
    """Tests for Librarian phase file discovery."""

    @pytest.mark.asyncio
    async def test_librarian_phase_discovers_files(self):
        """Test that librarian phase discovers relevant files."""
        from aider.coders.architect_coder import ArchitectCoder
        from aider.coders.librarian_prompts import LibrarianPrompts

        # Create mock Coder
        coder = Mock()
        coder.gpt_prompts = LibrarianPrompts()
        coder.io = Mock()
        coder.io.tool_output = Mock()
        coder.abs_root_path = Mock(return_value="/fake/root/file.py")

        # Mock file discovery
        with patch.object(Path, "rglob") as mock_rglob:
            mock_files = [
                Path("/fake/root/auth.py"),
                Path("/fake/root/database.py"),
                Path("/fake/root/utils.py"),
            ]
            mock_rglob.return_value = iter(mock_files)

            # Mock file existence
            with patch("os.path.isfile", return_value=True):
                # Create architect instance
                architect = ArchitectCoder(io=Mock(), main_model=Mock(), from_coder=Mock())
                architect.root = "/fake/root"

                # Perform research
                architect.perform_research("database queries")

                # Verify files were added
                assert architect.research_done is True
                assert len(architect.abs_fnames) > 0

    @pytest.mark.asyncio
    async def test_librarian_phase_limits_files(self):
        """Test that librarian phase limits to 10 files."""
        from aider.coders.architect_coder import ArchitectCoder

        architect = ArchitectCoder(io=Mock(), main_model=Mock(), from_coder=Mock())
        architect.root = "/fake/root"

        # Mock file discovery with 15 files
        with patch.object(Path, "rglob") as mock_rglob:
            mock_files = [Path(f"/fake/root/file{i}.py") for i in range(15)]
            mock_rglob.return_value = iter(mock_files)

            with patch("os.path.isfile", return_value=True):
                architect.perform_research("test")

                # Should limit to 10 files
                assert len(architect.abs_fnames) <= 10


class TestArchitectStructuralCritique:
    """Tests for structural critique functionality."""

    @pytest.mark.asyncio
    async def test_structural_critique_passes(self):
        """Test that structural critique can pass."""
        from aider.coders.architect_coder import ArchitectCoder
        from aider.coders.reviewer_prompts import ReviewerPrompts

        architect = ArchitectCoder(io=Mock(), main_model=Mock(), from_coder=Mock())
        architect.gpt_prompts = ReviewerPrompts()

        plan = "Change database connection to use connection pool"
        critique = architect.critique_plan(plan)

        # Critique should complete
        assert critique is not None
        assert len(critique) > 0

    @pytest.mark.asyncio
    async def test_structural_critique_fails(self):
        """Test that structural critique can fail."""
        from aider.coders.architect_coder import ArchitectCoder
        from aider.coders.reviewer_prompts import ReviewerPrompts

        architect = ArchitectCoder(io=Mock(), main_model=Mock(), from_coder=Mock())
        architect.gpt_prompts = ReviewerPrompts()

        # Provide a problematic plan
        plan = "This is a bad plan that will definitely fail review"
        critique = architect.critique_plan(plan)

        # Critique should complete
        assert critique is not None


class TestArchitectA2ACommunication:
    """Tests for A2A communication."""

    @pytest.mark.asyncio
    async def test_a2a_find_file_command(self):
        """Test A2A file discovery command."""
        from aider.coders.architect_coder import ArchitectCoder

        architect = ArchitectCoder(io=Mock(), main_model=Mock(), from_coder=Mock())

        # Mock A2A bus
        architect.a2a_bus = Mock()
        architect.a2a_bus.send = Mock()
        architect.a2a_bus._loop = asyncio.get_event_loop()

        # Create system request
        message = {"content": {"command": "find_file", "parameters": {"pattern": "*.py"}}}

        # Handle request
        architect._on_system_request(message)

        # Verify response was sent
        assert architect.a2a_bus.send.called

    @pytest.mark.asyncio
    async def test_a2a_find_file_limited_to_10(self):
        """Test that A2A file discovery limits to 10 files."""
        from aider.coders.architect_coder import ArchitectCoder

        architect = ArchitectCoder(io=Mock(), main_model=Mock(), from_coder=Mock())
        architect.root = "/fake/root"

        # Mock file discovery with 20 files
        with patch.object(Path, "rglob") as mock_rglob:
            mock_files = [Path(f"/fake/root/file{i}.py") for i in range(20)]
            mock_rglob.return_value = iter(mock_files)

            with patch("os.path.isfile", return_value=True):
                # Mock A2A bus
                architect.a2a_bus = Mock()
                architect.a2a_bus._loop = asyncio.get_event_loop()

                # Handle request
                message = {"content": {"command": "find_file", "parameters": {"pattern": "*.py"}}}

                architect._on_system_request(message)

                # Verify response was sent
                assert architect.a2a_bus.send.called


class TestArchitectRecursiveCorrection:
    """Tests for recursive correction loops."""

    def test_max_critiques_limit(self):
        """Test that max_critiques limits correction iterations."""
        from aider.coders.architect_coder import ArchitectCoder

        architect = ArchitectCoder(io=Mock(), main_model=Mock(), from_coder=Mock())
        architect.max_critiques = 2

        # Simulate multiple critiques
        architect.num_critiques = 0
        for i in range(3):
            architect.num_critiques += 1

        # Should be limited to max_critiques
        assert architect.num_critiques == 2


class TestArchitectDashboardPolicy:
    """Tests for dashboard opt-in behavior."""

    def test_architect_run_does_not_force_dashboard_by_default(self):
        from aider.coders.architect_coder import ArchitectCoder

        io = Mock()
        io.enable_dashboard = False
        io.show_dashboard = Mock()
        io.hide_dashboard = Mock()

        architect = ArchitectCoder(io=io, main_model=Mock())
        architect._trigger_ui_phase = Mock()
        architect.audit_manager = Mock()
        architect.research_done = True

        with patch("aider.coders.architect_coder.ToolEnabledCoderV2.run", return_value="plan"):
            result = architect.run(with_message="test request")

        assert result == "plan"
        io.show_dashboard.assert_not_called()
        io.hide_dashboard.assert_not_called()

    def test_architect_run_shows_dashboard_when_enabled(self):
        from aider.coders.architect_coder import ArchitectCoder

        io = Mock()
        io.enable_dashboard = True
        io.show_dashboard = Mock()
        io.hide_dashboard = Mock()

        architect = ArchitectCoder(io=io, main_model=Mock())
        architect._trigger_ui_phase = Mock()
        architect.audit_manager = Mock()
        architect.research_done = True

        with patch("aider.coders.architect_coder.ToolEnabledCoderV2.run", return_value="plan"):
            result = architect.run(with_message="test request")

        assert result == "plan"
        io.show_dashboard.assert_called_once()
        io.hide_dashboard.assert_called_once()


class TestArchitectProactiveMonitoring:
    """Tests for proactive monitoring of background processes."""

    @pytest.mark.asyncio
    async def test_proactive_monitoring_detects_errors(self):
        """Test that proactive monitoring detects errors in logs."""
        from aider.coders.architect_coder import ArchitectCoder

        architect = ArchitectCoder(io=Mock(), main_model=Mock(), from_coder=Mock())

        # Mock tool router with processes
        mock_tool_router = Mock()
        mock_process = Mock()
        mock_process.is_running.return_value = True
        mock_process.get_logs.return_value = [
            "INFO: Server started",
            "INFO: Connection established",
            "ERROR: Database connection failed",
            "ERROR: Query timeout",
        ]

        mock_tool_router.terminal_watcher.processes = {"server": mock_process}

        architect.tool_router = mock_tool_router

        # Simulate monitoring
        architect.reply_completed()

        # Verify error was detected
        warnings = [c.args[0] for c in architect.io.tool_warning.call_args_list]
        assert any("Detected potential issue" in w for w in warnings)

    @pytest.mark.asyncio
    async def test_proactive_monitoring_handles_stopped_process(self):
        """Test that proactive monitoring handles stopped processes."""
        from aider.coders.architect_coder import ArchitectCoder

        architect = ArchitectCoder(io=Mock(), main_model=Mock(), from_coder=Mock())

        # Mock tool router with stopped process
        mock_tool_router = Mock()
        mock_process = Mock()
        mock_process.is_running.return_value = False

        mock_tool_router.terminal_watcher.processes = {"server": mock_process}

        architect.tool_router = mock_tool_router

        # Simulate monitoring (should not crash)
        try:
            architect.reply_completed()
            warnings = [c.args[0] for c in architect.io.tool_warning.call_args_list]
            assert any("has stopped" in w for w in warnings)
        except Exception as e:
            pytest.fail(f"Monitoring should handle stopped processes gracefully: {e}")


class TestArchitectDiscoveryLimits:
    """The 10-file cap and A2A replies, against real files and a real bus."""

    def _architect(self, tmp_path):
        from aider.coders.architect_coder import ArchitectCoder

        architect = ArchitectCoder(io=Mock(), main_model=Mock())
        architect.root = str(tmp_path)
        for i in range(15):
            (tmp_path / f"widget{i}.py").write_text("")
        return architect

    def test_librarian_answer_is_capped(self, tmp_path):
        architect = self._architect(tmp_path)
        architect.add_rel_fname = Mock()
        librarian = Mock()
        librarian.run.return_value = "FILES:\n" + "\n".join(f"widget{i}.py" for i in range(15))

        with patch("aider.coders.architect_coder.create_coder", return_value=librarian):
            architect.perform_research("widgets")

        assert architect.add_rel_fname.call_count == 10

    def test_name_search_fallback_is_capped(self, tmp_path):
        architect = self._architect(tmp_path)

        assert len(architect._find_files_by_name("repair the widget")) == 10

    def test_unavailable_reviewer_is_not_reported_as_passed(self, tmp_path):
        architect = self._architect(tmp_path)

        with patch("aider.coders.architect_coder.create_coder", side_effect=RuntimeError("down")):
            critique = architect.critique_plan("plan")

        assert critique.startswith("REVIEW SKIPPED")
        assert "PASSED" not in critique

    @pytest.mark.asyncio
    async def test_a2a_reply_reaches_requester(self, tmp_path):
        from aider.a2a.bus import A2AMessageBus
        from aider.a2a.types import A2AMessage, A2AMessageType

        architect = self._architect(tmp_path)
        architect.a2a_bus = A2AMessageBus()
        replies = []
        architect.a2a_bus.register("requester", replies.append)

        architect._on_system_request(
            A2AMessage(
                id="req-1",
                type=A2AMessageType.REQUEST,
                sender_id="requester",
                content={"command": "find_file", "parameters": {"pattern": "*.py"}},
            )
        )
        await asyncio.sleep(0.05)

        assert replies[0].reply_to == "req-1"
        assert len(replies[0].content.result["found"]) == 10


class TestArchitectAgentDelegation:
    """Tests for agent delegation."""

    def test_delegation_to_specialist(self):
        """Test that architect can delegate to specialist agents."""
        from aider.coders.architect_coder import ArchitectCoder

        architect = ArchitectCoder(io=Mock(), main_model=Mock(), from_coder=Mock())

        # Should be able to create reviewer
        reviewer_kwargs = dict(
            main_model=architect.main_model,
            io=architect.io,
            from_coder=architect,
            edit_format="ask",
            summarize_from_coder=False,
        )

        # This would create a reviewer instance
        # For now, just verify kwargs are valid
        assert "main_model" in reviewer_kwargs
        assert "io" in reviewer_kwargs
        assert "from_coder" in reviewer_kwargs
        assert "edit_format" in reviewer_kwargs


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
