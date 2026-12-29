# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- MIT open-source license, `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `.env.example`, and GitHub issue/PR templates.
- `yt-mcp doctor` (`--json` supported) CLI diagnostics for Python runtime, workspace permissions, SQLite WAL state, `ffmpeg`/`ffprobe`, OS keyring, and optional extras.
- `yt-mcp ui --no-browser` flag and lightweight `GET /healthz` probe route on the portal server.
- Revamped Owner Portal & Local UI (`portal_ui.py`, `portal_screens.py`, `portal.py`) with studio control-plane styling, automatic dark/light preference support, workspace summary metrics, semantic status badges, and accessible disclosure controls while keeping zero external assets and strict CSP.

## [0.1.0] - 2026-12-24

### Added
- Local STDIO and opt-in Streamable HTTP FastMCP server exposing 70 YouTube research, growth, SEO, media production, Shorts batch rendering, and publishing tools.
- Persistent SQLite WAL job queue with atomic leases, checkpoints, quota-aware deferral, and ambiguous-write reconciliation.
- Separate Google OAuth flows for remote owner portal identity vs. YouTube channel authorization, plus per-client capability grants and revocation.
- Local passphrase-protected owner UI (`yt-mcp ui`) for Workspace approvals, Jobs, Media cleanup, and Vault Keys.
