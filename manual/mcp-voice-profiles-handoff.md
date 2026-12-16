# MCP voice profiles listening handoff

Human-run. Use one Jarvis process and two independent MCP agent sessions.
The check needs speakers and a cached Russian Silero package. Each test call
supplies `spoken_text`, so the Jarvis voice guide skips the Ollama pass.

## Prepare two known voices

1. In PowerShell, change to the Jarvis folder, which contains `Jarvis.cmd` and
   `.venv\Scripts\python.exe`. Close any running Jarvis. Only one process can
   hold the single-instance guard (`PROJECT.md`, "Architecture v2.0").
2. Back up `config.toml` and `config.ui.toml` if present so you can restore your
   settings after the check. The UI file has precedence over the base file
   (`src/jarvis/core/config.py`, `load_settings`). Edit existing tables in place
   and remove overrides for all the test keys, including `language_mode`,
   `queue_capacity`, `max_canvas_chars`, and `max_spoken_text_chars`, from
   `config.ui.toml`. The Settings form writes `language_mode` there; with
   `request` instead of `dynamic`, one voice reads a whole mixed phrase.
   Retain other settings, including the English route. If the `ru` table contains extra
   options, use only the keys shown below for the check. Use these test values
   in `config.toml` (`config.example.toml`, `[tts]`, `[tts.languages.ru]`, and
   `[mcp_mode]`):

   ```toml
   [tts]
   enabled = true
   language_mode = "dynamic"

   [tts.languages.ru]
   engine = "silero"
   model = "v3_1_ru"
   language = "ru"
   speaker = "eugene"
   sample_rate = 48000

   [mcp_mode]
   queue_capacity = 2
   max_canvas_chars = 256
   max_spoken_text_chars = 256

   [mcp_mode.voice_profiles.russian_baya]
   name = "Baya"
   speakers = { ru = "baya" }
   ```

   Remove any other `[mcp_mode.voice_profiles.*]` tables from `config.toml`
   and the entire `mcp_mode.voice_profiles` override from `config.ui.toml`
   for the duration of the check. The catalog then contains exactly two profiles. The reserved
   `default` profile is supplied by the server and follows the effective
   route. The sample pairs the default `eugene` speaker with `baya`.
3. If `v3_1_ru` is missing from the local cache, run the one-time setup command
   below before starting Jarvis. This command uses the network to prepare
   local weights. Source: `setup_tts_model.py`, `build_arg_parser`.

   ```powershell
   .\.venv\Scripts\python.exe setup_tts_model.py --language ru --model v3_1_ru
   ```

4. Start Jarvis in one PowerShell terminal. `Jarvis.cmd` passes
   `--status-console`, which shows the MCP state and speech queue. Confirm the
   server is listening and TTS is on.

   ```powershell
   .\Jarvis.cmd --mcp-mode
   ```

## Connect the agents

1. In a second PowerShell terminal in the same folder, get the effective MCP
   port and token file path. The defaults are `47821` and `mcp_mode.token`.
   The latter is created on first start and a relative path is resolved under
   the config directory (`src/jarvis/core/config.py`, `McpModeSettings`, and
   `src/jarvis/core/runtime_paths.py`, `runtime_paths`). The header
   uses the private token locally, so keep it out of the test report. These
   commands register a temporary Claude Code connection as documented in
   `README.md`, "Voice guide mode (`--mcp-mode`)". A different MCP agent can
   use the same URL and Bearer header.

   ```powershell
   $voiceCheckEndpoint = .\.venv\Scripts\python.exe -c "from jarvis.core.config import load_settings; from jarvis.core.runtime_paths import runtime_paths; s=load_settings(); print(s.mcp_mode.port); print(runtime_paths(s).mcp_token_file)"
   $voiceCheckPort, $voiceCheckTokenFile = $voiceCheckEndpoint
   $voiceCheckToken = (Get-Content -Raw -Encoding UTF8 -LiteralPath $voiceCheckTokenFile).Trim()
   claude mcp add -s user --transport http jarvis-voice-check "http://127.0.0.1:$voiceCheckPort/mcp" --header "Authorization: Bearer $voiceCheckToken"
   ```

2. Open two separate agent sessions with that MCP connection. Ask both to
   call `list_voices` on `jarvis-voice-check`. Each should return
   `default_voice_id = "default"` and profiles `default` and `russian_baya`.
   Both profiles have `effective_languages = ["en", "ru"]`. `russian_baya` has
   `languages = ["ru"]` and `default` has `languages = []` because it gets
   Russian from the base route. Tool sources: `src/jarvis/mcp_mode/server.py`,
   `build_speak_mcp`.

## Recognize the agents in a blind trial

1. Label the two sessions `A` and `B`. Assign `default` to `A` and
   `russian_baya` to `B`. Have each call `speak` on `jarvis-voice-check` once
   with its assigned `voice` and the same `canvas` and `spoken_text`,
   `Мне нужна ваша помощь.` Hear each voice with its label. Compare `A` with
   one additional call that omits `voice`. Those two `A` calls should sound
   the same. Wait for the queue to empty before the blind trial.
2. Have another person operate both sessions and keep the trial order from
   the listener. The helper runs this PowerShell command out of view and
   records the result privately:

   ```powershell
   if ((Get-Random -Minimum 0 -Maximum 2) -eq 0) { 'A', 'B' } else { 'B', 'A' }
   ```

   In the displayed order, the helper asks each session to make one `speak`
   call with its assigned `voice` and the same `canvas` and `spoken_text`,
   `Мне нужна ваша помощь.` Wait for the first call to finish before sending
   the second. Keep the terminals out of the listener's view and give the
   listener no cues about the selected session.
3. The listener records the session label for both heard replies before the
   helper reveals the order. Pass if both labels match the hidden order.
   Report the recorded labels and the revealed order.

## Verify FIFO playback

1. Start with an empty queue. Have `A` call `speak` with `voice = "default"`
   and the text below as both `canvas` and `spoken_text`. Prepare the next
   prompt in `B` so it can be submitted while the first reply is still
   audible. Have `B` call `speak` with the same text and
   `voice = "russian_baya"`.

   ```text
   Мне нужна ваша помощь. Пожалуйста, посмотрите на результат.
   Нужно выбрать один из двух вариантов. Сначала проверьте первый вариант,
   потом сравните его со вторым. Сообщите, какой из них вы предпочитаете.
   ```

2. The second submission should return `status = "queued"` and `position = 2`
   while the first is playing. Pass if the first message finishes normally
   and the second starts afterward in its assigned voice. Report the
   position and any interruption or mismatch.

Close the test Jarvis window, remove the temporary client registration with
`claude mcp remove jarvis-voice-check -s user`, and restore the backed-up config
files. Remove the test config if it did not exist before the check.
