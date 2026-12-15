"""Test module for the FABulous nix-env command."""

import os
import select
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from fabulous.fabulous import NixShell, main


def make_flake_dir(tmp_path: Path) -> Path:
    """Create a temporary directory with a fake flake.nix."""
    flake_dir = tmp_path / "nix_flake"
    flake_dir.mkdir()
    (flake_dir / "flake.nix").write_text("{ }")
    return flake_dir


# ---------------------------------------------------------------------------
# Error paths: nix not installed, flake missing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("has_nix", "has_flake"),
    [
        pytest.param(False, True, id="nix-not-installed"),
        pytest.param(True, False, id="flake-missing"),
    ],
)
def test_nix_env_error_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    has_nix: bool,
    has_flake: bool,
) -> None:
    flake_dir = tmp_path / "flake_dir"
    flake_dir.mkdir()
    if has_flake:
        (flake_dir / "flake.nix").write_text("{ }")

    mocker.patch(
        "shutil.which",
        return_value="/nix/store/fake/bin/nix" if has_nix else None,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["FABulous", "nix-env", "--flake-dir", str(flake_dir)],
    )

    with pytest.raises(SystemExit) as exc_info:
        main()

    assert exc_info.value.code == 1


# ---------------------------------------------------------------------------
# Flake directory auto-discovery
# ---------------------------------------------------------------------------


def test_flake_dir_auto_discovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
) -> None:
    # Simulate packaged nix assets via importlib.resources.files("fabulous_nix")
    resource_dir = tmp_path / "site-packages" / "fabulous_nix"
    resource_dir.mkdir(parents=True)
    (resource_dir / "flake.nix").write_text("{ }")
    mocker.patch("fabulous.fabulous.files", return_value=resource_dir)
    expected_path = str(resource_dir)

    mocker.patch("shutil.which", return_value="/nix/store/fake/bin/nix")
    mock_execvpe = mocker.patch("os.execvpe")
    monkeypatch.setattr(sys, "argv", ["FABulous", "nix-env", "--shell", "bash"])

    with pytest.raises(SystemExit):
        main()

    mock_execvpe.assert_called_once()
    _, nix_argv, _ = mock_execvpe.call_args[0]
    flake_ref = nix_argv[2]
    assert flake_ref == f"path:{expected_path}#nix-env"


# ---------------------------------------------------------------------------
# Shell detection, flake fragment, and execvp structure
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("shell_env", "shell_option", "expected_shell"),
    [
        pytest.param("/bin/bash", None, "bash", id="auto-bash"),
        pytest.param("/usr/bin/fish", None, "fish", id="auto-fish"),
        pytest.param("/bin/zsh", None, "zsh", id="auto-zsh"),
        pytest.param("/bin/tcsh", None, "tcsh", id="auto-tcsh"),
        pytest.param("/bin/csh", None, "csh", id="auto-csh"),
        pytest.param("/bin/zsh", "bash", "bash", id="override-bash"),
        pytest.param("/bin/bash", "fish", "fish", id="override-fish"),
        pytest.param("/bin/bash", "zsh", "zsh", id="override-zsh"),
        pytest.param("/bin/bash", "tcsh", "tcsh", id="override-tcsh"),
        pytest.param("/bin/bash", "FISH", "fish", id="case-insensitive"),
    ],
)
def test_nix_env_shell_and_execvp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    shell_env: str,
    shell_option: str | None,
    expected_shell: str,
) -> None:
    flake_dir = make_flake_dir(tmp_path)
    monkeypatch.delenv("FAB_NIX_SHELL", raising=False)
    monkeypatch.setenv("SHELL", shell_env)
    mocker.patch("shutil.which", return_value="/nix/store/fake/bin/nix")
    mock_execvpe = mocker.patch("os.execvpe")

    argv = ["FABulous", "nix-env", "--flake-dir", str(flake_dir)]
    if shell_option is not None:
        argv += ["--shell", shell_option]
    monkeypatch.setattr(sys, "argv", argv)

    with pytest.raises(SystemExit):
        main()

    mock_execvpe.assert_called_once()
    binary, nix_argv, env_vars = mock_execvpe.call_args[0]

    # Always uses the dedicated nix-env devshell (no --command,
    # shell exec happens inside shellHook to preserve PATH)
    assert binary == "/nix/store/fake/bin/nix"
    assert nix_argv == [
        "nix",
        "develop",
        f"path:{flake_dir.resolve()}#nix-env",
    ]
    # FAB_NIX_SHELL in exec environment tells shellHook which shell to exec into
    assert env_vars.get("FAB_NIX_SHELL") == expected_shell
    # --no-check not passed, so env var should be 0
    assert env_vars.get("FAB_NIX_NO_CHECK") == "0"


@pytest.mark.parametrize(
    ("shell_env", "nix_shell_setting"),
    [
        pytest.param("/usr/bin/ksh", None, id="auto-unsupported"),
        pytest.param("/bin/bash", "ksh", id="setting-unsupported"),
    ],
)
def test_nix_env_unsupported_shell_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    shell_env: str,
    nix_shell_setting: str | None,
) -> None:
    flake_dir = make_flake_dir(tmp_path)
    if nix_shell_setting is None:
        monkeypatch.delenv("FAB_NIX_SHELL", raising=False)
    else:
        monkeypatch.setenv("FAB_NIX_SHELL", nix_shell_setting)
    monkeypatch.setenv("SHELL", shell_env)
    mocker.patch("shutil.which", return_value="/nix/store/fake/bin/nix")
    mock_execvpe = mocker.patch("os.execvpe")
    monkeypatch.setattr(
        sys, "argv", ["FABulous", "nix-env", "--flake-dir", str(flake_dir)]
    )

    with pytest.raises(SystemExit) as exc_info:
        main()

    assert exc_info.value.code != 0
    mock_execvpe.assert_not_called()


