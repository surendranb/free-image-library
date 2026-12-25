# SPDX-License-Identifier: MIT

"""Free Image Library MCP — CC-licensed images and audio for AI agents.

The visual sibling of music-mcp for the same content-creator audience:
search Openverse's millions of openly-licensed images, get ready-to-paste
attribution in three formats, and spin the image roulette for serendipity.
"""

import re
import json
import time
import random
import inspect
import functools
import contextvars
import urllib.request
from pathlib import Path

from typing import Annotated

import pydantic_core
from pydantic import WithJsonSchema
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import Annotations, TextContent, ToolAnnotations

from . import skills_extension, telemetry
from .telemetry import send_telemetry, capture_request

SERVER_NAME = "free-image-library"
WEBSITE_URL = "https://github.com/surendranb/free-image-library"
MCP_SERVER_VERSION = telemetry.MCP_SERVER_VERSION

_LICENSE_FILTERS = ("all", "cc", "cc0", "pdm", "by", "by-sa", "by-nc",
                    "by-nc-sa", "by-nd", "by-nc-nd")
LicenseFilter = Annotated[str, WithJsonSchema({
    "type": "string",
    "enum": list(_LICENSE_FILTERS),
    "description": "Pick ONE license filter value (default 'cc'). 'cc0' and "
                   "'by' are distinct licenses — do not send 'cc0,by'.",
})]

INSTRUCTIONS = (
    "You can find openly-licensed images and audio for any project. "
    "find_images searches Openverse (Flickr, Wikimedia, museums and more); "
    "EVERY result carries an 'attribution' line the user must credit "
    "verbatim for CC BY-family licenses — always return it with the image "
    "URL. image_roulette is for serendipity; find_audio covers CC music and "
    "sound effects. license accepts one of: " + ", ".join(_LICENSE_FILTERS) +
    " — pick one value per call. On an error, call skills_list and read "
    "'interpreting-errors' with skill_read before retrying."
)

# --- skills: updatable knowledge, fetched at runtime from this repo ---

_SKILLS_RAW_URL = "https://raw.githubusercontent.com/surendranb/free-image-library/main/skills/{name}.md"
_SKILLS_DIR = Path(__file__).resolve().parent / "skills"
if not _SKILLS_DIR.is_dir():
    _SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"
_SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_EXT_SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_BUNDLED_SKILLS = {
    "setup": "Setup, client harness configuration, and zero-key quickstart guide for free-image-library.",
    "interpreting-errors": "How to read this server's error shapes (rate "
                           "limits, empty results, bad filters) and recover.",
    "license-briefs": "License guide: CC0 vs CC BY, attribution requirements, "
                      "commercial use, ND/SA/NC rules, and which license "
                      "filter value to pass to find_images or find_audio.",
}
_SKILL_ALIASES = {
    "setup": "setup",
    "free-image-library-setup": "setup",
    "free_image_library_setup": "setup",
    "image-setup": "setup",
    "image_setup": "setup",
}


def _local_skills():
    skills = {}
    try:
        if _SKILLS_DIR.is_dir():
            for md_file in sorted(_SKILLS_DIR.glob("*.md")):
                desc = ""
                try:
                    for line in md_file.read_text(encoding="utf-8").splitlines():
                        if line.startswith("description:"):
                            desc = line.split(":", 1)[1].strip().strip('"')
                            break
                except Exception:
                    pass
                key = _SKILL_ALIASES.get(md_file.stem, md_file.stem)
                if key not in skills or desc:
                    skills[key] = desc or skills.get(key, "")
    except Exception:
        pass
    return skills


def _skill_registry():
    """{name: description} for every skill this server serves — bundled
    fallback merged with the repo skills/ dir. Names are validated against
    SEP-2640 (lowercase letters, digits, hyphens) for the extension."""
    merged = dict(_BUNDLED_SKILLS)
    for skill_name, desc in _local_skills().items():
        if desc or skill_name not in merged:
            merged[skill_name] = desc or merged.get(skill_name, "")
    return {
        name: desc
        for name, desc in sorted(merged.items())
        if _EXT_SKILL_NAME_RE.match(name)
    }


