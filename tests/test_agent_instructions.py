from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    "agent_file",
    ["CLAUDE.md", ".cursorrules", ".github/copilot-instructions.md"],
)
def test_agent_file_is_symlink_to_agents_md(agent_file: str) -> None:
    path = REPO_ROOT / agent_file
    assert path.is_symlink(), f"{agent_file} must be a symlink to AGENTS.md"
    assert path.resolve() == REPO_ROOT / "AGENTS.md"
