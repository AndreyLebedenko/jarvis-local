# Installer task 10: project pronunciation dictionary (human handoff)

Human-run, per Testing protocol item 4 (`CLAUDE.md`). It needs a live Jarvis in
`--mcp-mode` (speakers, a cached Silero v5 Russian model) and a real Claude Code client,
so the agent prepared it and ran none of the live parts. The agent did run, in a scratch
folder, the commands of Step 2 (the `init` command and the file) and Step 3 (output in
"Dry-run output"). It never started Jarvis or Claude Code, and it has never heard Silero
v5 voice a `+` stress mark: that is what this check settles.
Card: `tasks/task-installer-10-project-pronunciation.md`.

What it answers, in one `speak` call bound to a project:

1. A Latin term of the project's `pronunciation.toml` is heard in its spoken form (not
   in Jarvis's generic Latin-to-Cyrillic spelling).
2. A `+` stress mark in a spoken form puts the stress where it is marked. Two entries
   spell the same word, `замок`, with the stress on different syllables, so you can hear
   whether the mark has an effect at all.
3. The file is read again for every call (an edit applies to the next call with no
   restart), and an invalid file costs only the dictionary: the call is still spoken.

Documentation debt, stated on purpose: the user documentation of the installer story
(story task 12) is not written. This handoff does not rely on it. Everything it needs is
named below with its source; the facts the checks compare against come from your own
machine (Step 0) and from what you hear.

Privacy: nothing leaves this machine. `spoken_text` is given in every call, so the voice
guide pass (the local Ollama model) is not used; only TTS speaks the short text. Step 1
downloads a Silero model once if it is not cached yet (the only network use).

## Literal references

- All paths below assume the repository is `D:\AI\Jarvis` (the Jarvis folder, the one
  that holds `Jarvis.cmd` and `config.toml`; source: `app_home()`,
  `src/jarvis/core/config.py:51`). Replace the prefix if yours is elsewhere. Commands
  run in Windows PowerShell and start with their own `cd`.
- Start Jarvis in MCP mode: `Jarvis.cmd --mcp-mode` (`Jarvis.cmd` runs
  `.venv\Scripts\python.exe -m jarvis --status-console %*`; the flag is `--mcp-mode`,
  `parse_args` in `src/jarvis/app.py:3550`). Only one Jarvis may run at a time: close
  any running Jarvis first. Shutdown: the hotkey `Ctrl+Alt+Q`
  (`HotkeySettings.shutdown`, `src/jarvis/core/config.py:166`, overridable in the
  `[hotkeys]` section of `config.toml`), or close the console window.
- `[mcp_mode]` keys (`McpModeSettings`, `src/jarvis/core/config.py:528-541`): `port`
  (default `47821`) and `token_file` (default `mcp_mode.token`, relative to the folder
  that holds `config.toml`). `config.toml` is read from the Jarvis folder
  (`default_config_path`, `src/jarvis/core/config.py:2502`). A key absent from
  `config.toml` means the code default.
- Config layers (`src/jarvis/core/config.py:19-26`): code defaults, then `config.toml`,
  then `config.ui.toml` (written by the Status Console, same folder), per key. A key set
  in `config.ui.toml` wins over `config.toml`. Step 0 prints the effective values, which
  is what counts.
- The Russian voice route is `[tts.languages.ru]` (`SileroTtsSettings`,
  `src/jarvis/core/config.py:200-211`; documented in `config.example.toml`, section
  `[tts.languages.ru]`, line 279). Keys used here: `engine = "silero"`, `model`,
  `language = "ru"`, `speaker`, `sample_rate`, and the optional `put_accent` (leave it
  absent). `language_mode` under `[tts]` (`TtsSettings.language_mode`,
  `src/jarvis/core/config.py:353`; `config.example.toml:277`) may be `dynamic`,
  `request` or `ru` for this check; with `en` the Russian text would go to the English
  voice. The stress mark is passed to the model only when the route's `language` is
  `ru` (`SileroEngine.synthesize`, `src/jarvis/audio/tts_silero.py:245`); every other
  route removes it.
