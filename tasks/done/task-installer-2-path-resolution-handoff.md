# Installer 2 handoff: start Jarvis from a foreign working directory

Task: `tasks/done/task-installer-2-path-resolution.md`. Story:
`tasks/story-installer-and-workspaces.md`.

Hardware-dependent (microphone stack, speakers, global hotkeys, live Ollama,
Silero model) - human-run, not CI. Automated tests already cover the path
logic (`tests/test_runtime_paths.py`, `tests/test_tts.py`,
`tests/test_mcp_mode_token.py`, with a decoy working directory). This checks
the real end-to-end path: the process is started from a directory that is NOT
the app home, and every file Jarvis reads or writes still lands in the app
home.

All commands are PowerShell. Run them in one PowerShell window unless a step
says otherwise.

## What must be true before you start

- Windows 11, Jarvis installed with `install.cmd` (the editable install the
  virtual environment needs; `<app home>\.venv\Scripts\python.exe` exists).
- Ollama is running and serves the model named in `[backend].model` (default
  `gemma4:12b`, `BackendSettings` in `src/jarvis/core/config.py`) at
  `[backend].endpoint` (default `http://localhost:11434`).
- The Silero model is cached: `<app home>\latest_silero_models.yml` exists and
  you ran `python setup_tts_model.py` once with network access
  (`setup_tts_model.py`). This handoff itself needs no network.
- No other Jarvis is running (single instance). If the tray launcher or a
  previous run is active, quit it first; the quit hotkey is `ctrl+alt+q`
  (`[hotkeys].shutdown`, `HotkeySettings` in `src/jarvis/core/config.py`,
  `config.example.toml`, README "Default hotkeys").
- Speech is not muted and TTS is on: step 1 prints the effective value.

## Step 0: set up the two directories

`$AppHome` is the repository checkout that holds `pyproject.toml` and
`config.toml` (on the author's machine `D:\AI\Jarvis`; change the first line if
yours differs). `$Foreign` is a fresh empty directory that is not the app home
and not below it. It is recreated on every run so no earlier run can leave
state behind.

```powershell
$AppHome = "D:\AI\Jarvis"
$Foreign = Join-Path $env:TEMP "jarvis-foreign-cwd"
$Py = Join-Path $AppHome ".venv\Scripts\python.exe"
if (Test-Path $Foreign) { Remove-Item -Recurse -Force $Foreign }
New-Item -ItemType Directory -Path $Foreign | Out-Null
Set-Location $Foreign
(Get-Location).Path
```

Expected: the last line prints `...\Temp\jarvis-foreign-cwd` (not the app
home).

## Step 1: configuration is found from the foreign directory

Still in `$Foreign`:

```powershell
& $Py -c "from jarvis.core.config import load_settings; from jarvis.core.runtime_paths import runtime_paths; s = load_settings(); p = runtime_paths(s); print('config_dir', s.config_dir); print('tts.enabled', s.tts.enabled); print('response.mode', s.response.mode); print('journal', p.journal_root); print('memory', p.memory_root); print('logs', p.log_directory); print('token', p.mcp_token_file); print('listening cue', p.sound_cues['listening'])"
```

Expected: `config_dir` equals `$AppHome`; `journal`, `memory`, `logs`, `token`,
and `listening cue` all start with `$AppHome` (unless `config.toml` /
`config.ui.toml` sets an absolute path for that key: `[journal].root`,
`[memory].root`, `[logging].directory`, `[mcp_mode].token_file`,
`[sound_cues].listening`; then that absolute path is shown as written);
`tts.enabled` is `True`. If `tts.enabled` is `False`, set `[tts].enabled =
true` in `$AppHome\config.toml` (and remove an `enabled = false` under `[tts]`
in `$AppHome\config.ui.toml` if present) before continuing.

## Step 2: record the app-home state before the run

```powershell
$before = Get-ChildItem "$AppHome\journal" -Directory | Select-Object -ExpandProperty Name
$logBefore = (Get-Item "$AppHome\logs\jarvis.log" -ErrorAction SilentlyContinue).LastWriteTime
"journal sessions before: $($before.Count)"
"log last write before: $logBefore"
```

Expected: any numbers (a fresh install has 0 sessions and an empty log time).

