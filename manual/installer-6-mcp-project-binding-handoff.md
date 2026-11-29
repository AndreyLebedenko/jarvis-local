# Installer task 6: MCP project binding (human handoff)

Human-run, per Testing protocol item 4 (`CLAUDE.md`). It needs a live Jarvis in
`--mcp-mode` (speakers, the configured TTS) and a real Claude Code client, so the
agent prepared it and ran none of the live parts. The agent did run, in scratch
folders, the commands of Step 0, Step 1 (the `init` command only), Step 2, and the
Step 7 script against a synthetic journal of two sessions made with the real
`JournalStore` (output in "Dry-run output"). It never started Jarvis or Claude Code.
Card: `tasks/task-installer-6-mcp-project-binding.md`.

What it answers: when Claude Code is started in a project directory and calls `speak`,
is the answer journaled in a session labelled with that project (`session.json` holds
`"project": "<id>"`); when it is started in a plain directory, is the answer journaled
in a separate, unlabelled session (no `session.json`); and does the `speak` result report
the applied project (`project`: `{id, name}` or `null`).

Documentation debt, stated on purpose: the user documentation of the installer story
(story task 12) is not written. This handoff does not rely on it. Everything it needs is
named below with its source, and the facts the checks compare against come from your own
machine (Step 0 and Step 2), not from this text.

Privacy: nothing leaves this machine. `spoken_text` is given in every call, so the voice
guide pass (the local Ollama model) is not used; only TTS speaks the short text.

## Literal references

- All paths below assume the repository is `D:\AI\Jarvis` (the Jarvis folder, the one
  that holds `Jarvis.cmd` and `config.toml`; source: `app_home()`,
  `src/jarvis/core/config.py:51`). Replace the prefix if yours is elsewhere. Commands
  run in Windows PowerShell and start with their own `cd`.
- Start Jarvis in MCP mode: `Jarvis.cmd --mcp-mode` (`Jarvis.cmd` line 9 runs
  `.venv\Scripts\python.exe -m jarvis --status-console %*`; the flag is `--mcp-mode`,
  `parse_args` in `src/jarvis/app.py:3571`). Only one Jarvis may run at a time: close
  any running Jarvis first. Shutdown: the hotkey `Ctrl+Alt+Q`
  (`HotkeySettings.shutdown`, `src/jarvis/core/config.py:166`, overridable in the
  `[hotkeys]` section of `config.toml`), or close the console window.
- `[mcp_mode]` keys (`McpModeSettings`, `src/jarvis/core/config.py:528-541`): `port`
  (default `47821`), `token_file` (default `mcp_mode.token`, relative to the folder that
  holds `config.toml`, `runtime_paths` in `src/jarvis/core/runtime_paths.py:70-77`),
  `max_project_chars` (default `1024`; not needed here). `config.toml` is read from the
  Jarvis folder (`default_config_path`, `src/jarvis/core/config.py:2502`). A key absent
  from `config.toml` means the code default.
