# Changelog

## 0.2.1 — 2026-12-27

- **Skills performance**: the skills catalog is built concurrently
  (`ThreadPoolExecutor`, 8 workers) and cached for 10 minutes, so repeated
  `skills/list`, `skills/get`, and skill resource reads are instant. The
  bundled `skills/` directory remains the offline fallback when GitHub fails.
- **One canonical layout and loader**: skills live only at
  `skills/<name>/SKILL.md`; the duplicate flat copies and second loader are
  gone. The extension, `skill://` resources, and `skills_list` / `skill_read`
  all use `skills_catalog.fetch_skill_markdown`.
- **Instructions**: server instructions and `skills_list` / `skill_read`
  descriptions now prefer the native `io.modelcontextprotocol/skills`
  extension when advertised, and mark the tools as the fallback.

## 0.2.0 — 2026-12-25

Skills-over-MCP extension and license-filter schema visibility.

- **Skills over MCP extension** (`io.modelcontextprotocol/skills`, SEP-2640):
  advertises `directoryRead` and serves `skills/list`, `skills/get`,
  `resources/directory/read`, and `skill://<name>/SKILL.md` resources from the
  same GitHub-first loader. Existing `skills_list` / `skill_read` tools remain.
- **Telemetry**: `skills_ext_supported` on capability-carrying events and a
  `skills_ext_called` event per extension request.
- **License filter schema**: `find_images`, `image_roulette` and `find_audio`
  now show the allowed `license` values (enum) in the tool schema and
  description — `cc0` and `by` are distinct values, not `cc0,by`. Runtime
  normalization and the existing `Unknown license … Candidates` error are
  unchanged.
- **Skill discoverability**: `license-briefs` description now covers license,
  CC0, CC BY, attribution and commercial use, and the skill lists the valid
  filter values. `skill_read` description clarifies it reads a playbook slug,
  not a media search.
- Requires Python ≥3.11 and `mcp[skills]>=2.4.1,<3`.

## 0.1.6 — 2026-12-11

Error-reduction & input normalization fixes, no breaking API change.

- **Absorb multi-license strings and SPDX variants.** `find_images` and
  `find_audio` now normalize comma-separated multi-license filters (e.g.
  `"cc0, by"` or `"PDM, CC0"`), `CC-*` / `CC_` SPDX forms, and versioned
  suffixes like `CC-BY-4.0`, routing mixed specific-CC + public-domain filters to
  Openverse's `license=` parameter without raising validation errors.
- **Clarify `skill_read` guidance.** Updated `skill_read` descriptions and error
  responses to list valid skill slugs and redirect media searches to
  `find_images` and `find_audio`.

## 0.1.5 — 2026-11-27

Discovery, no API change.

- **Registered in the official MCP registry.** The README now carries the
  `mcp-name` marker PyPI ownership validation requires, and the release
  workflow publishes `server.json` to the registry after PyPI, authenticating
  with GitHub OIDC so no long-lived token can expire.
- **Release gate reports npm failures.** A failed npm publish used to leave the
  workflow green. It now fails.

## 0.1.4 — 2026-11-24

Error classification fixes, no API change.

- **Zero-result searches are successes.** `find_images`, `image_roulette` and
  `find_audio` now return an empty list plus a `note` instead of an `error`
  object, so a real search with no matches is no longer reported as a failed
  call. The query-broadening hint is kept as guidance in `note`.
- **Upstream 5xx is transient.** Openverse HTTP 500/502/504 now reads
  `[TRANSIENT: retry once]` (not `[INPUT_FIXABLE]`); the argument advice is
  reserved for 4xx responses, where it belongs.
- `skills/interpreting-errors.md` updated to match both shapes.

## 0.1.3

Prior release. See git history for details.
