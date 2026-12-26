# SPDX-License-Identifier: MIT

"""Skills over MCP extension (`io.modelcontextprotocol/skills`, SEP-2640).

Advertises the extension through the MCP SDK's `Skills` provider, serving
`skills/list`, `skills/get`, `resources/directory/read`, and the
`skill://<skill-name>/SKILL.md` resources. Content comes from the single
GitHub-first, cached, parallel loader in `skills_catalog`, which the
`skills_list` / `skill_read` tools and `skill://<name>` resources also use.
Those tools remain the fallback for clients that do not implement the
extension.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from mcp.extensions.skills.catalog import SkillCatalog
from mcp.extensions.skills.server import Skills

from .skills_catalog import (
    build_catalog,
    cached_catalog_builder,
    conformant_skill_md,
    fetch_skill_markdown,
)

__all__ = [
    "build_catalog",
    "build_skills_extension",
    "conformant_skill_md",
    "fetch_skill_markdown",
]


def build_skills_extension(
    registry: Mapping[str, str],
    loader: Callable[[str], tuple[str | None, bool]] = fetch_skill_markdown,
    ttl_seconds: float | None = None,
) -> Skills:
    """The Skills extension provider, serving a TTL-cached catalog."""
    get_catalog = cached_catalog_builder(registry, loader, ttl_seconds)

    async def _get_catalog(_ctx) -> SkillCatalog:
        return get_catalog()

    return Skills(get_catalog=_get_catalog)
