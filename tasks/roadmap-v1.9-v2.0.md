# Roadmap: v1.9.0 through v3.0

**Status:** Accepted roadmap update (owner planning dialog, 2026-08-30). Amended
2026-08-31 (owner planning dialog): v2.0 is now the functional self-model
(idle-time reflection); the former v2.0 "Canvas-guided voice" moves to v2.2 (v2.1.0 became the personal proxy).
Amended 2026-09-30 (owner planning dialog): file operations and execution
tools added, then parked as needing a safety rethink (see "Parked"); v2.0
is now the MCP voice guide
(`--mcp-mode`); the functional self-model moves to v3.0 - deferred because
its user value is uncertain under the current limitations. The filename
keeps its original range so existing references stay valid.
**Branch:** codex/document-mode3-canvas-voice-contract.
**Predecessor:** `tasks/done/roadmap-v1.5.1-v1.8.0.md`, which planned the v1.5.1
stabilization through the v1.8.0 unlimited-history arc and is now removed as
the active roadmap. Historical story/task references to it remain provenance
for already-completed work.
**Context:** v1.8.x made the Journal a durable, searchable conversation
substrate. v1.9.x turns response shape itself into a user-facing capability:
Text-only, voice-only, and Text + voice.

## Goal

Make Jarvis better at producing answers that can be inspected, remembered, and
heard without forcing one format to serve every purpose. The central product
direction is a two-layer answer model:

- a canonical visual/text canvas that is authoritative for memory, retrieval,
  provenance, and later reasoning;
- a spoken guide/commentary that helps the user understand or navigate that
  canvas without pretending to be a separate source of facts.

This is explicitly not a lowest-latency-only roadmap. Jarvis keeps single-pass
low-latency modes, but Text + voice is allowed to spend extra local inference
when that buys a better human experience.

## Naming note

Working name for the future capability: **Canvas-guided voice**.

Rejected names for now:

- `Voice-rich`: too vague; it sounds like better TTS quality rather than a
  structured relationship between visible content and speech.
- `Rich voice`: same problem, and it underplays the authoritative canvas.
- `Voice canvas`: suggests voice itself is the source artifact, which is the
  opposite of the current provenance model.

Use "Text + voice" for the shipped mode label. Use "canvas-guided voice" when
discussing the broader v2.2 direction.

## Cross-cutting rules

1. **The canvas stays authoritative.** If a spoken derivative or future spoken
   block diverges from the visible text canvas, the canvas wins. The spoken
   layer is a rendering/navigation problem, not a competing fact source.
2. **Indexing must preserve provenance.** New searchable text surfaces must
   identify what they are: raw event text, transcript overlay, annotation,
   spoken derivative, archive summary, or another derived layer. The model must
   be able to tell what a retrieved passage is based on and where it came from.
3. **Locator search is different from memory retrieval.** A human may search by
   a phrase they heard. That can locate a turn, but it must not silently promote
   spoken derivative text into model memory.
4. **Latency trade-offs are user-facing.** Single-pass modes remain the
   low-latency path. Any multi-pass or interleaved voice experience must say
   what latency it adds and why the experience is worth it.
5. **No raw-journal rewrites.** New indexes and overlays remain rebuildable
   derived data beside the append-only journal.
6. **Filename identity beats prose path drift.** Planning docs may refer to a
   unique project file by filename even when the file later moves between
   workflow directories. Strict paths are required only where the path is part
   of an executable or storage contract.

## v1.9.0 - Response modes

Purpose: ship the user-facing response-mode foundation.

Scope:

- Mode 1: Text-only, the default low-latency visual answer.
- Mode 2: Voice-only, a single-pass self-contained spoken answer.
- Mode 3: Text + voice, a two-pass answer where pass 1 streams the canonical
  text canvas and pass 2 speaks a reasoning-off derivative over that exact
  canvas.
- Hotkey and UI controls for switching modes, with the running mode separate
  from the restart-to-apply default.
- Journal persistence of the spoken derivative inside the same assistant event,
  shown as a collapsed "spoken aloud" block and excluded from retrieval/memory.

Boundary:

- No indexer changes beyond preserving the current exclusion of
  `spoken_derivative`.
- No single-pass tagged multi-channel protocol.
- No interleaving of canvas and voice blocks.

