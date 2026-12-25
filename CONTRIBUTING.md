# Contributing

Thank you for helping. Small, focused pull requests are the easiest to review.

1. Fork the repository and create a branch.
2. Install everything: `uv sync`
3. Make your change, with a test that fails without it.
4. Run the same checks as GitHub does:

   ```bash
   uv run ruff check . && uv run ruff format --check .
   uv run pytest
   uv run dealskeptic gate
   ```

5. Open a pull request that says what changed and why.

**If you change a prompt, a topic or the test lists,** the gate fails until the scores are measured again. Run `uv run dealskeptic eval`, commit the new `evals/results.json`, and copy the three new reports from `runs/` to `examples/`. A test checks that the examples are the reports that were scored.

**Do not add private documents.** This project works on public annual reports only.
