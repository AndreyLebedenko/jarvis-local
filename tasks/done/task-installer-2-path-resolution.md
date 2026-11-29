# Task: Installer 2 - path inventory and cwd independence

**Status:** Completed. Implemented and reviewed 2026-11-29 (independent
review: no blockers). The owner ran
`tasks/done/task-installer-2-path-resolution-handoff.md` on 2026-11-29 and
reported that every step worked as expected.
**Story:** `story-installer-and-workspaces.md`, task 2 (sequence revised
2026-11-29).
**Predecessor:** `tasks/done/task-installer-1-bootstrap-installer.md`.
**Depends on:** nothing. Tasks 3 (project manifest) and 6 (project binding)
build on the resolution contract fixed here.
**Kind:** runtime path handling in `src/jarvis`; no new feature visible to the
user beyond "Jarvis works when started from any directory".

## Summary

Make every path-valued setting resolve against the root that owns it instead
of the process cwd, and make the Silero model load without the process cwd
being the app home. Until projects land (tasks 3 and 6) every setting is owned
by the app home, so in practice this task removes the hidden requirement that
Jarvis is started from its own directory.

## Why this exists

Today the launchers hide the dependency instead of removing it: `Jarvis.cmd`
runs `cd /d "%~dp0"` before starting Python, and the tray launcher starts the
runtime with `cwd=request.settings.home` (`src/jarvis/launcher/process.py`).
Started from any other directory, Jarvis reads the wrong or no `config.toml`,
writes journal, memory, logs, and the MCP token under that directory, loses
sound cues, and refuses Silero start-up (`ensure_model_cached` in
`src/jarvis/audio/tts_silero.py` checks `Path("latest_silero_models.yml")`
against the cwd because `silero_tts()` reads the manifest from there). The
project model needs a fixed contract before a second root appears.

## Current state (verified 2026-11-29 on `main`, commit `b86fa6b`)

Known cwd-relative inputs; the inventory deliverable below must confirm the
list is complete:

- `DEFAULT_CONFIG_PATH = Path("config.toml")` and
  `DEFAULT_UI_CONFIG_PATH = Path("config.ui.toml")` in
  `src/jarvis/core/config.py`. `load_settings()` already reads the UI layer
  next to the base config and file-referenced prompts from
  `path.parent / ".jarvis"`; both inherit only the base path's cwd dependency.
- Consumers that wrap a configured string in `Path(...)` and use it as is:
  `JournalStore(Path(settings.journal.root))` in `app.py`,
  `memory/files.py` (`[memory].root`), `core/log_config.py` and
  `core/debug_transcript.py` (`[logging].directory`),
  `mcp_mode/server.py` (`[mcp_mode].token_file`).
- Other path settings known to the deployment tool
  (`tools/deployment_snapshot.py`): `[sound_cues]` files,
  `[personal_proxy].topics_file` and `.public_names_file`, and the Piper route
  fields `model`, `config_path`, `espeak_data_dir`, `download_dir`
  (`audio/tts_piper.py`). `[brand].icon` is validated in `config.py`.
- Silero: `ensure_model_cached` already finds the app home as
  `Path(__file__).resolve().parents[3]`; only the second check and the library
  call depend on the cwd.

Precedents to reuse:

- The deployment tool resolves a relative configured path against the home
  that holds the config (`_configured_path` in `tools/deployment_plan.py`,
  `_source_path` in `tools/deployment_snapshot.py`) and rejects ambiguous
  Windows paths such as `C:foo` or `\foo`.
- `tests/test_config.py::test_default_ui_path_sits_next_to_the_given_base_path`
  proves cwd independence by monkeypatching the cwd to a decoy directory.

## Resolution contract

- An absolute path is used as is.
- A relative path resolves against the directory of the base config file that
  was loaded. In production that file is `<app home>/config.toml`, so the
  owning root is the app home. This matches both precedents above and keeps
  tests that load a config from a temporary directory self-contained. Task 3
  adds the project root as a second owner; nothing here may assume there will
  only ever be one.
- An ambiguous Windows path (drive-relative or root-relative without a drive)
  is a `ConfigError` naming the key, as in the deployment tool.
- The default config location is `<app home>/config.toml`, with the app home
  derived from the installed package location, never from the cwd.
- Settings written back to disk (`config.ui.toml` saves) never persist a
  resolved absolute path in place of the user's relative value.

## Boundary

In scope:

1. **Inventory.** List every path-valued setting and every code path that
   opens a file by a configured or hard-coded relative path, with its owning
   root. Record it in this card. The list above is the starting point, not
   the answer.
2. **Resolution.** Apply the contract once, at one place, for every inventory
   entry. Consumers receive resolved paths; no consumer joins against the cwd.
3. **Default config discovery** from the app home.
4. **Silero manifest.** Load the model without the cwd being the app home, for
   example by an explicit manifest path if the library allows it, or by a
   scoped change of the working directory around the library call only.
   Changing the cwd for the whole process is out: it would make every missed
   cwd-relative path silently app-home-relative and hide gaps in the
   inventory.
5. **Tests** (pure logic): every inventory entry resolves against the config
   directory with the cwd monkeypatched to a decoy; absolute values pass
   through; ambiguous paths are rejected; UI-layer saves keep relative values.
6. **Human-run handoff** for starting Jarvis from a foreign cwd (sound cues,
   Silero speech, journal and memory written under the app home, MCP mode
   token under the app home). Must follow Testing protocol rule 4.
7. **Docs.** `PROJECT.md` records the resolution contract; the story's
   "Current state" section is updated.

Out of scope (later tasks or never here):

- `.jarvis.local/`, `--workspace`, project ids, the project root as a second
  owner (tasks 3 and 6).