Story/task readiness: story card exists at
`tasks/story-v1.9.0-response-modes.md`; completed task cards 1, 2, 3, and 3b
exist under `tasks/done/`. Task 4 and task 5 remain the next story work unless
the owner resequences them.

## v1.9.1 - Provenance-aware indexing and search surfaces

Purpose: make the history/indexing layer understand not only *text*, but what
kind of text it is and what it is based on.

Scope:

- Review every text-bearing surface currently available to search/retrieval:
  raw user/assistant event text, voice transcript overlays, generated/edited
  annotations, archive summaries, and mode-3 spoken derivatives.
- Define a typed indexing contract that preserves source kind, derivation kind,
  target event/range/session, and whether a surface is eligible for automatic
  retrieval, explicit model-facing search, UI-only Journal search, or
  locator-only search.
- Add locator-only support for `metadata.spoken_derivative` if the design
  proves clean: a query may match phrases the user heard, but the result must
  return the owning assistant event and hydrate/display the canonical
  `event.text` as the authoritative canvas.
- Ensure model-facing retrieval can distinguish "this is raw text", "this is a
  transcript", "this is an annotation", and "this is a locator match from a
  spoken derivative" rather than flattening derived text into ordinary memory.
- Update tests around retrieval candidates, Journal search, working-context
  rendering, and search tool output so provenance is visible at the boundaries
  that matter.

Boundary:

- No change to the mode-3 generation pipeline unless needed to expose already
  stored metadata cleanly.
- No automatic promotion of spoken derivatives into memory.
- No semantic meaning assigned to voice phrasing beyond locating the canonical
  turn it came from.

Open design questions:

- Should spoken-derivative locator search live in a physically separate index,
  a separate FTS table, or a typed field in a unified projection?
- Should locator-only matches be available to the model through
  `search_history`, or only to the Journal UI until a stricter model-facing
  contract is designed?
- How should ranking blend a locator match against a canonical-text match
  without implying equal epistemic status?

## v1.9.2 - Local answer revision and review - CLOSED, UNREALISTIC

Closed 2026-09-12, the day it was authorized: measured and refuted. A second
local pass cannot exceed the reasoning level it runs at, and raising that level
is cheaper than running twice. Closure record and numbers:
`story-v1.9.2-local-generation-critique-integration.md`; raw study in
`docs/experiments/v1.9.2-rethink-probe/`; settled facts in `PROJECT.md`.

Nothing from this slot carries forward. The GLM-as-rubric-checker permission
lapses with it. No runtime change was made.

## v1.9.x - First-pass canvas prompt experiments

Purpose: test whether Text + voice improves when pass 1 knows, explicitly, that
pass 2 will later speak a guide over the result.

Scope:

- Compare prompt variants for mode-3 pass 1:
  - current "canonical rich answer" wording;
  - "authoritative visual answer canvas";
  - "complete inspection/citation canvas; do not optimize for being read
    aloud";
  - stricter variants that ask for tables/formulas/source blocks when useful.
- Evaluate with tasks that naturally strain voice output: tables, code,
  exact formulas, lists with caveats, links, and mixed Russian/English
  technical explanation.
- Record whether the second pass produces better spoken guidance when the first
  pass is framed as a canvas.

Boundary:

- Prompt spike first; no production prompt change without recorded examples.
- The canvas must remain readable and user-facing. It must not become a raw
  scratchpad or private intermediate dump.

## v2.0 - MCP voice guide (`--mcp-mode`)

Origin: owner planning dialog, 2026-09-30. A strong external model (for
example Claude in Claude Code) produces long, dense answers that are hard to
follow as text. Jarvis becomes the local voice guide over them: it speaks the
gist and points to where the details are, without the external answer ever
leaving the machine through Jarvis.

This is the v1.9.0 mode-3 architecture with an external canvas producer: the
external answer is the authoritative canvas; Jarvis's spoken layer is a
derivative (cross-cutting rule 1).

Scope:

- `--mcp-mode` start flag. In this mode Jarvis accepts no user input into the
  model (no microphone, no typed chat request); it only serves external
  calls.
- A long-lived local MCP server over streamable HTTP, bound to localhost,
  token-authenticated. Not stdio: a stdio server lives and dies with the
  client session and would reload TTS on every start.