## Step 3: assistant mode from the foreign directory

Still in `$Foreign` (do NOT `cd` to `$AppHome`, and do not use `Jarvis.cmd`,
which changes directory itself):

```powershell
& $Py -m jarvis --status-console
```

The Status Console window opens. Wait until the console shows the listening
state, then:

1. Put a request on the clipboard from a second PowerShell window (or any
   program):
   `Set-Clipboard "Reply with one short sentence in Russian."`
2. Press `ctrl+alt+v` (`[hotkeys].clipboard_submit`, README "Default hotkeys").
3. Listen. Expected, in order: the clipboard cue, then the thinking cue (both
   generated or loaded from `<app home>\sounds\`), then a spoken Russian
   sentence by the Silero voice, then the listening cue when the turn ends.
   If you do not know what the cues sound like, compare with a run started
   the usual way (`Jarvis.cmd`): they are the same sounds.
4. Press `ctrl+alt+q` (`[hotkeys].shutdown`) to quit Jarvis. Return to the
   first window.

## Step 4: nothing leaked into the foreign directory

```powershell
Get-ChildItem $Foreign -Force
```

Expected: no output. Any entry (`logs`, `journal`, `memory`, `sounds`,
`mcp_mode.token`, `config.ui.toml`, or anything else) is a failure; copy its
name into the results.

## Step 5: the app home received the run

```powershell
$after = Get-ChildItem "$AppHome\journal" -Directory | Select-Object -ExpandProperty Name
$new = $after | Where-Object { $_ -notin $before }
"new journal sessions: $($new.Count)"; $new
"log last write after: $((Get-Item "$AppHome\logs\jarvis.log").LastWriteTime)"
Get-ChildItem "$AppHome\sounds" | Select-Object Name
```

Expected: at least one new journal session directory; the log last-write time
is later than `$logBefore` (it is now); `sounds` lists the `.wav` cue files.
If `[journal].root` or `[logging].directory` is an absolute path in your
config, look there instead (step 1 printed it).

Memory is covered by the leak check in step 4 (a `memory` directory in
`$Foreign` would be a failure) and by the unit tests. A memory write happens
only when the model calls the `remember` tool, which this handoff does not
force.

## Step 6: voice guide mode creates its token under the app home

Quit Jarvis first (step 3.4). Moving the old token aside makes the check
independent of whether one already exists:

```powershell
$Token = Join-Path $AppHome "mcp_mode.token"
if (Test-Path $Token) { Move-Item $Token "$Token.handoff-backup" -Force }
& $Py -m jarvis --status-console --mcp-mode
```

Wait until the Status Console shows the MCP server as listening (port
`[mcp_mode].port`, default `47821`, `McpModeSettings` in
`src/jarvis/core/config.py`), then quit with `ctrl+alt+q` and, in the first
window:

```powershell
Test-Path $Token
Get-ChildItem $Foreign -Force
if (Test-Path "$Token.handoff-backup") { Move-Item "$Token.handoff-backup" $Token -Force }
```

Expected: `Test-Path $Token` prints `True` (created under the app home);
`Get-ChildItem $Foreign -Force` prints nothing. The last line restores your
previous token so MCP clients that stored it keep working. If your
`config.toml` sets `[mcp_mode].token_file` to an absolute path, check that
path instead of `$Token` and skip the move.

## Step 7: clean up

```powershell
Set-Location $AppHome
Remove-Item -Recurse -Force $Foreign
```

## Report

Paste this filled in:

- Step 1: the printed `config_dir`, and whether `journal`, `memory`, `logs`,
  `token`, `listening cue` all start with the app home.
- Step 3: which cues you heard (clipboard, thinking, listening) and whether
  the spoken sentence was Russian and by the Silero voice; any error window or
  traceback text.
- Step 4: the exact output of `Get-ChildItem $Foreign -Force` (empty or names).
- Step 5: number of new journal sessions; whether the log time advanced;
  whether `sounds` listed the cue files.
- Step 6: `Test-Path $Token` result; the `$Foreign` listing; whether the
  Status Console showed the MCP server as listening.
- Anything that felt wrong: a missing cue, silence, a refusal to start, a
  startup error that names a path.
