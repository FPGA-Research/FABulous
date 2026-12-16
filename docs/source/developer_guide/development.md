(development)=

# Development

This page covers all aspects of contributing to FABulous, including development environment setup, coding standards, and contribution workflows.

(development-env-setup)=

## Development Environment Setup

FABulous has two development environments and they are alternatives, not layers. Which one you are in decides how every command on this page is run, so pick one before reading on.

[uv](https://github.com/astral-sh/uv) manages the Python side: it owns `uv.lock`, resolves the same versions CI does, and builds the `.venv/` you work in. Use it on its own for Python work, that is the fabric model, the HDL and chip-database writers, the CLI and the test suite.

[Nix](#nix-install) additionally pins the EDA toolchain (GHDL, Yosys, NextPNR, OpenROAD, LibreLane). Anything that shells out to those tools, the ASIC backend under `gds_flow_test`, `librelane_plugin_fabulous` and `fabulous/fabric_generator/gds_generator`, only works there. The Nix devshell builds its own virtualenv from `uv.lock` and activates it on entry, so inside it neither `uv sync` nor `uv run` has a job to do. See [Running commands inside the Nix devshell](#nix-devshell-commands).

The [Dev Container](#dev-container) is a fallback for contributors who cannot install Nix. It behaves like the uv environment, with the editable install already in place.

:::{note}
Do not mix the two. `uv run` always targets the project's `.venv/` and ignores whatever virtualenv is active, so running it inside the Nix devshell silently executes against a different interpreter than the EDA tools were built for.
:::

### Installing uv

Linux/macOS:

```console
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Restart your shell or source the `env` snippet the installer prints.

macOS with Homebrew:

```console
brew install uv
```

Windows:

```console
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
```

PyPI:

```console
pip install uv
```

### Setting up the development environment

Clone the repository and set up the development environment:

```console
git clone https://github.com/FPGA-Research/FABulous
cd FABulous
uv sync
```

`uv sync` is the whole setup. It creates `.venv/`, installs the locked runtime and `dev` dependencies, installs FABulous itself editable, and generates the `fabulous_nix/` and `librelane_plugin_fabulous/` side-packages.

After the sync, run commands either through `uv run`, which needs no activation, or from an activated environment:

```console
source .venv/bin/activate    # bash/zsh
source .venv/bin/activate.fish
```

Activation is a convenience only. `uv run` reaches the same interpreter without it, and is what the `task` targets use.

Common development commands:

```console
# Using uv run:
uv run FABulous -h           # run CLI with project dependencies
uv run pytest               # run test suite
uv run pytest -k test_name  # run specific test
uv run ruff check           # lint code
uv run ruff format          # format code

# Or with activated environment:
(.venv) $ FABulous -h
(.venv) $ pytest
(.venv) $ ruff check
(.venv) $ ruff format
```

Dependency management:

```console
uv add <package>             # add runtime dependency
uv add --group dev <package> # add development dependency
uv remove <package>          # remove dependency
uv lock                      # refresh lock file after manual edits
```

(nix-devshell-commands)=

### Running commands inside the Nix devshell

Enter the devshell with `FABulous nix-env` from a checkout, or `nix develop` (`nix develop .#fish`, `nix develop .#zsh`) for the plain shells. Both activate an editable virtualenv built from `uv.lock` out of the Nix store and put the EDA tools on `PATH`, so commands are run bare.

```console
FABulous -h
pytest
ruff check
```

`FABulous nix-env` does two things the plain shells do not. It deactivates any virtualenv or conda environment that is already active, and it verifies the EDA tools resolve to `/nix/store`, failing on entry if any does not. Under `nix develop` both are yours to handle, and the deactivation matters, because an environment that is still active keeps its `PATH` entries ahead of the devshell's and can shadow the Nix tools with system ones.

Two things must not be done inside the devshell. Do not `source .venv/bin/activate`, because that shadows the store virtualenv with a Python that the EDA tools were not built against. Do not prefix commands with `uv run`, for the same reason but silently: `uv run` targets the project's `.venv/` and ignores the active virtualenv, printing at most a warning. Where `.venv/` does not exist it creates an empty one rather than failing.

That last point bites the `task` targets, which hardcode `uv run`. Inside the devshell, run the underlying command directly instead:

| Task | Devshell equivalent |
| --- | --- |
| `task test -- <args>` | `python scripts/run_tests.py <args>` |
| `task ci` | `pre-commit run --all-files`, then `task docs-build` |
| `task sync-demo` | `python scripts/sync_demo_tile_gds_config.py` |
| `task smoke-test` | `FABULOUS=FABulous task smoke-test` |

`task smoke-test` is parameterised for this and takes the launcher prefix as a variable. `task docs-build` and `task docs-server` build the docs in a separate uv environment under `docs/`, driven by `docs/Makefile` rather than by the root `.venv/`.

:::{note}
`FABulous nix-env` invoked without `--flake-dir` uses the `flake.nix` bundled into the installed `fabulous_nix` package, which is a build-time copy of the repository's. When developing the flake itself, run `nix develop` from the checkout so the file you are editing is the file being evaluated.
:::

(dev-container)=

## Dev Container (Docker-based Development)

For contributors who prefer a containerized development environment, FABulous provides a pre-configured [Dev Container](https://containers.dev/) setup. This option is intended as a fallback for contributors who cannot use Nix or do not have access to it; Nix remains the preferred method when it is available.

### Working in the Container

Once inside the container, the workspace is mounted at `/workspaces`. You can run FABulous commands directly:

```console
FABulous -h                  # run CLI
pytest                       # run test suite
ruff check                   # lint code
ruff format                  # format code
```

:::{note}
The Dev Container uses an editable install, so any changes you make to the FABulous source code are immediately reflected without reinstalling.
:::

### Alternative: Running the Docker Image Directly

If you prefer to use the Docker image without VS Code, you can run it directly:

```console
# Pull the development image
docker pull ghcr.io/fpga-research/fabulous:dev

# Run interactively with your local repo mounted
docker run -it --rm -v $(pwd):/workspaces ghcr.io/fpga-research/fabulous:dev

# Or use the release image (non-editable install)
docker pull ghcr.io/fpga-research/fabulous:latest
docker run -it --rm ghcr.io/fpga-research/fabulous:latest FABulous -h
```

(pre-commit)=

## Pre-commit Hooks

We use [pre-commit](https://pre-commit.com/) hooks to maintain code quality.
These hooks automatically run formatters and linters before each commit.

Install pre-commit hooks:

```console
uv run pre-commit install
```

The Verilog lint hook runs the `verilator` on your `PATH`. The Nix devshell provides it; otherwise install it yourself, for example with the [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build).

The hooks will now run automatically on `git commit`. You can also run them manually:

```console
uv run pre-commit run --all-files
```

If you need to bypass the hooks temporarily (not recommended):

```console
git commit --no-verify
```

(task-automation)=

## Task Automation with Taskfile

FABulous includes a root [Taskfile](https://taskfile.dev) to streamline common development and workflow tasks. In the uv environment, run them as `task <task-name>`; every target below invokes `uv run` for you, so no activation is needed. Inside the Nix devshell they need the substitutions in [Running commands inside the Nix devshell](#nix-devshell-commands).

```console
task test           # Run the pytest suite (supports forwarded args, see below)
task ci             # Run pre-commit hooks and build docs
task smoke-test     # Full end-to-end check: create demo, generate fabric, run simulation
task docs-build     # Build the documentation
task docs-server    # Serve docs with live-reload
task clean-all      # Remove build artefacts and caches
task sync-demo      # Synchronise demo tile GDS configuration
task upgrade        # Upgrade lockfiles, update Nix flake, run tests
```

### Example Workflows

**Before submitting a PR:**

```console
task ci
```

**Run tests with custom options:**

```console
task test -- -p 8             # 8 parallel groups
task test -- -p auto -k foo   # filter by name
task test -- --runslow        # include slow tests
```

**Full integration smoke test:**

```console
task smoke-test
```

**Documentation development:**

```console
task docs-server
```

:::{note}
All available tasks are listed with `task --list`. Full definitions are in the root `Taskfile.yml`.
:::

(code-standards)=

## Code Standards

### Code Formatting

We use [Ruff](https://docs.astral.sh/ruff/) for both linting and formatting.
The configuration is defined in `ruff.toml` in the repository root.

Format your code before committing:

```console
uv run ruff format
```

Check for linting issues:

```console
uv run ruff check
uv run ruff check --fix  # auto-fix issues where possible
```

### Documentation Style

- Follow [numpy docstring style](https://numpydoc.readthedocs.io/en/latest/format.html)
- Keep docstrings concise but complete
- Include examples for complex functions
- Update documentation when changing APIs

### Testing

- Write tests for new functionality
- Ensure existing tests pass before submitting PRs
- Run the full test suite: `uv run pytest`
- Check test coverage where applicable

(ai-usage)=

### Coding Assistants and Generative AI

Using coding assistants or generative AI tools for development is permitted.
However, contributors must adhere to the following guidelines:

- **Quality standards apply equally.** AI-assisted contributions are held to
  the same quality standards as manually written code. Low-quality,
  boilerplate-heavy, or poorly structured code will be rejected regardless of
  how it was produced.

- **You are responsible for your submissions.** Contributors bear full
  responsibility for the correctness, licensing, and quality of all code they
  submit, whether it was written manually, generated by AI tools, or created
  through any other means. This includes the licensing attestation in
  [`CONTRIBUTING.md`](https://github.com/FPGA-Research/FABulous/blob/main/CONTRIBUTING.md):
  by opening a pull request you affirm you have the right to license the
  contribution under Apache 2.0, regardless of how it was produced.

- **Understand what you submit.** You must be able to explain and defend every
  change in your contribution. Submitting code you do not understand is not
  acceptable.

- **Verify, do not trust.** Confirm the change actually solves the problem you
  set out to solve. A green CI run proves the configured checks pass, not that
  the behaviour is correct. AI tools can produce code that satisfies the tests
  for the wrong reason; manual verification of the relevant flow is your
  responsibility.

- **Follow project conventions.** AI-generated code must conform to the
  project's coding standards, formatting rules, and architectural patterns.
  Run `task ci` before submitting.

(contribution-workflow)=

## Contribution Workflow

We follow a standard Git workflow for contributions. Please ensure you're familiar with this process before contributing.

### Getting Started

1. Check the [issues](https://github.com/FPGA-Research/FABulous/issues) and the latest commits at the [FABulous main branch](https://github.com/FPGA-Research/FABulous) to see if your feature or bug fix has already been reported or implemented.
2. Fork the repository on GitHub.
3. Clone your forked repository to your local machine.
4. Use the latest version of the `main` branch as base for your work.

### Making Changes

1. Create a new branch for your feature or bug fix:

   ```console
   git checkout -b feature/your-feature-name
   ```

2. Set up the development environment as described above.

3. Make your changes, following the coding standards outlined in this document.

4. Write or update tests as necessary.

5. Ensure all tests pass and code is properly formatted.

6. Commit your changes with clear, descriptive commit messages using the [conventional commits style](https://www.conventionalcommits.org/en/v1.0.0/).

### Submitting Changes

1. Push your changes to your forked repository:

   ```console
   git push origin feature/your-feature-name
   ```

2. Submit a pull request to the main repository.

3. Ensure your pull request targets the `main` branch of the original repository.

4. Check that your pull request passes all CI checks. If it does not, please fix the issues first.

5. We will review your pull request and may request changes or provide feedback. Please be responsive to these requests.

(commit-style)=

### Commit Message Style

We use the [conventional commits](https://www.conventionalcommits.org/en/v1.0.0/) style for commit messages and pull requests. This helps us automatically generate changelogs and understand the history of changes better.

Format: `<type>[(<optional scope>)]: <description>`

Examples:

- `feat: add support for new tile type`
- `fix: resolve bitstream generation issue`
- `docs: update installation instructions`
- `test: add integration tests for fabric generator`
- `chore(ci): update workflow`

Types:

- `feat`: new feature
- `fix`: bug fix
- `docs`: documentation changes
- `test`: adding or updating tests
- `refactor`: code refactoring
- `perf`: performance improvements
- `chore`: maintenance tasks

(development-notes)=

## Development Notes

### Environment Management

- **Always use uv for development** to ensure dependency resolution is consistent with CI
- Issues arising only under ad-hoc pip environments may be closed with a request to reproduce under uv
- The `uv.lock` file is the authoritative source for exact dependency versions
- When adding dependencies, prefer adding them via `uv add` rather than manually editing `pyproject.toml`

### Project Structure

- Development dependencies are defined in the `[dependency-groups]` section of `pyproject.toml`
- Regular dependencies are in the `[project]` dependencies list
- Test configuration is in `[tool.pytest.ini_options]` in `pyproject.toml`
- Pre-commit configuration is in `.pre-commit-config.yaml`

### CI/CD

- All pull requests must pass CI checks
- CI runs tests, linting, and formatting checks
- CI uses the same uv-based environment as local development
- Lock file changes are automatically validated

## License

By contributing to this project, you agree that your contributions will be licensed under the project's [Apache 2.0 License](https://opensource.org/licenses/Apache-2.0).
