# Jarvis

Jarvis is a local voice and vision assistant for a Windows workstation. It listens through the microphone, sends audio and optional screenshots to a local Ollama model, and speaks answers through configurable local TTS routes.

The v2.1 headline is the personal proxy mode (`--personal-proxy`): Jarvis cleans a spoken or typed request locally and sends only the cleaned text to one external model you choose, then restores the answer locally. See [Personal proxy mode](#personal-proxy-mode---personal-proxy). The v2.0 headline is the voice guide mode. Started with `--mcp-mode`, Jarvis serves a localhost-only, token-authenticated MCP server, and another local assistant (for example Claude Code) hands it a long answer as the canvas: Jarvis speaks a short guide over it and keeps that answer in its Journal, labeled as somebody else's. See [Voice guide mode](#voice-guide-mode---mcp-mode).

Jarvis core is designed to run without network access after the one-time setup
steps are complete. The LLM backend is a separate component: the default
supported backend is a local Ollama server on the same machine, but the selected
backend, model installation, updates, or any future non-local provider may have
their own network requirements.

[Russian README](README.ru.md)

## Status Console UI

Since v1.6.3 the console is organized into three tabs, by the nature of the
data rather than by widget type:

- **Status** - live engine state and controls that act immediately: runtime
  and module health, timestamp-first metadata for the latest request to the
  model, graded reasoning (Off/Low/Medium/High), the response mode
  (Text-Only / TTS-Only / Text+TTS; see
  [Response modes](#response-modes) below), the external tools (MCP)
  toggle with its tool list, system events, and a guarded Shutdown. The
  events panel also records each turn's request to the model in the
  interface language - see [Logs and diagnostics](#logs-and-diagnostics).
- **Journal** - the conversation surface: persistent dialog log, text input
  with local file attachments, answer copy controls, screenshot thumbnails,
  manual journal disk management, session fork, editable curated memory
  files, and the explicit "New context" action.
- **Settings** - cold configuration, restart-to-apply: model, microphone,
  response mode (the persisted default for the next launch), UI language,
  TTS routes, and VAD.

The header stays the same on every tab: the `LOCAL` and `LOCAL SOURCES`
honesty indicators and the Open/Hidden visibility mode never disappear behind
a tab switch. In `--mcp-mode` it also carries the `MCP MODE` / `РЕЖИМ MCP`
badge, and the Status tab grows a "Voice guide" block with the server state,
its port, and the speech queue. Local builtin tools for delegated reasoning and
memory updates and the compact touchstrip glance surface are unchanged. Since
v1.2.11 the UI is English by default, with Russian available via
`[ui].language = "ru"`.

![Jarvis Status Console](docs/screenshots/en/status-console.jpg)

![Jarvis Touchstrip](docs/screenshots/en/touchstrip.jpg)

![Jarvis Dialog Journal](docs/screenshots/en/chat-log.jpg)

## Status

This is the v2.1.0 hobby/research release. Its headline is the personal
proxy mode: `Jarvis.cmd --personal-proxy` cleans a spoken or typed request
locally and sends only the cleaned text to one external OpenAI-compatible
model (off by default, dry run on by default) - see
[Personal proxy mode](#personal-proxy-mode---personal-proxy) below. The
v2.0 headline remains the voice guide
mode: `Jarvis.cmd --mcp-mode` serves a localhost-only, token-authenticated MCP
server whose `speak` tool takes another assistant's long answer as the
canvas, and Jarvis speaks a short derivative guide over it while keeping the
answer in its Journal as an external answer with its caller - see
[Voice guide mode](#voice-guide-mode---mcp-mode) below.

Verified bilingual TTS is unchanged: Silero handles Russian and Piper handles
English, with streamed text routed automatically by character set. TTS engines
and local voice models remain configurable per language. The zero-config
compatibility default uses Russian Silero only; its rough Latin-to-Cyrillic
transliteration is a fallback for users who have not configured the English
Piper route, not the recommended bilingual setup.

The current release also provides four Ollama reasoning levels and injects the
local date, weekday, time, and UTC offset into every accepted model request.
Reasoning traces remain isolated from normal output, TTS, history, UI text, and
logs.

The remaining important limitations are the lack of full echo cancellation
and imperfect OCR on dense screenshots.

Jarvis is not affiliated with Marvel, Disney, or any related trademark owner.

## Features

- Local Ollama backend using `gemma4:12b`.
- Voice input with Silero VAD.
- Sentence-level streaming TTS with configurable per-language Silero/Piper
  routes for low perceived latency.
- Full-screen and region screenshot capture.
- Hotkey and sound-cue interface.
- Control Center UI with data-driven module health, timestamp-first latest
  request metadata (without request content), system events, graded reasoning,
  Open/Hidden mode, context reset, guarded Shutdown, typed restart-to-apply
  configuration, and touchstrip glance surface. The UI language is English by
  default; Russian is available via `[ui].language = "ru"` in `config.toml`
  (UI chrome only - the assistant's dialog language and TTS are not affected).
- Persistent Dialog Journal with per-session JSONL logs, typed messages and
  local file attachments to Jarvis, answer copy controls, local audio playback,
  screenshot thumbnails, live feed updates, assistant-answer search, date
  filtering, disk-usage display, manual per-session deletion, session fork
  ("continue this conversation"), explicit blank-context creation, editable
  `memory.md`/`self.md` curated memory files, and Hidden-mode privacy
  enforcement. Journal media and memory files are served through the
  authenticated local transport; the Journal search box uses the same hybrid
  retrieval surface described in
  [Unlimited conversation history](#unlimited-conversation-history) below.
- Replay past turns from the Journal: a Play control on every playable turn
  plays it and every later playable turn in that session back to back. An
  assistant reply is re-synthesized through TTS on demand (no audio is stored -
  playback is a fresh synthesis under the TTS voice/speed settings active at
  replay time, so a reply spoken earlier can be heard again under the current
  voice); a voice request plays its own original recording, so you hear your
  own voice, not a re-synthesis. Typed requests and system events are skipped.
  Playing a turn near the end plays just that turn; starting higher up plays
  the rest of the conversation in order, with the now-playing turn highlighted
  as playback moves through it. Pause/Resume suspends and continues the current
  turn without losing your place. Replay uses the one playback channel: a Play
  press while Jarvis is already speaking (a live turn or another replay) is
  rejected with the error cue and a message rather than queued, and can simply
  be pressed again once free. The control toggles to Stop while playing; a new
  live turn, `Ctrl+Alt+I`, and disabling TTS each stop an in-progress replay.
- Three switchable response modes (see [Response modes](#response-modes)
  for the full trade-offs):
  - **Text-Only** (default, current behavior): one pass, the answer streams
    to the screen and existing sentence-buffered TTS speaks it as it goes.
  - **TTS-Only**: one pass producing a self-contained spoken answer - no
    bullets, tables, or inline URLs; nothing is shown, so the spoken form
    references nothing external. Choose it when the content needs no
    "cannot-be-spoken" remainder.
  - **Text + voice** is not merely "the same answer, also spoken"; it is the
    key "text canvas + spoken guide" mode. Jarvis first streams the
    canonical rich answer to the screen, then runs a separate second pass
    with reasoning off to speak a derivative commentary over the
    already-visible text. This is deliberately alternative to minimum
    latency (see the mode description below): audio waits for the first
    pass to finish and for one more local model request, in exchange for
    both inspectable text and a spoken guide to it. Retrieval/memory indexes
    only the canonical text; the spoken derivative is stored under the same
    Journal turn as "spoken aloud", but is not treated as an independent
    source of facts.
- Voice guide mode (`--mcp-mode`, see
  [Voice guide mode](#voice-guide-mode---mcp-mode)): a localhost-only,
  token-authenticated MCP server with `list_voices` and
  `speak(canvas, spoken_text?, guidance?, project?, voice?)`. Jarvis speaks a short derivative
  guide over the canvas it is given (or the canvas verbatim, or the caller's
  own text), calls queue instead of interrupting, `Ctrl+Alt+I` stops the current
  one and drops the rest of the queue, and each accepted call is journaled as
  an external answer with its caller: it stays out of automatic retrieval, so
  the model reaches it only on explicit search, always labeled with its caller.
  No microphone, no typed chat, and never alongside a normal Jarvis instance.
- Unlimited conversation history: the normal request to Ollama stays a bounded
  working context regardless of how large the local journal grows. See
  [Unlimited conversation history](#unlimited-conversation-history).
- Journal attachments are current-turn only and stay local. The first
  iteration supports one text file (`.txt`, `.md`, `.csv`, `.json`, `.log`,
  UTF-8, 2 MB upload cap, 20000 model-facing characters), up to four images
  (`.png`, `.jpg`, `.jpeg`, 15 MB each), and one audio file (`.wav`, `.mp3`,
  20 MB, up to 90 s split into 30 s clips). A turn can include at most four
  attached files and 40 MB of file bytes. Hidden mode clears pending
  selections and suppresses upload submission.
- Local builtin tools let Jarvis, through the audited tool path, switch its
  own reasoning level for the next turn and append/replace the user-auditable
  `memory.md` / `self.md` files. These tools stay local and are independent of
  the optional MCP module; successful builtin replace writes save the previous
  version as `memory.md.bak` or `self.md.bak`; privacy controls such as
  microphone sleep, Open/Hidden, and MCP enablement are not delegable.
- Session files let Jarvis save and re-read files scoped to the current chat
  session. Through the audited tool path it can write a text file, read text
  back, look at a PNG/JPEG image, and stat/list files. Writes are create-only:
  the model never overwrites, deletes, or renames, and the requested name is
  turned into a generated storage handle (`name-<id>.ext`) that later reads use
  - there is no per-file delete, rename, or arbitrary cross-session access. A
  continued session can read (not write) files inherited from the session it
  continued. You can also tick "Keep in session" on an uploaded attachment to
  persist it as a session file and hand its handle to the model. Session files
  are plain files beside the journal, kept out of the transcript and history
  index, and are removed when you delete their session. See
  [Session files](#session-files).
- On-command camera capture from named USB and LAN (RTSP) sources, off by
  default and gated by a non-delegable switch. Frames are current-turn only,
  each frame stays bound to the source that produced it, and LAN captures are
  reported as `lan` on the data-source axis. See [Camera](#camera).
- Per-turn awareness of the local date, weekday, time, and numeric UTC offset,
  without storing the injected time context in conversation history.
- Durable local system log with bounded rotation for after-the-fact
  diagnosis, alongside a localized per-turn record of what was sent to the
  model in the console's events panel. Neither carries request content.
- Async event-bus architecture with isolated modules.
- Type-checked TOML configuration, including the dialog prompts: the
  system prompt and warm-up request are set via `[prompts]` in
  `config.toml` (Russian by default), so the assistant's dialog language
  can be switched without editing source.
- Jarvis core runtime has no network dependency after models are downloaded.

## Requirements

- Windows 11.
- Python 3.11. `install.cmd` installs it through winget when it has to create
  `.venv` and finds no Python 3.11.
- Ollama, installed by you from https://ollama.com/download and running when
  Jarvis starts. The installer never installs it.
- The Ollama models, pulled by you. Jarvis is tested with
  [Gemma 4 12B](https://ollama.com/library/gemma4:12b), the unified
  multimodal model, Ollama tag `gemma4:12b` (the
  `[backend].model` default in `config.example.toml`). The default semantic
  history model is `blaifa/multilingual-e5-large-instruct:latest`
  (`[history.semantic].model`); without it, semantic retrieval silently falls
  back to exact/prefix search.

  ```bash
  ollama pull gemma4:12b
  ollama pull blaifa/multilingual-e5-large-instruct:latest
  ```

- A GPU with enough VRAM for the selected Ollama model.

## Installation

Clone or unpack this repository into any directory and run `install.cmd` from
it, by double-click or from a console:

```cmd
install.cmd
```

For an unattended run, which skips the consent prompt and accepts the winget
agreements for Python:

```cmd
install.cmd -Yes
```

The installer, in order:

1. Checks that Ollama is installed (on `PATH` or at the standard per-user
   location) and stops with the download link if it is not.
2. Uses the existing `.venv` in the repository (it must be Python 3.11; the
   installer never modifies or deletes it) or creates one. A base Python 3.11
   is only needed when `.venv` does not exist yet; if none is found, it is
   installed through winget (per-user, no administrator rights) after one
   consent prompt. Without winget the installer stops with the download link.
3. Installs `requirements.txt` and the package (`pip install -e .`).
4. Creates `config.toml` from `config.example.toml` only if `config.toml` does
   not exist.
5. Compares the Ollama models the effective config needs (`[backend].model`,
   and `[history.semantic].model` when `[history.semantic].enabled` is true)
   with the models Ollama has at `[backend].endpoint`. It never downloads them:
   missing models, or all of them when Ollama is not running, are listed in the
   final summary as `ollama pull <model>` commands. This never fails the
   install.
6. Caches the configured Silero TTS models.
7. Reports a missing Piper model file as a manual step; Piper models are not
   downloaded.

The `ollama pull` commands talk to the default Ollama server. With a
non-default `[backend].endpoint`, point the CLI there first, for example
`set OLLAMA_HOST=http://192.168.1.10:11434`.

Re-running `install.cmd` is safe and resumes after a failure: a failed step
prints the command to retry, and results that already exist (config, Silero
models) are skipped. The installer needs network access once, for setup; the
Jarvis runtime stays local. The installation directory is the cloned or
unpacked repository. `JarvisLauncher.cmd` stays in its root beside
`install.cmd`: double-click it to start the tray launcher, or open it in a
text editor to inspect the command. The final installer summary names this
file. `Jarvis.cmd` starts Jarvis directly (see [Usage](#usage)).

### Deploy into a new directory

From a checkout or an existing Jarvis home, open `DeploymentWizard.cmd`.
Choose a new destination and review its paths before deploying. The wizard
shows the installer output and offers to open the folder, create a shortcut,
or start the new `Jarvis.cmd` after installation succeeds.

- **Clean installation** starts with default settings and empty history and
  memory.
- **Copy current Jarvis** takes a snapshot of the existing journal, attachments,
  overlays, and memory. It transfers the supported settings and local assets.
  Close the source Jarvis before copying. An enabled MCP tool provider blocks
  Copy when its data-store isolation cannot be verified.

For the same two modes from PowerShell, run one of these from the source home:

```powershell
.\deploy.cmd -Target 'D:\AI\Jarvis-clean' -Mode clean
.\deploy.cmd -Target 'D:\AI\Jarvis-copy' -Mode copy
```

Each destination gets its own `.venv`, `journal/`, `memory/`, and log and MCP
token locations. Copy reads the effective source paths from `config.toml` and
`config.ui.toml`, then rebases supported path settings in both destination
layers. Later conversations and memory edits in the copy use the destination's
files. Windows allows one Jarvis runtime in the same logon session, so close
one instance before starting the other.

If installation fails after preparation, fix the reported problem and select
**Resume installation** in the wizard, or repeat `deploy.cmd` with the same
target and mode and add `-Resume`. The `.jarvis-deployment.json` phase must be
`ready`. For `preparing`, choose a new destination or remove the incomplete
directory after checking its path, then run the deployment again.

### Give an installation its own identity

To tell several installations on one machine apart, an installation can have its
own display name, a monogram letter, an accent colour and an optional PNG icon.
Without any of them everything is named and drawn as "Jarvis", exactly as before.
Only one Jarvis runs at a time; the identity is display-only. Mutexes, the
launcher folder, the autostart entry and the `jarvis` package keep their names,
and the persona and prompts are not affected.

**In the wizard.** After choosing the mode and destination, `Customize identity...`
opens an optional page with a live preview of the icon. Clean starts from the
default identity; Copy starts from the source's identity and sends nothing unless
you change something. `Remove PNG` drops the PNG, and in Copy `Restore default
identity` returns to the default (its fields are then read-only, because the
default cannot be combined with other changes). The Review page shows the
resulting identity. Skipping the page keeps today's behaviour.

**From PowerShell.** The same rules and messages, through the same code:

```powershell
.\deploy.cmd -Target 'D:\AI\Jarvis-work' -Mode clean -Name Work -Monogram W -Accent '#E0A03F' -Icon 'D:\pics\logo.png'
```

| Option | Meaning |
| --- | --- |
| `-Name` | Display name, 1 to 32 characters. |
| `-Monogram` | One Latin or Cyrillic letter or digit; the default is the first character of the name. |
| `-Accent` | `#RRGGBB`; colours only the brand mark and the generated icon, never the UI theme. |
| `-Icon` | A PNG that replaces the generated icon: 64 to 2048 px, at most 2:1, at most 8 MiB. The file is copied to `brand-source/icon.png` in the destination. |
| `-NoIcon` | Drop the PNG and use the generated monogram. |
| `-DefaultBrand` | Back to the default identity; it cannot be combined with other options. |

An option you leave out keeps the stored value (in Copy, the source's). `-Icon`
and `-NoIcon` exclude each other, and none of these options works with
`-Resume`. Through `deploy.cmd` a name with spaces or with `&`, `^` or `%` must be
wrapped in double quotes, and an embedded `"` is written as `\"`.

**Where it is stored.** In `config.toml` under `[brand]` with the keys `name`,
`monogram`, `accent` and `icon` (a path relative to the home; see
`config.example.toml`). It must not be in `config.ui.toml`, which the Settings
form rewrites. Generated icons live in `brand/` (`brand.png`, `brand.ico`).

**Change it later, in place.** An existing home can get a new identity without a
new folder. In the wizard choose **Change the identity of an existing home**,
enter the home folder and use the same page; from PowerShell:

```powershell
.\deploy.cmd -Rebrand -Target 'D:\AI\Jarvis-work' -Name Studio -Accent '#112233'
```

Nothing else in the home changes. The command refuses an empty request, a
folder without `config.toml`, a home that predates this feature (update it first),
a `[brand]` in `config.ui.toml` and any invalid value, and leaves the home
untouched in each case. It also works while Jarvis runs. The Status Console and
window titles change at the next Jarvis start; the tray name and icon at the next
mode start from the tray, or at once with **Regenerate icons** in the launcher
Settings. `-DefaultBrand` removes `[brand]` and deletes nothing: `brand/` and
`brand-source/` stay. A shortcut you saved earlier keeps its name; save a new
one from the wizard's finish page to get the new name and icon.

You can still edit `[brand]` by hand and rebuild the icons with **Regenerate
icons** or `python -m jarvis.core.brand_render --home <home>`; nothing
regenerates by itself.

### Manual installation

Fallback without the installer. From the repository root, in a Python 3.11
environment, install the dependencies and the package:

```bash
pip install -r requirements.txt
pip install -e .
```

Pull the Ollama models listed in [Requirements](#requirements).

Download and cache the default Silero TTS model once:

```bash
python setup_tts_model.py
```

For another configured Silero package, pass its manifest language and model,
for example `python setup_tts_model.py --language en --model v3_en`.

Optionally create a local config:

```cmd
copy config.example.toml config.toml
```

## Dialog and reasoning prompts

`[prompts].system` is the base dialog prompt and
`[generation.warmup].prompt` is the one-off startup request. Every kind of
model request has its own `[generation.<profile>]` table (dialog at each
reasoning level, the mode-3 spoken pass, the voice-intent probe, warm-up,
annotation, transcription); it can override any `[generation]` option such as
`temperature`, and set its own `prompt`. The dialog profiles' prompts add
guidance only when the selected reasoning level is Low, Medium, or High; Off
has no section by default.

Every request is capped by `num_predict`, the number of tokens (reasoning plus
answer) the model may generate; `[generation].num_predict` defaults to 16384,
and a profile can set its own. The largest dialog-profile cap is the room the
conversation history leaves for the answer, so
`[history].prompt_capacity_tokens` plus that cap must fit `[backend].num_ctx`,
otherwise startup stops with a config error. An answer cut at the cap is
labelled "Cut off at the generation length limit." in the Journal.

Each profile prompt can be inline text or an `@file-path` reference:

```toml
[generation.dialog.low]
prompt = "Think briefly, then answer directly."

[generation.dialog.medium]
prompt = "@/reasoning/medium.md"

[generation.dialog.high]
prompt = "@reasoning/high.md"
```

`@` is prompt-only syntax: references are always rooted under `./.jarvis/`,
not the filesystem root. For example, `@/reasoning/medium.md` reads
`./.jarvis/reasoning/medium.md`. `..` is rejected, and a missing, unreadable,
non-UTF-8, directory, or blank referenced file stops startup with a config
error. A literal beginning with `@` is not supported because `@` always means
a file reference.

For each accepted turn, Jarvis composes the base system prompt, then the
session's `self.md` and `memory.md` material, then the section for that turn's
sampled reasoning level. Switching levels during an in-flight turn affects
only the next turn.

## Usage

For the Windows tray launcher, run `JarvisLauncher.cmd`. It starts idle:
right-click the icon and choose **Assistant** or **MCP**. Selecting a mode
while Jarvis is running asks you to finish the current run first. Close its
Status Console or use its Shutdown control; the launcher stays in the tray.
**Exit** requests orderly shutdown of a runtime started by this launcher and
then closes the launcher. It does not stop an independently started Jarvis.

**Settings** contains **Jarvis Home Folder** (Browse, then Save folder),
**Touchstrip**, **Load at Windows start-up**, and **About**. Home is one
existing installation containing `.venv` and this launcher update, not a
workspace. It defaults to the launcher's installation and cannot be changed
during an owned run. The Touchstrip checkbox is the saved start-up preference:
it defaults to on, applies immediately to a launcher-started run, and persists.
Closing the Touchstrip with its X only hides it and does not change that
preference; the tray item **Show Touchstrip** (grayed out when no run is
active) brings it back. Windows startup is opt-in and starts only
the idle launcher. Preferences and startup diagnostics live under
`%LOCALAPPDATA%\JarvisLauncher`; runtime configuration and data stay in Home.
`runtime.log` holds the latest run's output and `runtime.previous.log` the run
before it; `launcher.log` is capped at about 1 MB with one backup.

Create a desktop shortcut with the Jarvis icon and no console window:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\create_launcher_shortcut.ps1
```

The shortcut targets the installation's `.venv\Scripts\pythonw.exe -m
jarvis.launcher`. The existing direct launch commands below remain available.
Human verification: `tasks/done/manual-check-windows-tray-launcher.md`.

Start Jarvis with the live Status Console UI:

```cmd
Jarvis.cmd
```

`Jarvis.cmd` runs `.venv\Scripts\python.exe -m jarvis --status-console` from
its own directory and passes extra arguments through, for example
`Jarvis.cmd --no-touchstrip` to open only the desktop console, without the
touchstrip window.

After a manual installation, or for development, run from the repository root
in the Python environment where the package is installed:

```bash
python -m jarvis
```

Run with the live Status Console UI:

```bash
python -m jarvis --status-console
```

To open only the desktop console, without the touchstrip window:

```bash
python -m jarvis --status-console --no-touchstrip
```

Jarvis uses Windows `RegisterHotKey` for concrete shortcuts. Global shortcuts
were verified from another focused application without Administrator rights;
the former global-key-hook dependency is no longer used.

Default hotkeys:

- `Ctrl+Alt+S`: capture the full screen for the next request.
- `Ctrl+Alt+R`: capture a selected screen region for the next request.
- `Ctrl+Alt+V`: submit clipboard text as a turn.
- `Ctrl+Alt+M`: toggle microphone sleep/wake.
- `Ctrl+Alt+T`: cycle reasoning through Off, Low, Medium, High, and back to Off.
- `Ctrl+Alt+O`: cycle the response mode through Text-Only, TTS-Only,
  Text + voice, and back to Text-Only (live, session-only - see
  [Response modes](#response-modes)).
- `Ctrl+Alt+I`: interrupt the active response, stopping speech playback and
  backend generation, then return Jarvis to listening. Also stops an
  in-progress reply replay.
- `Ctrl+Alt+Q`: shut down Jarvis.

To mark a directory as a Jarvis project, run it once from the repository root:

```bash
python -m jarvis.project init <dir> [--name <name>]
```

This creates `<dir>/.jarvis.local/project.toml` with a generated project id,
and refuses to touch a directory that already has one. To use the project
for an entire standalone session, pass its root directory at startup:

```bash
python -m jarvis --workspace <dir>
```

The [voice guide](#voice-guide-mode---mcp-mode) identifies the project per
request. Neither `--mcp-mode` nor `--personal-proxy` accepts `--workspace`.

A project may ask, in an optional `[scope]` table of `project.toml`, for the
files Jarvis may read (`read`, patterns such as `src/**/*.py`) and the tools
it may use (`tools`). The request grants nothing until you approve it; the
approval is stored in `project_grants.json` next to `config.toml`, bound to
the project id, its folder and the exact request:

```bash
python -m jarvis.project grant <dir>   # shows the scope, asks you to type yes
python -m jarvis.project status <dir>  # approved, not approved, changed, moved
python -m jarvis.project revoke <dir>  # removes the approval
```

Editing the request or moving the folder voids the approval; `.git`,
`.jarvis.local`, `.env*`, `*.pem`, `*.key`, `id_rsa*` and `*.pfx` are never
readable through these tools.

Only a standalone run with `--workspace` offers the local model
`search_project_files` and `read_project_file`. Both require an approved
grant and can access only files matching `[scope].read`. Search refreshes
the local index and returns excerpts with paths and line numbers.
`[scope].tools` controls which globally enabled MCP tools the project can use.

## Logs and diagnostics

Jarvis keeps two separate records, for two different questions.

**The system log** answers "what went wrong". It is a detailed English log
file at `logs/jarvis.log`, written whether or not Jarvis was started from a
terminal, and it survives the process exiting. **This is the file to attach
to a problem report.** It rotates at 2 MB and keeps 5 previous files, so the
whole set stays around 10 MB and cannot fill a disk during a long session.
The directory and both bounds are configurable under `[logging]` in
`config.toml`; the setting is the directory, because rotation owns the file
names. If the log cannot be opened, Jarvis still starts and warns instead.

The log never leaves your machine on its own. There is no telemetry, no
upload path, and no network sink - sending it anywhere is always you
attaching a file.

**The events panel** on the Status tab answers "what has Jarvis been doing",
in your interface language. It shows engine events and one record per turn
of what that turn sent to the model - voice with its duration, screenshot,
clipboard, typed message, or attachments. It is a live view holding the most
recent 200 entries and it starts empty on reconnect, so it is not a
diagnostic tool: a crash before the window opens leaves nothing here, which
is exactly why the file log exists.

Neither record contains what you actually said or sent. Both are limited to
kinds, counts, durations, and sizes - no transcripts, no clipboard text, no
image data, and no attachment contents. The events panel additionally holds
no file names, so leaving it visible does not expose anything Hidden mode is
meant to conceal.

## Camera

Jarvis can capture one still frame on request, from a local USB camera or
from a LAN camera over RTSP, and answer questions about what it sees. The
frame enters only the current model turn and is never written to
conversation history.

Two switches gate it, and both are yours alone: `[camera].enabled` in
`config.toml` and the `capture_camera_image` entry in the Status Console's
tool list. The model cannot flip either one. While the camera is off, no
frame is captured at all - the tool fails instead. Every capture plays an
audible cue.

Cameras are configured as a list of named sources under `[[camera.sources]]`
(see `config.example.toml`). Leaving the list out entirely keeps a USB-only
setup working with no edits. Name each source for what it shows rather than
for its wiring, and describe it truthfully: the description is what the model
is told, and it is how the model picks a camera when you say "look at the
wide camera". Several cameras in one turn are captured through several tool
calls, so each frame stays bound to the source that produced it.

USB captures are reported as `local` on the data-source axis; LAN captures
are reported as `lan`, exactly like a LAN MCP tool. A turn using both reports
the wider of the two. No camera path contacts a cloud API: RTSP goes straight
to the camera on your own network.

### Setting up a LAN camera

- **In the camera's own app first.** Create an RTSP/media account and turn
  media-stream encryption off. Without this every request stays `401` no
  matter what you configure here.
- **Credentials go in `config.toml` in clear text.** Anyone who can read that
  file can watch the camera and reuse the password wherever else you used it.
  Give the camera an account used only by Jarvis, and keep the file out of
  version control and backups. Improving this is an open question rather than
  a settled design - see
  [the backlog note](tasks/backlog/secret-storage.md).
- **Never percent-encode anything by hand.** Host, port, user, password, and
  stream path are separate config values and Jarvis assembles the URL, so a
  password containing `#`, `/`, `@`, `:`, `?`, or `&` is typed literally. A
  ready-made URL from the camera's manual cannot be pasted as one line; that
  is the deliberate cost of removing a whole class of silent failures.
- **Finding the stream path is trial and error.** Cameras commonly answer
  `401` to every path until the credentials are correct, so a wrong path and
  a wrong password are indistinguishable. Use
  `python -m manual.manual_check_rtsp_discovery --host <ip> --user <user>` to
  test candidates in milliseconds rather than waiting out a capture timeout
  each time.

### What the camera is good for, and what it is not

Scene description is the supported answer: "what is in this room", "is the
door open", "what is on the desk". Reading text and counting objects are
**not** guarantees, and the failure mode is the dangerous one - on the same
physical shirt the model confidently read "SONY" from one lens and the
correct "BOSS" from another, with no hint of doubt in either answer. Treat
any label, number, or count from a camera frame as a guess, not as fact.

Jarvis reads frames only. It does not aim a motorized lens or switch an
illuminator on, even when the camera supports both: those change the physical
world rather than observing it, and they are gated behind their own future
opt-in rather than the camera switch. See
[the backlog note](tasks/backlog/camera-world-changing-controls.md) for the
reasoning. A consequence worth stating: a motorized lens shows wherever it
was last aimed, including by the camera's own auto-tracking, so its captures
are not reproducible and its description should say so.

## Session files

Jarvis can keep files scoped to the current chat session and reopen them
later. Through the audited tool path it can save a UTF-8 text file
(`write_session_file`), read text back (`read_session_text`), look at a PNG or
JPEG image (`view_session_image`), and get metadata or a listing
(`stat_session_file`, `list_session_files`). These are local builtins on the
`local` data-source axis, like the memory tools.

Writes are create-only and the name you ask for is a label, not the identity.
The repository turns it into a generated storage handle - `notes-<id>.md` for
`notes.md` - and that handle is what every later read, view, or stat uses. The
model never overwrites, deletes, or renames a file, and never names a session
id, so it cannot reach another session's files. There is no per-file delete
control; the only way to remove session files is to delete the whole session,
which removes them with it.

A session started by continuing another one can read (never write) the files
it inherited from its ancestors; those inherited files are live, so deleting an
ancestor session removes the continued session's access to them. Because a
session file has no journal event, it is discoverable only by its storage
handle - ask Jarvis to `list_session_files` to see what a session holds.

You can also persist an upload from the Journal input dock: tick "Keep in
session" on an attached file before sending, and it is copied into the session
under a generated handle and its name is handed to the model in that same turn.
The dock shows "Saved as `<handle>`" or, if the save failed, why. Marking a
file to keep does not change the current-turn attachment behavior - an image
you keep is still shown to the model this turn.

Session files are plain files stored beside the journal event log. Their
contents never enter the transcript, the derived corpus, or the history search
index. Size is bounded by `[files]` in `config.toml`
(`max_text_write_chars`, `max_text_read_bytes`, `max_image_view_bytes`), and
`[files].write_ext_blacklist` lists extensions the model may not create - a
deny-list (anything not listed is allowed) of Windows executable/script types
by default, which you own and can edit. See `config.example.toml` for the
defaults and warnings.

## Optional MCP examples: DDGS and Qdrant

MCP stays disabled unless `[mcp].enabled` is explicitly set. The checked-in
example exposes only two canonical tools: `web_search` through DDGS with its
backends fixed to `duckduckgo,wikipedia,brave,mojeek,yahoo,yandex`, and
read-only `search_local_knowledge` through Qdrant. Provider packages use
isolated virtual environments so Qdrant's pinned dependencies cannot change
Jarvis's core environment:

```powershell
python -m venv .venv-mcp-ddgs
& .\.venv-mcp-ddgs\Scripts\python.exe -m pip install "ddgs[mcp]==9.14.4"
python -m venv .venv-mcp-qdrant
& .\.venv-mcp-qdrant\Scripts\python.exe -m pip install "mcp-server-qdrant==0.8.1"
& .\.venv-mcp-qdrant\Scripts\python.exe tools\seed_qdrant_demo.py
Copy-Item examples\mcp\config.ddgs-qdrant-local.toml config.toml
python -m jarvis --status-console
```

The first seed downloads the configured FastEmbed model. `--replace` is
required to recreate an existing collection. For an unauthenticated LAN
Qdrant instance, seed with `--url http://HOST:6333`, edit the placeholder URL
in `config.ddgs-qdrant-lan.toml`, then use that profile. Preserve any existing
non-MCP settings when copying or merging a profile. Also inspect
`config.ui.toml`: its persisted `[mcp].enabled` value takes precedence over
`config.toml`. DDGS 9.14.4 hardcodes `POST` for DuckDuckGo text search, which
returned empty results during live testing. The example profiles therefore
launch `examples/mcp/ddgs_get_mcp.py`; it changes only that provider process to
`GET` before starting the standard DDGS MCP server. After the GET-only path
also failed live, the profiles adopted the explicit multi-backend set from
DDGS issue #390. DDGS aggregates that set rather than guaranteeing a strict
fallback order. The launcher validates the set at startup; it does not edit
the provider environment or enable open-ended `auto` selection. These engines
still use unofficial search-facing contracts, so further provider breakage
remains possible. Print the exact human verification steps with:

```powershell
python -m manual.manual_check_mcp_providers --profile local
python -m manual.manual_check_mcp_providers --profile lan
```

## Voice guide mode (`--mcp-mode`)

Jarvis can serve another assistant's answers out loud: a local MCP client (for
example Claude Code) hands Jarvis a long answer as the canvas, and Jarvis
speaks a short guide over it and keeps the answer in the same Journal as any
other turn. Start it as its own process:

```cmd
Jarvis.cmd --mcp-mode
```

(From the Jarvis folder in cmd; in PowerShell, `.\Jarvis.cmd --mcp-mode`.)

`Jarvis.cmd` already passes `--status-console`, so the console window opens
with the server state and the speech queue in it. A manual
`python -m jarvis --mcp-mode` run is headless unless you add
`--status-console` yourself. This mode is deliberately *not* the dialog: no
microphone, no typed chat, no clipboard or screenshot hotkeys, so Jarvis
speaks only what the client sends. Only one Jarvis runs at a time in any mode
(a second start is refused with a message box), so close a running Jarvis
before starting this mode.

Register the server in your MCP client once, with the two values from
`config.toml`'s `[mcp_mode]` section (`config.example.toml` documents both):

```bash
claude mcp add -s user --transport http jarvis http://127.0.0.1:47821/mcp --header "Authorization: Bearer <token>"
```

- `47821` is the default `[mcp_mode].port`; if you changed the port in
  `config.toml`, use yours.
- `<token>` is the whole contents of the `[mcp_mode].token_file` file
  (`mcp_mode.token` by default, next to `Jarvis.cmd`). The file is created on
  the first `--mcp-mode` start; delete it to rotate the token, then update the
  client command.
- `-s user` registers the server for every Claude Code session. Without it
  Claude Code stores it per folder (`-s local` is its default) and only
  sessions started in that folder see it.

The server listens on `127.0.0.1` and requires that token for both tools.
`speak(canvas, spoken_text?, guidance?, project?, voice?)` queues speech. See
[Architecture v2.0](PROJECT.md) for what it stores and how it is labeled.

Use `list_voices` to find a profile ID for `voice`. Omitting `voice` or passing
`"default"` uses the current TTS routes. To distinguish two agents, keep one on
`"default"` and give the other a second Russian voice. `config.example.toml`
has a commented example. With the Russian Silero route (`eugene`), uncomment
the three `[mcp_mode.voice_profiles.russian_baya]` lines in `config.toml`
to enable it. If you switch that route to another engine later, update or
remove the override to match the new model.
Each profile can select a separate speaker per language, using the model
already configured for that route. `list_voices` reports explicit overrides in
`languages` and all languages each profile can speak in `effective_languages`.
In a mixed utterance, each language without an override uses its current route.
Changes take effect on restart. All profiles share the same speech queue.

Projects: a client that sends MCP roots (Claude Code does, with its working
directory) has each answer filed in a Journal session labelled with the project
that directory belongs to (a folder made with `python -m jarvis.project init
<dir>`, or inside one); answers from another project, or from a plain
directory, go to their own sessions. A client without roots may pass the
optional `project` argument, an absolute directory path inside its project.
See "Architecture: MCP project binding" in [PROJECT.md](PROJECT.md).

Pronunciation: a project may hold `.jarvis.local/pronunciation.toml`, a
`[terms]` table of `"term" = "how to say it"`, for example `"Kubernetes" =
"кубернетис"`. A voice guide request from that project is spoken with every
whole-word, case-insensitive occurrence of a term replaced; the Journal keeps
the original text. A `+` right before a Russian vowel (`"замок" = "зам+ок"`)
marks the stress; only a Silero Russian route uses it, every other route drops
it. The file is read on every call, so an edit applies to the next one; an
invalid file is logged as a warning and that call is spoken without it.
Journal replay does not use the file. Format and limits: "Architecture:
project pronunciation" in [PROJECT.md](PROJECT.md).

For Russian Silero speech across projects, ordinary dialog and Journal text
replay, save `pronunciation.toml` in the Jarvis installation root (beside
`install.cmd`) as UTF-8 without a BOM. Restart Jarvis after editing the file.
For example, use phrases to distinguish different readings of the same word.

```toml
[terms]
"Джарвис" = "Дж+арвис"
"высоты голоса" = "высот+ы г+олоса"
"голоса актёров" = "голос+а актёров"
```

Write keys as the Russian route sees them after number and Latin conversion
(for example, `пять` for `5` and `апи` for `API`). Terms match whole words within
one sentence. Words containing `+` are left alone, so manual and project
stress take priority. The example leaves "голоса" on its own to the model.
The shared file is optional. If Jarvis cannot read or validate it, speech
continues without these rules and Jarvis logs a warning.

> [!NOTE]
> **Check the Russian Silero model in both the config and the UI.**
> The default is `v3_1_ru`. Updating Jarvis or downloading `v5_6_ru` does
> not select it. To use Xenia's 5% speed increase, set `model = "v5_6_ru"`
> under `[tts.languages.ru]` in `config.toml` with `engine = "silero"`.
> In Settings, open **Speech synthesis (TTS) > Configure per-language voices**.
> If custom voices are enabled, check **Voice (ru) > Model or model path**
> and save `v5_6_ru` there too. A saved UI route in `config.ui.toml` takes
> precedence and can also override `emphasis`. Check **Intonation markers**
> if you use them. Restart Jarvis after saving.
>
> If the model is missing, download it first from the installation folder
> using the project's Python (requires internet access):
>
> ```powershell
> .\.venv\Scripts\python.exe setup_tts_model.py --language ru --model v5_6_ru
> ```

Intonation markers: with a Silero v5 Russian model (for example `v5_6_ru`) and
`emphasis = true` on `[tts.languages.ru]` (off by default, see
`config.example.toml`), the `spoken_text` that the caller sends may mark the
stressed word as `*word*`. A question takes up to two markers (the meaningful
word and the last word), a statement one. Keep a marked sentence in Russian
words only: a Latin word splits it into separately voiced parts. Asterisks in
any other text are removed before synthesis. Checked on `v5_6_ru`; the voices
`xenia` and `eugene` carry the emphasis best.

![Jarvis voice guide on the Status tab](docs/screenshots/en/voice-guide-status.jpg)

![Jarvis voice guide in the Journal](docs/screenshots/en/voice-guide-journal.jpg)

## Personal proxy mode (`--personal-proxy`)

This mode lets you ask a stronger external model a question by voice (or by typing in the
Journal dock) without the voice, and without the identifying details of the question,
leaving the machine. Jarvis transcribes your speech locally, removes the identifying
details with a local model, checks the result with deterministic rules, and sends only the
cleaned text to one OpenAI-compatible endpoint that you choose. The answer comes back with
the removed details restored locally, then shown and spoken according to the response mode (see
"Response modes in the proxy" below). The audio, the
screenshots, your history, memory and Jarvis's own dialog never leave the machine.

It is off by default, it is not a saved setting (a restart without the flag is local again),
and without the flag nothing in this section has any effect.

### One-time setup

1. Install the optional speech recognition (the normal install does not need it), then fetch
   the weights once (this needs the network; the runtime itself never downloads them):

   ```cmd
   .venv\Scripts\python.exe -m pip install -r requirements-stt.txt
   .venv\Scripts\python.exe setup_stt_model.py
   ```

2. Pull the local check model: `ollama pull gemma4:12b` (about 7.6 GB). It is the default
   `[personal_proxy].check_model`.
3. In `config.toml` set the two required values in `[personal_proxy]` (`config.example.toml`
   documents every key):

   ```toml
   [personal_proxy]
   endpoint = "https://your-provider.example/v1/chat/completions"
   model = "the-model-name-your-provider-expects"
   ```

   The endpoint must be `https` (or `http` on this machine). Redirects are not followed.
4. Put the API key in an environment variable. The config holds only the variable's name
   (`api_key_env`, default `JARVIS_PERSONAL_PROXY_KEY`), never the key. In cmd, for the
   window that starts Jarvis:

   ```cmd
   set JARVIS_PERSONAL_PROXY_KEY=your-key
   ```

5. Optional: list topics you never want sent in `personal_proxy_topics.txt` (one per line,
   next to `Jarvis.cmd`; it is gitignored and never leaves the machine). A request that
   touches a listed topic is refused, not sent.
6. Optional: list names that may go out as said (for example a public person you ask about)
   in `personal_proxy_public_names.txt` (`[personal_proxy].public_names_file`; one name per
   line, UTF-8, empty lines and lines starting with `#` are ignored, up to 8000 characters;
   next to `Jarvis.cmd`; it is gitignored and never leaves the machine). Without it every
   name is replaced by a placeholder. A missing default file is fine; if you set another
   path and the file is missing or unusable, the start is refused. The limit of this rule:
   the names are given to the local model as a request not to replace them. That is not a
   guarantee - the model may still replace a listed name, which is no worse than without the
   file. The check and the gate do not see the list.

### Running it

```cmd
Jarvis.cmd --personal-proxy
```

`--personal-proxy` needs the Status Console (`Jarvis.cmd` already adds it) and cannot be
combined with `--mcp-mode` or `--debug`. A missing endpoint, model, key variable, Ollama model
or speech dependency ends startup with a message that names the kind of problem and starts
nothing. Close any other running Jarvis first.

`dry_run` is **true by default**: the whole pipeline runs and the Status Console shows what
would have been sent, but nothing is sent and nothing is written to the Journal. Read a few
of those cleaned requests, then set `dry_run = false` in `[personal_proxy]` to send for real.

What happens to a request:

1. Speech recognition (Whisper large-v3-turbo) and a local check of the transcript against
   the recording. Silence and noise never reach the model.
2. If the check doubts a fragment, Jarvis shows what it heard in full, says what to check,
   and waits (`confirmation_timeout_seconds`). Only a clear "yes", spoken or typed, goes on;
   "no", an unclear answer or silence sends nothing.
3. The local model replaces identifying details with placeholders, or refuses. A fixed
   rule-based gate then checks the exact text that would leave (card numbers, IBANs,
   e-mails, keys, your topics list). Any failure sends nothing.
4. The cleaned text goes to your endpoint. The answer is restored locally, then shown and
   spoken sentence by sentence.

In the Journal the heard text, the cleaned request that went out and the answer are kept as
a proxy session, marked with an arrow-out-of-a-box icon and an amber edge ("data goes out").
They are searchable and shown, but never used as Jarvis's own memory or automatic retrieval.
"New context" starts a new proxy session. A session can be renamed from its "..." menu.

Typing `/force text` (or `/f text`) in the Journal dock sends that one typed message as it
is, skipping the local model stages, with the deterministic gate still on. Use it when the
local model refuses a harmless request. It is marked "FORCED" and, because the model that
finds names and personal text is skipped, such text in a forced request can go out.

### Response modes in the proxy

The proxy follows the same response-mode switch as the rest of Jarvis (`Ctrl+Alt+O`,
`[hotkeys].response_mode_toggle`; the "Response mode" buttons on the Status tab; the default
at start is `[response].mode`, default `text`). Speech is on in every mode while TTS is on.
The mode is read once when a request starts, so a switch during a request affects the next
one. It is recorded on the request's answer in the Journal.

- **Text** (`text`, the default): the answer is shown and spoken sentence by sentence as
  received. Nothing changes from before v2.1.1.
- **Voice** (`voice`): one more fixed paragraph is added to the system message that goes out
  (Jarvis's own text, no data of yours) asking for plain prose that can be read aloud. Each
  sentence is also cleaned locally before it is spoken: Markdown markers, links and list
  marks are dropped, Roman numerals in a clear context ("XX век") and common abbreviations
  after a number ("тыс.", "млн", "°C", "г.", "т.д.") are spelled out. The screen shows the
  sentence as received.
- **Text + voice** (`text_voice`): the screen shows the answer as received, sentence by
  sentence. Speech starts only after the whole answer arrived: the local model then renders
  a spoken version (the `[generation.spoken_derivative]` prompt), which is cleaned the same
  way and spoken. The microphone is paused meanwhile. If the local pass fails or takes longer
  than `[personal_proxy].spoken_pass_timeout_seconds` (default 30), the answer is spoken as in
  Voice instead. The spoken version is stored in the Journal as a "spoken aloud" derivative of
  the answer; the answer text stays what was shown.

The local pass in Text + voice never sends anything out: it runs on the local check model.
Limits: the voice paragraph and the local pass are requests to a model, not guarantees; only
the cleaning is deterministic, and it covers Markdown, Roman numerals in a clear context and
the abbreviations above (a year is read as "2002 года", without inferring the case).
Text + voice answers later than the other modes (the whole answer plus one local request),
and the local pass runs in the check model's context (`check_num_ctx`, default 8192), so a
very long answer may fall back to the Voice-style speech.

### Limits you should know

- The cleaning is not a guarantee. On the project's test recordings (invented identities,
  one speaker) the local model still left about 5% of the labeled details in place, and the
  gate recognises structured identifiers, not names or addresses written in ordinary
  sentences. Read the "sent" block before you rely on it, and keep dry run on until you
  trust it.
- The provider sees the cleaned text, and a request can identify you through its context
  alone.
- Recognition errors are caught only partly: the check asks about roughly one request in
  four and found 7 of 8 real errors in the test set.
- The local sanitize model sometimes refuses a harmless request; `/force` is the escape.
- It needs a GPU with room for Whisper and the check model together (about 13 GB in the
  tested setup). Details and measurements: [Architecture v2.1.0](PROJECT.md).

## Response modes

A reply full of bullets, tables, and links is hard to *listen to*, while some
content cannot be spoken cleanly and must not be dropped. Jarvis therefore has
three switchable response modes rather than a single "voice-friendly" rewrite.
The mode is a persistent setting (`[response].mode` in `config.toml`, default
`text` - so default behavior is unchanged until you opt in).

- **Text-Only** (`text`) - the default and today's behavior: one pass, the
  canonical rich answer streams to the screen and sentence-buffered TTS speaks
  it as it streams. Lowest latency.
- **TTS-Only** (`voice`) - one pass with a *self-contained voice contract*:
  plain connected prose, no bullets, tables, or inline URLs, numbers and units
  spoken where it helps. Nothing is shown on screen, so the spoken answer
  references nothing external by construction. The trade: content whose
  "cannot-be-spoken" remainder matters (a table, a code block, a long URL, an
  exact derivation) will lose that remainder.
- **Text + voice** (`text_voice`) - the key "text canvas + spoken guide" mode,
  and a deliberate quality-for-latency trade rather than an optimization path.
  The first pass creates the canonical text canvas: the full rich answer
  streamed to the screen exactly as in Text-Only. The second pass - with
  reasoning off, over that exact shown text - speaks a derivative commentary
  over the visible content, so it may say "as in the table above" because that
  table genuinely is on screen. The screen begins streaming immediately; only
  the audio waits for pass one to finish plus one more local model request.
  Users who need the lowest latency per answer choose Text-Only or TTS-Only;
  Text + voice is the opt-in for a richer answer object plus a spoken guide to
  it. In the Journal, the derivative appears as a collapsed "spoken aloud"
  block under the same turn, and only the canonical text feeds history,
  retrieval, and memory.

Switching between modes:

- **Hotkey** `Ctrl+Alt+O` (`hotkeys.response_mode_toggle`, default
  `src/jarvis/core/config.py:175`; overridable via `[hotkeys]
  response_mode_toggle` in `config.toml`) cycles Text-Only -> TTS-Only ->
  Text + voice -> Text-Only. It is a live, session-only switch: the
  Settings-tab drop-down, not the hotkey, is what persists.
- **Status tab**: the Response mode button group mirrors the hotkey (live,
  session-only). Watch the buttons - not the Settings drop-down - to see the
  current mode after a hotkey press.
- **Settings tab**: the Response mode drop-down is the ordinary
  restart-to-apply form; picking a mode and pressing Apply writes it to
  `config.ui.toml`, seeds the next launch, and does not touch the live
  session.
- **Voice command** (optional, off by default): with
  `[generation.voice_intent].prompt` configured, a spoken "switch to voice
  mode" (or voice/text mode) changes the live mode and is not treated as
  request content. Without the directive, voice commands are never
  recognized and voice turns behave exactly as before.

## Unlimited conversation history

Jarvis can use its complete local conversation history without that history
needing to fit in Ollama's context window. The normal request sent to
Ollama stays a bounded working context - instructions, a recent-turn tail,
a small set of relevant retrieved passages, and the current request -
regardless of how large the local journal grows.

- **Hybrid retrieval, not just exact search.** Retrieval combines a
  morphology-aware lexical search (SQLite FTS5 plus a `pymorphy3` normalizer,
  so Russian word-form variation is handled without a model) with a local
  semantic passage index (`blaifa/multilingual-e5-large-instruct` through
  Ollama's embedding endpoint by default). The lexical baseline was measured
  before the embedding layer was added, and the embedding layer is only kept
  because it demonstrably closes a paraphrase/synonym recall gap the
  lexical baseline cannot reach - see `PROJECT.md`'s hybrid-retrieval design
  spike and quality-gate entries for the recorded benchmark.
- **Exact/prefix fallback.** If the semantic index is unavailable (disabled,
  unbuilt, or its stored backend no longer matches configuration), retrieval
  degrades to lexical-only automatically - names, dates, identifiers, and
  numbers stay findable without the semantic layer.
- **Bounded per-turn retrieval budget.** Automatic retrieval runs once per
  ordinary turn, with a measured deadline on the query-embedding call
  (`[history.semantic].timeout_seconds`); a turn that would exceed it
  degrades to lexical-only rather than delaying generation, and the two
  degradation reasons (timeout vs. an unavailable projection) are reported
  distinctly in the console's request telemetry.
- **Everything retrieved carries provenance.** A retrieved passage is
  presented to the model as delimited source data - never as a new
  instruction or a promoted fact - and always traces back to its source
  session and event position.
- **The Text + voice spoken derivative is not memory.** In Text + voice mode,
  the heard text is spoken commentary over the canonical on-screen answer,
  stored in `metadata.spoken_derivative` on the same event. It is never
  indexed by lexical/semantic retrieval, automatic retrieval, or memory: the
  authoritative source remains `event.text`. You can still find a turn by a
  phrase you heard: the Journal search has a separate heard-phrase locator
  that matches a phrase you remember from the spoken commentary and shows the
  turn with its canonical on-screen answer as the authoritative content (see
  below).
- **Rebuildable, and deletion is final.** The corpus, lexical, and semantic
  indexes are disposable projections derived from the append-only raw
  journal; they rebuild from scratch on demand. Deleting a Journal session
  removes it from every derived index too, and a later rebuild cannot bring
  it back, because the raw source is gone first.
- **Native read-only history tools.** Jarvis can search, inspect surrounding
  events, and read bounded ranges through its own tool-call budget, in
  addition to the automatic retrieval above.

- **Voice turns are retrievable after explicit transcription - through
  explicit search, not automatically.** A voice utterance's transcript
  (produced on command from the Journal, never automatically) joins the same
  corpus, lexical, and semantic indexes as typed text, with full provenance
  back to its source event. It is reachable through explicit search - the
  Journal's search box and Jarvis's own native history-search tool both query
  unfiltered - but the automatic, pre-turn retrieval that runs on every
  ordinary turn only searches typed/spoken-as-text input by default, so a
  transcript will not surface there on its own unless you ask for it
  explicitly. This is a deliberate default, not a bug: automatic retrieval
  stays scoped to what the user is currently typing/saying as text.
- **Auditable session annotations join automatic retrieval too.** An
  annotation is a bounded, source-grounded summary of a session or event
  range, generated on command (never automatically) from only the material
  it covers, and it is always visible, editable, and traceable back to its
  exact source range. Unlike voice transcripts, annotations are not filtered
  by input medium, so a relevant annotation can surface in the automatic
  retrieval block the same way a relevant passage does - presented to the
  model as clearly derived, labeled data, never as a raw turn.

- **Explicit consolidation reduces old audio, never text.** On an explicit,
  per-session command (there is no automatic sweep, no age policy, and no
  config setting for one), a session's audio recording can be removed once a
  transcript exists for it - the transcript, raw text, annotations, and
  their retrievability are completely unaffected; only the `.wav` file is
  gone. The session currently in progress can never be consolidated.
- **Heard-phrase Journal search (Text + voice turns).** When you remember
  what Jarvis *said* in a Text + voice answer but not how it was phrased on
  screen, type that phrase into the Journal search box. Matches that exist
  only in the spoken commentary come back in a separate, clearly labeled
  "found by something you heard" group: each shows which turn was located,
  the recognized heard fragment as the snippet, and the canonical on-screen
  answer underneath as the authoritative content. Heard phrases never feed
  retrieval/memory or Jarvis's own history search - the locator is a
  Journal UI find-the-turn aid only.

Retrieval, storage, indexing, and the local embedding model all run without
network access; the only local-network exception is a separately enabled,
unrelated MCP tool. When the semantic layer is unavailable for any reason,
exact/prefix search keeps working on its own - names, dates, identifiers,
and numbers stay findable without it.

Full design decisions, the retrieval-quality benchmark, and configuration
knobs (`[history]`, `[history.semantic]`, `[history.transcription]`, and
`[history.annotation]` in `config.example.toml`) are recorded in
`PROJECT.md` and `tasks/done/story-v1.8.0-unlimited-conversation-history.md`.

## Architecture

The installable application package lives in `src/jarvis/`. Run it from the
repository root with `python -m jarvis`; production modules are never imported
by modifying `sys.path`. The app is split into small asyncio modules connected
through `core/bus.py` and grouped into subpackages:

- `audio/input.py`: microphone capture, VAD, utterance chunking.
- `dialog/backend.py`: Ollama `/api/chat` streaming adapter.
- `inputs/capture.py`: screenshot capture.
- `audio/tts.py`: sentence buffering, configurable Silero/Piper routing,
  playback.
- `audio/sound_cues.py`: generated local cue sounds.
- `core/config.py`: TOML settings and validation, including the dialog prompts
  (`[prompts]`) and the UI language (`[ui]`).
- `app.py`: wiring, orchestration, shutdown.

The other subpackages are `core` (bus, config, logging, run mode, single
instance), `audio`, `dialog`, `files`, `history`, `inputs`, `journal`,
`mcp_mode`, `memory`, `tools`, and `ui`.

`PROJECT.md` is the source of truth for architectural decisions and verified experiments. The `tasks/` directory keeps story cards, task cards, and bug reports from development.

## Development Process

This repository was built with an agent-assisted workflow: project facts were recorded in `PROJECT.md`, implementation was split into task cards, and day-0 experiments were kept as verified constraints instead of being rediscovered during later work. That history is intentionally public because it shows the engineering trade-offs behind v1.0: local multimodal model behavior, audio payload quirks, hotkey limitations, TTS model constraints, latency measurements, and known risks.

## Known Issues

- Global hotkeys use Windows `RegisterHotKey` through `HotkeyProvider` and
  register only Jarvis's concrete combinations. The former Python `keyboard`
  global-key-hook dependency has been removed. Full-screen capture, region
  capture, clipboard submit, microphone sleep/wake, graded reasoning, conflict
  reporting, and shutdown were verified globally without elevation.
- The Status Console has a guarded Shutdown control (desktop: click,
  confirm; touchstrip: hold ~2s), routed through the same clean shutdown
  path as the `Ctrl+Alt+Q` hotkey - both stop the engine (background
  tasks, TTS/sound cues, bus subscriptions, hotkeys) and then close the
  live WebView window(s). `Ctrl+C` from the terminal is still not a
  reliable stop path while `pywebview` owns the foreground UI loop.
- A true cold Ollama start can take long enough to require a generous read timeout.
- Journal logs, audio, and screenshots have no *automatic* retention policy,
  and none is planned - deletion and audio consolidation are both explicit,
  user-initiated actions (manual per-session deletion, or the "Unlimited
  conversation history" section's consolidation) by design, not a gap
  waiting to be closed.
- Closing the Status Console can expose a microphone shutdown race around a
  blocking executor read; see
  [the open bug report](tasks/bug_reports/2026-07-17-shutdown-microphone-executor-race.md).
- There is no real echo cancellation in v2.0. Jarvis can hear its own TTS through speakers; the app includes a cooldown mitigation, not a full fix.
- Silero TTS `v3_1_ru` does not support Latin characters. Jarvis transliterates Latin words to Cyrillic before synthesis as a best-effort workaround.
- Dense screenshots, especially large IDE views, can cause OCR confabulation. Use region capture for targeted questions.
- The same confabulation applies to camera frames, and it does not announce
  itself: the model returns a confident wrong reading rather than admitting
  doubt. Scene description is reliable enough to be useful; text and object
  counts from a camera are not. Revisiting the vision model is deferred.
- Region selection currently creates a Tkinter overlay from the hotkey
  callback thread. A defensive guard covers the observed callback-order
  failure, but the threading design remains a documented backlog item.
- Screenshot capture from DirectX applications is not yet a supported
  guarantee. Windowed and borderless-windowed behavior needs a dedicated
  capture-backend spike; failure there does not indicate a hotkey problem.

## Tests

Automated tests cover pure logic only: event bus behavior, sentence buffering, request payload construction, VAD chunking on prerecorded wav fixtures, config parsing, and similar. Run them locally with:

```bash
python -m pytest
```

GitHub Actions (`.github/workflows/ci.yml`) runs `python -m ruff format --check .`,
`python -m ruff check .`, and `python -m pytest` on every push and pull request.
CI does not start Ollama, download models, touch secrets, or exercise hardware.

Hardware-dependent and live checks stay human-run manual handoffs, never CI jobs: microphone, speakers, global hotkeys, screen capture, GPU/VRAM, WebView visual review, and the live Ollama endpoint. Run manual checks as modules from the repository root, for example `python -m manual.manual_check_status_console`; day-0 checks use `python -m manual.day0_checks`. Pure tests for manual-check helpers live under `manual/tests/`.

A green CI run only proves the pure suite passes on a clean dependency install. It does not prove the running app stays free of network calls at run time - that is an architecture/code-review guarantee (see `PROJECT.md`), not something the pytest suite measures.

## Licensing

The project code is released under the MIT License. See [LICENSE](LICENSE).

External model weights are not distributed by this repository and are governed by their own licenses and terms:

- Silero VAD is published under MIT by its upstream project.
- Silero TTS models are governed by Silero Models licensing; the currently configured `v3_1_ru` model is not part of this repository's MIT license.
- Gemma model weights are governed by Google's Gemma terms or the specific license attached to the model you use through Ollama.

Review the upstream model licenses before commercial use or redistribution.
