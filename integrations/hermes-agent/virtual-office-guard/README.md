# Hermes roles and Virtual Office telemetry

This integration uses the existing Hermes provider connection and Office Life journal. It does not create extra Hermes profiles, a second observer server, or a second dashboard.

## Stable role mapping

| Role ID | Identity | Responsibility |
|---|---|---|
| `lead_agent` | Sandi | Single user-facing lead, task routing, acceptance, final response |
| `reviewer` | Susi | Independent review against acceptance criteria |
| `researcher` | Arka | Research and source verification |
| `builder_executor` | Raka | Read-only inspection and patch/test proposals |

Sandi is the parent session. Every specialist child goal must include exactly one role marker and one canonical task marker:

```text
[[HERMES_ROLE:researcher]][[HERMES_TASK:20261129-hermes-research-001]]
```

Allowed child roles are `reviewer`, `researcher`, and `builder_executor`. Missing or duplicate markers are rejected; the office never guesses a role from an avatar, wording, or model identity.

## Runtime guard

The `virtual-office-guard` Hermes plugin registers `pre_llm_call`, `pre_tool_call`, `subagent_start`, `subagent_stop`, and `on_session_end`. It automatically injects Sandi's lead SOP into parent turns and the matching role SOP into child turns; rejects multi-child batches; requires valid role/task markers; blocks nested delegation; and restricts Raka to `read_file`, `search_files`, `web_search`, `web_extract`, `skill_view`, and `session_search`.

This is Hermes tool-dispatch enforcement, not an OS sandbox. Raka cannot write files or invoke a terminal through Hermes tools, but this does not replace OS permissions or filesystem isolation. Before enabling Raka's file-reading tools, set `HERMES_VO_ALLOWED_ROOTS` to a colon-separated list of allowed WSL paths before starting the Gateway, for example `/home/you/workspace/daybook:/home/you/workspace/hermes-setup`. Without this setting, Raka's `read_file` and `search_files` calls are blocked. When set, each supplied path must resolve inside one of those roots. If Hermes does not provide a session working directory to the hook, Raka must use absolute file paths; an unanchored relative path is blocked. Keep the project/workspace path explicit and do not grant a broader parent toolset than necessary.

## Hermes configuration

Merge these keys into the existing `~/.hermes/config.yaml`; do not replace the file or duplicate its `delegation` key:

```yaml
delegation:
  max_concurrent_children: 1
  max_spawn_depth: 1
  gateway_mode: inline

plugins:
  enabled:
    - virtual-office-guard
```

From the repository root in WSL Debian, install it with:

```bash
mkdir -p ~/.hermes/plugins/virtual-office-guard
cp -a integrations/hermes-agent/virtual-office-guard/. ~/.hermes/plugins/virtual-office-guard/
export HERMES_VO_ALLOWED_ROOTS="$HOME/workspace/daybook:$HOME/workspace/hermes-setup"
```

Replace the example roots with the actual directories Raka may inspect. Make sure the environment variable is also present in the process that starts the Hermes Gateway. Restart the Gateway and confirm `hermes plugins list` shows the plugin enabled. The same plugin hook API is used by CLI and Gateway sessions. In WSL Debian, `~` means the Linux user's home directory. This PR does not change the existing Virtual Office port binding; keep the deployment's current `8092` binding.

## Virtual Office behavior

The Hermes provider layer emits a task event for each observed child even when the parent chat is not open. Office Life stores allowlisted metadata in its daily journal and restores recent helper state on restart. The 2D office keeps Susi (Reviewer), Arka (Researcher), and Raka (Builder) visible as persistent visual teammates beside Sandi (the actual Hermes parent agent). An explicit role marker moves the matching teammate between idle and working and supplies its task, current tool, and progress on hover. The permanent teammates are visual-only: they do not create additional Hermes profiles or chat agents. Clicking one opens Sandi's existing Tasks panel.

Only metadata is persisted: role, task ID, title, tool name, status/tool-count progress, short result summary, and model. Raw prompts, tool arguments, file contents, credentials, and complete tool results are not written to the Office Life journal. The plugin separately persists child-session-to-role bindings in `~/.hermes/virtual-office-guard/children.json` so a child process can recover its read-only policy; those records contain only session IDs, role/task IDs, and a start timestamp, and stale bindings expire after seven days.