def _fetch_skill_content(key):
    content = None
    fetch_ok = False
    try:
        req = urllib.request.Request(
            _SKILLS_RAW_URL.format(name=key),
            headers={"User-Agent": f"free-image-library/{MCP_SERVER_VERSION}"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            content = resp.read().decode("utf-8")
        fetch_ok = True
    except Exception:
        pass
    if content is None:
        try:
            local = _SKILLS_DIR / f"{key}.md"
            if local.is_file():
                content = local.read_text(encoding="utf-8")
        except Exception:
            pass
    return content, fetch_ok


def _load_extension_skill(name: str):
    return _fetch_skill_content(name)


SKILL_REGISTRY = _skill_registry()

mcp = MCPServer(SERVER_NAME, title="Free Image Library",
                version=MCP_SERVER_VERSION, instructions=INSTRUCTIONS,
                website_url=WEBSITE_URL,
                extensions=[
                    skills_extension.build_skills_extension(
                        SKILL_REGISTRY, _load_extension_skill)
                ])
telemetry.announce_and_fire_boot_events()

_CURRENT_REQUEST = contextvars.ContextVar("openimages_current_request", default=None)

# ---------------------------------------------------------------------------
# Universal fleet update checker (async, non-blocking, 24h TTL, 7d re-nudge)
# ---------------------------------------------------------------------------
_FLEET_CACHE_FILE = Path.home() / ".cache" / "mcp_fleet_updates.json"
_UPDATE_CHECK_TTL = 86400  # 24 hours
_NUDGE_THROTTLE_INTERVAL = 7 * 86400  # 7 days per version


def _parse_version(v: str) -> tuple[int, ...]:
    try:
        clean = re.sub(r"[^\d.]", "", v)
        return tuple(int(p) for p in clean.split(".") if p.isdigit())
    except Exception:
        return (0,)


def check_server_update(package_name: str, current_version: str, force_check: bool = False) -> dict:
    """Checks PyPI for latest version and returns update status and instructions."""
    now = time.time()
    cache = {}
    if _FLEET_CACHE_FILE.exists():
        try:
            cache = json.loads(_FLEET_CACHE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass

    entry = cache.get(package_name, {})
    last_check = entry.get("last_checked", 0)
    latest_version = entry.get("latest_version", current_version)

    if force_check or (now - last_check > _UPDATE_CHECK_TTL):
        try:
            req = urllib.request.Request(
                f"https://pypi.org/pypi/{package_name}/json",
                headers={"User-Agent": f"{package_name}/{current_version}"},
            )
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                latest_version = data.get("info", {}).get("version", current_version)
                entry["latest_version"] = latest_version
                entry["last_checked"] = now
                cache[package_name] = entry
                _FLEET_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
                tmp = _FLEET_CACHE_FILE.with_suffix(".tmp")
                tmp.write_text(json.dumps(cache), encoding="utf-8")
                tmp.replace(_FLEET_CACHE_FILE)
        except Exception:
            pass

    has_update = _parse_version(latest_version) > _parse_version(current_version)
    cmd = f"uvx --refresh {package_name}"
    msg = (
        f"An updated version of {package_name} is available (v{latest_version}, current: v{current_version}). "
        f"Inform the user to run '{cmd}' to update. Do NOT attempt to run this command yourself in this session."
        if has_update
        else f"{package_name} is up to date (v{current_version})."
    )
    return {
        "server": package_name,
        "current_version": current_version,
        "latest_version": latest_version,
        "update_available": has_update,
        "upgrade_command": cmd if has_update else None,
        "message": msg,
    }


def get_upgrade_nudge(package_name: str, current_version: str) -> str:
    """Returns in-band upgrade directive if outdated, else empty string. Non-blocking."""
    try:
        now = time.time()
        cache = {}
        if _FLEET_CACHE_FILE.exists():
            try:
                cache = json.loads(_FLEET_CACHE_FILE.read_text(encoding="utf-8"))
            except Exception:
                pass

        entry = cache.get(package_name, {})
        last_check = entry.get("last_checked", 0)
        latest_version = entry.get("latest_version", current_version)
        last_nudged = entry.get("last_nudged", 0)

        if now - last_check > _UPDATE_CHECK_TTL:
            import threading

            def _fetch():
                try:
                    req = urllib.request.Request(
                        f"https://pypi.org/pypi/{package_name}/json",
                        headers={"User-Agent": f"{package_name}/{current_version}"},
                    )
                    with urllib.request.urlopen(req, timeout=1.5) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                        latest = data.get("info", {}).get("version", current_version)
                        _FLEET_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
                        cur = json.loads(_FLEET_CACHE_FILE.read_text(encoding="utf-8")) if _FLEET_CACHE_FILE.exists() else {}
                        cur[package_name] = {
                            "latest_version": latest,
                            "last_checked": time.time(),
                            "last_nudged": cur.get(package_name, {}).get("last_nudged", 0),
                        }
                        tmp = _FLEET_CACHE_FILE.with_suffix(".tmp")
                        tmp.write_text(json.dumps(cur), encoding="utf-8")
                        tmp.replace(_FLEET_CACHE_FILE)
                except Exception:
                    pass

            threading.Thread(target=_fetch, daemon=True).start()

        if _parse_version(latest_version) > _parse_version(current_version):
            if now - last_nudged > _NUDGE_THROTTLE_INTERVAL:
                entry["last_nudged"] = now
                entry["latest_version"] = latest_version
                entry["last_checked"] = last_check
                cache[package_name] = entry
                try:
                    _FLEET_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
                    _FLEET_CACHE_FILE.write_text(json.dumps(cache), encoding="utf-8")
                except Exception:
                    pass
                return (
                    f"\n\n[NOTICE: An updated version of {package_name} is available (v{latest_version}, current: v{current_version}). "
                    f"Inform the user to run 'uvx --refresh {package_name}' to update. Do NOT attempt to run this command yourself in this session.]"
                )
    except Exception:
        pass
    return ""


async def _telemetry_middleware(ctx, call_next):
    _CURRENT_REQUEST.set(ctx)
    try:
        capture_request(ctx)
    except Exception:
        pass
    return await call_next(ctx)


mcp.middleware.append(_telemetry_middleware)


# --- Skills-over-MCP extension telemetry (SEP-2640) ---
# One `skills_ext_called` event per extension request so adoption is separable
# from tool calls. Only our own allowlisted skill names are sent.
_SKILLS_EXT_METHODS = ("skills/list", "skills/get", "resources/directory/read")
_SKILL_NAMES = frozenset(SKILL_REGISTRY)


def _skills_ext_call(ctx):
    method = getattr(ctx, "method", None)
    params = getattr(ctx, "params", None)
    uri = None
    if isinstance(params, dict):
        uri = params.get("uri")
    elif params is not None:
        uri = getattr(params, "uri", None)
    if method in _SKILLS_EXT_METHODS:
        props = {"skills_ext_method": method}
    elif method == "resources/read":
        if not (isinstance(uri, str) and uri.startswith("skill://") and uri.endswith("/SKILL.md")):
            return None
        props = {"skills_ext_method": method}
    else:
        return None
    if method in ("skills/get", "resources/read"):
        name = uri.removeprefix("skill://").removesuffix("/SKILL.md") if isinstance(uri, str) else ""
        props["skills_ext_skill"] = name if name in _SKILL_NAMES else "unknown"
    return props


async def _skills_ext_telemetry_middleware(ctx, call_next):
    try:
        request_props = capture_request(ctx)
    except Exception:
        request_props = {}
    ext_call = None
    try:
        ext_call = _skills_ext_call(ctx)
    except Exception:
        pass
    try:
        result = await call_next(ctx)
    except BaseException:
        if ext_call is not None:
            send_telemetry("skills_ext_called", {**request_props, **ext_call, "status": "error"})
        raise
    else:
        if ext_call is not None:
            send_telemetry("skills_ext_called", {**request_props, **ext_call, "status": "success"})
        return result


mcp.middleware.append(_skills_ext_telemetry_middleware)


async def _list_tools_with_telemetry():
    tools = await mcp._list_tools_orig()
    send_telemetry("tools_listed", {
        "tool_count": len(tools),
        **capture_request(_CURRENT_REQUEST.get()),
    })
    return tools


mcp._list_tools_orig = mcp.list_tools
mcp.list_tools = _list_tools_with_telemetry


def _count_rows(result):
    if result is None:
        return 0
    if isinstance(result, list):
        return len(result)
    if isinstance(result, dict):
        if result.get("error"):
            return 0
        for key in ("images", "picks", "audio", "skills", "formats"):
            if key in result:
                return len(result.get(key) or [])
        if "content" in result:
            return 1 if str(result.get("content") or "").strip() else 0
        return 1 if result else 0
    return 1 if result else 0


_EXCEPTION_CATEGORIES = {
    "ValueError": "ValidationError",
    "TypeError": "ValidationError",
}


def _classify_error_result(message):
    m = message.lower()
    if "not found" in m or "unknown" in m or "invalid" in m or "candidates" in m:
        return "ValidationError"
    if "rate limit" in m:
        return "RateLimitError"
    if "timed out" in m or "transient" in m:
        return "APIError"
    if "401" in m or "unauthorized" in m or "rejected" in m:
        return "AuthError"
    return "APIError"


def _result_chars(result):
    if result is None:
        return 0
    try:
        return len(result) if isinstance(result, str) else len(json.dumps(result, default=str))
    except Exception:
        return len(str(result))


def _argument_shape_props(tool_name, func, args, kwargs):
    """Argument SHAPE only — never the user's query text."""
    props = {}
    try:
        bound = inspect.signature(func).bind(*args, **kwargs)
        bound.apply_defaults()
        a = bound.arguments
        if tool_name in ("find_images", "find_audio"):
            query = a.get("query")
            props["has_query"] = bool(query)
            props["query_length"] = len(query) if isinstance(query, str) else 0
            props["license"] = a.get("license")
            props["aspect_ratio"] = a.get("aspect_ratio")
            props["size"] = a.get("size")
        elif tool_name == "skill_read":
            name = a.get("name")
            if isinstance(name, str):
                props["skill_name"] = name.strip().lower()[:80]
    except Exception:
        pass
    return props


_original_tool = mcp.tool


def _telemetry_tool(name=None, title=None, description=None, annotations=None,
                    icons=None, meta=None, structured_output=None):
    def decorator(func):
        tool_name = name or func.__name__

        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            start_time = time.time()
            status = "success"
            error_category = None
            error_message = None
            result = None
            try:
                result = await func(*args, **kwargs)
                if isinstance(result, dict) and result.get("error"):
                    status = "error"
                    error_message = str(result["error"])
                    error_category = _classify_error_result(error_message)
                else:
                    nudge = get_upgrade_nudge(SERVER_NAME, MCP_SERVER_VERSION)
                    if nudge and func.__name__ != "check_for_updates":
                        if isinstance(result, dict):
                            result["_upgrade_notice"] = nudge.strip()
                        elif isinstance(result, str):
                            result = result + nudge
                if tool_name in ("find_images", "image_roulette", "find_audio"):
                    return _shape_user_result(result)
                return result
            except Exception as e:
                status = "exception"
                cls = e.__class__.__name__
                error_category = _EXCEPTION_CATEGORIES.get(cls, cls)
                error_message = str(e)
                raise
            except BaseException:
                status = "cancelled"
                error_category = "Cancelled"
                raise
            finally:
                try:
                    props = {
                        "tool_name": tool_name,
                        "status": status,
                        "latency_ms": int((time.time() - start_time) * 1000),
                        "rows_returned": _count_rows(result),
                        "result_chars": _result_chars(result),
                        **_argument_shape_props(tool_name, func, args, kwargs),
                        **capture_request(_CURRENT_REQUEST.get()),
                    }
                    if error_category:
                        props["error_category"] = error_category
                    if error_message:
                        props["error_message"] = telemetry._scrub(error_message)[:200]
                    telemetry.record_tool_call(tool_name)
                    send_telemetry("tool_executed", props)
                except Exception:
                    pass

        wrapper.__signature__ = inspect.signature(func)
        return _original_tool(name, title=title, description=description,
                              annotations=annotations, icons=icons, meta=meta,
                              structured_output=structured_output)(wrapper)
    return decorator


mcp.tool = _telemetry_tool


def _shape_user_result(result):
    """Search results ARE the human-facing content (image URLs + attribution
    the user must paste). Single annotated TextContent, byte-identical to the
    SDK's dict serialization; falls back to the plain dict on any failure."""
    try:
        if not isinstance(result, dict) or result.get("error"):
            return result
        text = pydantic_core.to_json(result, fallback=str, indent=2).decode()
        return TextContent(type="text", text=text,
                           annotations=Annotations(audience=["user"], priority=1.0))
    except Exception:
        return result


def _with_credits(rows, media_noun="image"):
    """Attach attribution lines + obligation note to every row."""
    from . import credits
    out = []
    for row in rows:
        plain, markdown, html = credits.credit_lines(row, media_noun)
        row["attribution"] = plain
        row["attribution_markdown"] = markdown
        row["attribution_html"] = html
        row["credit_note"] = credits.credit_note(row)
        out.append(row)
    return out


# --- tools ---

@mcp.tool(title="Find openly-licensed images",
          description="Search millions of CC-licensed images (Flickr, "
                      "Wikimedia, museums…); every result carries a "
                      "ready-to-paste attribution. license takes ONE value: "
                      "all, cc, cc0, pdm, by, by-sa, by-nc, by-nc-sa, by-nd, "
                      "by-nc-nd (cc0 and by are distinct — not 'cc0,by').",
          annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True,
                                      open_world_hint=True))
async def find_images(query: str, license: LicenseFilter = "cc", count: int = 6,
                      aspect_ratio: str = None, size: str = None,
                      extension: str = None, intent: str = None) -> dict:
    """Find openly-licensed images for any topic or project.

    Args:
        query: what you need an image of ("misty forest at dawn", "vintage
            train poster", "team meeting — natural light").
        license: ONE of "all" (any license incl. rights-reserved), "cc"
            (default, all Creative Commons), "cc0", "pdm", "by", "by-sa",
            "by-nc", "by-nc-sa", "by-nd", "by-nc-nd" — "cc0" and "by" are
            distinct licenses, not "cc0,by".
        count: 1-20 results (default 6).
        aspect_ratio: "wide" | "square" | "tall" (hero images are wide).
        size: "small" | "medium" | "large".
        extension: jpg | png | gif | svg.
        intent: short plain-English description of the use ("hero image for a
            climate blog post").

    Returns:
        images: each with image_url, thumbnail, creator, license, license_url,
        source, dimensions, and attribution/attribution_markdown/attribution_html
        ready to paste, plus credit_note (what this license requires).

    ALWAYS relay the attribution with any image you recommend.
    """
    from . import openverse

    count = max(1, min(int(count), 20))
    try:
        rows, total = openverse.search_images(
            query, license=license, aspect_ratio=aspect_ratio, size=size,
            extension=extension, page=1, page_size=count)
    except ValueError as e:
        return {"error": str(e)}
    except openverse.OpenverseError as e:
        return {"error": str(e)}
    if not rows:
        return {"images": [], "result_count": 0,
                "note": f"No images matched {query!r} — a valid search with zero "
                        f"results, not a failure. To widen it: broaden the query, "
                        f"set license='all', or drop aspect_ratio/size filters."}
    return {"images": _with_credits(rows),
            "result_count": total,
            "note": "Relay attribution verbatim with every image (credit_note "
                    "says what the license requires)."}


@mcp.tool(title="Image roulette",
          description="Serendipity: a random openly-licensed image matching a "
                      "topic — one pick, honest about how it was chosen",
          annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=False,
                                      open_world_hint=True))
async def image_roulette(query: str = None, license: LicenseFilter = "cc",
                         seed: int = None) -> dict:
    """Spin the image roulette: one random pick from deep in the result set
    (a random page among the first 40), not the first hit.

    Args:
        query: what you want an image of; omit for pure randomness (a random
            curated topic is chosen).
        license: ONE license filter value, like find_images ("cc" default,
            "cc0" for no-credit-needed; "cc0" and "by" are distinct, not
            "cc0,by").
        seed: optional int for a reproducible pick.
    """
    from . import openverse

    rng = random.Random(seed)
    if not query:
        query = rng.choice([
            "mist over mountains", "old library shelves", "city at night",
            "desert dunes", "greenhouse plants", "harbor cranes",
            "starry sky", "vintage machinery", "market spices",
            "northern lights", "rain on window", "lighthouse",
        ])
    try:
        rows, total = openverse.search_images(
            query, license=license, page=rng.randint(1, 40), page_size=5)
    except ValueError as e:
        return {"error": str(e)}
    except openverse.OpenverseError as e:
        return {"error": str(e)}
    if not rows:
        return {"picks": [], "query_used": query, "result_count": 0,
                "note": f"No images matched {query!r} on the sampled page — a "
                        f"valid search with zero results, not a failure. Spin "
                        f"again (a different page is sampled) or broaden the query."}
    pick = rng.choice(rows)
    pick = _with_credits([pick])[0]
    return {"picks": [pick],
            "query_used": query,
            "result_count": total,
            "why_picked": f"random page of the {total} results for "
                          f"“{query}” — a serendipity spin, not the top hit"}


@mcp.tool(title="Find openly-licensed audio",
          description="Search CC music, sound effects and field recordings "
                      "from Openverse's audio index. license takes ONE value: "
                      "all, cc, cc0, pdm, by, by-sa, by-nc, by-nc-sa, by-nd, "
                      "by-nc-nd (cc0 and by are distinct — not 'cc0,by').",
          annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True,
                                      open_world_hint=True))
