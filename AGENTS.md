# Project Rules — ai-news-dashboard

Keep `AGENTS.md <= 16,000` bytes, `CLAUDE.md` as `@AGENTS.md`, `STATUS.md <= 40` lines, and `RUNBOOK.md <= 80` lines.

## Scope & Guardrails
- **Public GitHub Pages Repo:** Never commit personal emails, credentials, tokens, local filesystem paths, or private operational data.
- **Canonical Entry Points:** `scripts/fetch_news.py` builds `docs/data/latest.json`; GitHub Actions `.github/workflows/update-news.yml` publishes `docs/` daily.
- **Tests:** Run `.venv/bin/python -m pytest scripts/tests/ -q` (monotonic floor `>= 69` tests in `prove.toml`).
