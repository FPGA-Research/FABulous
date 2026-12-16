"""Check that the high_memory marks still name real reference projects."""

from pathlib import Path

import pytest

from tests.reference_test.reference_projects_test import (
    HIGH_MEMORY_PROJECTS,
    load_reference_projects_config,
)


def test_high_memory_projects_exist_in_the_default_config(
    config_path: Path, projects_dir: Path
) -> None:
    """A renamed project must not lose its high_memory mark unnoticed."""
    if config_path != projects_dir / "reference_projects_config.yaml":
        pytest.skip(f"{config_path} is a custom config")

    names = {project.name for project in load_reference_projects_config(config_path)}
    missing = HIGH_MEMORY_PROJECTS - names
    assert not missing, (
        f"HIGH_MEMORY_PROJECTS names {sorted(missing)}, which {config_path} does "
        "not define. Update HIGH_MEMORY_PROJECTS to match the config."
    )
