# agent-explore

![License](https://img.shields.io/badge/license-MIT-blue.svg)
![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![MCP](https://img.shields.io/badge/agent-connector-8A2BE2.svg)

![agent-explore demo](assets/demo.svg)

An agent connector: an agent that understands your preferences proactively
recommends information as swipeable cards, like a feed. You can also ask the
agent about a card. Recommendations combine advice with personality-matched,
colloquial expression, so cards feel alive and worth reading.

Most products either let a platform algorithm decide what you see, or make you
search yourself. This project flips it: the agent knows you first, watches the
world for you, then tells you in words you actually want to read.

## Core ideas

- **The agent knows you**: a preference file records what you care about, your
  personality, and how you like things expressed; the agent extracts keywords
  and decides what to collect
- **Proactive recommendations**: no searching needed; the agent collects on a
  schedule and pushes information cards you swipe through like a feed
- **Cards with life**: not cold title-plus-summary, but advice combined with
  personality-matched colloquial expression
- **Ask about a card**: swipe to an interesting card and ask the agent about it

## How it works

1. **Preference-driven**: write what you care about in `user_preferences.md`;
   the agent main model extracts keywords
2. **No duplicate extraction**: local JSON records MD5 hashes of processed
   files; unchanged preferences are not re-extracted
3. **Multi-source search**: Tavily + RSS feeds per keyword, merged and
   deduplicated by URL and normalized title; each keyword searched at most
   once per 24 hours
4. **Event aggregation + card making**: reports of the same event are
   clustered and merged into one card (extra links kept in `sources`);
   cards carry title, summary, recommendation, tags, source link
5. **Swipe UI**: swipe right (or ♥) to keep a card, swipe left (or ✕) to
   skip it; click sides to browse without recording; Enter for details
6. **Swipe preference learning**: keep/skip signals update local topic and
   expression-style weights (`data/swipe_preferences.json`, inspectable via
   `GET /api/preferences`); later cards are ranked and drawn with those
   weights, and the learned summary is fed back into card making. Pure local
   statistics — no model call per swipe. With no swipe history the original
   order is unchanged
7. **Language library**: default language follows the connected agent; add
   other languages in the panel and cards are pre-translated at collection
   time and cached, never translated in real time

## Quick start

```bash
pip install -r requirements.txt
cp config.example.json config.json   # fill in agent main model + Tavily keys (mock mode is demo data; real keys = real collection)
python3 server.py
```

Open http://localhost:8080 and swipe.

## Configuration

- `main_model`: the agent main model, used for everything by default
  (keyword extraction, card recommendations, language pre-translation).
  Any OpenAI-compatible API (DeepSeek, Qwen, Kimi, Agnes, ...).
  Add `card_model` only if you want a separate card model.
- `tavily.api_key`: Tavily search key
- `preference_files`: preference file list
- `languages`: language library (default follows the agent; library = loaded
  languages; available = languages you can add)
- `card_max_age_days`: cards older than this leave the swipe pool (default 14, 0 = never)
- `fast_cooldown_hours`: cooldown for news-like keywords (default 6; others 24)
- `quality_threshold`: quality filter 0-10, default 4 (lenient), 0 disables;
  scoring failure keeps everything, scores are stored on cards (no black box).
  Note: scoring adds one extra model call per batch — free on free tiers,
  a real cost on paid models; set 0 to disable
- `keyword_search_cooldown_hours`: per-keyword search cooldown (default 24)
- `event_cluster_threshold`: event clustering similarity 0-1 (default 0.35).
  Higher = fewer merges, more cards; lower = more merging. Raise it if
  different stories get merged into one card, lower it if the same story
  shows up as several cards
- `run_interval_seconds`: collection interval
- `swipe_learning.enabled` / `swipe_learning.strength`: keep/skip preference
  learning on/off and strength 0-3 (default on, 1.0; 0 = original order)

## Project layout

```
agent/
  extractor.py   keyword extraction (MD5 dedupe)
  searcher.py    web search (24h cooldown dedupe)
  card_maker.py  card generation with recommendation (URL dedupe)
  swipe_learning.py  keep/skip topic + style weights and card ranking
  translator.py  language-library pre-translation cache
  llm_client.py  OpenAI-compatible model client
  runner.py      collection pipeline + scheduler
  store.py       local storage
  hasher.py      file hashing
web/             swipe frontend
server.py        HTTP server (frontend + collection API)
```

## Roadmap

- [ ] Ask the agent about a card: chat in card detail (#1)
- [ ] Backfill translations for existing cards when a language is added (#2)
- [x] Preference learning from swipe behavior (#3)

## Tests

```bash
python3 -m unittest discover -s tests   # stdlib only, no extra deps
```

## Contributing

Issues and pull requests are welcome. Please keep changes focused and
describe what you tested.

## License

MIT
