# HA History Tools

Read-only Home Assistant Recorder history via the **built-in Assist / MCP Server**.

## Installation via Home Assistant Marketplace (2026.11+)

1. Open **Settings → Marketplace** and choose **Add from link**.
2. Enter `https://github.com/B-Hartley/ha-history-tools` and connect GitHub if prompted.
3. Choose **Integration** if asked, then install **HA History Tools**.
4. Add `ha_history_tools:` to `configuration.yaml` (or use the opt-in diagnostics configuration below).
5. Check configuration, restart Home Assistant and refresh/reconnect your MCP client.

Future updates are offered under **Settings → Updates**. This is a custom repository, not a listing in the public Marketplace catalog. Until a GitHub release is published, the Marketplace installs the latest default-branch commit.

## Manual installation (Home Assistant 2026.10+)

1. Copy `custom_components/ha_history_tools` into Home Assistant's `/config/custom_components/`.
2. Add the following to your **configuration.yaml**:

   ```yaml
   ha_history_tools:
   ```

3. Use **Developer Tools -> YAML -> Check configuration**.
4. Restart Home Assistant.
5. Check **Settings -> System -> Logs** for any errors mentioning `ha_history_tools`.
6. Make sure your **Model Context Protocol Server** exposes the Assist LLM API and reconnect/refresh your ChatGPT connection. Look for tools `ha_history_tools__get_entity_history` and `ha_history_tools__get_recent_activity`.

There is **no Settings -> Devices & services configuration flow**. The `ha_history_tools:` YAML entry activates this initial version. No external port, token, database configuration or separate MCP instance is needed.

## Tools

- **Get entity history**: request exact entity IDs and a period (1-168 hours; default 24), returning state transitions and local timestamps.
- **Get recent activity**: look for recorded changes from exposed person, motion, door and occupancy entities (default two hours).

Recorder must be running and recording the requested sensors. Its own retention and exclusions still apply. Sensor data cannot establish who moved or prove an absence of movement.

## Security requirements

The tools use the **live Assist exposure list** associated with the actual requesting assistant, via `llm_context.assistant`. This is checked against Home Assistant's `async_should_expose` before and after querying. If no requesting assistant is identified, the tool is unavailable. A denied entity causes the entire explicit history request to fail. Activity searches only consider exposed entities. The uploaded text whitelist is **never read in production**.

**Important:** Check that the MCP connection uses the intended Assist assistant. Do not expose these tools through other broad APIs.

## First test sequence

1. Ask whether an exposed test door opened in the last hour. Expect its entity history.
2. Ask: "What activity has there been in the house during the last two hours?"
3. Ask for a deliberately *unexposed* entity's history; it must be denied.
4. Temporarily unexpose a test entity in Home Assistant Assist settings. Check that its history is denied on the next request, then restore exposure.

## Status

The history tools have been used on a live installation; the new diagnostics still require live validation. If it fails to load or tools are absent, open an issue or share the Home Assistant logs. Do not use as a security enforcement mechanism until the unexposed-entity and revocation tests pass.

Logbook and statistics tools are not included in this first build.

## Recent activity filtering (PR #1 update)

The activity tool now reports only confirmed binary-sensor `off -> on` events and meaningful `person` location transitions. Initial readings and recovery from `unknown`/`unavailable` are ignored, avoiding false activity during Home Assistant restarts. Raw entity history remains unchanged for debugging. Filtering is deliberately conservative: an event at the very start of a query window with no previous known state will not be counted. The activity response reports source truncation if Recorder returns too many changes.

Regression cases are in `tests/test_activity_filter.py` (run with `pytest -q tests/test_activity_filter.py` in a Home Assistant development environment). The tests have not yet been executed against a HA 2026.10 installation.

## One-call home context

Call `ha_history_tools__get_home_context` with `{}` as the first call when you want an overview of the house. It reads `sensor.home_start_here` plus up to nine linked semantic summaries in a single MCP request. It follows only defined summary pointer attributes and includes only entities currently exposed to the requesting Assist assistant. Context is deliberately bounded; large attributes may be omitted. The tool reports which linked summary keys are inaccessible.

The companion `ha_history_tools__get_entity_details` tool accepts `{"entity_ids":["sensor.home_start_here","sensor.home_live_summary"]}` to inspect specific exposed entities and all attributes within size limits.

Neither tool writes to Home Assistant. Both use live exposure checks. The one-call overview is a **current-state snapshot**, not a replacement for `GetEntityHistory`, `GetRecentActivity` or the separate Frigate camera connector. This build still needs a live installation check following restart.


## Automation and script diagnostics (0.2.0)

These additional read-only MCP tools are opt-in and require an active Home Assistant
administrator account. They use the loaded configuration and the same retained
trace data as the Home Assistant automation editor (not an arbitrary file reader).
The existing history tools retain their normal Assist exposure checks.

