# Task: Per-request voice profiles in MCP mode

Status: Completed.
Priority: First upcoming feature in the active roadmap.
Origin: [MCP voice selection backlog](../backlog/mcp-voice-selection.md).

## Summary

Let the owner recognize which background agent is calling by the sound of its
voice. Launch with two contrasting Russian voices, one masculine and one
feminine. Both agents use the same Jarvis instance, MCP endpoint, and FIFO
speech queue.

## Voice profiles and routing

- A Jarvis voice is a locally configured profile with a stable ID and a
  display name. It can select a different TTS voice for each language.
  The profile ID is the public MCP value. Each language entry resolves to a
  voice supported by its configured TTS engine.
- The existing speech-language rules determine the language of each synthesis
  unit. Use the selected profile's voice for that language when configured.
  Otherwise use the effective existing TTS route for that language. In the
  first release, both profiles select Russian voices and all other languages
  use their existing routes. This also applies to non-Russian units in mixed
  utterances.
- Preserve the effective existing voice and language routing for calls that
  omit `voice`, including installations with existing configuration. The
  advertised default profile represents this behavior.

## MCP contract

- `list_voices` returns the profile IDs, display names, languages with an
  explicit voice selection per profile, and the default profile ID.
- `speak` accepts an optional `voice` profile ID. An unknown ID produces a
  tool error before enqueueing. Resolve the profile when accepting the request
  and carry it with that queue item through synthesis.
- Apply the selection to all current `speak` speech sources, including
  generated guides, verbatim canvases, and caller-supplied `spoken_text`.
  Profile selection belongs to the request. MCP sessions continue to share one
  FIFO queue. Playback uses the shared player and its existing controls.

## Implementation sequence

1. Define and validate the local profiles and language fallback against the
   existing TTS configuration. Update `config.example.toml` with two Russian
   voice selections and document the default behavior.
2. Add the MCP discovery and selection contract. Carry the resolved profile
   through the existing voice-guide queue and shared player to TTS synthesis.
3. Verify the automated criteria and prepare a human listening handoff. Update
   `PROJECT.md`, `README.md`, and `README.ru.md` with the implemented contract.

## Acceptance criteria

- [x] `list_voices` advertises the two profiles, their Russian voice coverage,
      and the default profile ID.
- [x] Omitting `voice` yields the same routing as explicitly selecting the
      default. Existing configuration continues to work.
- [x] An unknown profile ID returns a tool error and consumes no queue slot.
- [x] Each profile selects its Russian voice. Non-Russian synthesis units use
      the existing language routes with either profile. Automated tests cover
      Russian-only, non-Russian, and mixed speech.
- [x] An end-to-end automated test with a fake TTS engine submits different
      profiles from two MCP clients while playback is busy. Both requests play
      in FIFO order, each with its selected voice, with no overlap or
      interruption caused by submission.
- [x] The human listening check confirms the owner can distinguish the two
      agents by their Russian voices alone.
- [x] `python -m pytest`, `ruff check`, and `ruff format --check` pass.

## Acceptance

Accepted in full by the owner, 2026-12-16, after listening to both voices and a
mixed Russian and English phrase on a live MCP server. The blind trial of the
handoff was not reported.

As delivered:

- The second profile is opt-in: `config.example.toml` carries it commented out,
  so an existing installation keeps a single voice until it is uncommented.
- Mixed speech uses the English route only with `[tts].language_mode =
  "dynamic"`; in `request` mode one voice reads the whole phrase.
- A misspelled speaker name is accepted at startup and fails at playback.
- The Settings form refuses a config the next start could not load, except the
  MCP-only single-voice Silero JIT check.