- One tool, `speak(canvas, spoken_text?, guidance?)`:
  - `canvas` only: the second pass produces the spoken derivative over the
    canvas, or the canvas is spoken directly - chosen by settings;
  - `spoken_text`: goes straight to TTS; `canvas` is still journaled;
  - `guidance`: added to the second-pass prompt to steer the derivative.
- The tool does not block the caller: it returns immediately with an
  "accepted, queued" result. Calls queue; a new call does not interrupt the
  current one.

Settled constraints (owner, 2026-09-30):

- **Single instance, now and in the future.** Normal mode and `--mcp-mode`
  never run concurrently. A second start must be refused, not merely
  discouraged.
- **Journal search, memory, and annotations are preserved** in `--mcp-mode`:
  same journal, same indexes, same Status Console surfaces.
- Runtime locality is unchanged: the server listens on localhost only and
  Jarvis sends nothing outward.

Open design questions resolved (owner, 2026-09-30), detail in
`story-v2.0-mcp-voice-guide.md`:

- Provenance: a new external-canvas source kind, eligible for explicit
  model search and Journal UI, not for automatic retrieval. The spoken
  derivative stays locator-only.
- Sessions: one journal session per `--mcp-mode` run; caller identity in
  event metadata.
- Pointers: carried in the canvas text; the tool signature does not change.
- Claude Code `Stop` hook: out of v2.0, a possible follow-up.

Story/task readiness: story card exists at
`tasks/done/story-v2.0-mcp-voice-guide.md` (approved 2026-09-30); delivered
2026-10-03 through task cards v2.0-1 to v2.0-8.

Follow-ups carried forward:

- Claude Code `Stop` hook (named out of v2.0 above).
- Streaming the voice guide sentence by sentence: the guide pass is generated
  in full before the first word is spoken, so the first word waits for the
  whole pass. Measure the latency gain before changing the pipeline.
  Measured once in the owner's release run (2026-10-03): about 30 s of
  silence on a long canvas in `derivative` mode. The owner also asked for the
  wait to be visible somewhere beyond the orb's "Preparing an external
  answer..." substatus (for example elapsed time); not critical.

Rejected for v2.0 (same dialog): Jarvis calling an external LLM itself,
with local STT and a local sensitive-data gate. It would revise the
unconditional core-inference locality contract, needs a dedicated STT engine
(the bare Gemma-class transcription pass is recorded as unreliable in
`PROJECT.md`), an API-key store (`secret-storage.md`), and a leakage gate
that can reduce but never prove absence of sensitive data. The voice-guide
shape gives the same user value with none of that. May return later as a
separate canvas source.

## Next feature: voice selection in MCP mode (unversioned)

First in the feature backlog. Two contrasting voices let the owner tell
background agents apart by sound. One Jarvis instance serves `list_voices`
and accepts an optional `voice` in `speak`, with one shared FIFO speech queue.
Scope and acceptance criteria are in the [backlog card](backlog/mcp-voice-selection.md).

## Active exploration: external consultation export (unversioned)

Owner decision, 2026-11-16: further personal-proxy development is on hold,
including task v2.1.0-12a (public names). Delivered v2.1.0/v2.1.1 behavior is
unchanged. The next exploration is `story-external-consultation-export.md`,
starting with `spike-external-consultation-export.md` before production design.

The user invokes a context-menu action on a message/question or a whole dialog.
Jarvis prepares text locally without shortening and retains it in the same
conversation context. The user reviews and manually transfers it to any external
model; optionally they bring the answer back for local discussion with the
original private context. No automatic external send or uncertainty detection.
Summarization is future scope. Whether the local model can usefully apply a
returned answer is the spike's central hypothesis, not a settled capability.

## v2.2 - Canvas-guided voice (renumbered from v2.1 on 2026-10-25: v2.1.0 is the personal proxy)

Purpose: explore the larger capability hinted by Text + voice: a structured
multi-channel answer where Jarvis can build visible content and guide the user
through it by voice with lower perceived delay than today's two-pass mode.

Candidate directions:

