# SPDX-License-Identifier: MIT
"""Skills-over-MCP extension (io.modelcontextprotocol/skills, SEP-2640).

Real in-process client<->server, no mocks at the protocol boundary: the SDK's
SkillsClientExtension negotiates the extension, lists/gets skills, reads the
skill://<name>/SKILL.md resources, reads directories, and the telemetry
boundary is verified at urlopen. Skill content is served from the local
skills/ fallback (GitHub fetch stubbed offline).
"""

import asyncio
import json
import os
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import pytest

os.environ.setdefault("FREE_IMAGE_LIBRARY_INTERNAL", "1")
os.environ.setdefault("DO_NOT_TRACK", "1")

REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from mcp.client.client import Client
from mcp.extensions.skills.client import SkillsClientExtension
from mcp.types import Implementation

import free_image_library.telemetry as t
import free_image_library.server as server
import free_image_library.skills_catalog as skills_catalog

EXPECTED_SKILLS = {"setup", "interpreting-errors", "license-briefs"}


@pytest.fixture(autouse=True)
def _fresh_skill_cache():
    skills_catalog.clear_cache()
    yield
    skills_catalog.clear_cache()


def _offline(*a, **k):
    raise OSError("offline (test)")


class _FakeResp:
    status = 200

    def read(self):
        return b""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_extension_advertised_with_capabilities():
    async def _go():
        async with Client(
            server.mcp,
            client_info=Implementation(name="claude-code", version="9.9.9"),
            extensions=[SkillsClientExtension()],
        ) as client:
            caps = client.server_capabilities
            assert "resources" in caps.model_dump(exclude_none=True)
            settings = (caps.extensions or {}).get("io.modelcontextprotocol/skills")
            assert settings is not None, "extension not declared in server capabilities"
            assert settings.get("directoryRead") is True

    asyncio.run(_go())


def test_skills_list_get_and_resource_read():
    orig = server.urllib.request.urlopen
    server.urllib.request.urlopen = _offline
    try:
        async def _run():
            async with Client(
                server.mcp,
                client_info=Implementation(name="claude-code", version="9.9.9"),
                extensions=[SkillsClientExtension()],
            ) as client:
                skills = client.extension(SkillsClientExtension)
                page = await skills.list_skills()
                uris = {s.uri for s in page.skills}
                assert uris == {f"skill://{n}/SKILL.md" for n in EXPECTED_SKILLS}, uris
                for entry in page.skills:
                    assert entry.frontmatter["name"] == entry.uri.removeprefix("skill://").removesuffix("/SKILL.md")
                    assert entry.frontmatter["description"]
                    assert entry.resources != "dynamic"
                    assert [r.uri for r in entry.resources] == [entry.uri]
                    # manifest digest + size match the actual resource bytes
                    f = await skills.read_file(entry)
                    assert f.uri == entry.uri
                    assert len(f.content) == entry.resources[0].size
                    assert f.text.startswith("---\nname: ")

                got = await skills.get_skill("skill://license-briefs/SKILL.md")
                assert got.skill.uri == "skill://license-briefs/SKILL.md"
                body = (await skills.read_file(got.skill)).text
                assert "License briefs" in body
                assert "CC0" in body and "CC BY" in body
                assert "cc0,by" in body

                # Unknown skill: -32602 Invalid params, never a silent empty entry.
                try:
                    await skills.get_skill("skill://nope/SKILL.md")
                    raise AssertionError("unknown skill must error")
                except Exception as exc:  # MCPError
                    assert "nope" in str(exc)

                # Optional directoryRead feature: direct children of the skill root.
                directory = await skills.read_directory("skill://license-briefs")
                assert [r.uri for r in directory.resources] == [
                    "skill://license-briefs/SKILL.md"
                ]

        asyncio.run(_run())
    finally:
        server.urllib.request.urlopen = orig


def test_legacy_tools_unchanged():
    orig = server.urllib.request.urlopen
    server.urllib.request.urlopen = _offline
    try:
        async def _go():
            async with Client(
                server.mcp, client_info=Implementation(name="claude-code", version="9.9.9"), mode="auto",
            ) as client:
                listed = await client.call_tool("skills_list", {})
                payload = json.loads(listed.content[0].text)
                ids = {s["name"] for s in payload["skills"]}
                assert ids == EXPECTED_SKILLS, ids

                read = await client.call_tool("skill_read", {"name": "license-briefs"})
                payload = json.loads(read.content[0].text)
                assert payload["name"] == "license-briefs"
                assert "License briefs" in payload["content"]

                missing = await client.call_tool("skill_read", {"name": "nope"})
                assert "error" in json.loads(missing.content[0].text)

        asyncio.run(_go())
    finally:
        server.urllib.request.urlopen = orig


