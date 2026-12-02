# AI News Dashboard

A daily AI news dashboard that auto-updates every morning via GitHub Actions. Reduces clutter through smart deduplication and relevance scoring. Provides category filtering, keyword search, and dedicated sections for major AI platforms.

## Features

- **20 RSS feeds** from top AI sources (TechCrunch, Ars Technica, The Verge, MIT Tech Review, OpenAI, DeepMind, HuggingFace, arXiv, etc.)
- **Smart dedup**: 3-layer deduplication (URL normalization, arXiv paper IDs, fuzzy title matching)
- **Relevance scoring**: source authority + recency (48h decay) + cross-outlet coverage bonus (same-outlet and arXiv cross-list matches ignored); research papers count at half weight
- **Three tabs**: All (briefing), Labs (every official lab post), Saved
- **Briefing view**: Top stories (last 48h, one per source, at most one lab post, unopened first), lab posts from the last 48h, news by day (max 2 per source per day), research papers collapsed
- **Story grouping**: articles covering the same story across outlets are grouped (TF-IDF on title + summary, no paid APIs); the lead is the lab's own post when there is one, others sit under "More coverage", and coverage boosts ranking
- **Why it matters / Angle**: one-line Axios-style context plus an angle for building and selling AI services, generated once a day with GitHub Models' free tier (needs `models: read` in the workflow; skipped silently otherwise)
- **Learns your sources**: sources you open or save rank slightly higher within each day (stored on your device, fades over 30 days)
- **More content types**: Hacker News discussions (last 48h), new GitHub repos gaining stars and trending Hugging Face models (spam/clone filtered), podcasts (feeds found via Apple's directory; episodes play in the app), and "Voices" newsletters (Mollick, Import AI, Latent Space, Lenny, Stratechery)
- **Navigation**: jump bar to every section, collapsible sections (remembered on your device), topic filters (Agents, Models, Business, Policy & safety, Open source, Dev tools)
- **Desktop layout**: on wide screens, a three-column front page (sidebar with sections/topics, main reading column with a large lead story, right rail for Watch/Discussions/Tools/Listen that scrolls on its own). Layout toggle: Auto / Desktop / Compact. "Phone preview" shows the real mobile layout in a device frame
- **Media in the app**: article thumbnails from feeds, YouTube videos and podcast episodes play in place; full articles open at the source (publishers block embedding, and republishing them would breach copyright)
- **Watch**: best YouTube video per lens (Selling / Building / Frontier) from 10 curated channels, ranked by views relative to each channel's usual (Shorts, paid-promotion outliers and off-topic videos filtered). Channels live in `video_channels` in `scripts/feeds_config.yaml`
- **New since last visit**: count in the header and a New badge; opening a story marks it read
- **Feed health**: "N feeds down" in the header lists feeds that errored or returned nothing
- **Keyboard** (shown only with a keyboard/trackpad): / search, J/K move, Enter expand, O open, S save
- **Dark/light mode** with localStorage persistence
- **Auto-updates daily** via GitHub Actions (14:00 UTC)
- **Zero cost**: GitHub Pages hosting + GitHub Actions cron
- **Lab detection**: posts from openai.com, anthropic.com, deepmind.google, blog.google and ai.meta.com
- **Installable app**: add it to an iPad/iPhone Home Screen; it opens full screen and keeps the last update for offline reading
- **Lean data**: news from the last 14 days plus the newest 75 arXiv papers (about 300 KB, down from 3 MB)

## Install on iPad or iPhone

1. Open https://linosanchez1234-prog.github.io/ai-news-dashboard/ in **Safari**.
2. Tap **Share** (square with an arrow), then **Add to Home Screen**, then **Add**.
3. Open it from the new **AI News** icon. Tap ↻ in the header to reload; it also checks for news when you come back after 30+ minutes.

Updates you push to `main` reach the installed app automatically. After changing `docs/assets/*` or `docs/index.html`, bump `VERSION` in `docs/sw.js` so devices drop the old cached copy.

## Quick Start

```bash
# Install dependencies
pip install -r scripts/requirements.txt

# Run the fetch pipeline
python scripts/fetch_news.py

# Open the dashboard
open docs/index.html
```

## How It Works

1. GitHub Actions triggers daily at 14:00 UTC
2. Python fetches ~20 RSS feeds with bounded concurrency
3. Three-layer deduplication removes duplicate stories
4. Articles scored and assigned tiers (Trending / Notable)
5. Compound keyword rules categorize by platform and topic
6. Output written to `docs/data/latest.json`
7. GitHub Pages serves the static dashboard

## Project Structure

```
├── .github/workflows/update-news.yml   # Daily cron
├── scripts/
│   ├── fetch_news.py                   # Main pipeline
│   ├── dedup.py                        # Dedup + scoring
│   ├── categorize.py                   # Category assignment
│   ├── feeds_config.yaml               # All feeds + platform config
│   └── tests/                          # Unit tests
├── state/feed_health.json              # Cross-run feed health
├── docs/                               # Dashboard (GitHub Pages)
│   ├── index.html
│   ├── data/latest.json                # Current articles
│   └── assets/                         # CSS + JS
```

## Adding a New Platform

Edit `scripts/feeds_config.yaml`:

```yaml
platforms:
  - name: NewPlatform
    primary_keywords: ["NewPlatform"]
    context_keywords: ["AI", "model"]
    source_domains: ["newplatform.com"]
```

The dashboard will automatically show a filter chip for it.

## Tests

```bash
pytest scripts/tests/ -v
```

## Deployment

1. Push to GitHub
2. Enable GitHub Pages: Settings > Pages > Source: `docs/` on `main`
3. Dashboard available at `https://<username>.github.io/<repo>/`
4. GitHub Actions runs daily — no maintenance needed