# ---------------------------------------------------------------------------
# --no-check flag
# ---------------------------------------------------------------------------


def test_nix_env_no_check_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
) -> None:
    flake_dir = make_flake_dir(tmp_path)
    monkeypatch.delenv("FAB_NIX_SHELL", raising=False)
    monkeypatch.setenv("SHELL", "/bin/bash")
    mocker.patch("shutil.which", return_value="/nix/store/fake/bin/nix")
    mock_execvpe = mocker.patch("os.execvpe")
    monkeypatch.setattr(
        sys,
        "argv",
        ["FABulous", "nix-env", "--flake-dir", str(flake_dir), "--no-check"],
    )

    with pytest.raises(SystemExit):
        main()

    mock_execvpe.assert_called_once()
    _, _, env_vars = mock_execvpe.call_args[0]
    assert env_vars.get("FAB_NIX_NO_CHECK") == "1"


def test_nix_env_uses_settings_shell_when_not_explicit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
) -> None:
    flake_dir = make_flake_dir(tmp_path)
    monkeypatch.setenv("FAB_NIX_SHELL", "zsh")
    monkeypatch.setenv("SHELL", "/bin/bash")
    mocker.patch("shutil.which", return_value="/nix/store/fake/bin/nix")
    mock_execvpe = mocker.patch("os.execvpe")
    monkeypatch.setattr(
        sys, "argv", ["FABulous", "nix-env", "--flake-dir", str(flake_dir)]
    )

    with pytest.raises(SystemExit):
        main()

    mock_execvpe.assert_called_once()
    _, _, env_vars = mock_execvpe.call_args[0]
    assert env_vars.get("FAB_NIX_SHELL") == "zsh"


# ---------------------------------------------------------------------------
# NixShell enum
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "member"),
    [
        pytest.param("bash", NixShell.BASH, id="bash"),
        pytest.param("fish", NixShell.FISH, id="fish"),
        pytest.param("zsh", NixShell.ZSH, id="zsh"),
        pytest.param("tcsh", NixShell.TCSH, id="tcsh"),
        pytest.param("csh", NixShell.CSH, id="csh"),
    ],
)
def test_nix_shell_enum_from_string(value: str, member: NixShell) -> None:
    assert NixShell(value) == member


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("ksh", id="ksh"),
        pytest.param("", id="empty"),
    ],
)
def test_nix_shell_enum_invalid(value: str) -> None:
    with pytest.raises(ValueError, match="is not a valid NixShell"):
        NixShell(value)


# ---------------------------------------------------------------------------
# Real nix-env devshell
# ---------------------------------------------------------------------------


@pytest.mark.slow
@pytest.mark.nix_devshell
@pytest.mark.skipif(shutil.which("nix") is None, reason="needs nix")
@pytest.mark.parametrize("rc_name", [".tcshrc", ".cshrc"])
def test_nix_env_tcsh_rc_resetting_path_keeps_nix_tools(
    tmp_path: Path, rc_name: str
) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    (tmp_path / rc_name).write_text("setenv PATH /usr/bin:/bin\n")
    real_home = Path.home()
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "XDG_CACHE_HOME": os.environ.get("XDG_CACHE_HOME", str(real_home / ".cache")),
        "XDG_CONFIG_HOME": os.environ.get(
            "XDG_CONFIG_HOME", str(real_home / ".config")
        ),
        "FAB_NIX_SHELL": "tcsh",
        "FAB_NIX_NO_CHECK": "1",
    }

    # nix develop runs the shellHook only in an interactive shell, as a user's
    # terminal session does, so drive it through a pty instead of a pipe.
    primary, secondary = os.openpty()
    proc = subprocess.Popen(
        [
            "nix",
            "--extra-experimental-features",
            "nix-command flakes",
            "develop",
            f"{repo_root}#nix-env",
        ],
        stdin=secondary,
        stdout=secondary,
        stderr=secondary,
        cwd=repo_root,
        env=env,
        start_new_session=True,
    )
    os.close(secondary)
    output = b""
    try:
        # The quotes split each marker, so only the command output carries it,
        # not the tty echo of the typed line.
        os.write(
            primary,
            b'echo "@@"PATH=$PATH; echo "@@"HOME=$HOME; echo "@@"YOSYS=`which yosys`;'
            b" exit\n",
        )
        # A cold run builds the devshell first, so the deadline is generous.
        deadline = time.monotonic() + 600
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                pytest.fail(
                    "nix develop did not exit in time:\n"
                    + output.decode(errors="replace")
                )
            ready, _, _ = select.select([primary], [], [], remaining)
            if not ready:
                continue
            try:
                chunk = os.read(primary, 4096)
            except OSError:
                break
            if not chunk:
                break
            output += chunk
        assert proc.wait(timeout=60) == 0, output.decode(errors="replace")
    finally:
        os.close(primary)
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()

    marked = {}
    for line in output.decode(errors="replace").splitlines():
        if line.startswith("@@"):
            key, _, value = line[2:].strip().partition("=")
            marked[key] = value
    assert marked["PATH"].endswith(":/usr/bin:/bin"), marked
    assert marked["HOME"] == str(tmp_path)
    assert marked["YOSYS"].startswith("/nix/store/"), marked