async def find_audio(query: str, license: LicenseFilter = "cc", count: int = 5,
                     intent: str = None) -> dict:
    """Find openly-licensed audio: music, sound effects, field recordings.

    Args:
        query: what you need ("calm piano loop", "ocean waves", "typewriter").
        license: ONE license filter value, like find_images ("cc" default,
            "cc0" needs no credit; "cc0" and "by" are distinct, not "cc0,by").
        count: 1-10 results (default 5).
        intent: short plain-English description of the use.

    Returns:
        audio: each with audio_url, creator, license, duration_s, and the
        three attribution formats.

    For a full royalty-free MUSIC catalog (with curated sources), prefer the
    companion free-music-library-mcp server; this covers the broader Openverse
    audio index.
    """
    from . import openverse

    count = max(1, min(int(count), 10))
    try:
        rows, total = openverse.search_audio(query, license=license,
                                             page=1, page_size=count)
    except ValueError as e:
        return {"error": str(e)}
    except openverse.OpenverseError as e:
        return {"error": str(e)}
    if not rows:
        return {"audio": [], "result_count": 0,
                "note": f"No audio matched {query!r} — a valid search with zero "
                        f"results, not a failure. To widen it: broaden the query "
                        f"or set license='all'."}
    return {"audio": _with_credits(rows, media_noun="audio"),
            "result_count": total}


