# Installer task 13: standalone project selection, `--workspace` (human handoff)

Human-run, per Testing protocol item 4 (`CLAUDE.md`). It needs a live Jarvis (Ollama with
the configured model, speakers, the configured TTS, a console window), so the agent
prepared it and ran none of the live parts. The agent did run, in a scratch folder, the
commands of Step 1 (the `init` command and the files) and Step 2 (output in "Dry-run
output"). It never started Jarvis, so everything from Step 4 on is unverified until you
run it.
Card: `tasks/done/task-installer-13-standalone-workspace.md`.

What it answers:

1. `Jarvis.cmd --workspace <dir>` on a project that nobody approved starts anyway, logs
   one INFO line naming the project, its id, its resolved root and the grant state, and
   one WARNING that names the state, the root and the exact command to approve it. On an
   approved project the same start logs the INFO line and no warning.
2. A directory that is not a project, or a flag combination that cannot work, fails
   before anything starts, with one line and a dedicated exit code.
3. A term of the project's `pronunciation.toml` is heard in its spoken form in a reply of
   the standalone Jarvis, while the text in the Journal keeps the term as written, and an
   edit of the file applies to the next reply without a restart.
4. The session of the run is labelled with the project id (`session.json`).
5. Optional (Steps 3, 6 and 7, they need one `config.toml` edit): inside the project an
   MCP tool is offered only when it is granted, and a grant made while Jarvis runs applies
   to the next turn. The tools come from a local probe server that touches no network.

Documentation debt, stated on purpose: the user documentation of the installer story
(story task 12) is not written. This handoff does not rely on it. Everything it needs is
named below with its source; the facts the checks compare against come from your own
machine (Step 0) and from what you see and hear.

## Who runs what (split agreed with the owner, 2026-12-07)

Everything that needs no speakers, no microphone and no live model was run by the
agent on 2026-12-07:

- Steps 0, 1 and 2 as written (their output is in "Agent run output" at the end).
- Steps 4 to 9 through `manual/installer_13_agent_run.py`: the real standalone app
  (`build_app` with the project, `wire`, the real `TtsOutput` and `McpHost`) with a
  scripted model, a TTS engine that records the text it is given, and a temporary app
  home, so `project_grants.json`, the journal and `config.toml` of this folder are not
  touched; the probe MCP server runs in its own process and the grant and revoke
  commands are the real ones. Run it yourself with
  `.venv\Scripts\python.exe manual\installer_13_agent_run.py` (exit 0 when every check
  passes). It answers questions 1 (start-up lines, both states), 4, 5, and of question 3
  everything except the sound itself.

Left for you, about five minutes, needs Jarvis stopped beforehand: Steps 0 and 1 (to
get your own project), Step 4 (the two start-up lines in the real log, started by
`Jarvis.cmd`), Step 5 up to and including the label (hear the two words, see the
Journal), and the cleanup of Step 9 without the `revoke` line (nothing was approved).
Steps 2, 3, 6, 7 and 8 are optional for you.

Privacy: nothing leaves this machine. The probe MCP server (Step 3) opens no socket and
reads no file. The model that answers is the local Ollama one.

## Literal references

- All paths below assume the repository is `D:\AI\Jarvis` (the Jarvis folder, the one
  that holds `Jarvis.cmd` and `config.toml`; source: `app_home()`,
  `src/jarvis/core/config.py:51`). Replace the prefix if yours is elsewhere. Commands
  run in Windows PowerShell and start with their own `cd`.
- Start Jarvis: `Jarvis.cmd --workspace "<project dir>"` from a `cmd` prompt in
  `D:\AI\Jarvis` (`Jarvis.cmd` runs `.venv\Scripts\python.exe -m jarvis --status-console
  %*`; the flag is `--workspace DIR`, `parse_args` in `src/jarvis/app.py:3662`). The
  directory is the project root itself, exactly: a subfolder of a project is refused
  (`load_workspace`, `src/jarvis/project/workspace.py`). Only one Jarvis may run at a
  time: close any running Jarvis first. Shutdown: the hotkey `Ctrl+Alt+Q`
  (`HotkeySettings.shutdown`, `src/jarvis/core/config.py:166`, overridable in the
  `[hotkeys]` section of `config.toml`), or close the console window.
- Exit codes (`src/jarvis/app_project.py:20`, `src/jarvis/core/single_instance.py:19`,
  `src/jarvis/app.py:3081-3082`): `6` = the `--workspace` project cannot be loaded
  (one line on stderr, `Cannot start with --workspace: <path>: <problem>`), `2` = an
  argument error (`--workspace` together with `--mcp-mode` or `--personal-proxy`,
  `parse_args`), `3` = another Jarvis is running, `4` and `5` = MCP mode and personal
  proxy start-up failures. The project is checked before the single-instance guard.
- Create a project: `.venv\Scripts\python.exe -m jarvis.project init <dir> --name <name>`
  (`src/jarvis/project/__main__.py`). It prints `Created project <root> (name: <name>,
  id: <id>)`. It refuses a directory inside the Jarvis folder
  (`src/jarvis/project/creation.py`), so use a directory outside `D:\AI\Jarvis`.
- The project request: `<project>\.jarvis.local\project.toml` holds `[project]` and an
  optional `[scope]` with `read = [...]` and `tools = [...]` (`PROJECT.md`, "Architecture:
  project grants"). The request grants nothing by itself.
- Approve, inspect, revoke (`src/jarvis/project/grant_commands.py`):
  `.venv\Scripts\python.exe -m jarvis.project grant <dir>` prints the project and what it
  requests, then asks you to type `yes` (anything else cancels; there is no flag that
  skips the question) and prints `Approved, stored in <file>`;
  `... -m jarvis.project status <dir>` prints `State: APPROVED`, `NOT_APPROVED`,
  `CHANGED` or `MOVED`; `... -m jarvis.project revoke <dir>` removes the approval. The
  approval is stored in `project_grants.json` in the Jarvis folder
  (`RuntimePaths.project_grants_file`, `src/jarvis/core/runtime_paths.py:39`; Step 0
  prints the path). The commands read the default config of the Jarvis folder, as
  Jarvis does.
- Start-up lines (`src/jarvis/project/startup_report.py:37`, called from `run()`,
  `src/jarvis/app.py:3297`, through `report_project_startup`,
  `src/jarvis/app_project.py:40`), in the system log:
  `INFO jarvis.app: Project '<name>' (id <32 hex>) at <resolved root>: grant <state>`
  with `<state>` one of `approved`, `not approved`, `changed since approval`, `moved
  since approval`, `unreadable`; and, for every state but `approved`,
  `WARNING jarvis.app: Project '<name>' at <root> has no approved grant (<state>); no
  MCP tool is offered inside it. To approve it, run: python -m jarvis.project grant
  <root>`.
- The grant is read again at the start of every turn that can use tools
  (`ToolAwareDialog.chat` -> `ProjectToolAccess.begin_turn`,
  `src/jarvis/tools/project_access.py:60`). When the state changed it logs
  `INFO jarvis.tools.project_access: Project grant of <root> is now <state>`; an
  unreadable store logs a WARNING instead.
- Tool rule (`PROJECT.md`, "Architecture: standalone workspace"): inside the project an
  MCP tool is offered and admitted only if it is enabled AND listed in the approved
  `[scope].tools` (the name the model sees); builtin tools are not filtered. A call to a
  tool that is not granted is refused with `Tool not granted for this project: '<name>'`
  (`src/jarvis/tools/interception.py:409`). The log line of a tool call is
  `Calling tool '<name>' via '<server>': ...` (`src/jarvis/tools/interception.py:283`).
- The dictionary file: `<project>\.jarvis.local\pronunciation.toml`
  (`PRONUNCIATION_FILE_NAME`, `src/jarvis/project/pronunciation_loading.py:11`), one
  table `[terms]` of `"term" = "spoken form"`. Standalone replies are spoken through it:
  the file is read for every spoken reply (`TtsOutput.on_request_started`,
  `src/jarvis/audio/tts.py:468`) and applied to each speech unit
  (`TtsOutput._schedule_voiced`, `src/jarvis/audio/tts.py:554`); screen text and the
  journal are not changed. On an invalid file the log has `Pronunciation dictionary not
  applied: <problem>` and the reply is spoken as written.
- Text input: the Journal view of the console window has a text input
  (`README.md:28`, "Journal"); a typed message is a normal turn and its answer is spoken
  while `[tts].enabled` is true (`TtsSettings.enabled`, `src/jarvis/core/config.py:349`,
  the default; the console also has a speech on/off toggle) in every response mode
  (`[response].mode`, default `text`, `config.example.toml:553`).
- The speech language route: `[tts].language_mode` (`TtsSettings.language_mode`,
  `src/jarvis/core/config.py:353`, default `dynamic`) and the routes
  `[tts.languages.ru]`, `[tts.languages.en]` (`config.example.toml`, section `[tts]`).
  The dictionary forms below are Cyrillic, so any Russian route that speaks Cyrillic
  text works; with `language_mode = "en"` the Cyrillic would go to the English voice, so
  do not use that value for this check.
- MCP servers of Jarvis as a client: `[mcp]` and `[mcp.servers.<name>]`
  (`McpSettings`, `McpServerSettings`, `src/jarvis/core/config.py:492-521`; documented in
  `config.example.toml:608-643`). `[mcp].enabled` (default `false`) switches the module
  on at start-up; the Control Center toggle is stored in `config.ui.toml` and wins over
  `config.toml` per key (config layers, `src/jarvis/core/config.py:19-26`), so Step 0
  prints the effective value.
- The system log is `logs\jarvis.log` (`LOG_FILE_NAME`, `src/jarvis/core/log_config.py:25`;
  `[logging].directory`, default `logs`, `src/jarvis/core/config.py:691`; Step 0 prints the
  effective directory). Each start appends to it, so every check below takes the last
  matching lines.
- The session label: the journal keeps one folder per session under `[journal].root`
  (Step 0 prints it); a labelled session has `"project": "<id>"` in its `session.json`
  (`SESSION_METADATA_FILE_NAME`, `src/jarvis/journal/session_metadata.py:14`).

## Steps

State-independent start: Step 0 prints the effective values this check depends on, and
Step 1 creates the project folder fresh (it deletes an earlier one). Every step says what
you should see; write down the first step that differs.

### Step 0. This installation's facts

```powershell
cd D:\AI\Jarvis
@'
from jarvis.core.config import default_config_path, load_settings
from jarvis.core.runtime_paths import runtime_paths

settings = load_settings(default_config_path())
paths = runtime_paths(settings)
print("tts enabled:", settings.tts.enabled)
print("tts language_mode:", settings.tts.language_mode)
print("response mode:", settings.response.mode)
print("shutdown hotkey:", settings.hotkeys.shutdown)
print("mcp enabled:", settings.mcp.enabled, "servers:", sorted(settings.mcp.servers))
print("log directory:", paths.log_directory)
print("journal root:", paths.journal_root)
print("grant store:", paths.project_grants_file)
'@ | .venv\Scripts\python.exe -
```

(The closing `'@` must start at the first column of its line.) You should see eight lines.
Note the log directory, the journal root and the grant store. `tts enabled` must be
`True` and `tts language_mode` must not be `en`; if not, fix it in `config.toml` (and in
`config.ui.toml` when that file overrides it) and run the script again. If the grant
store file already exists it may hold approvals of other projects; this check touches
only the record of its own project.

### Step 1. A scratch project with a request and a dictionary

```powershell
cd D:\AI\Jarvis
$project = "$env:TEMP\jarvis-ws13-project"
if (Test-Path $project) { Remove-Item -Recurse -Force $project }
New-Item -ItemType Directory -Force $project | Out-Null
.venv\Scripts\python.exe -m jarvis.project init $project --name ScratchCheck
$utf8 = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::AppendAllText("$project\.jarvis.local\project.toml", "`n[scope]`ntools = [`"probe_echo`"]`n", $utf8)
$terms = @'
[terms]
"nginx" = "энджин икс"
"Kubernetes" = "кубернетис"
'@
[System.IO.File]::WriteAllText("$project\.jarvis.local\pronunciation.toml", $terms, $utf8)
.venv\Scripts\python.exe -m jarvis.project status $project
```

You should see `Created project ...jarvis-ws13-project (name: ScratchCheck, id: <32
hex>)`, then `Project: ScratchCheck`, `Id: <32 hex>`, `Root: ...`, `State:
NOT_APPROVED` and `  no approval is stored for this project id`. Write down the `Id`
(Step 5 compares it) and the `Root` (it is the link-followed path; Step 4 compares it).
The files are written as UTF-8 without a byte-order mark on purpose: Jarvis refuses
`pronunciation.toml` when it starts with one.

### Step 2. Start-up refusals (no Jarvis is started)

```powershell
cd D:\AI\Jarvis
$project = "$env:TEMP\jarvis-ws13-project"
.venv\Scripts\python.exe -m jarvis --workspace "$env:TEMP\jarvis-ws13-nowhere"
"exit: $LASTEXITCODE"
.venv\Scripts\python.exe -m jarvis --workspace $env:TEMP
"exit: $LASTEXITCODE"
.venv\Scripts\python.exe -m jarvis --workspace $project --mcp-mode
"exit: $LASTEXITCODE"
```

You should see: first `Cannot start with --workspace: <your TEMP>\jarvis-ws13-nowhere:
not an existing directory` and `exit: 6`; second `Cannot start with --workspace:
<your TEMP>\.jarvis.local: not a Jarvis project, directory is missing` and `exit: 6`;
third a usage text and `error: --workspace and --mcp-mode cannot be combined: MCP mode
binds a project for each request` and `exit: 2`. Each failure prints before any
console window opens, and it does so even while another Jarvis is running (the project is
checked before the single-instance guard).

### Step 3. Optional: a local MCP server for the grant check

Skip this step, Step 6 and Step 7 if you do not want to touch `config.toml`; the rest of
the check does not need it. The probe server is
`manual\installer_13_probe_mcp_server.py`: two tools, `probe_echo` (returns its text) and
`probe_time` (returns a fixed sentence), no network, no files. The project of Step 1
requests only `probe_echo`.

In `D:\AI\Jarvis\config.toml` make the existing `[mcp]` section read as below (edit it
rather than adding a second `[mcp]`; append the server table after it) and write down
the previous value of `enabled`:

```toml
[mcp]
enabled = true

[mcp.servers.workspace_probe]
command = 'D:\AI\Jarvis\.venv\Scripts\python.exe'
args = ['D:\AI\Jarvis\manual\installer_13_probe_mcp_server.py']
data_boundary = "local"
```

Run the Step 0 script again. `mcp enabled` must be `True` and `servers` must list
`workspace_probe`; if `mcp enabled` is still `False`, `config.ui.toml` overrides it:
change it there (the `[mcp]` table, key `enabled`) and run the script once more.

### Step 4. Start on a project nobody approved

```cmd
cd /d D:\AI\Jarvis
Jarvis.cmd --workspace "%TEMP%\jarvis-ws13-project"
```

Wait for the console window to finish starting. Then, in PowerShell (use the log
directory of Step 0):

```powershell
Select-String -Path "D:\AI\Jarvis\logs\jarvis.log" -Pattern "ScratchCheck" | Select-Object -Last 2 | ForEach-Object Line
```

You should see exactly two lines, the first at INFO and the second at WARNING:

```
<time> INFO jarvis.app: Project 'ScratchCheck' (id <the Id of Step 1>) at <the Root of Step 1>: grant not approved
<time> WARNING jarvis.app: Project 'ScratchCheck' at <the Root of Step 1> has no approved grant (not approved); no MCP tool is offered inside it. To approve it, run: python -m jarvis.project grant <the Root of Step 1>
```

The id and the root must be the ones Step 1 printed. Anything else (no line, the wrong
root, a missing WARNING, or a different state) is a failure: stop and report it.

### Step 5. A dictionary term is heard, the text is not changed, the session is labelled

With Jarvis running from Step 4, type this into the Journal text input of the console
window and send it:

```
Repeat these words exactly and add nothing: first nginx, second Kubernetes.
```

Wait for the speech to end. What you should hear, in Russian: "энджин икс" for the first
word and "кубернетис" for the second (not "нгинкс", not an English "engine X", not a
letter-by-letter spelling). What you should see in the Journal: the answer shows `nginx`
and `Kubernetes` as written. (A model may reword the sentence a little; the two words
must be in it. If it omitted one, ask again.) Write down what you heard for each word.

Then the label, in PowerShell (journal root from Step 0):

```powershell
Get-ChildItem "<journal root>" -Directory | Sort-Object LastWriteTime | Select-Object -Last 1 | ForEach-Object { Get-Content -Raw -Encoding UTF8 "$($_.FullName)\session.json" }
```

You should see a JSON document with `"project": "<the Id of Step 1>"`.

Control without a restart. In PowerShell:

```powershell
$project = "$env:TEMP\jarvis-ws13-project"
Rename-Item "$project\.jarvis.local\pronunciation.toml" pronunciation.toml.off
```

Send the same sentence again from the Journal input. You should now hear the two words as
Jarvis spoke them before this feature (the English voice or its own Cyrillic spelling,
depending on your routes), not the forms above. Then restore the file and send the
sentence once more; the forms are back:

```powershell
$project = "$env:TEMP\jarvis-ws13-project"
Rename-Item "$project\.jarvis.local\pronunciation.toml.off" pronunciation.toml
```

### Step 6. Optional: no MCP tool without an approval

Only if you did Step 3. With Jarvis still running on the unapproved project, type:

```
Use the probe_echo tool with the text ping and tell me what it returned.
```

Jarvis should answer that it has no such tool (any wording). Then check that no call was
made:

```powershell
Select-String -Path "D:\AI\Jarvis\logs\jarvis.log" -Pattern "Calling tool 'probe_echo'" | Select-Object -Last 1 | ForEach-Object Line
```

You should see no output (a line from an earlier run of this check is not a failure if
its time is older than this step).

### Step 7. Optional: approve while Jarvis runs, the next turn uses it

Only if you did Step 3. In a second PowerShell window:

```powershell
cd D:\AI\Jarvis
.venv\Scripts\python.exe -m jarvis.project grant "$env:TEMP\jarvis-ws13-project"
```

You should see `Project: ScratchCheck`, the Id and Root of Step 1, `Read patterns:
none`, `Tools: probe_echo`, and the prompt `Type 'yes' to approve this request;
anything else cancels:`. Type `yes`. You should see `Approved, stored in <the grant
store of Step 0>`.

Without restarting Jarvis, type into the Journal input:

```
Use the probe_echo tool with the text ping and tell me what it returned.
```

Jarvis should answer with `probe_echo says: ping` (any wording around it). Then:

```powershell
Select-String -Path "D:\AI\Jarvis\logs\jarvis.log" -Pattern "Project grant of|Calling tool 'probe_echo'" | Select-Object -Last 2 | ForEach-Object Line
```

You should see an INFO line `jarvis.tools.project_access: Project grant of <Root> is now
approved` and then `Calling tool 'probe_echo' via 'workspace_probe': ...`. Finally type:

```
Use the probe_time tool and tell me what it returned.
```

`probe_time` is not in the project's request, so Jarvis should answer that it has no such
tool, and the log must have no `Calling tool 'probe_time'` line:

```powershell
Select-String -Path "D:\AI\Jarvis\logs\jarvis.log" -Pattern "Calling tool 'probe_time'" | Select-Object -Last 1 | ForEach-Object Line
```

You should see no output.

### Step 8. Restart on the approved project

Stop Jarvis (`Ctrl+Alt+Q`) and start it again as in Step 4. Then:

```powershell
Select-String -Path "D:\AI\Jarvis\logs\jarvis.log" -Pattern "ScratchCheck" | Select-Object -Last 1 | ForEach-Object Line
```

You should see one INFO line ending `grant approved`, and it must be the last line that
mentions `ScratchCheck` (no WARNING after it). If you skipped Step 7, approve first with
the command of Step 7 (Jarvis stopped), then start and run this check.

### Step 9. Clean up

Stop Jarvis (`Ctrl+Alt+Q`). Then:

```powershell
cd D:\AI\Jarvis
$project = "$env:TEMP\jarvis-ws13-project"
.venv\Scripts\python.exe -m jarvis.project revoke $project
Remove-Item -Recurse -Force $project
```

You should see `Revoked the approval of ScratchCheck (<id>).` Restore `config.toml` (and
`config.ui.toml` if you changed it) to the values you wrote down in Step 3, and delete
the `[mcp.servers.workspace_probe]` table. The session folders made by this check in the
journal root are real journal data: delete them in the Journal view, or leave them.

## What to report back

- For Step 4: the two log lines.
- For Step 5: for each of the two words what you heard ("энджин икс", "кубернетис", or
  something else, and what), what the Journal showed, and the `project` value of
  `session.json`. The renamed-file control is optional.
- For any optional step you ran: its output.
- The first step that differed from "You should see", if any.

## Agent run output (2026-12-07, this machine)

Steps 0 to 2 (Step 2 also checked `--workspace` with `--personal-proxy --status-console`):

```
tts enabled: True
tts language_mode: request
response mode: voice
shutdown hotkey: ctrl+alt+q
mcp enabled: False servers: ['knowledge', 'web']
log directory: D:\AI\Jarvis\logs
journal root: D:\AI\Jarvis\journal
grant store: D:\AI\Jarvis\project_grants.json
Created project <TEMP>\jarvis-ws13-project (name: ScratchCheck, id: d9e70d0e56f24dafb03db8ae7627c046)
State: NOT_APPROVED
Cannot start with --workspace: <TEMP>\jarvis-ws13-nowhere: not an existing directory
exit: 6
Cannot start with --workspace: <TEMP>\.jarvis.local: not a Jarvis project, directory is missing
exit: 6
__main__.py: error: --workspace and --mcp-mode cannot be combined: MCP mode binds a project for each request
exit: 2
__main__.py: error: --workspace and --personal-proxy cannot be combined: the proxy does not route by project
exit: 2
```

`manual/installer_13_agent_run.py`: 18 checks, 0 failed. They cover:
- the start-up INFO and WARNING lines of an unapproved project and the single INFO
  line of an approved one;
- the probe tools registered; the dictionary forms sent to the Russian route while
  the screen and the journal keep `nginx` and `Kubernetes`;
- the session label;
- a renamed and a restored dictionary taking effect on the next reply;
- `probe_echo` neither offered nor admitted before the approval (a forced call is
  refused with `Tool not granted for this project`), then offered and called after a
  `grant` made while running, with its result in the answer; `probe_time` never
  offered and refused;
- `revoke`.

Two deliberate breaks confirmed that the run catches what it claims: with the grant
check always permitting, 4 checks fail (Steps 6 and 7), and with the dictionary never
applied, 3 checks fail (Step 5).

## Dry-run output (agent, this repository, for comparison only)

Step 1 and Step 2 against a scratch project (no Jarvis started):

```
Created project <temp>\jarvis-ws13-dry (name: WorkspaceCheck, id: bcf9903d41c34e4fade63c18039284ea)
Cannot start with --workspace: <temp>\jarvis-ws13-nowhere: not an existing directory
exit: 6
Cannot start with --workspace: <temp>\.jarvis.local: not a Jarvis project, directory is missing
exit: 6
__main__.py: error: --workspace and --mcp-mode cannot be combined: MCP mode binds a project for each request
exit: 2
Project: WorkspaceCheck
Id: bcf9903d41c34e4fade63c18039284ea
Root: <temp>\jarvis-ws13-dry
State: NOT_APPROVED
  no approval is stored for this project id
```

The id of your own project differs.

## Owner live run (2026-12-07)

Steps 0, 1, 4, 5 and the Step 9 cleanup run by the owner with
`[tts].language_mode = "request"`. Start-up lines and session labels matched.
The first run heard the dictionary forms spelled letter by letter: the
single-language mode sent the Cyrillic replacement to the English voice. After
the fix (replaced pieces voiced on the route of their own script, stress mark
included; agent run step 5 now covers `dynamic` and `request`) the repeat run
of Step 5 sounded correct.
