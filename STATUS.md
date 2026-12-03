# Status

- **Goal** Daily AI news briefing dashboard auto-updated via GitHub Actions and hosted on GitHub Pages.
- **Stage** Closed `KAIZEN-021`: added `prove.toml` (`pytest` floor `69`) and internal spine docs (`AGENTS.md`, `CLAUDE.md`, `RUNBOOK.md`, `STATUS.md`) for zero-skip receipts.
- **Updated** 2026-12-02

## Done this session

- Added `prove.toml` declaring `python3 -m pytest scripts/tests/ -q` with `min_tests = 69`.
- Added minimal public-safe `AGENTS.md`, `CLAUDE.md`, `RUNBOOK.md`, and `STATUS.md` passing `spine_check.py --tier auto`.

## Next step

- Keep `docs/data/latest.json` auto-updating via `.github/workflows/update-news.yml`.
