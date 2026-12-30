# HA History Tools

Read-only Home Assistant Recorder history via the **built-in Assist / MCP Server**.

## Installation via Home Assistant Marketplace (2026.11+)

1. Open **Settings → Marketplace** and choose **Add from link**.
2. Enter `https://github.com/B-Hartley/ha-history-tools` and connect GitHub if prompted.
3. Choose **Integration** if asked, then install **HA History Tools**.
4. Add `ha_history_tools:` to `configuration.yaml` (or use the opt-in configuration inspection below).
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

- **Get home context**: read the Home Start Here summary and linked exposed entities in one call.
- **Inspect configuration** (MCP administrator, explicit local opt-in): inspect approved YAML, source files and dashboards.
- **Get entity details**: retained for non-MCP Assist clients only. For MCP, use Spook's current-state tools.

## Security requirements

The tools use the **live Assist exposure list** associated with the actual requesting assistant, via `llm_context.assistant`. This is checked against Home Assistant's `async_should_expose` before and after querying. If no requesting assistant is identified, the tool is unavailable. A denied entity causes the entire explicit history request to fail. Activity searches only consider exposed entities. The uploaded text whitelist is **never read in production**.

**Important:** Check that the MCP connection uses the intended Assist assistant. Do not expose these tools through other broad APIs.

## First test sequence

1. Ask whether an exposed test door opened in the last hour. Expect its entity history.
2. Ask: "What activity has there been in the house during the last two hours?"
3. Ask for a deliberately *unexposed* entity's history; it must be denied.
4. Temporarily unexpose a test entity in Home Assistant Assist settings. Check that its history is denied on the next request, then restore exposure.

## Status

The history tools have been used on a live installation; configuration inspection and tool consolidation should be checked after upgrading. If it fails to load or tools are absent, open an issue or share the Home Assistant logs. Do not use as a security enforcement mechanism until the unexposed-entity and revocation tests pass.

Logbook and statistics tools are not included in this first build.

## Recent activity filtering (PR #1 update)

The activity tool now reports only confirmed binary-sensor `off -> on` events and meaningful `person` location transitions. Initial readings and recovery from `unknown`/`unavailable` are ignored, avoiding false activity during Home Assistant restarts. Raw entity history remains unchanged for debugging. Filtering is deliberately conservative: an event at the very start of a query window with no previous known state will not be counted. The activity response reports source truncation if Recorder returns too many changes.

Regression cases are in `tests/test_activity_filter.py` (run with `pytest -q tests/test_activity_filter.py` in a Home Assistant development environment). The tests have not yet been executed against a HA 2026.10 installation.

## One-call home context

Call `ha_history_tools__get_home_context` with `{}` as the first call when you want an overview of the house. It reads `sensor.home_start_here` plus up to nine linked semantic summaries in a single MCP request. It follows only defined summary pointer attributes and includes only entities currently exposed to the requesting Assist assistant. Context is deliberately bounded; large attributes may be omitted. The tool reports which linked summary keys are inaccessible.

For ordinary Assist clients, `ha_history_tools__get_entity_details` can inspect specific exposed entities and bounded attributes. It is no longer registered for MCP; use `spook__get_states` or `spook__describe` on a connection that exposes Spook. Those tools have different access rules.

Neither tool writes to Home Assistant. Both use live exposure checks. The one-call overview is a **current-state snapshot**, not a replacement for `GetEntityHistory`, `GetRecentActivity` or the separate Frigate camera connector. This build still needs a live installation check following restart.


## MCP tool consolidation (0.5.0)

Four redundant tools are no longer exposed by this component on MCP:

| Retired MCP tool | Replacement on an administrator connection |
| --- | --- |
| `ha_history_tools__get_entity_details` | `spook__get_states`, `spook__describe` |
| `ha_history_tools__get_automation_yaml` | `automation__get_config`, `script__get_config`; approved source YAML via configuration inspection |
| `ha_history_tools__list_automation_traces` | `trace__list_traces` or `spook__automation_runs` |
| `ha_history_tools__get_automation_trace` | `trace__get_trace` |

The native tools are not exact wire-format or permission equivalents. In particular, trace responses may differ in detail and pagination. This version assumes these replacement tools are already enabled on the administrator MCP connection. It does not expose or grant new access to any entity, and does not change the exposure checks on the retained history and context tools. The restricted entity-details tool remains available to non-MCP Assist clients.

The old `diagnostic_entities` YAML option is now ignored with a warning and can be deleted. Existing configurations continue to load. Keep `diagnostic_inspection: true` if you use file inspection. The old custom automation/trace readers and their integration dependencies have been removed. Upgrade the complete integration folder, check configuration, restart Home Assistant and refresh the MCP connection. Expect four tools from this component rather than eight.

## Configuration inspection (0.3.0)

Explicitly opt in using:

```yaml
ha_history_tools:
  diagnostic_inspection: true
```

Remove any obsolete diagnostic_entities list. Restart and reconnect an authenticated administrator MCP client. Use ha_history_tools__inspect_configuration with operation list_files, list_dashboards, dashboard_resources, dashboard (path is dashboard ID), read_file (path is listed file), or dependencies (path is entity ID). Follow next_offset for long results.

