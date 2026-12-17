# Contributing to vpp-mcp

Thanks for helping. The README and `docs/` are in English (a Polish README is in `README.pl.md`); issues and pull requests may be written in English or Polish.

## Reporting bugs and requesting features

Use the [issue forms](https://github.com/Nikodem5/vpp-mcp/issues/new/choose):

- **Bug report**: include the vpp-mcp version (`python -m pip show vpp-mcp`), your Visual Paradigm version, OS, MCP client, the prompt or tool call you used, and the logs/error text.
- **Feature request**: describe the problem or use case first, then the solution you have in mind.

**Do not attach confidential or graded coursework `.vpp` files to public issues or PRs.** Share a minimal reproduction instead: a small new project (or a few classes) that still shows the problem.

## Contributing code

1. Fork the repository and create a branch from `main`.
2. Set up the environment (Python 3.10+):

   ```
   python -m pip install -e ".[dev]"
   ```

3. Make your change and run the tests and the lint check:

   ```
   python -m pytest -v -rs
   python -m flake8 --select=F401,F821,F822,F823,F841 vpp_mcp tests
   ```

   The `flake8` command and `python -m pytest -v -rs` are the same checks CI runs (undefined names, unused imports and unused variables; tests on Ubuntu, Windows and macOS with Python 3.10–3.13). `tests/smoke_test.py` works on any `.vpp` with a class diagram: `python tests/smoke_test.py path/to/project.vpp`. It writes an edited copy to the temp directory and prints its path.

   Most tests run against a small synthetic `.vpp` generated on the fly by `tests/conftest.py`, so they need no project file. Only tests marked `sample` need a real Visual Paradigm project and are skipped cleanly unless you point them at one with `VPP_SAMPLE`:

   ```
   VPP_SAMPLE=path/to/project.vpp python -m pytest -v -rs
   ```

   (On Windows PowerShell: `$env:VPP_SAMPLE = "path\to\project.vpp"`.) Without `VPP_SAMPLE` only the `sample`-marked tests are skipped; they live in `tests/test_patterns.py`, `tests/test_render.py`, `tests/test_render_seq.py`, `tests/test_folder.py` and `tests/test_seq_top_ref.py`. The sample is only read, never modified; test outputs go to pytest's temporary directory. The sample tests pick classes and diagrams from any real project and skip when it has none.

4. Open a pull request against `main`.

`docs/` describes the `.vpp` format (SQLite container, DEFINITION syntax, class and sequence diagrams). Read it before changing anything that writes files, and update it if you learn something new about the format.

## Pull request expectations

- Keep PRs small and focused: one change per PR.
- Describe what changed and why, and how you verified it.
- Format correctness is verified in Visual Paradigm itself, not only by tests. If your change affects the `.vpp` files the server produces, open the result in Visual Paradigm, save it (Ctrl+S), and state which VP version you used.
- Add or update tests where practical. Add a sample-based test if it needs `VPP_SAMPLE`; it must skip cleanly without it.
- Do not edit generated or ignored files (`build/`, `*.egg-info/`, `*.vpp`).

## Review and merging

`main` is protected, so all changes go through a pull request. The maintainer (Nikodem5) reviews and merges every PR.

## License

By contributing you agree that your contributions are licensed under the [MIT License](LICENSE).