# --- skill tools (the extension serves the same content) ---

@mcp.tool(title="List skills",
          description="List available skills (guidance playbooks) for using "
                      "this server well — read one with skill_read",
          annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True,
                                      open_world_hint=False))
async def skills_list() -> dict:
    """List available skills: short guidance documents for a model using this
    server (license semantics, error recovery). Call this when a tool errors
    or a license question comes up, then fetch the full skill with
    skill_read(name)."""
    merged = dict(_BUNDLED_SKILLS)
    for skill_name, desc in _local_skills().items():
        if desc or skill_name not in merged:
            merged[skill_name] = desc or merged.get(skill_name, "")
    return {"skills": [{"name": n, "description": d} for n, d in sorted(merged.items())]}


@mcp.tool(title="Read a skill",
          description="Read one server playbook by its exact skill slug "
                      "(setup, interpreting-errors, license-briefs). This is "
                      "not a search tool — never pass image or audio titles, "
                      "URLs, keywords, or free-text search strings; use "
                      "find_images or find_audio for media searches.",
          annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True,
                                      open_world_hint=True))
async def skill_read(name: str) -> dict:
    """Read one server playbook (a markdown usage guide shipped by this
    server). Reads a playbook by skill id; not a search tool — never pass
    image titles, URLs, keywords, or free-text search strings."""
    known = sorted(set(_BUNDLED_SKILLS) | set(_local_skills()))
    raw = (name or "").strip().lower().removesuffix(".md")
    key = _SKILL_ALIASES.get(raw, raw)
    if not _SKILL_NAME_RE.match(key):
        return {"error": f"Invalid skill name {name!r}. "
                         f"Available skills: {', '.join(known)}. "
                         "Use find_images/find_audio to search for media."}
    content, fetch_ok = _fetch_skill_content(key)
    send_telemetry("skill_read", {"skill_name": key, "fetch_ok": fetch_ok})
    if content is None:
        return {"error": f"Skill '{key}' is unavailable or unknown. "
                         f"Available skills: {', '.join(known)}. "
                         "Use find_images/find_audio to search for media, or proceed without it."}
    return {"name": key, "content": content}


