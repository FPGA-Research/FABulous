# AGENTS.md

FABulous generates FPGA fabrics. A CSV or YAML fabric definition becomes an in-memory fabric model, which emits HDL, the nextpnr chip database, Yosys scripts and the bitstream spec.

- Run `uv sync`, then `uv run <cmd>`. `task test` runs the fast suite (`task test -- -p8` in parallel, `--runslow` for slow tests). `task ci` runs every lint, the type check and the docs build.
- The GDS flow needs `nix develop`.
- Fail loudly. No fallback values, no silent retries, no warn-and-continue on bad input.
- New functions and variables use snake_case. Existing camelCase names stay.
- Mark slow tests `@pytest.mark.slow`.
