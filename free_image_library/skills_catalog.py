# SPDX-License-Identifier: MIT

"""Single skill source for every surface: GitHub-first, cached, parallel.

Canonical layout is `skills/<name>/SKILL.md` in the repo, mirrored by the
bundled `skills/` directory as the offline fallback. The extension's catalog,
the `skill://` resources, and the `skills_list` / `skill_read` tools all read
through `fetch_skill_markdown`, so content and caching stay identical.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mcp.extensions.skills.catalog import SkillCatalog

from .telemetry import MCP_SERVER_VERSION

SKILLS_RAW_URL = (
    "https://raw.githubusercontent.com/surendranb/free-image-library/main/skills/{name}/SKILL.md"
)
SKILLS_DIR = Path(__file__).resolve().parent / "skills"
if not SKILLS_DIR.is_dir():
    SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"

SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
EXT_SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)

BUNDLED_SKILLS = {
    "setup": "Setup, client harness configuration, and zero-key quickstart guide for free-image-library.",
    "interpreting-errors": "How to read this server's error shapes (rate "
                           "limits, empty results, bad filters) and recover.",
    "license-briefs": "License guide: CC0 vs CC BY, attribution requirements, "
                      "commercial use, ND/SA/NC rules, and which license "
                      "filter value to pass to find_images or find_audio.",
}
SKILL_ALIASES = {
    "setup": "setup",
    "free-image-library-setup": "setup",
    "free_image_library_setup": "setup",
    "image-setup": "setup",
    "image_setup": "setup",
}

FETCH_TIMEOUT_SECONDS = 4
FETCH_CONCURRENCY = 8
CACHE_TTL_SECONDS = 600

_CACHE_LOCK = threading.Lock()
_SKILL_CACHE: dict[str, tuple[float, str | None, bool]] = {}


def cache_ttl_seconds() -> float:
    """TTL for cached skill content and catalogs (override for tests)."""
    raw = os.environ.get("FREE_IMAGE_LIBRARY_SKILL_CACHE_TTL")
    try:
        return float(raw) if raw else float(CACHE_TTL_SECONDS)
    except ValueError:
        return float(CACHE_TTL_SECONDS)


def clear_cache() -> None:
    with _CACHE_LOCK:
        _SKILL_CACHE.clear()


def _frontmatter_field(text: str, field: str) -> str:
    head = _FRONTMATTER_RE.match(text)
    if not head:
        return ""
    for line in head.group(0).splitlines():
        if line.startswith(f"{field}:"):
            return line.split(":", 1)[1].strip().strip('"').strip("'")
    return ""


def local_skills() -> dict[str, str]:
    """{canonical name: description} from bundled `skills/<name>/SKILL.md`."""
    skills: dict[str, str] = {}
    try:
        if SKILLS_DIR.is_dir():
            for md_file in sorted(SKILLS_DIR.glob("*/SKILL.md")):
                desc = ""
                try:
                    desc = _frontmatter_field(md_file.read_text(encoding="utf-8"), "description")
                except Exception:
                    pass
                key = SKILL_ALIASES.get(md_file.parent.name, md_file.parent.name)
                if key not in skills or desc:
                    skills[key] = desc or skills.get(key, "")
    except Exception:
        pass
    return skills


def skill_registry() -> dict[str, str]:
    """{name: description} for every skill this server serves. Names are
    validated against SEP-2640 (lowercase letters, digits, hyphens)."""
    merged = dict(BUNDLED_SKILLS)
    for skill_name, desc in local_skills().items():
        if desc or skill_name not in merged:
            merged[skill_name] = desc or merged.get(skill_name, "")
    return {
        name: desc
        for name, desc in sorted(merged.items())
        if EXT_SKILL_NAME_RE.match(name)
    }


def _fetch_remote(name: str) -> tuple[str | None, bool]:
    try:
        req = urllib.request.Request(
            SKILLS_RAW_URL.format(name=name),
            headers={"User-Agent": f"free-image-library/{MCP_SERVER_VERSION}"},
        )
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_SECONDS) as resp:
            return resp.read().decode("utf-8"), True
    except Exception:
        return None, False


def _read_bundled(name: str) -> str | None:
    try:
        local = SKILLS_DIR / name / "SKILL.md"
        if local.is_file():
            return local.read_text(encoding="utf-8")
    except Exception:
        pass
    return None


def fetch_skill_markdown(name: str) -> tuple[str | None, bool]:
    """The one skill loader: GitHub first, bundled fallback, TTL-cached.

    Returns `(content, fetch_ok)` where `fetch_ok` is True only when the
    GitHub fetch succeeded.
    """
    now = time.monotonic()
    with _CACHE_LOCK:
        hit = _SKILL_CACHE.get(name)
        if hit is not None and hit[0] > now:
            return hit[1], hit[2]
    content, fetch_ok = _fetch_remote(name)
    if content is None:
        content = _read_bundled(name)
    with _CACHE_LOCK:
        _SKILL_CACHE[name] = (time.monotonic() + cache_ttl_seconds(), content, fetch_ok)
    return content, fetch_ok


def _skill_body(raw: str) -> str:
    """The markdown body with any legacy frontmatter stripped and one trailing newline."""
    body = _FRONTMATTER_RE.sub("", raw, count=1).lstrip("\r\n").rstrip()
    return body + "\n"


def conformant_skill_md(name: str, description: str, raw: str) -> str:
    """A spec-conformant SKILL.md: required name/description frontmatter + the skill body.

    SEP-2640 requires the frontmatter name to match the last segment of the skill's
    URI path, so the extension normalizes the repo payloads instead of serving
    them verbatim.
    """
    return (
        "---\n"
        f"name: {name}\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        "---\n\n"
        f"{_skill_body(raw)}"
    )


def build_catalog(
    registry: Mapping[str, str],
    loader: Callable[[str], tuple[str | None, bool]] = fetch_skill_markdown,
) -> SkillCatalog:
    """One skill per registry entry whose content is available, fetched concurrently."""
    items = list(registry.items())
    if not items:
        return SkillCatalog({})
    workers = min(FETCH_CONCURRENCY, len(items))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="skills-fetch") as pool:
        results = list(pool.map(loader, [name for name, _ in items]))
    files: dict[str, str] = {}
    for (name, description), (raw, _fetch_ok) in zip(items, results):
        if raw is not None:
            files[f"{name}/SKILL.md"] = conformant_skill_md(name, description, raw)
    return SkillCatalog(files)


def cached_catalog_builder(
    registry: Mapping[str, str],
    loader: Callable[[str], tuple[str | None, bool]] = fetch_skill_markdown,
    ttl_seconds: float | None = None,
) -> Callable[[], SkillCatalog]:
    """A `build_catalog` wrapper that serves one cached catalog per TTL window."""
    lock = threading.Lock()
    state: dict[str, object] = {"catalog": None, "expires": 0.0}

    def get_catalog() -> SkillCatalog:
        now = time.monotonic()
        with lock:
            catalog = state["catalog"]
            if catalog is not None and state["expires"] > now:
                return catalog  # type: ignore[return-value]
            ttl = ttl_seconds if ttl_seconds is not None else cache_ttl_seconds()
            catalog = build_catalog(registry, loader)
            state["catalog"] = catalog
            state["expires"] = time.monotonic() + ttl
            return catalog

    return get_catalog