In `configuration.yaml`, replace the empty `ha_history_tools:` entry with, for example:

```yaml
ha_history_tools:
  diagnostic_entities:
    - automation.example_scheduler
    - script.example_script
```

Add exact automation/script entity IDs as needed; no wildcards. An empty or
absent list denies all diagnostics. Changes to this local list require a restart.
Copy the complete updated integration folder, check configuration, restart and
refresh/reconnect the MCP connection using an administrator account. Diagnostic
approval is independent of normal Assist exposure so that read-only inspection
does not require exposing an automation as an executable Assist device.

- `ha_history_tools__get_automation_yaml`: `{"entity_id":"automation.example_scheduler"}`.
  Returns the loaded raw configuration rendered as YAML, not exact source-file formatting/comments.
- `ha_history_tools__list_automation_traces`: same entity ID, optional `limit` (1–20).
  Returns retained run IDs and timestamps, newest first.
- `ha_history_tools__get_automation_trace`: same entity ID, optional `run_id` (latest by default).
  Returns execution details as JSON text. Follow `next_offset` for long results;
  specify the returned run ID for subsequent pages.

Trace retention is controlled by HA (for example `trace: {stored_traces: 20}`
on an automation). Traces are not created retroactively and automation trace
storage needs a stable automation ID. Some traces may be unavailable after
restart. The integration does not change retention or trigger/modify automations.

**Security:** only approve entities whose configuration and trace contents you
are comfortable sharing with your MCP client. Common credential field names are
masked, but inline secrets, expanded YAML secrets, templates, arbitrary variable
names and historical payloads can still contain sensitive data. These tools are
not a general secret scrubber. No generic file access or execution debugging
commands are exposed. Any authenticated administrator using this MCP server can
read approved diagnostics; the allowlist is not a per-client authorization list.

Unit tests: `pytest -q tests/test_diagnostics.py` in a HA development environment.
Before relying on diagnostics, check that an approved automation returns YAML
and traces, that an unapproved entity is denied, and that a non-admin connection
is denied. Runtime verification is required against the installed HA version.


## Configuration inspection (0.3.0)

Explicitly opt in using:

```yaml
ha_history_tools:
  diagnostic_inspection: true
```

Preserve any existing diagnostic_entities list. Restart and reconnect an authenticated administrator MCP client. Use ha_history_tools__inspect_configuration with operation list_files, list_dashboards, dashboard_resources, dashboard (path is dashboard ID), read_file (path is listed file), or dependencies (path is entity ID). Follow next_offset for long results.

This reads persisted dashboard storage, approved YAML and custom component source files. Unsaved changes, generated dashboards, arbitrary include directories and runtime integration internals are not covered. Dependency searches are bounded and literal, not a complete dependency graph. No files are written or commands executed. Secret filenames, arbitrary storage records, traversal and symlinks are blocked. Credential masking is best effort only: approved files may still contain sensitive values in arbitrary strings, URLs or code. Enable only for trusted administrator clients. All administrators using the MCP server can access the approved file categories when enabled.

Live testing is required before production installation. Check administrator access, non-admin denial, disabled opt-in denial, storage and YAML dashboards, and redaction against representative local configuration. Configuration validation is not included in this release.


### MCP response compatibility (0.3.1)

Inspection responses now place paged text under result.configuration_text, with offset, next_offset and other metadata alongside it. The top-level content key is avoided because some MCP client adapters interpret it as a transport envelope and discard the payload. No authorization or file-access permissions have changed. This is a targeted compatibility fix; a live MCP round trip is required to confirm the diagnosis.


### Expanded configuration discovery (0.4.0)

The existing opt-in remains unchanged. The inspection tool now discovers YAML dashboards declared directly in configuration.yaml, reads their original files, and follows literal Home Assistant include tags recursively from known configuration roots. Directory includes are supported. YAML is composed without running constructors or resolving secrets. Unreferenced files outside the approved roots, sensitive filenames, symlinks, traversal, media and arbitrary storage remain blocked.

Inventory results no longer stop at 1,000 files. Follow next_offset to obtain every text page; file_count and discovery_failure_count (reported as failure_count for inventory) identify coverage. Dependency scans now work in bounded batches (up to 200 files or approximately 16 MB each), with next_offset representing a file index rather than a character index. Continue until null, aggregate hits and check skipped and discovery_failure_count. Configuration is scanned before integration source code. Search results are literal matches, not a complete semantic graph. Files changing between requests may change pagination.

YAML dashboards defined indirectly through an include in the lovelace section are not yet discovered as named dashboards, though their referenced files may be discoverable. Parent-directory includes are intentionally denied. Configuration validation, public-file metadata and registry-based replacement ranking are separate future work. No write access has been added.
