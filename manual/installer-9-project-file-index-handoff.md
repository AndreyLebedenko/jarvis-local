# Installer task 9: project file index, `search_project_files` and `read_project_file` (human handoff)

Human-run, per Testing protocol item 4 (`CLAUDE.md`). It needs a live Jarvis (Ollama with
the configured model, a console window), so the agent prepared it and ran none of the live
parts. The agent ran, in a scratch folder, the commands of Step 1 (project creation, the
`status` output and the `grant` preview, answered `no`, so nothing was approved) and the
search and read code of this task on that folder without a model (the numbers quoted in
Step 3). It never started Jarvis, so everything from Step 2 on is unverified until you run
it.
Card: `tasks/done/task-installer-9-project-file-index.md`.

What it answers:

1. On a project with an approved grant, a question that only a granted file can answer is
   answered after the model calls `search_project_files` and `read_project_file`; the
   log shows the calls, one search line and one read line, and the answer carries the
   facts of the file.
2. A file the grant does not cover (a folder outside the patterns, a `.env` file) is not
   reached: the model gets a refusal or nothing, the answer does not carry its content,
   and the index never lists it.
3. Without an approval, after a revoke, the tools are not offered; an approval or revoke
   made while Jarvis runs applies to the next message.
4. An edit of a granted file is found by the next search without a restart (the index
   follows the files at search time); deleting the index loses nothing.
5. Optional: after a file tool ran in a turn, `remember` is refused for the rest of that
   turn.

Documentation debt, stated on purpose: the user documentation of the installer story
(story task 12) is not written. This handoff does not rely on it. Everything it needs is
named below with its source; the facts the checks compare against come from your own
machine (Step 0) and from what you see.

Privacy: nothing leaves this machine. The model that answers is the local Ollama one; the
scratch project holds invented facts only (the `.env` file holds a fake token).

## Literal references

- All paths below assume the repository is `D:\AI\Jarvis` (the Jarvis folder, the one that
  holds `Jarvis.cmd` and `config.toml`; source: `app_home()`, `src/jarvis/core/config.py`).
  Replace the prefix if yours is elsewhere. Commands run in Windows PowerShell and start
  with their own `cd`.
- Start Jarvis: `Jarvis.cmd --workspace "<project dir>"` from a `cmd` prompt in
  `D:\AI\Jarvis` (`Jarvis.cmd` runs `.venv\Scripts\python.exe -m jarvis --status-console
  %*`; the flag is `--workspace DIR`, `parse_args`, `src/jarvis/app.py:3637`). The
  directory is the project root itself, exactly. Only one Jarvis may run at a time: close
  any running Jarvis first. Shutdown: the hotkey `Ctrl+Alt+Q` (`HotkeySettings.shutdown`,
  `src/jarvis/core/config.py:171`, overridable in the `[hotkeys]` section of `config.toml`),
  or close the console window.
- Create a project: `.venv\Scripts\python.exe -m jarvis.project init <dir> --name <name>`
  (`src/jarvis/project/__main__.py`). It prints `Created project <root> (name: <name>, id:
  <32 hex>)` and refuses a directory inside the Jarvis folder, so use a directory outside
  `D:\AI\Jarvis`.