- `[journal]` keys (`JournalSettings`, `src/jarvis/core/config.py:599-601`): `enabled`
  (default `true`) and `root` (default `journal`, resolved against the folder that holds
  `config.toml`). One session is one folder `<root>\<session id>\` whose name looks like
  `20260717-222941-402ff9` (`new_session_id`, `src/jarvis/journal/events.py:142`), with
  `events.jsonl` (`src/jarvis/journal/store.py:25`) in it. A labelled session also holds
  `session.json` (`SESSION_METADATA_FILE_NAME`, `src/jarvis/journal/session_metadata.py:14`)
  whose key `project` (`_PROJECT_KEY`, same file, line 19) is the project id. An
  unlabelled session has no `session.json` unless it was renamed.
- Create a project: `.venv\Scripts\python.exe -m jarvis.project init <dir>`
  (`src/jarvis/project/__main__.py`). It prints
  `Created project <root> (name: <name>, id: <id>)`. It refuses a directory inside the
  Jarvis folder (`src/jarvis/project/creation.py:35-41`), so use directories outside
  `D:\AI\Jarvis`. The project is any directory holding `.jarvis.local\project.toml`;
  a caller inside a subfolder belongs to the nearest enclosing project
  (`find_project`, `src/jarvis/project/lookup.py:6`, walks up to the filesystem root).
- The tool: `speak(canvas, spoken_text?, guidance?, project?)`
  (`src/jarvis/mcp_mode/server.py:247`). Claude Code sends its working directory as an
  MCP root, and Jarvis takes the project from it (`src/jarvis/mcp_mode/project_binding.py`).
  The result is JSON containing `"status": "queued"` and `"project"`: `{"id": "<32 hex>",
  "name": "<name>"}` or `null`. If Claude Code also passes a `project` argument itself,
  the result may add `"project_arg_ignored": true`; that is expected and harmless.
- Register the server in Claude Code (README section "Voice guide mode (`--mcp-mode`)"):
  `claude mcp add -s user --transport http jarvis http://127.0.0.1:<port>/mcp --header "Authorization: Bearer <token>"`
  with `<port>` and `<token>` from Step 0. `claude mcp list` shows what is registered; a
  stale `jarvis` entry (other port or token) is removed with
  `claude mcp remove jarvis -s user` before adding.

## Steps

State-independent start: the journal may already hold any number of sessions; the steps
compare the folder before and after, so the start state does not matter. Every step says
what you should see; write down the first step that differs.

### Step 0. This installation's facts

```powershell
cd D:\AI\Jarvis
@'
from jarvis.core.config import default_config_path, load_settings
from jarvis.core.runtime_paths import runtime_paths

settings = load_settings(default_config_path())
paths = runtime_paths(settings)
print("port:", settings.mcp_mode.port)
print("token file:", paths.mcp_token_file)
print("journal root:", paths.journal_root)
print("journal enabled:", settings.journal.enabled)
'@ | .venv\Scripts\python.exe -
```

(The closing `'@` must start at the first column of its line.) You should see four
lines. `journal enabled` must be `True` (if it is `False`, set
`[journal].enabled = true` in `config.toml` for this check and restore it after). Note
the port, the token file, and the journal root. If the token file does not exist yet, it
is created by the first start in Step 3; do Step 3 before registering.

### Step 1. Two directories outside the Jarvis folder

```powershell
cd D:\AI\Jarvis
New-Item -ItemType Directory -Force "$env:TEMP\jarvis-bind-project", "$env:TEMP\jarvis-bind-plain" | Out-Null
.venv\Scripts\python.exe -m jarvis.project init "$env:TEMP\jarvis-bind-project" --name BindProject
```

You should see `Created project ...jarvis-bind-project (name: BindProject, id: <32 hex>)`.
Copy the id: it is the one value the checks compare against. If it says
`already exists, the existing project is left untouched`, an earlier run left the
directory: read the id from the `id` line of
`Get-Content "$env:TEMP\jarvis-bind-project\.jarvis.local\project.toml"`.

### Step 2. The plain directory must have no project above it

```powershell
cd D:\AI\Jarvis
$plain = "$env:TEMP\jarvis-bind-plain"
.venv\Scripts\python.exe -c "import sys; from jarvis.project import find_project; print(find_project(sys.argv[1]))" $plain
```

You should see `None`. If it prints a path, some parent of `%TEMP%` is a project:
pick another plain directory (any existing directory outside the Jarvis folder with this
property) and use it in Step 5 instead.

### Step 3. Start Jarvis in MCP mode and register it

```cmd
cd /d D:\AI\Jarvis
Jarvis.cmd --mcp-mode
```

The Status Console opens with the `MCP MODE` badge, and its Status tab shows a "Voice
guide" block with the server state and the port from Step 0 (README, section on the
Status Console header). Then, once (skip if `claude mcp list` already shows
`jarvis` with this port and token):

```powershell
claude mcp add -s user --transport http jarvis http://127.0.0.1:47821/mcp --header "Authorization: Bearer <token>"
```

Replace `47821` with the port from Step 0 and `<token>` with the whole contents of the
token file. `claude mcp list` should show `jarvis` as connected.