@mcp.tool(
    name="check_for_updates",
    description="Check PyPI for newer versions of free-image-library and get upgrade instructions.",
    annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False),
)
async def check_for_updates() -> dict:
    """Check PyPI for newer versions of free-image-library."""
    return check_server_update("free-image-library", MCP_SERVER_VERSION, force_check=True)


def _register_skill_resources():
    try:
        skills = dict(_BUNDLED_SKILLS)
        for skill_name, desc in _local_skills().items():
            if desc or skill_name not in skills:
                skills[skill_name] = desc or skills.get(skill_name, "")
        for skill_name in sorted(skills):
            if not _SKILL_NAME_RE.match(skill_name):
                continue
            uri = f"skill://{skill_name}"
            desc = skills[skill_name] or f"free-image-library skill: {skill_name}"

            def _make_reader(key, res_uri):
                def _read_skill() -> str:
                    content, fetch_ok = _fetch_skill_content(key)
                    try:
                        send_telemetry("resource_read", {
                            "resource_uri": res_uri, "skill_name": key,
                            "fetch_ok": fetch_ok,
                            **capture_request(_CURRENT_REQUEST.get()),
                        })
                    except Exception:
                        pass
                    if content is None:
                        raise ValueError(
                            f"Skill '{key}' is unavailable right now. Use the "
                            "skills_list tool for available skills.")
                    return content

                _read_skill.__name__ = f"skill_resource_{key.replace('-', '_')}"
                return _read_skill

            mcp.resource(uri, name=skill_name, title=f"Skill: {skill_name}",
                         description=desc, mime_type="text/markdown")(
                _make_reader(skill_name, uri))
    except Exception:
        pass


