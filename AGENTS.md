# Engineering rules

- Use atomic Conventional Commits on feature branches; never force-push or merge without authorization.
- Host AI supplies reasoning. Do not add a general-purpose AI API adapter.
- Stdio is the default. HTTP must remain disabled until OAuth and remote access controls are implemented.
- Never publish publicly, delete videos, or mutate live channels in automated tests.
- Keep secrets out of logs, commits and MCP responses. Use a shared absolute runtime directory.
- Use persistent worker-owned jobs, atomic leases and provider reconciliation for external writes.
- All YouTube requests must pass through a shared quota-aware client.
- Do not enable custom derived metrics or live experiments until their policy gates are satisfied.
- Run pytest and Ruff; add tests with every behavioral change.
- Report untested behavior and blockers explicitly.