This reads persisted dashboard storage, approved YAML and custom component source files. Unsaved changes, generated dashboards, arbitrary include directories and runtime integration internals are not covered. Dependency searches are bounded and literal, not a complete dependency graph. No files are written or commands executed. Secret filenames, arbitrary storage records, traversal and symlinks are blocked. Credential masking is best effort only: approved files may still contain sensitive values in arbitrary strings, URLs or code. Enable only for trusted administrator clients. All administrators using the MCP server can access the approved file categories when enabled.

Live testing is required before production installation. Check administrator access, non-admin denial, disabled opt-in denial, storage and YAML dashboards, and redaction against representative local configuration. Configuration validation is not included in this release.


### MCP response compatibility (0.3.1)

Inspection responses now place paged text under result.configuration_text, with offset, next_offset and other metadata alongside it. The top-level content key is avoided because some MCP client adapters interpret it as a transport envelope and discard the payload. No authorization or file-access permissions have changed. This is a targeted compatibility fix; a live MCP round trip is required to confirm the diagnosis.


### Expanded configuration discovery (0.4.0)

The existing opt-in remains unchanged. The inspection tool now discovers YAML dashboards declared directly in configuration.yaml, reads their original files, and follows literal Home Assistant include tags recursively from known configuration roots. Directory includes are supported. YAML is composed without running constructors or resolving secrets. Unreferenced files outside the approved roots, sensitive filenames, symlinks, traversal, media and arbitrary storage remain blocked.

Inventory results no longer stop at 1,000 files. Follow next_offset to obtain every text page; file_count and discovery_failure_count (reported as failure_count for inventory) identify coverage. Dependency scans now work in bounded batches (up to 200 files or approximately 16 MB each), with next_offset representing a file index rather than a character index. Continue until null, aggregate hits and check skipped and discovery_failure_count. Configuration is scanned before integration source code. Search results are literal matches, not a complete semantic graph. Files changing between requests may change pagination.

YAML dashboards defined indirectly through an include in the lovelace section are not yet discovered as named dashboards, though their referenced files may be discoverable. Parent-directory includes are intentionally denied. Configuration validation, public-file metadata and registry-based replacement ranking are separate future work. Inspection remains read-only.

## Optional YAML editing with Spook 6.2

Disabled by default. The editor uses private Python APIs from
[Spook's VS Code backend](https://github.com/frenck/spook/blob/v6.2.0/custom_components/spook/ectoplasms/spook/websocket/editor/folder/folder_write.py).
Install and load Spook 6.2.0 on Home Assistant 2026.12.1 or later first.
Backend changes can break editing. There is no standalone write fallback.

Back up your configuration. Grant only trusted MCP administrators access.
A package can define automations and actions, so granting edits can affect
the whole home. The preview ticket is a sequencing check, not human approval.
Merge existing file names or the following patterns into the existing configuration, for example

```yaml
ha_history_tools:
  diagnostic_inspection: true
  editable_yaml:
    - "packages/**/*.yaml"
    - "dashboards/**/*.yaml"
    - "ui-*.yaml"
```

Check configuration, restart and refresh MCP. Paths must be relative YAML
files under packages/, dashboards/, lovelace/ or root ui-*.yaml. The three patterns above are the only supported wildcards. Directory
patterns include files directly in the named directory and any depth below
it, including future files. The ui- pattern only matches root files.
Wildcard rules exclude ha_history.yaml so the package controlling access
stays outside the recursive grant. Exact filenames still work alongside
patterns, including .yml files. No
linked files, creation, deletion or managed automation files. Remove
editable_yaml and restart to disable writes.

1. Read the file with inspect_configuration. Never use masked text as source.
2. Call ha_history_tools__edit_yaml with operation preview, path, old and new.
   Use one unique literal match, up to 24,000 characters per argument. The
   response includes the starting line, file hashes and a ten-minute preview
   ticket. A new preview replaces the previous one for that administrator/file.
3. After reviewing the proposed replacement, use operation apply, path and
   ticket (the preview value). Spook checks for intervening changes and
   swaps in the draft. No reload or restart is performed.
4. Check Home Assistant configuration before reloading. Preview checks YAML
   syntax and root shape only. For rollback use operation undo, path and
   ticket (the undo value returned by apply). One previous version per
   administrator/file lives in RAM until another apply or restart. Undo
   refuses changed files. Keep independent backups.

The optional filesystem tests in tests/test_editing.py require Spook
installed alongside this component to exercise the real draft writer.

## Optional Hall Lite editor (0.6.0)

Requires the same loaded Spook backend as the YAML editor. This separate
permission defaults to off. It allows authenticated MCP administrators to
read and change executable JavaScript on the Home Assistant origin. Only
enable it for trusted administrators. A page edit can affect signed-in
sessions. Never store secrets in this publicly served file.

Merge these keys into the existing section, preserving other settings.

```yaml
ha_history_tools:
  diagnostic_inspection: true
  edit_hall_lite: true
```

Check configuration, restart Home Assistant and refresh the MCP connection.
Remove the option and restart to disable the tool. No editable_yaml rule
grants this capability. The file must already exist at www/hall-lite.html.

Use ha_history_tools__hall_lite with operation read and follow next_offset
until null. Restart the read if the SHA-256 changes between pages. For
preview provide old and new (one unique match, up to 24,000 characters
each). Review the proposed change before applying. Document boundary checks
do not validate JavaScript or guarantee safety. Use operation apply with
the preview as ticket within ten minutes. Verify the returned hash by
reading again and refresh Hall Lite. Use operation undo with the returned
undo ticket before another save or restart. No path argument is accepted.