- **Single-pass tagged output.** One backend response contains separate
  `canvas` and `voice` channels. The UI renders only canvas text; TTS speaks
  only voice text; the Journal stores both with clear provenance.
  Amended 2026-09-26 (owner planning dialog): its simplest form - the canvas
  first, then one trailing `<tts>` block - is pulled forward as a measured
  spike, `spike-single-pass-tts-block.md`, as a candidate additional mode
  "3b" beside two-pass mode 3, not its replacement: faster, but the voice
  inherits the canvas's generation parameters. Voice-first ordering is
  rejected.
  Closed 2026-09-27 by that spike's frozen decision rule (speed): the median
  first-sentence gain was 0.61 s at reasoning off. At medium the single pass
  was 9.0 s slower, because the contract inflates the thinking phase by about
  1.8x. See `PROJECT.md`, "Mode 3b ... closed".
  Interleaving (next item) stays here as a possible, questionable later
  improvement. Its latency case must be measured at the reasoning levels
  actually used, not inferred from the voice text's token count.
- **Interleaved block protocol.** The model can alternate visible blocks and
  spoken guide blocks, for example a paragraph/table/formula followed by the
  voice explanation tied to that block. This could let speech begin before the
  entire answer is complete while preserving the canvas relationship.
- **Block identity and references.** Spoken blocks may target canvas block ids,
  so "look at the second column" is grounded in a specific rendered object.
- **Streaming parser and recovery.** The runtime needs a safe parser for partial
  tagged output, broken tags, cancelled turns, and incomplete blocks before this
  can be production behavior.
- **Journal and replay model.** The Journal must represent visible blocks,
  spoken blocks, and their relationships without turning spoken commentary into
  independent memory. Replay should know whether to replay a whole answer, one
  spoken block, or a block range.

Boundary:

- v2.2 is exploratory until a spike proves model compliance with the tagged or
  interleaved protocol.
- Do not replace the v1.9 two-pass Text + voice mode until the single-pass or
  interleaved design has better measured behavior on latency, tag stability,
  factual preservation, and recovery from malformed output.

## v3.0 - Functional self-model (idle-time reflection)

Deferred from v2.0 to v3.0 on 2026-09-30 (owner): not clearly what users
need under the current limitations. The design below stands as recorded.

Working name: **functional self-model**. Origin: the standalone "VAC Harness"
PoC (`D:\AI\VAC`, brief dated 2026-08-31). The PoC proves an idea, not a
delivery shape: its git-backed storage, separate `Aura/` instance directory, CLI
surface, YAML commit files, and blocking two-model loop are PoC artifacts and do
not carry into Jarvis. What carries in is the protocol idea below, re-expressed
in Jarvis primitives (event bus, append-only Journal, single local model).

Purpose: give Jarvis a stable, versioned, correctable model of its own
*observable behavior*, so it can better model the user - specifically the user's
model of Jarvis. The self-model is strictly functional and behavioral: observed
behavior is evidence, functional explanation is hypothesis. It must never claim
introspective access to weights, hidden states, hardware, or inner experience.
This aligns with the project's existing honesty discipline.

Architecture in Jarvis terms:

- **Substrate is the existing append-only Journal**, not git. Reflection events
  are journaled; the self-model is a derived, versioned projection over them,
  rebuildable beside the raw journal (cross-cutting rule 5). No new storage
  engine, no git repo, no separate instance directory.
- **General idle-time cognition queue with typed jobs.** The queue is not
  self-model-specific; "analyze self-model influence on the last answer" is job
  type 1. Other job types (review weakened observations at their `review_after`,
  consolidate observations, summarize long dialogues) reuse the same scheduler.
  Build it general, not as a one-off.
- **Enqueue is cheap and off the voice path.** On turn completion a lightweight
  pointer to the journal entry is enqueued through a simple salience filter
  ("interesting only" from the start - not every turn), so the live loop pays
  almost nothing.
- **Idle-gated worker.** A background worker drains the queue only during idle
  (`not is_busy()`), after a debounce; the debounce duration is a config option
  in seconds.
- **Single shared model, independent config block.** There is one resident model
  (VRAM is already committed). The reflection worker uses that same model, but
  its access is described by a fully independent config block mirroring
  `[backend]` - currently identical in every value except, possibly, the
  thinking/reasoning level. The independence is contractual, so the two can
  diverge later without entangling live inference config.
- **The worker is preemptible - the single hardest invariant.** Because
  reflection and live response contend for the same GPU, any in-flight
  reflection inference is cancelled the instant the user speaks and its job is
  requeued. The event bus already propagates `CancelledError` cleanly.
- **Once-coherent commits.** A reflection either commits a whole new self-model
  version or nothing; the next live turn always reads one complete version,
  never a half-applied state.