- Launcher changes. `Jarvis.cmd` and the tray launcher may keep setting the
  cwd; they simply stop being required to.
- Deployment tool changes, except reusing or extracting its path checks into
  shared code if that removes a duplicate. If extraction would change
  deployment behavior, stop and report (CLAUDE.md 0.3).
- Any change to the meaning of `[memory].self_file` / `.memory_file`, which
  stay relative to `[memory].root`.

## Stop conditions specific to this task

- The Silero library offers no way to load without the cwd manifest, and a
  scoped working-directory change cannot be made safe against concurrent
  file access in the same process: stop and report options (CLAUDE.md 0.4).
- The inventory finds a path whose owner is unclear (app home or future
  project): stop and ask instead of choosing.

## Acceptance criteria

- The inventory in this card is complete and each entry names its owning root.
- With the cwd set to an unrelated directory, `load_settings()` with no
  arguments loads `<app home>/config.toml`, and every relative path setting
  resolves under the config directory. Covered by tests with a decoy cwd.
- Absolute values are unchanged; ambiguous Windows paths fail with the key
  named.
- No consumer under `src/jarvis` resolves a configured path against the cwd.
- Silero start-up no longer requires the cwd to hold
  `latest_silero_models.yml`; the existing offline guarantee (a missing model
  fails loudly, never downloads) is unchanged.
- Saving UI settings keeps relative values relative.
- `python -m pytest`, `ruff check`, and `ruff format --check` pass; the
  handoff is prepared and passes `tools/check_handoff_self_sufficiency.py`.
- `PROJECT.md` records the contract in the same commit as the change.

## Inventory (2026-11-29, as implemented)

Owning root for every entry below is the **config directory**: the directory of
the base `config.toml` that was loaded, which is the app home in production
(`Settings.config_dir`, `core/config.py`; `app_home()` is derived from the
package location, never from the cwd). Raw values stay in `Settings` as the
user wrote them; `runtime_paths(settings)` (`core/runtime_paths.py`) resolves
them once per run (`run()` resolves first because logging and sound cues start
before an app exists, or reuses the paths of a prebuilt app, and passes them to
`build_app()`, which stores them as `App.paths`). The composition root and the
MCP and proxy starts read that one object and hand the resolved `Path` to the
consumer.
No consumer joins a configured string against the cwd any more.

| Setting / relative path | Owning root | Resolved at | Consumer |
| --- | --- | --- | --- |
| base config, no argument | app home | `default_config_path()` | `load_settings()`, `load_brand()` |
| `config.ui.toml` (UI layer) | config dir | `path.with_name(...)` in `load_settings`; `RuntimePaths.ui_config_file` | `App.ui_config_path`, `StatusConsoleApi` (default `app_home() / config.ui.toml`) |
| `.jarvis/` prompt files | config dir | `path.parent / ".jarvis"` in `load_settings` | prompt-reference reader in `core/config.py` |
| `[journal].root` | config dir | `RuntimePaths.journal_root` | `JournalStore`; every journal db and session-file store derives from `store.root` |
| `[memory].root` (+ `self_file`, `memory_file` relative to it) | config dir | `RuntimePaths.memory_root` | `build_memory_file_specs(settings, root)` |
| `[logging].directory` | config dir | `RuntimePaths.log_directory` | `configure_logging`, `configure_debug_transcript` |
| `[mcp_mode].token_file` | config dir | `RuntimePaths.mcp_token_file` | `prepare_mcp_mode_server` |
| `[personal_proxy].topics_file`, `.public_names_file` | config dir | `RuntimePaths.personal_proxy_*` | `read_topics`, `read_public_names` (`is_default` still compares the raw value) |
| `[sound_cues]` (11 files) | config dir | `RuntimePaths.sound_cues` | `ensure_generated`, `SoundCuePlayer` |
| `[tts.languages.*]` Piper `model`, `config_path`, `espeak_data_dir`, `download_dir` | config dir | `RuntimePaths.piper` | `PiperEngine` via `build_tts_engine(settings, piper_paths)` |
| `[brand].icon` | app home (explicit `home` argument) | `validate_icon_png(home, ...)` in `core/brand_icon.py` | brand rendering; was never cwd-based, unchanged |
| `latest_silero_models.yml` | app home | `app_home()` in `audio/tts_silero.py` | `ensure_model_cached`; `silero_tts()` runs inside a scoped chdir to the app home |
| Silero weights | the installed `silero` package directory | `silero_module.__file__` | `ensure_model_cached` (offline check) |
| `tools/generate_brand_icons.ps1` | app home | `app_home()` in `core/brand_render.py` | icon renderer |
| `launcher/assets`, `status_console_ui/` | the installed package | `__file__` | not cwd-based, unchanged |

Not part of this contract:

- A config path given explicitly to `load_settings(path)` is the caller's
  location (a relative one is relative to the caller's cwd, as for any CLI
  argument); everything above then follows that file's directory.
- The launcher keeps its own state under `%LOCALAPPDATA%\JarvisLauncher` and
  starts the runtime with `cwd=<home>` (`launcher/process.py`); out of scope.
- Settings that look like names rather than paths: `[personal_proxy].stt_model`,
  TTS model names.

Open item, needs an owner decision (CLAUDE.md 0.1; not changed here):

- `[mcp.servers.*].command` and `.args` (`tools/mcp_client.py` builds
  `StdioServerParameters` without `cwd`): the stdio child inherits the process
  cwd, so a relative script path in `args` still resolves against the cwd of
  whoever started Jarvis. The argv is opaque (we cannot tell which arguments
  are paths), and when projects arrive a server may want the project root
  instead of the app home. Choosing `cwd=<config dir>` would preserve behavior
  under `Jarvis.cmd` and the tray launcher (both already start in the app
  home), but it is a decision about ownership, so it is left for the owner.
