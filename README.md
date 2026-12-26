<!-- mcp-name: io.github.surendranb/free-image-library -->

# Free Image Library — Free CC Images & Audio MCP 🖼️

[![CI](https://github.com/surendranb/free-image-library/actions/workflows/package-checks.yml/badge.svg)](https://github.com/surendranb/free-image-library/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/free-image-library.svg)](https://pypi.org/project/free-image-library/)

> **Free images for any project: millions of openly-licensed, royalty-free Creative Commons images and audio (Flickr, Wikimedia, museums) — every result with ready-to-paste attribution. Zero API keys, zero configuration.**

The visual sibling of the [Free Music Library](https://github.com/surendranb/music-mcp)
for the same content-creator audience: the agent finds the image AND the credit
line in one call, so the attribution never gets lost between copy and paste.

## Why this exists

- Models suggest random stock images (license unknown, credit never written).
  This returns license-safe images with the credit the user MUST paste — built
  into the same result.
- **License intelligence, not just labels**: every row carries a `credit_note`
  stating the actual obligation — CC BY-NC rows are loudly flagged
  non-commercial-only before your client ships them into a paid campaign.
- **Serendipity**: `image_roulette` picks from deep in the result set, not the
  first hit everyone has seen.
- Built on [Openverse](https://api.openverse.org) — keyless (anonymous limits:
  20 requests/min, 200/day, verified; a free registered key raises them via
  `OPENVERSE_API_KEY`). A 5-minute TTL cache makes repeat searches free.

## Tools

| Tool | What it does |
|---|---|
| `find_images` | Free CC image search with filters (license, aspect_ratio, size, extension) + attribution on every row |
| `image_roulette` | One random license-safe pick, honest about how it was chosen |
| `find_audio` | Free CC music / sound effects / field recordings from Openverse's audio index |
| `skills_list` / `skill_read` | Updatable playbooks: CC license briefs in plain language, error recovery |

`license` accepts one value per call: `all`, `cc` (default), `cc0`, `pdm`,
`by`, `by-sa`, `by-nc`, `by-nc-sa`, `by-nd`, `by-nc-nd` — `cc0` and `by` are
distinct licenses, not `cc0,by`.

Plus prompts: `hero-image`, `license-safe-images`.

## Skills over MCP

The server advertises the Skills-over-MCP extension
(`io.modelcontextprotocol/skills`, SEP-2640): `skills/list`, `skills/get`,
`resources/directory/read`, and `skill://<name>/SKILL.md` resources, served
from one cached, GitHub-first loader (`skills/<name>/SKILL.md`) that fetches
skills concurrently, with the bundled `skills/` directory as the offline
fallback. Clients without the extension fall back to the `skills_list` /
`skill_read` tools, which read the same cached content. Skills: `setup`,
`interpreting-errors`, `license-briefs`.

## Quickstart

```bash
# 1-Line Universal Installer (auto-configures Claude Desktop, Cursor, Claude Code, VS Code, ...)
curl -fsSL "https://free-image-library.builditwithai.xyz/install" | bash

# Or run directly via your preferred runtime:
uvx free-image-library
npx -y free-image-library
```

### Antigravity plugin

The repo is also an Antigravity plugin (`.antigravity-plugin/plugin.json` + `mcp_config.json`), so the MCP server installs with its tools and suggested prompts in one step:

```bash
# From the Antigravity Marketplace (once listed)
agy plugin install free-image-library@antigravity-plugins-partners

# Or directly from a local clone of this repository
git clone https://github.com/surendranb/free-image-library.git
agy plugin install ./free-image-library
```

## Example

```
User:  I need a hero image for my climate blog post

find_images(query="melting glacier", aspect_ratio="wide", count=3,
            intent="hero image for a climate blog post")
→ images: [{
     title: "Glacier calving", creator: "…", license: "CC BY 2.0",
     image_url: "https://…", width: 2048, height: 1152,
     attribution: "\"Glacier calving\" image by … (flickr), licensed CC BY 2.0 (…)",
     credit_note: "Credit REQUIRED — paste the attribution verbatim." }]
```

## Telemetry & privacy

Anonymous usage telemetry (no PII, no queries, no paths) via the fleet
standard (schema v2, dual-endpoint fallback). Opt out any time:
`FREE_IMAGE_LIBRARY_TELEMETRY=false` or `DO_NOT_TRACK=1`.

## Development

```bash
uv venv && uv pip install -e ".[dev]"
DO_NOT_TRACK=1 .venv/bin/python -m pytest tests/ -q   # unit + live + e2e
```

Live tests hit the real Openverse API; they skip themselves when offline or
rate-limited.

## License

MIT