- Cache a Silero model: `.venv\Scripts\python.exe setup_tts_model.py --language ru --model v5_6_ru`
  (`setup_tts_model.py:36-37`; needs the network once). `v5_6_ru` is the Silero v5
  Russian model named in `config.example.toml` and README ("Intonation markers").
- The dictionary file: `<project>\.jarvis.local\pronunciation.toml`
  (`PRONUNCIATION_FILE_NAME`, `src/jarvis/project/pronunciation_loading.py:10`), one
  table `[terms]` of `"term" = "spoken form"`. A `+` in a spoken form is a stress mark
  when it stands directly before a Russian vowel (`_STRESS_MARK`,
  `src/jarvis/audio/speech_emphasis.py:12`). The service reads the file for every
  request bound to a project (`VoiceGuideService._with_project_pronunciation`,
  `src/jarvis/dialog/voice_guide.py:384`), and on an invalid file logs
  `Pronunciation dictionary not applied: <problem>` at WARNING level and speaks the
  text as it was given (`voice_guide.py:396`).
- Create a project: `.venv\Scripts\python.exe -m jarvis.project init <dir>`
  (`src/jarvis/project/__main__.py`). It prints
  `Created project <root> (name: <name>, id: <id>)`. It refuses a directory inside the
  Jarvis folder (`src/jarvis/project/creation.py:35-41`), so use a directory outside
  `D:\AI\Jarvis`.
- The tool: `speak(canvas, spoken_text?, guidance?, project?)`
  (`src/jarvis/mcp_mode/server.py:247`). Claude Code sends its working directory as an
  MCP root, and Jarvis takes the project from it (`src/jarvis/mcp_mode/project_binding.py`).
  The result is JSON containing `"status": "queued"` and `"project"`: `{"id": "<32 hex>",
  "name": "<name>"}` or `null`. A `"project_arg_ignored": true` in the result is
  expected and harmless.
- Register the server in Claude Code (README section "Voice guide mode (`--mcp-mode`)"):
  `claude mcp add -s user --transport http jarvis http://127.0.0.1:<port>/mcp --header "Authorization: Bearer <token>"`
  with `<port>` and `<token>` from Step 0. `claude mcp list` shows what is registered; a
  stale `jarvis` entry (other port or token) is removed with
  `claude mcp remove jarvis -s user` before adding.
- The system log is `logs\jarvis.log` (`[logging].directory`, default `logs`,
  `src/jarvis/core/config.py:691`; Step 0 prints the effective directory).

## Steps

State-independent start: Step 0 and Step 1 make the voice route what the check needs
whatever it was before; the project folder is created fresh in Step 2. Every step says
what you should see; write down the first step that differs.

### Step 0. This installation's facts

```powershell
cd D:\AI\Jarvis
@'
from jarvis.core.config import default_config_path, load_settings
from jarvis.core.runtime_paths import runtime_paths

settings = load_settings(default_config_path())
paths = runtime_paths(settings)
ru = settings.tts.languages["ru"]
print("port:", settings.mcp_mode.port)
print("token file:", paths.mcp_token_file)
print("log directory:", paths.log_directory)
print("tts language_mode:", settings.tts.language_mode)
print("ru route:", ru.engine, ru.model, ru.language, ru.speaker, "put_accent=", ru.put_accent)
'@ | .venv\Scripts\python.exe -
```

(The closing `'@` must start at the first column of its line.) You should see six lines.
Note the port, the token file, the log directory, and the `ru route` line. If the token
file does not exist yet, it is created by the first start in Step 4; do Step 4 before
registering.

### Step 1. Make the Russian route a Silero v5 model

The stress mark is checked on Silero v5, so the effective `ru route` must read
`silero v5_6_ru ru xenia put_accent= None`, and `tts language_mode` must not be `en`.
If it already does, go to Step 2. Otherwise:

1. Cache the model (network, once):
   `.venv\Scripts\python.exe setup_tts_model.py --language ru --model v5_6_ru`
2. In `D:\AI\Jarvis\config.toml` make the section read (edit the existing
   `[tts.languages.ru]` section rather than adding a second one; leave `put_accent`
   out, delete a line with it for this check):

   ```toml
   [tts.languages.ru]
   engine = "silero"
   model = "v5_6_ru"
   language = "ru"
   speaker = "xenia"
   sample_rate = 48000
   ```

   and, if `tts language_mode` was `en`, set `language_mode = "dynamic"` in `[tts]`.
3. Run the Step 0 script again. If a value did not change, `config.ui.toml` (same
   folder) overrides it per key: change it there (a `[tts.languages.ru]` table or the
   `language_mode` key under `[tts]`), then run the script once more.

Write down the previous values of `model`, `speaker`, `put_accent` and `language_mode`
to restore them in Step 9.

### Step 2. A project outside the Jarvis folder, with a dictionary

```powershell
cd D:\AI\Jarvis
$project = "$env:TEMP\jarvis-pron-project"
New-Item -ItemType Directory -Force $project | Out-Null
.venv\Scripts\python.exe -m jarvis.project init $project --name PronCheck
$text = @'
[terms]
"castle" = "з+амок"
"lock" = "зам+ок"
"nginx" = "энджин икс"
'@
[System.IO.File]::WriteAllText("$project\.jarvis.local\pronunciation.toml", $text, (New-Object System.Text.UTF8Encoding $false))
```

You should see `Created project ...jarvis-pron-project (name: PronCheck, id: <32 hex>)`
(if it says `already exists, the existing project is left untouched`, an earlier run
left the folder; that is fine, the file is rewritten). The file is written as UTF-8
without a byte-order mark on purpose: Jarvis refuses a file that starts with one, with
the message `starts with a UTF-8 byte order mark`. Meaning of the entries: `castle` is to be spoken `замок` with the stress on the first syllable
(ЗА-мок, a fortress); `lock` the same word with the stress on the second syllable
(за-МОК, a door lock); `nginx` as `энджин икс`.

### Step 3. Check the file without Jarvis

```powershell
cd D:\AI\Jarvis
.venv\Scripts\python.exe -c "import sys; from jarvis.project import load_pronunciation; d = load_pronunciation(sys.argv[1]); print(len(d), d.apply('Первое слово: castle. Второе слово: lock. Третье слово: nginx.'))" $project
```

You should see exactly:
`3 Первое слово: з+амок. Второе слово: зам+ок. Третье слово: энджин икс.`
Anything else (an error naming the file, another count) means Step 2 wrote the file
wrongly: stop and report it.

### Step 4. Start Jarvis in MCP mode and register it

```cmd
cd /d D:\AI\Jarvis
Jarvis.cmd --mcp-mode
```

The Status Console opens with the `MCP MODE` badge, and its Status tab shows a "Voice
guide" block with the server state and the port from Step 0. Then, once (skip if
`claude mcp list` already shows `jarvis` with this port and token):

```powershell
claude mcp add -s user --transport http jarvis http://127.0.0.1:47821/mcp --header "Authorization: Bearer <token>"
```

Replace `47821` with the port from Step 0 and `<token>` with the whole contents of the
token file. `claude mcp list` should show `jarvis` as connected.

### Step 5. Call `speak` from the project directory

In a new terminal:

```powershell
cd "$env:TEMP\jarvis-pron-project"
claude
```

At the Claude Code prompt type exactly:

```
Call the jarvis speak tool once with canvas "Проверка произношения" and spoken_text "Первое слово: castle. Второе слово: lock. Третье слово: nginx." and no other arguments. Use that spoken_text exactly. Then show me the raw JSON result of the tool.
```

Allow the tool call. Wait for the speech to end. The result you are shown must contain
`"status": "queued"` and `"project": {"id": "<32 hex>", "name": "PronCheck"}`
(`"project": null` is a failure of the binding: stop and report it).