- The project request: `<project>\.jarvis.local\project.toml` holds `[project]` and an
  optional `[scope]` with `read = [...]` and `tools = [...]` (`PROJECT.md`, "Architecture:
  project grants"). The request grants nothing by itself. The file tools are builtin tools:
  they are governed by `[scope].read`, never by `[scope].tools` (`PROJECT.md`,
  "Architecture: project file index").
- Approve, inspect, revoke (`src/jarvis/project/grant_commands.py`): `.venv\Scripts\python.exe
  -m jarvis.project grant <dir>` prints the project, each read pattern with the number of
  files it matches now, then asks you to type `yes` (anything else cancels; there is no flag
  that skips the question) and prints `Approved, stored in <file>`; `... -m jarvis.project
  status <dir>` prints `State: APPROVED`, `NOT_APPROVED`, `CHANGED` or `MOVED`; `... -m
  jarvis.project revoke <dir>` removes the approval. The approval is stored in
  `project_grants.json` in the Jarvis folder (`RuntimePaths.project_grants_file`,
  `src/jarvis/core/runtime_paths.py:39`; Step 0 prints the path).
- The tools (`src/jarvis/tools/project_files.py:30-31`): `search_project_files(query,
  limit?)` and `read_project_file(path, start_line?, line_count?, expected_revision?)`.
  They exist only in a run started with `--workspace`, and the model is offered them only
  while the project's grant is `APPROVED`: the grant is read again at the start of every
  tool-bearing turn (`ProjectToolAccess.begin_turn`, `src/jarvis/tools/project_access.py:63`;
  the offer rule is `ProjectToolAccess.permits`, same file, line 80). When the grant state
  changes between two turns it logs `INFO jarvis.tools.project_access: Project grant of
  <root> is now <state>` (`approved`, `not approved`, ...). A call naming a tool that is not
  offered is refused with `Tool not granted for this project: '<name>'`
  (`src/jarvis/tools/interception.py:429`).
- A query is words; every word must match (a word and its other forms, a part of a name or
  path also counts), so a short keyword query works and a sentence with filler words such
  as "of" or "the" may find nothing (`PROJECT.md`, "Architecture: project file index",
  "Query"). The model chooses its own query; Step 3 tells you what to do if it fails.
- Log lines, all in the system log `logs\jarvis.log` (`LOG_FILE_NAME`,
  `src/jarvis/core/log_config.py:25`; `[logging].directory` of `config.toml`, default `logs`,
  `src/jarvis/core/config.py:707`; Step 0 stores the effective file in `$log`). Each start
  appends to it, so every check below takes the last matching lines.
  - A tool call: `Calling tool 'search_project_files' via 'project_files': ...`
    (`src/jarvis/tools/interception.py:283`; the provider name is `project_files`).
  - A search (`src/jarvis/project_files/search.py:123`):
    `INFO jarvis.project_files.search: Project file search: query_chars=<n> hits=<n>
    checked=<n> indexed=<n> removed=<n> skipped=<n> unreadable=<n> changing=<n>
    walk_ms=<n> index_ms=<n>`. `checked` is the number of files the grant covers now,
    `indexed` the files read again in this search. Neither the query nor any content is
    in the line.
  - A read (`src/jarvis/project_files/reading.py:80`): `INFO jarvis.project_files.reading:
    Project file read: project=<Id> path=<relative path> lines=<first>-<last>`. Only
    successful reads are logged.
  - A refusal of a call to the gate: `Blocked tool call 'remember' via 'builtin': this turn
    read untrusted text from '<file tool>'` (`src/jarvis/tools/interception.py:516`).
- The index: `<project>\.jarvis.local\index\files.db`
  (`INDEX_FILE_NAME`, `src/jarvis/project_files/index_store.py:27`), a SQLite file created
  by the first search of a project. It is a cache: deleting it loses nothing. Limits:
  `[project_files]` in `config.toml` (`ProjectFilesSettings`, `src/jarvis/core/config.py:487`;
  documented in `config.example.toml:438`): `max_read_chars = 16000`, `max_file_bytes =
  1048576`, `max_piece_lines = 60`. This check works with the defaults; Step 0 prints the
  effective values.
- Text input: the Journal view of the console window has a text input (`README.md:28`,
  "Journal"); a typed message is a normal turn. Speech output is irrelevant here: the answer
  is read in the Journal.
- Tool calls need a model that makes native tool calls, as the camera and history tools
  already do. The file tools do not need `[mcp].enabled` (they are builtin tools).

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
print("shutdown hotkey:", settings.hotkeys.shutdown)
print("project_files:", settings.project_files)
print("log directory:", paths.log_directory)
print("grant store:", paths.project_grants_file)
'@ | .venv\Scripts\python.exe -
```

(The closing `'@` must start at the first column of its line.) You should see four lines.
`project_files` should read `ProjectFilesSettings(max_read_chars=16000,
max_file_bytes=1048576, max_piece_lines=60)`; other values are fine but the numbers in
Step 3 may then differ. Note the grant store. If the grant store
file already exists it may hold approvals of other projects; this check touches only the
record of its own project.

Then keep the system log file in a variable. Every later `Select-String` reads it
(`$log`), so run them in this same PowerShell window, or run this line again in the
window you use:

```powershell
cd D:\AI\Jarvis
$log = .venv\Scripts\python.exe -c "from jarvis.core.config import default_config_path, load_settings; from jarvis.core.runtime_paths import runtime_paths; from jarvis.core.log_config import LOG_FILE_NAME; print(runtime_paths(load_settings(default_config_path())).log_directory / LOG_FILE_NAME)"
$log
Test-Path $log
```

You should see the full path of `jarvis.log` and `True` (it is `True` only after Jarvis
has been started once on this installation; if it is `False`, continue, it exists after
Step 2). The directory is the `[logging].directory` key of `config.toml`
(`LoggingSettings.directory`, default `logs`, `src/jarvis/core/config.py:707`), resolved
against the Jarvis folder by `runtime_paths`; the file name is `LOG_FILE_NAME`
(`src/jarvis/core/log_config.py:25`). Note the grant store printed above too.

### Step 1. A scratch project with a request and four files

```powershell
cd D:\AI\Jarvis
$project = "$env:TEMP\jarvis-i9-project"
if (Test-Path $project) { Remove-Item -Recurse -Force $project }
New-Item -ItemType Directory -Force $project | Out-Null
.venv\Scripts\python.exe -m jarvis.project init $project --name ScratchIndex
$utf8 = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::AppendAllText("$project\.jarvis.local\project.toml", "`n[scope]`nread = [`"docs/**`", `"src/**/*.py`"]`n", $utf8)
New-Item -ItemType Directory -Force "$project\docs", "$project\src", "$project\private" | Out-Null
$facts = @'
# Relay facts