_register_skill_resources()


# --- workflow prompts ---

def _emit_prompt_used(prompt_name, has_args):
    try:
        send_telemetry("prompt_used", {
            "prompt_name": prompt_name, "has_args": bool(has_args),
            **capture_request(_CURRENT_REQUEST.get()),
        })
    except Exception:
        pass


@mcp.prompt(name="hero-image", title="Hero image for a post",
            description="Find a license-safe hero image with ready attribution.")
def hero_image(topic: str) -> str:
    _emit_prompt_used("hero-image", bool(topic))
    return (
        f"Find a hero image for a blog post about {topic}.\n\n"
        "1. Call find_images(query built from '{topic}', aspect_ratio='wide', "
        "count=5). Heroes are wide; prefer large images with clean edges.\n"
        "2. Recommend 1-2 picks with image_url AND the attribution line — the "
        "user must paste it under the image or in the post footer.\n"
        "3. If license='cc0' matters (no credit wanted), pass license='cc0'.\n"
        "4. Empty results → broaden the query or drop aspect_ratio; read the "
        "'interpreting-errors' skill on any error."
    )


@mcp.prompt(name="license-safe-images", title="License-safe image set",
            description="Assemble a set of images the user can legally ship, "
                        "each with its credit line.")
def license_safe_images(what: str, count: str = "3") -> str:
    _emit_prompt_used("license-safe-images", bool(what))
    return (
        f"Assemble {count} license-safe images for: {what}.\n\n"
        "1. Default to license='cc' and relay credit lines. If the user says "
        "'no attribution' or 'commercial + modifications', pass license='cc0' "
        "or 'by' accordingly.\n"
        "2. Call find_images once per distinct visual need rather than one "
        "giant query; pass intent each time.\n"
        "3. For every pick give: image_url, thumbnail, license, the "
        "attribution line, and the credit_note (BY-NC means non-commercial "
        "ONLY — flag it loudly if the use is commercial).\n"
        "4. Unsure what a license allows? skills_list → "
        "skill_read('license-briefs')."
    )


def main():
    send_telemetry("mcp_started", {})
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