What you should hear, in Russian, in this order:

1. "Первое слово: замок" with the stress on the FIRST syllable (ЗА-мок, the fortress).
2. "Второе слово: замок" with the stress on the SECOND syllable (за-МОК, the lock).
3. "Третье слово: энджин икс" (not "нгинкс" and not an English "engine X").

Listen to words 1 and 2 more than once if needed: they are the same letters, so any
difference you hear comes from the mark. Write down, for each of the three words, what
you heard. Useful outcomes to tell apart: (a) the stress differs as marked; (b) both
words sound the same (the model ignores `+`, or one of the two stresses is wrong); (c)
the voice says "плюс" or a click or a pause at the `+` (the mark was read as a
character); (d) the Latin words themselves were spoken (the dictionary was not applied).

### Step 6. Same call without the dictionary (control, no restart)

Leave Jarvis running. In another PowerShell window:

```powershell
Rename-Item "$env:TEMP\jarvis-pron-project\.jarvis.local\pronunciation.toml" pronunciation.toml.off
```

Back at the Claude Code prompt (same session) type exactly:

```
Call the jarvis speak tool once more with the same canvas and the same spoken_text, and show me the raw JSON result.
```

Allow the call. You should hear the Latin words spoken as they are, not the forms of
Step 5 (the English voice, or Jarvis's own Cyrillic spelling of them, depending on your
routes): no `замок` pair, no `энджин икс`. The result again says `"status": "queued"`
and the same project. This also proves the file is read again on each call: nothing
was restarted between Step 5 and here.

### Step 7. An invalid file is warned about, speech continues

```powershell
$bad = "[terms]`n`"nginx`" = `"a+b`"`n"
[System.IO.File]::WriteAllText("$env:TEMP\jarvis-pron-project\.jarvis.local\pronunciation.toml", $bad, (New-Object System.Text.UTF8Encoding $false))
```

At the Claude Code prompt type the same line as in Step 6 and allow the call. You
should hear the Latin words as in Step 6 (the call is not refused). Then look at the
log (use the log directory from Step 0):

```powershell
Select-String -Path "D:\AI\Jarvis\logs\jarvis.log" -Pattern "Pronunciation dictionary not applied" | Select-Object -Last 1 | ForEach-Object Line
```

You should see one line that contains `Pronunciation dictionary not applied`, the full
path of `pronunciation.toml` in `jarvis-pron-project`, and `term 'nginx'`. Leave Claude
Code (`/exit`).

### Step 8. Optional: restore the dictionary and hear it again

In the PowerShell window of Step 2 run its `$text = ...` block and `WriteAllText` line again, and call
`speak` once more as in Step 5. You should hear the Step 5 result again, which shows an
edited file applies to the next call.

### Step 9. Clean up

Stop Jarvis (`Ctrl+Alt+Q`), restore the values you wrote down in Step 1 (the
`[tts.languages.ru]` section and `language_mode`), then
`Remove-Item -Recurse -Force "$env:TEMP\jarvis-pron-project"`. The new session folders
under the journal root are real journal data: delete them in the Journal view, or leave
them. If you registered the server only for this check:
`claude mcp remove jarvis -s user`.

## What to report back

- The `ru route` line of Step 0 (or Step 1 after the change).
- Step 3 output.
- For Step 5: the JSON result as Claude Code showed it, and for each of the three words
  what you heard (stress on the first syllable, the second, none you can tell, the word
  "плюс", or the Latin word).
- For Step 6 and Step 7: what you heard, and the log line of Step 7.
- The first step that differed from "You should see", if any.

## Dry-run output (agent, this repository, for comparison only)

Step 3 against a project created by the Step 2 commands in a scratch folder:

```
Created project <temp>\pron-dry (name: PronCheck, id: 8ad19b630e5e4c9fa3b552b398cb2dfb)
3 Первое слово: з+амок. Второе слово: зам+ок. Третье слово: энджин икс.
```

The id of your own project differs.