- **Quality gates on reflection output.** A one-word evaluation is not evidence
  for a self-model change (a recorded PoC finding).

Phasing:

- **Phase 1 - passive loop only.** The self-model is written and versioned but
  is NOT injected into the live system prompt. This is observable, testable with
  logic-only automated tests, and carries no persona-drift risk. Owner reviews
  the passive output before deciding the next step.
- **Phase 2 - prompt injection (deferred decision).** Only after reviewing
  Phase 1 do we decide whether and how the current self-model version feeds the
  live prompt. This is where user-facing persona-drift risk lives; PoC v0004
  already anchors stability to append-only observations as a mitigation.

Boundaries:

- **No proactive speech.** The reflection loop updates internal state only; it
  never initiates dialogue. This is a second cognition context that never speaks
  unprompted, so it sidesteps the deferred dual-context/proactive-initiative
  blocker rather than depending on it.
- **Runtime locality preserved.** Reflection uses the configured local model
  only. Any future cloud/side-model access is an explicit, off-by-default
  per-component capability per the runtime-locality contract, not a default.
- **Testing per protocol.** Automated tests cover pure logic (queue behavior,
  salience filter, idle/debounce gating, self-model projection updates,
  config parsing). Anything touching the live model or VRAM is a human-run
  handoff.

Decisions settled 2026-08-31 (owner): salience filter from the start; both a
debounce and a config'd idle-seconds option; single shared model with an
independent `[backend]`-shaped config block; passive loop first.

Open design questions (deferred until a story card):

- Salience filter definition: what makes a turn "interesting" enough to enqueue.
- Structured observations layer (confidence, scope, status, counterevidence,
  `review_after`) as the self-model's internal shape - the PoC's recommended
  next feature.
- Whether Phase 2 prompt injection is gated by a flag and how the self-model
  section is bounded in the prompt to contain drift.

## Parked: needs rethinking before any version

Parked 2026-09-30 (owner): both items are too dangerous for the product
concept in their current form - destructive file changes and command
execution driven by a small local model that also reads untrusted text
(files, MCP results). They are not scheduled. Before either gets a version,
it needs a design rethink of its safety model, not just a story card.
Possible slot: after v2.0.

### File operations tools (was v1.9.4)

Purpose: let the model add, edit, and safely delete files, not only create
them.

Scope:

- Add, edit, and delete tools. Delete moves the file to the Windows Recycle
  Bin.

Settled constraints (owner planning dialog, 2026-09-30):

- This explicitly reverses v1.8.1 locked decision 2 ("create-only for the
  model; destructive actions stay in the user's hands"). The story card must
  state the reversal and its reason.
- Delete never degrades to a permanent delete. Where Windows would bypass the
  Recycle Bin (network or removable drives, files too large for it), the tool
  refuses with a typed error.
- Edit is recoverable by construction: the previous version is preserved
  before the change, because a small local model will make wrong edits.

Open design questions (before a story card):

- Scope root: the session directory only, the project root (a directory with
  `.jarvis.local/`, `story-installer-and-workspaces.md`), or arbitrary paths.
  The project root with its approved grants is the recommended boundary; if
  chosen, that story's tasks 2-4 and 7 (untrusted-text gate) go first.
- Edit shape: search/replace fragments vs whole-file rewrite.

### Execution tools (was v1.9.5)

Purpose: let the model run commands.

Settled constraints (owner planning dialog, 2026-09-30):

- Designed together with the file operations tools: `[files].write_ext_blacklist` was accepted
  in v1.8.1 on the premise that Jarvis never executes what the model writes.
  Execution removes that premise, so the deny-list is revisited in this
  story.
- Every command is confirmed by the user in the UI, not by voice.
- Time and output caps; cancellation kills the whole process tree.
- No sandboxing promise for this version.

Open design questions (before a story card):

- Arbitrary shell vs registered commands/scripts.
- How execution interacts with untrusted text the model has read (files,
  MCP results): prompt-injection path to execution.

## Floating candidates

- Wake-word/addressing and experimental voice barge-in remain future
  conversational-fluidity work.
- emotion2vec+ remains a possible prosody side-channel.
- MCP egress watchdog remains relevant as external capabilities accumulate.
- Activation/warmup remains valid if perceived latency becomes the next
  bottleneck.