### Step 4. Record the journal before the calls

```powershell
$root = "<journal root from Step 0>"
$before = @(Get-ChildItem $root -Directory | Where-Object { $_.Name -match '^\d{8}-\d{6}-' } | ForEach-Object Name)
$before.Count
```

(Keep this PowerShell window open: `$before` and `$root` are used in Step 7.)

### Step 5. Call `speak` from the project directory

In a new terminal:

```powershell
cd "$env:TEMP\jarvis-bind-project"
claude
```

At the Claude Code prompt type exactly:

```
Call the jarvis speak tool once with canvas "Binding check project" and spoken_text "Check project.". Then show me the raw JSON result of the tool.
```

Allow the tool call when Claude Code asks. You should hear "Check project." and the
result you are shown must contain `"status": "queued"` and
`"project": {"id": "<the id from Step 1>", "name": "BindProject"}`. A
`"project": null` here is a failure of the binding. Wait until the speech has ended and
ten seconds more, then leave Claude Code (`/exit`).

### Step 6. Call `speak` from the plain directory

```powershell
cd $plain
claude
```

(`$plain` as defined in Step 2, or the replacement you chose there.) At the prompt type
exactly:

```
Call the jarvis speak tool once with canvas "Binding check plain" and spoken_text "Check plain.". Then show me the raw JSON result of the tool.
```

Allow the tool call. You should hear "Check plain." and the result must contain
`"status": "queued"` and `"project": null`. Wait until the speech has ended and ten
seconds more, then `/exit`.

### Step 7. Read the journal

In the PowerShell window of Step 4:

```powershell
$new = @(Get-ChildItem $root -Directory | Where-Object { $_.Name -match '^\d{8}-\d{6}-' -and $before -notcontains $_.Name })
"new session folders: $($new.Count)"
foreach ($dir in $new) {
    "== $($dir.Name)"
    $meta = Join-Path $dir.FullName "session.json"
    if (Test-Path $meta) { Get-Content -Raw -Encoding UTF8 $meta } else { "(no session.json)" }
    Get-Content -Encoding UTF8 (Join-Path $dir.FullName "events.jsonl") | ForEach-Object { ($_ | ConvertFrom-Json).text }
}
```

You should see:

- `new session folders: 2`;
- one folder whose only event text is `Binding check project` and whose `session.json`
  contains `"project": "<the id from Step 1>"`;
- one folder whose only event text is `Binding check plain` and that prints
  `(no session.json)`.

Pass: the three statements above hold. Fail and what it means: `new session folders: 1`
(both answers in one session, routing did not split them); both folders unlabelled or the
project folder unlabelled (the roots were not used); a `session.json` with `project` in
the plain folder (a project was found above the plain directory, recheck Step 2).

### Step 8. Clean up

Stop Jarvis (`Ctrl+Alt+Q`), then
`Remove-Item -Recurse -Force "$env:TEMP\jarvis-bind-project", "$env:TEMP\jarvis-bind-plain"`.
The two new session folders under the journal root are real journal data: delete them in
the Journal view, or leave them. If you registered the server only for this check:
`claude mcp remove jarvis -s user`.

## What to report back

The two `speak` results as Claude Code showed them, the output of Step 7, and the
first step that differed from "You should see", if any.

## Dry-run output (agent, this repository, for comparison only)

```
port: 47821
token file: D:\AI\Jarvis\mcp_mode.token
journal root: D:\AI\Jarvis\journal
journal enabled: True
Created project <temp>\jarvis-bind-project-dryrun (name: BindProject, id: 72ce2b12bab24125906c9394fa77c96d)
None
```

Step 7 against a synthetic journal (one labelled session, one unlabelled):

```
new session folders: 2
== 20260101-100000-aaaaaa
{ "version": 1, "project": "0123456789abcdef0123456789abcdef" }   (printed on several lines)
Binding check project
== 20260101-100100-bbbbbb
(no session.json)
Binding check plain
```

The id of your own project differs; compare against the one Step 1 prints for you.
