# Operational Runbook — ai-news-dashboard (`<= 80` Lines)

<!-- tier: internal -->
<!-- archetype: tool -->

## Architecture
- **Pipeline:** `scripts/fetch_news.py` fetches configured feeds (`scripts/feeds_config.yaml`), deduplicates (`scripts/dedup.py`), clusters (`scripts/cluster.py`), categorizes (`scripts/categorize.py`), enriches (`scripts/enrich.py`), and writes `docs/data/latest.json`.
- **Hosting:** Static PWA in `docs/` deployed on GitHub Pages (`main`) via `.github/workflows/update-news.yml`.

## Canonical Commands
```bash
# 1. Run unit tests
.venv/bin/python -m pytest scripts/tests/ -q

# 2. Refresh feed data locally
.venv/bin/python scripts/fetch_news.py
```
