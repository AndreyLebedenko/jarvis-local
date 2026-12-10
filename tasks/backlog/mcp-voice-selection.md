# Backlog: Per-request voice selection in MCP mode

Status: Backlog.
Priority: First among upcoming feature work in the active roadmap.
Origin: Owner planning discussion, 2026-12-10.
Task card: [Per-request voice profiles in MCP mode](../task-mcp-voice-selection.md).

## Summary

Let two background agents use distinct voices when they need the owner's
attention, so the owner can tell who is calling by sound. A Jarvis voice is a
profile that selects a TTS voice per language. Start with two contrasting
Russian voices, one masculine and one feminine. Other languages use their
existing TTS routes.

## Scope

- Keep one Jarvis instance, one MCP endpoint, and the existing shared FIFO
  speech queue. Clients use the existing MCP session handling.
- Expose a `list_voices` tool that returns the locally configured voice IDs,
  their display names, and the default voice ID.
- Add optional `voice` to `speak`. Resolve the voice ID at submission and carry
  the selection with that queue item through synthesis. Voice choice is per
  request, independent of the MCP session or other requests.

## Acceptance criteria

- [ ] `list_voices` advertises both configured voices and identifies the default.
- [ ] Existing `speak` calls that omit `voice` retain the current default sound.
- [ ] An unknown `voice` returns a clear tool error before entering the queue.
- [ ] Two MCP clients can submit different voice IDs to the same endpoint while
      playback is busy. Both items use their own voice and play in FIFO order
      without overlap or interruption from submission.
- [ ] In a human listening check with the two agents, the owner can tell which
      agent called by the voice alone.
