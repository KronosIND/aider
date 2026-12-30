"""Tests for OpenClawBridge SKILL.md metadata parsing and script resolution."""

from pathlib import Path

import pytest

from aider.openclaw_bridge import OpenClawBridge

JSON_STYLE = """---
name: comfyui
description: Generate images. Triggers on requests like "generate an image".
metadata:
  {
    "openclaw":
      {
        "emoji": "🖼️",
        "requires": { "bins": ["python3"] }
      }
  }
---

# ComfyUI
"""

INLINE_JSON = """---
name: demo
description: Demo skill
metadata: {"openclaw": {"emoji": "🧪", "requires": {"bins": ["jq"]}, "install": [{"id": "brew"}]}}
---
body
"""

YAML_STYLE = """---
name: skill-metadata
description: Query skill quality scores.
metadata:
  openclaw:
    emoji: 📊
    requires:
      bins: [python3, jq]
    install: []
---
body
"""

# The description has an unquoted ": " so the frontmatter is not valid YAML.
INVALID_YAML_JSON_METADATA = """---
name: odd
description: Use for: things, and "other" things
metadata: {"openclaw": {"requires": {"bins": ["curl"]}}}
---
body
"""


@pytest.fixture
def bridge(tmp_path):
    return OpenClawBridge(skills_paths=[tmp_path])


def test_multiline_json_metadata(bridge):
    meta = bridge._parse_skill_md(JSON_STYLE, "comfyui")
    assert meta.requires == {"bins": ["python3"]}
    assert meta.emoji == "🖼️"
    assert "openclaw" in meta.raw_metadata


def test_inline_json_metadata(bridge):
    meta = bridge._parse_skill_md(INLINE_JSON, "demo")
    assert meta.requires == {"bins": ["jq"]}
    assert meta.install == [{"id": "brew"}]
    assert meta.emoji == "🧪"


def test_yaml_mapping_metadata(bridge):
    meta = bridge._parse_skill_md(YAML_STYLE, "skill-metadata")
    assert meta.requires == {"bins": ["python3", "jq"]}
    assert meta.install == []
    assert meta.emoji == "📊"


def test_json_metadata_when_frontmatter_is_not_valid_yaml(bridge):
    meta = bridge._parse_skill_md(INVALID_YAML_JSON_METADATA, "odd")
    assert meta.requires == {"bins": ["curl"]}


def test_no_metadata(bridge):
    meta = bridge._parse_skill_md("---\nname: plain\ndescription: Plain\n---\nbody\n", "plain")
    assert meta.requires == {}
    assert meta.raw_metadata == {}


def _skill(tmp_path: Path, name: str, scripts) -> Path:
    scripts_dir = tmp_path / name / "scripts"
    scripts_dir.mkdir(parents=True)
    for script in scripts:
        (scripts_dir / script).write_text("#!/bin/sh\n")
    return tmp_path / name


def _find(bridge, skill_path, action):
    found = bridge._find_script(skill_path, skill_path.name, action)
    return found.name if found else None


def test_exact_action_name_wins(bridge, tmp_path):
    path = _skill(tmp_path, "comfyui", ["status.py", "comfyui_status.py", "comfyui.py"])
    assert _find(bridge, path, "status") == "status.py"


def test_skill_action_name(bridge, tmp_path):
    path = _skill(tmp_path, "comfyui", ["comfyui_status.sh", "comfyui.py", "run.py"])
    assert _find(bridge, path, "status") == "comfyui_status.sh"


def test_unique_suffix_match(bridge, tmp_path):
    # Layout of the real comfyui skill: `/skill run comfyui status`
    path = _skill(tmp_path, "comfyui", ["comfy_status.py", "txt2img.py", "run_workflow.py"])
    assert _find(bridge, path, "status") == "comfy_status.py"
    assert _find(bridge, path, "txt2img") == "txt2img.py"


def test_ambiguous_suffix_match_is_ignored(bridge, tmp_path):
    path = _skill(tmp_path, "svc", ["a_status.py", "b_status.py", "run.sh"])
    assert _find(bridge, path, "status") == "run.sh"


def test_dashed_action(bridge, tmp_path):
    path = _skill(tmp_path, "github", ["pr_list.py"])
    assert _find(bridge, path, "pr-list") == "pr_list.py"


def test_fallbacks_and_missing(bridge, tmp_path):
    path = _skill(tmp_path, "tool", ["tool.py"])
    assert _find(bridge, path, "anything") == "tool.py"
    empty = _skill(tmp_path, "empty", [])
    assert _find(bridge, empty, "status") is None
    assert _find(bridge, path, "../evil") is None