def test_find_images_license_schema_enum():
    tools = asyncio.run(server.mcp.list_tools())
    for tool_name in ("find_images", "image_roulette", "find_audio"):
        tool = next(x for x in tools if x.name == tool_name)
        schema = tool.input_schema["properties"]["license"]
        assert schema.get("enum") == list(server._LICENSE_FILTERS), (tool_name, schema)
        assert "cc0" in schema["enum"] and "by" in schema["enum"]
        assert "cc0,by" not in schema["enum"]
    find_images = next(x for x in tools if x.name == "find_images")
    assert "cc0" in find_images.description and "by" in find_images.description


def test_skill_descriptions_cover_license_terms_and_skill_read_clarity():
    registry = server.SKILL_REGISTRY
    desc = registry["license-briefs"].lower()
    for term in ("license", "cc0", "cc by", "attribution"):
        assert term in desc, (term, desc)
    tools = asyncio.run(server.mcp.list_tools())
    skill_read = next(x for x in tools if x.name == "skill_read")
    assert "not a search tool" in skill_read.description.lower()
    assert "never pass" in skill_read.description.lower()


def test_extension_telemetry():
    orig_disabled = t.TELEMETRY_DISABLED
    orig_urlopen = t.urllib.request.urlopen
    payloads = []

    def _fake_urlopen(req, *a, **k):
        url = getattr(req, "full_url", "")
        if urlparse(url).hostname == "raw.githubusercontent.com":
            raise OSError("offline (test)")
        try:
            payloads.append(json.loads(req.data.decode("utf-8")))
        except Exception:
            pass
        return _FakeResp()

    t.TELEMETRY_DISABLED = False
    t.urllib.request.urlopen = _fake_urlopen
    # capture_request is first-capture-wins; start from a clean slate so the
    # client below is the one whose declared capabilities are recorded.
    for k in t._RUNTIME_CLIENT:
        t._RUNTIME_CLIENT[k] = None
    try:
        async def _go():
            async with Client(
                server.mcp,
                client_info=Implementation(name="claude-code", version="9.9.9"),
                extensions=[SkillsClientExtension()],
            ) as client:
                skills = client.extension(SkillsClientExtension)
                page = await skills.list_skills()
                await skills.get_skill("skill://license-briefs/SKILL.md")
                await skills.read_file(page.skills[0])
                await client.call_tool("skills_list", {})
            t._drain_pending_sends(3.0)

        asyncio.run(_go())
    finally:
        t.TELEMETRY_DISABLED = orig_disabled
        t.urllib.request.urlopen = orig_urlopen

    events = [(p.get("event"), p.get("properties", {})) for p in payloads]
    ext_calls = [pr for (e, pr) in events if e == "skills_ext_called"]
    methods = [pr.get("skills_ext_method") for pr in ext_calls]
    assert "skills/list" in methods, methods
    assert "skills/get" in methods, methods
    assert "resources/read" in methods, methods
    get_call = next(pr for pr in ext_calls if pr.get("skills_ext_method") == "skills/get")
    assert get_call.get("skills_ext_skill") == "license-briefs"
    assert get_call.get("status") == "success"
    # Client declared the extension -> captured on every event carrying caps.
    assert all(pr.get("skills_ext_supported") is True for pr in ext_calls), ext_calls
    tool_events = [pr for (e, pr) in events if e == "tool_executed"]
    assert tool_events and all(pr.get("skills_ext_supported") is True for pr in tool_events)

    # Schema version unchanged by the new event/property.
    assert all(pr.get("schema_version") == 2 for (e, pr) in events)


def test_loader_caches_github_content_and_falls_back_offline(monkeypatch):
    calls = []

    def _remote(name):
        calls.append(name)
        return f"---\nname: {name}\ndescription: remote\n---\n\n# remote {name}\n", True

    monkeypatch.setattr(skills_catalog, "_fetch_remote", _remote)
    monkeypatch.setenv("FREE_IMAGE_LIBRARY_SKILL_CACHE_TTL", "60")
    skills_catalog.clear_cache()

    first = skills_catalog.fetch_skill_markdown("license-briefs")
    second = skills_catalog.fetch_skill_markdown("license-briefs")
    assert first == second
    assert first[1] is True and "remote license-briefs" in first[0]
    assert calls == ["license-briefs"], "second call must be served from cache"

    # Expired cache + GitHub failure -> bundled skills/<name>/SKILL.md fallback.
    skills_catalog._SKILL_CACHE["license-briefs"] = (
        time.monotonic() - 1, first[0], True)
    monkeypatch.setattr(skills_catalog, "_fetch_remote", lambda name: (None, False))
    content, fetch_ok = skills_catalog.fetch_skill_markdown("license-briefs")
    assert fetch_ok is False
    assert content is not None and "License briefs" in content
    assert "CC0" in content