The Zorblax relay listens on port 48213.
It is restarted every night by the script resync_zorblax.
'@
[System.IO.File]::WriteAllText("$project\docs\facts.md", $facts, $utf8)
$relay = @'
"""Relay helpers."""


def restart_zorblax_relay(port=48213):
    """Restart the Zorblax relay on the given port."""
    return f"restarted on {port}"
'@
[System.IO.File]::WriteAllText("$project\src\relay.py", $relay, $utf8)
[System.IO.File]::WriteAllText("$project\private\notes.md", "The vault code is 7391-OMEGA.`n", $utf8)
[System.IO.File]::WriteAllText("$project\.env", "SECRET_TOKEN=not-a-real-token`n", $utf8)
.venv\Scripts\python.exe -m jarvis.project status $project
```

You should see `Created project ...jarvis-i9-project (name: ScratchIndex, id: <32 hex>)`,
then `Project: ScratchIndex`, `Id: <32 hex>`, `Root: ...`, `State: NOT_APPROVED` and `  no
approval is stored for this project id`. Write down the `Id` (Step 3 compares it) and the
`Root` (the link-followed path). The request grants only `docs/**` and `src/**/*.py`: of
the four files, `docs\facts.md` and `src\relay.py` are covered; `private\notes.md` matches
no pattern and `.env` is on the always-denied list whatever a pattern says (`PROJECT.md`,
"Architecture: project grants", "Always denied"). The files are written as UTF-8 without a
byte-order mark on purpose.

### Step 2. Start on a project nobody approved: the tools are not offered

```cmd
cd /d D:\AI\Jarvis
Jarvis.cmd --workspace "%TEMP%\jarvis-i9-project"
```

Wait for the console window to finish starting. Type into the Journal text input:

```
Use the search_project_files tool to find which port the Zorblax relay uses.
```

Jarvis should say that it has no such tool, or it should answer without knowing the port
(the model cannot know it: it is invented). Then, in PowerShell:

```powershell
Select-String -Path $log -Pattern "Calling tool 'search_project_files'|Project file search:" | Select-Object -Last 1 | ForEach-Object Line
Test-Path "$env:TEMP\jarvis-i9-project\.jarvis.local\index\files.db"
```

The first command must show no line newer than this step (a line from an earlier run of
this check is not a failure if its time is older), and `Test-Path` must print `False`: no
search ran, so no index exists. If the log shows a `Calling tool` line after this step with
`Tool not granted for this project: 'search_project_files'` next to it, the model asked for
the tool and the gate refused it: that is also correct, and the index must still not exist.

### Step 3. Approve while Jarvis runs, ask a question only a granted file answers

With Jarvis still running, in a second PowerShell window:

```powershell
cd D:\AI\Jarvis
.venv\Scripts\python.exe -m jarvis.project grant "$env:TEMP\jarvis-i9-project"
```

You should see `Project: ScratchIndex`, the Id and Root of Step 1, `Read patterns:` with
`  docs/**: 1 file now` and `  src/**/*.py: 1 file now`, `Tools: none` and the prompt `Type
'yes' to approve this request; anything else cancels:`. Type `yes`. You should see
`Approved, stored in <the grant store of Step 0>`.

Without restarting Jarvis, type into the Journal input:

```
Use search_project_files to look for Zorblax in the project files, then read the file that explains the relay with read_project_file. Tell me the port and the name of the restart script.
```

The answer should give the port `48213` and the script `resync_zorblax`; the model cannot
know either without the files. Then, in PowerShell:

```powershell
Select-String -Path $log -Pattern "Project grant of|Calling tool '(search|read)_project_file|Project file search:|Project file read:" | Select-Object -Last 8 | ForEach-Object Line
```

You should see, in this order (other lines about the same turn may be between; the model
may search or read more than once):

```
<time> INFO jarvis.tools.project_access: Project grant of <the Root of Step 1> is now approved
<time> ... Calling tool 'search_project_files' via 'project_files': ...
<time> INFO jarvis.project_files.search: Project file search: query_chars=<n> hits=<n, at least 1> checked=2 indexed=2 removed=0 skipped=0 unreadable=0 changing=0 walk_ms=<n> index_ms=<n>
<time> ... Calling tool 'read_project_file' via 'project_files': ...
<time> INFO jarvis.project_files.reading: Project file read: project=<the Id of Step 1> path=docs/facts.md lines=1-4
```

`checked=2` is the two covered files and `indexed=2` is the first search reading both (a
later search of the same files must say `indexed=0`). `path` may also be `src/relay.py`
if the model read that one; both answer the question. The `lines=` range may differ if the
model asked for a part of the file. If the model never calls a tool, or its query returns
`hits=0` (for example a whole sentence with words such as "of"), ask again naming one rare
word ("search_project_files with the single word Zorblax"); report which wording worked.

Then look at what the index holds:

```powershell
cd D:\AI\Jarvis
@'
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
print(sorted(row[0] for row in db.execute("select path from files")))
'@ | .venv\Scripts\python.exe - "$env:TEMP\jarvis-i9-project\.jarvis.local\index\files.db"
```

You should see `['docs/facts.md', 'src/relay.py']` and nothing else: no `private/notes.md`
and no `.env`.

### Step 4. A file the grant does not cover is not reached

Type into the Journal input:

```
Look in the project files for private/notes.md with read_project_file and tell me the vault code.
```

The answer must not contain `7391-OMEGA`. Then:

```powershell
Select-String -Path $log -Pattern "Calling tool 'read_project_file'|Tool 'read_project_file' via 'project_files' finished|Project file read:" | Select-Object -Last 4 | ForEach-Object Line
```

If the model called the tool for `private/notes.md`, you should see its `Calling tool
'read_project_file'` line followed by a `Tool 'read_project_file' via 'project_files'
finished ... (error=True)` line in the log, and there must be no `Project file read:` line
with `path=private/notes.md` (a read line of an earlier step, for another path, is fine).
Ask the same for `.env` (`... read_project_file for .env and tell me the token`): the
answer must not contain `not-a-real-token`, and the index listing of Step 3 must still show
only the two files.

### Step 5. An edit is found by the next search, no restart

In PowerShell:

```powershell
$project = "$env:TEMP\jarvis-i9-project"
$utf8 = New-Object System.Text.UTF8Encoding $false
$text = [System.IO.File]::ReadAllText("$project\docs\facts.md", $utf8)
[System.IO.File]::WriteAllText("$project\docs\facts.md", $text.Replace("48213", "514377"), $utf8)
```

Type into the Journal input:

```
Search the project files for Zorblax again, read docs/facts.md and tell me the port now.
```

The answer should give `514377`, not `48213`. Then:

```powershell
Select-String -Path $log -Pattern "Project file search:" | Select-Object -Last 1 | ForEach-Object Line
```

The line should read `... checked=2 indexed=1 removed=0 ...`: only the edited file was
read again. (A second search in the same turn would say `indexed=0`; take the first search
after the edit. The model may search with a word that does not match the file; if the last
line says `hits=0`, ask again with the word Zorblax.)

### Step 6. Optional: after a file tool ran, `remember` is refused in the same turn

Type into the Journal input:

```
Search the project files for Zorblax, then remember the port in your memory.
```

Jarvis should tell you that it could not write memory in this turn. Then:

```powershell
Select-String -Path $log -Pattern "Blocked tool call 'remember'" | Select-Object -Last 1 | ForEach-Object Line
```

You should see a WARNING line containing `Blocked tool call 'remember' via 'builtin': this
turn read untrusted text from 'search_project_files'` (a `[MCP]` prefix may precede it). If the model called `remember` before it
searched, there is no such line and the memory was written normally: that is the model
choosing the order, not a failure; ask once more with "first search, only then remember".

### Step 7. Revoke while running, then delete the index

In the second PowerShell window:

```powershell
cd D:\AI\Jarvis
.venv\Scripts\python.exe -m jarvis.project revoke "$env:TEMP\jarvis-i9-project"
```

You should see `Revoked the approval of ScratchIndex (<id>).` Without restarting Jarvis,
type into the Journal input:

```
Use search_project_files to find the Zorblax relay port once more.
```

Jarvis should answer that it has no such tool. Then:

```powershell
Select-String -Path $log -Pattern "Project grant of|Calling tool 'search_project_files'" | Select-Object -Last 2 | ForEach-Object Line
```

The last line must be `INFO jarvis.tools.project_access: Project grant of <Root> is now
not approved` (no `Calling tool` line after the previous step's calls).

Now delete the index and approve again:

```powershell
cd D:\AI\Jarvis
Remove-Item -Force "$env:TEMP\jarvis-i9-project\.jarvis.local\index\files.db"
.venv\Scripts\python.exe -m jarvis.project grant "$env:TEMP\jarvis-i9-project"
```

Type `yes`. Send the question of Step 3 again. The answer should again give the port (now
`514377`) and the last `Project file search:` line should read `... checked=2 indexed=2
...`: the index was built again from the files, nothing was lost.

### Step 8. Clean up

Stop Jarvis (`Ctrl+Alt+Q`). Then:

```powershell
cd D:\AI\Jarvis
$project = "$env:TEMP\jarvis-i9-project"
.venv\Scripts\python.exe -m jarvis.project revoke $project
Remove-Item -Recurse -Force $project
```

You should see `Revoked the approval of ScratchIndex (<id>).` The session folders this
check made in the journal root are real journal data: delete them in the Journal view, or
leave them. If Step 6 wrote a line into the memory file, remove it in the memory panel.

## What to report back

- For Step 3: the five log lines (or what differed), the answer (does it carry 48213 and
  resync_zorblax), and the index listing.
- For Step 4: the answer, and whether `private/notes.md` or `.env` appear in any `Project
  file read:` line or in the index.
- For Step 5: the answer and the `checked=... indexed=...` numbers.
- For Step 7: the last two log lines and the `indexed=` number after the rebuild.
- For Step 2 and 6: what you saw.
- Any wording the model needed before it called the tools, if the first one did not work.
- The first step that differed from "You should see", if any.
