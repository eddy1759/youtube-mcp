# Contributing to YouTube MCP

Thank you for contributing! Please review the architecture and testing guidelines below before opening a pull request.

## Prerequisites

- **Python 3.12+**
- **[uv](https://docs.astral.sh/uv/)** for environment and dependency management
- **FFmpeg & FFprobe** on `PATH` (with `libass` if working on subtitle burn-in)

## Local Development Setup

```bash
git clone https://github.com/eddy1759/youtube-mcp.git
cd youtube-mcp
uv python install 3.12
uv sync --extra shorts-auto
```

Run environment diagnostics:

```bash
uv run yt-mcp doctor
```

Run linter, full test suite, and package build:

```bash
uv run --extra shorts-auto ruff check .
uv run --extra shorts-auto pytest -q
uv build
```

## Engineering Rules

1. **Host supplies reasoning:** Never add a general-purpose LLM chat/completion adapter inside `yt-mcp`.
2. **Owner approval for external writes:** All consequential YouTube channel/video mutations must stage an immutable approval payload executed by `yt-mcp-worker` after explicit owner approval.
3. **Shared quota accounting:** Every YouTube Data API call must pass through `QuotaManager` (`quota.py`).
4. **No live channel mutations in tests:** Use mocked transports, Starlette `TestClient`, and temporary SQLite workspaces; never publish or mutate live YouTube channels in automated tests.
5. **Strict portal CSP & escaping:** `portal_ui.py`, `portal_screens.py`, and `portal.py` must stay dependency-free (no inline `<script>`, no external CDNs) and escape all dynamic HTML values with `html.escape`.
6. **Commit style & tests:** Use atomic Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`) and include regression tests for every behavioral change.

## Pull Request Checklist

- [ ] `ruff check .` passes with zero errors
- [ ] `pytest -q` passes with zero failures or new warnings
- [ ] `uv build` succeeds cleanly
- [ ] No secrets, credentials, or local filesystem paths committed
- [ ] Documentation updated if CLI flags, environment variables, or MCP tools changed