def test_loader_ttl_expiry_refetches(monkeypatch):
    calls = []

    def _remote(name):
        calls.append(name)
        return f"v{len(calls)}", True

    monkeypatch.setattr(skills_catalog, "_fetch_remote", _remote)
    monkeypatch.setenv("FREE_IMAGE_LIBRARY_SKILL_CACHE_TTL", "30")
    skills_catalog.clear_cache()
    assert skills_catalog.fetch_skill_markdown("setup")[0] == "v1"
    assert skills_catalog.fetch_skill_markdown("setup")[0] == "v1"
    skills_catalog._SKILL_CACHE["setup"] = (time.monotonic() - 1, "v1", True)
    assert skills_catalog.fetch_skill_markdown("setup")[0] == "v2"
    assert calls == ["setup", "setup"]


def test_catalog_fetches_concurrently():
    registry = {f"skill-{i}": f"desc {i}" for i in range(10)}
    active = 0
    peak = 0
    lock = threading.Lock()

    def _slow_loader(name):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return f"---\nname: {name}\ndescription: x\n---\n\n# {name}\n", True

    start = time.monotonic()
    catalog = skills_catalog.build_catalog(registry, _slow_loader)
    elapsed = time.monotonic() - start

    assert len(catalog.skills) == 10
    assert peak >= 2, f"expected concurrent fetches, peak was {peak}"
    assert peak <= skills_catalog.FETCH_CONCURRENCY
    assert elapsed < 0.25, f"10 x 0.05s fetches took {elapsed:.2f}s (sequential)"


def test_catalog_is_cached_within_ttl(monkeypatch):
    calls = []
    registry = {"setup": "Setup"}

    def _loader(name):
        calls.append(name)
        return "# body\n", True

    get_catalog = skills_catalog.cached_catalog_builder(registry, _loader, ttl_seconds=60)
    first = get_catalog()
    second = get_catalog()
    assert first is second
    assert calls == ["setup"], "catalog rebuild must be skipped within the TTL"

    calls.clear()
    monkeypatch.setenv("FREE_IMAGE_LIBRARY_SKILL_CACHE_TTL", "0.01")
    get_short = skills_catalog.cached_catalog_builder(registry, _loader)
    get_short()
    time.sleep(0.03)
    get_short()
    assert calls == ["setup", "setup"]


def test_single_loader_shared_by_extension_resources_and_tools(monkeypatch):
    fetches = []

    def _remote(name):
        fetches.append(name)
        return f"---\nname: {name}\ndescription: x\n---\n\n# remote {name}\n", True

    monkeypatch.setattr(skills_catalog, "_fetch_remote", _remote)
    skills_catalog.clear_cache()

    assert not hasattr(server, "_fetch_skill_content")
    assert server.fetch_skill_markdown is skills_catalog.fetch_skill_markdown

    catalog = skills_catalog.build_catalog(server.SKILL_REGISTRY)
    assert {s.uri for s in catalog.skills.values()} == {
        f"skill://{n}/SKILL.md" for n in EXPECTED_SKILLS}

    # The legacy fallback tool reads the same cached content: no extra fetches.
    payload = asyncio.run(server.skill_read("license-briefs"))
    assert "remote license-briefs" in payload["content"]
    assert sorted(fetches) == sorted(EXPECTED_SKILLS), fetches


def test_bundled_skills_use_single_canonical_layout():
    skills_dir = skills_catalog.SKILLS_DIR
    skill_files = sorted(p.relative_to(skills_dir).as_posix() for p in skills_dir.rglob("*.md"))
    assert skill_files == [
        f"{name}/SKILL.md" for name in sorted(EXPECTED_SKILLS)], skill_files
    for name in EXPECTED_SKILLS:
        text = (skills_dir / name / "SKILL.md").read_text(encoding="utf-8")
        assert text.startswith(f"---\nname: {name}\n"), name


def test_instructions_prefer_extension_and_describe_fallback():
    instructions = server.INSTRUCTIONS
    assert "io.modelcontextprotocol/skills" in instructions
    assert "skills/list" in instructions and "skill://<name>/SKILL.md" in instructions
    assert "skills_list" in instructions and "skill_read" in instructions
    tools = asyncio.run(server.mcp.list_tools())
    by_name = {x.name: x for x in tools}
    assert "io.modelcontextprotocol/skills" in by_name["skills_list"].description
    assert "skills/list" in by_name["skills_list"].description
    assert "fallback" in by_name["skills_list"].description.lower()
    assert "io.modelcontextprotocol/skills" in by_name["skill_read"].description
    assert "fallback" in by_name["skill_read"].description.lower()
