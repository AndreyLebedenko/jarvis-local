# Project: Jarvis — Local Voice/Vision Assistant

Owner: private. Workdir: repository root. Windows 11, local consumer GPU.
Goal: a fast local voice interface to an LLM, with on-demand screen capture.
**Runtime locality contract (revised 2026-07-14, story-v1.4.0 task 2 -
supersedes the pre-v1.4.0 single-tier wording below and everywhere else in
this file):** core and inference remain local unconditionally - Jarvis's
own orchestration, conversation state, and the configured local Ollama
backend require no network access, and this does not change based on
configuration, testing method, or which components are enabled. External
network access exists only as an explicit per-component capability (for
example an MCP tool provider): off by default, enabled only by explicit
user action, and reported honestly on the data-source axis - a turn whose
tool call left the machine is labeled as such, independently of
`DataLocality` (which reports where inference runs, not whether a tool
call reached the network). With every such capability disabled - the
default, and the only state that exists before story-v1.4.0 lands - the
runtime is unconditionally local, byte-identical to the pre-v1.4.0
guarantee.
`--personal-proxy` (story v2.1.0) is the second such capability and the first
that sends text out: a spoken request is transcribed and sanitized locally,
and only the sanitized text may go to the external OpenAI-compatible endpoint
configured in `[personal_proxy]`. The one explicit exception is the typed `/force`
command (task 10d): that single message is sent as typed, without the local model
stages (the transcript check, the sanitize pass with its topics refusal, the
confirmation question), so it may carry names and other personal text; the
deterministic outbound gate (phone, card, IBAN, e-mail, key, password and the other
detectors, and its topic-phrase check) still runs on it, and it is visibly marked as
forced. What the gate does not cover: it recognises structured identifiers in their
usual written forms; names, addresses in free text, and spelled-out or obfuscated numbers
and e-mails are not recognised, and in a forced request nothing else catches them
(restoration is a no-op there, since nothing was replaced). Nothing but the system
prompt and that text goes out, and a spoken request is never forced. Jarvis's orchestration, conversation state,
and Ollama inference stay local exactly as above. It exists only when the run
is started with the explicit `--personal-proxy` flag (requires
`--status-console`, excludes `--mcp-mode`) and `[personal_proxy].endpoint` and
`model` are set; a missing endpoint or model ends startup with an error, never
a silent fall back to local. It is off by default and is not a persistent
setting, so a restart without the flag is local again. A turn answered
externally is reported as `DataLocality.EXTERNAL`; every other turn stays
`LOCAL`. The reporting seam (`personal_proxy/common/locality.py`) is wired by the
application (v2.1.0 task 9b): the Status Console indicator reads `EXTERNAL` only
while the external stream is read. Without the flag the runtime is
byte-identical to the v2.0 behavior.
`--mcp-mode` (story v2.0) adds an inbound path, not an outbound one: it serves
one streamable-HTTP MCP endpoint on `127.0.0.1` only, behind a bearer token,
so another assistant's answer can reach Jarvis without Jarvis reaching
anything. Text that arrives that way is journaled locally, is labeled
everywhere it is shown or handed to the model as another assistant's claim
rather than Jarvis's own, and is never sent onward. Rationale: MCP integration
(v1.4.0) gives Jarvis its first capability that can leave the machine at all; the human decision was to
make that boundary explicit and per-component rather than erode the old
blanket guarantee silently. Backend/model installation and non-local
inference providers remain outside Jarvis core guarantees, as before. This
file is the single source of truth for architectural decisions; update it
when a decision changes.

Long-term product direction lives in [VISION.md](VISION.md). `PROJECT.md`
records verified facts and current architecture; `VISION.md` records where the
system is intended to grow.

## Verified facts (day-0 experiments, July 2026 — do not re-litigate)

- Backend: **Ollama**, model **`gemma4:12b-it-qat`** (Gemma 4 12B, encoder-free
  unified multimodal: text + image + audio in one backbone).
  Default model changed 2026-09-26 (owner): `[backend].model` now defaults to
  the official Ollama tag `gemma4:12b` (https://ollama.com/library/gemma4:12b);
  `gemma4:12b-it-qat` was used only because no official quantization was
  available at the time. The same Gemma 4 12B model; facts in this file that
  name `gemma4:12b-it-qat` record what was measured on that tag and stay as
  written.
- **Audio and images both reach the model via the `images` field** of
  `/api/chat` (base64). A dedicated `audio` field is silently dropped by
  Ollama — never use it.
- Audio input: max 30 s per clip, 16 kHz mono wav. Place media before text
  in the prompt.
- **Ollama thinking mode is safe to wire only if reasoning tokens stay out
  of `ResponseToken` consumers.** Verified locally on 2026-07-06 against
  Ollama 0.31.1 and `gemma4:12b-it-qat`: `/api/chat` accepts top-level
  `think: false` / `think: true`. With `think: true`, reasoning streamed in
  `message.thinking` while final answer text streamed in `message.content`;
  with `think: false`, no `message.thinking` chunks appeared. This held for
  both text-only and image input through the existing `images` field. No
  inline reasoning markers appeared in `message.content` in either variant,
  so content tokens remained clean for TTS in the measured cases. Manual
  timings: text off 7.47 s (cold-ish first request, load 7.15 s), text on
  2.24 s; media off 0.79 s, media on 2.31 s. Warm generation cost increased
  as expected because thinking produced many more tokens (media eval_count
  10 off vs 161 on; text eval_count 13 off vs 163 on). Future runtime wiring
  must discard or separately route `message.thinking`; reasoning tokens must
  never be published as `ResponseToken` or reach the TTS pipeline.
- Audio fidelity: verified — model transcribed Russian speech verbatim.
- **Intonation/prosody classification is unreliable in this quant** (detects
  that deliveries differ, misclassifies which is which). Decision: v1.0 is
  words-only. An `emotion2vec+` side-channel module (CPU-capable) is a planned
  v1.x plug-in via the event bus; do not build it into v1.0.
- Measured performance: load ~0.3 s (warm), audio prefill ~0.1–0.3 s,
  generation ~87 tok/s. VRAM under load: ~10.9/16 GB → ~5 GB headroom for TTS.
- Context: `num_ctx: 65536` (verified to fit; if VRAM pressure appears, first
  try `OLLAMA_KV_CACHE_TYPE=q8_0`, then drop to 32768). Since task v1.8.0-4,
  lowering `backend.num_ctx` also requires lowering `[history]`
  `prompt_capacity_tokens` and/or `reasoning_generation_reserve_tokens` so
  their sum still fits the configured context window; a standalone `num_ctx`
  reduction is a startup `ConfigError`. Since 2026-09-26 the reserve is the
  largest dialog-profile `num_predict` (default 16384), and the history key is
  gone (see "Architecture: generation profiles (2026-09-26)").
- **Context budget estimator and defaults, 2026-07-31 (task v1.8.0-3):**
  pre-dispatch budgeting uses the no-dependency conservative estimator
  `ceil(canonical_utf8_bytes / 2) + 32 + 12 * message_count + 24 * tool_count`,
  followed by one global `1024`-token safety margin for the complete assembled
  prompt. The owner-run live spike used Ollama 0.32.5,
  `gemma4:12b-it-qat`, and `num_ctx = 65536`; all eight measured payloads
  returned stable `prompt_eval_count` values across repeated runs. Observed
  prompt counts ranged from 472 to 2441 tokens. The estimator never
  underestimated; maximum observed underestimation was 0 tokens, minimum
  estimator headroom was 876 tokens, and minimum headroom after the global
  margin was 1900 tokens. Task v1.8.0-4 must implement these exact `[history]`
  defaults: `prompt_capacity_tokens = 49152`,
  `recent_history_max_tokens = 24576`,
  `automatic_retrieval_max_tokens = 8192`,
  `tool_result_reserve_tokens = 8192`,
  `reasoning_generation_reserve_tokens = 16384`,
  `estimator_safety_margin_tokens = 1024`, and
  `minimum_recent_exchanges = 1`. `prompt_capacity_tokens` is input capacity
  and excludes the separate reasoning/generation reserve; the two defaults
  sum exactly to the verified `backend.num_ctx = 65536`, so a smaller
  `backend.num_ctx` must be configured together with smaller history capacity
  and/or generation reserve values. Recent-history and automatic
  retrieval values are optional maxima, while tool/result and
  reasoning/generation reserves are mandatory and cannot be borrowed. Rejected
  approaches: `prompt_eval_count` is exact but post-dispatch only, and a
  standalone SentencePiece tokenizer is neither supplied by an Ollama model
  name nor exact for Ollama's rendered Gemma4 chat template. Since 2026-09-26
  the reasoning/generation reserve is no longer a `[history]` key: it is the
  largest dialog-profile `num_predict`, default 16384, so the verified sum
  49152 + 16384 = 65536 is unchanged
  (`tasks/done/task-generation-num-predict-cap.md`).
- **Derived history corpus schema, 2026-07-31 (task v1.8.0-5):** the first
  rebuildable history corpus is a separate SQLite database named
  `history_corpus.db`, owned by `HistoryCorpusRepository` under
  `src/jarvis/journal/`. Schema version 1 stores one normalized row per valid
  raw `JournalEventRecord`: stable reference, timestamp and numeric sort key,
  role, source, raw text, media JSON plus media count, transcript, and metadata
  JSON. Metadata and media are stored as JSON text and decoded back to JSON
  values at the inspection boundary; raw JSONL events and media bytes remain
  untouched. `rebuild()` is a full transactional replacement from
  `JournalStore`: corrupt raw lines are skipped by replay and absent from the
  corpus, and any failure rolls back to the prior valid corpus. Unknown newer
  schema versions fail explicitly. The pre-existing disposable
  `JournalSearchIndex` database remains the separate `index.db` owned by
  `src/jarvis/journal/search.py`; task v1.8.0-5 neither migrates nor deletes it.
  Later FTS/search tasks decide whether to rebuild or replace that index. This
  task does not add FTS, query APIs, live append-time updates, transcripts,
  annotations, tools, UI wiring, or context assembly.
- **Effective-transcript retrieval consumers, 2026-08-05 (task v1.8.0-20).**
  A voice turn is recorded with empty `text` and its audio as media; its words
  live only in the derived transcript overlay (task v1.8.0-18). Retrieval must
  index and hydrate that overlay text so voice content becomes searchable
  without rewriting the raw journal. The chosen model (owner-approved):
  - **Effective text is a derived corpus column, not a rewrite of raw text.**
    `history_corpus.db` schema is bumped to version 2, adding an
    `effective_text` column: raw text when the event has its own text, else the
    transcript overlay text, else empty. Raw `text` stays byte-untouched for
    provenance. The corpus FTS and the semantic passage store index
    `effective_text`; `HistoryCorpusEvent.indexed_text` and `text_is_transcript`
    are derived, and retrieval candidates / range reads carry the transcript as
    their text with a `text_is_transcript` flag so it is source-framed as a
    transcript, never silently as the user's own words. That flag is propagated
    end to end: `HistoryRetrievalCandidate` -> automatic-retrieval
    `RetrievedHistoryPassage` -> the model-facing working-context JSON block, so
    a retrieved transcript is never framed as an ordinary user turn. The corpus
    and semantic
    projections resolve the overlay through an injected
    `EffectiveTranscriptResolver` (a `TranscriptOverlayTextResolver` over the
    overlay repo); a normal text turn never consults it. The single shared
    `HistoryCorpusRepository` (`JournalSearchIndex.repository`) is the
    transcript-aware writer, so all readers see the same effective text.
    The Journal UI search uses this full corpus surface for both `user` and
    `assistant` roles, including effective voice transcripts; it no longer
    applies the legacy assistant-only filter.
  - **A transcript edit/generation re-projects one event through the
    lifecycle.** Transcription and edits happen after the event exists, not via
    `JournalEventAppended`. A successful overlay write publishes
    `TranscriptOverlayChanged(reference)`; `HistoryProjectionLifecycle`
    subscribes (like it does for appends), reads the raw event, and re-projects
    that single event into corpus/FTS/semantic off-thread. No unrelated session
    is rebuilt. Overlay writers do not know about projections. Re-projection is
    serialized and coalesced per event: while one event's re-projection runs, a
    further change for the same event marks a single rerun rather than starting
    a concurrent run, so the corpus and semantic writes cannot commit out of
    order and leave the two projections reflecting different overlay versions.
  - **API/UI are read/edit/generate over the same overlay + service.** New
    authenticated endpoints `GET|PUT /api/journal/transcripts/{session}/{pos}`
    and `POST .../generate` follow the existing `_require_http_token` +
    Hidden-mode suppression pattern; edits store `TranscriptSource.EDITED`,
    generate runs the task v1.8.0-19 `TranscriptionService` (reasoning off,
    audio via `images`), and both publish `TranscriptOverlayChanged` on success.
    The Journal UI shows a transcript panel (status, editable text, Save,
    Transcribe) only on past voice events; there is no automatic background
    transcription. Config: `[history.transcription]` (`enabled`,
    `max_concurrency`); the instruction (formerly `instruction` here) is
    `[generation.transcription].prompt` since the 2026-09-26 generation
    profiles. Live transcription quality remains a human-run manual
    handoff (`manual/manual_check_transcription_service.py`).
- **Annotation overlay store, 2026-08-06 (task v1.8.0-21).** Bounded,
  source-grounded session annotations are a derived overlay in a separate
  `annotation_overlays.db` beside the raw journal (same root as the transcript
  overlay), owned by `AnnotationOverlayRepository`; raw JSONL is never
  rewritten. Each annotation anchors to a whole session or an inclusive event
  range and carries `author`, `source` (`GENERATED`/`EDITED`), `status`
  (`ACTIVE`/`DISMISSED`), and JSON metadata. `EDITED` covers any human change up
  to a full rewrite - there is no separate human-authored source. `ACTIVE` is
  the normal state and the generator writes it directly (no human-approval
  gate); `DISMISSED` hides an annotation without deleting it, for audit.
  Limits: text 20000 chars, author 200, <=200 annotations per session, metadata
  <=32 keys and <=4000 serialized chars. Session deletion removes annotations
  through the registered `AnnotationHistoryProjection` in
  `HistoryProjectionLifecycle` (its `project_event` is a deliberate no-op -
  annotations are written explicitly, not derived from an appended event). This
  card is storage only; model generation (task 22), the typed retrieval seam,
  API, and UI (task 23) are out of scope, and the story-level design lives in
  `story-v1.8.0` decision 5. Full contract and rationale in that story card.
- **Annotation generator, 2026-08-07 (task v1.8.0-22).** Explicit,
  source-grounded, non-dialog Ollama generation of session annotations
  (`AnnotationGenerationService`), mirroring the transcription service: reads a
  target through the history read API, summarizes only the cited material,
  writes a `GENERATED` overlay anchored to that target; no `ResponseToken`,
  bounded semaphore, model/options audited from the real payload. Target is a
  whole session (its full span is read; stored as whole-session, not a frozen
  range) or an inclusive event range. Source grounding is structural (only cited
  events are in the prompt). Bounds: `max_source_events` (<=200),
  `max_source_chars` (default 24000, ~12000 tokens - rejects oversize *before*
  the model, since raw event text has no per-event cap), `max_annotation_chars`.
  Config `[history.annotation]`; `reasoning` reuses `ReasoningLevel`
  (off/low/medium/high). Since the 2026-09-26 generation profiles, `reasoning`
  and the instruction (formerly `instruction`) live in `[generation.annotation]`
  (`reasoning`, `prompt`). Owner-approved defaults (2026-08-07): `reasoning=off`
  and a Russian default instruction with an attribution clause. Both defaults
  were chosen from a live A/B on `gemma4:12b-it-qat` (agent-run under the
  owner's supervision, harness in scratchpad), not from taste:
  - **Reasoning off is the default.** On objective faithfulness traps
    (self-correction 3.11-not-3.10, numeric 26->12, distractor grounding,
    reasoning-trace leakage), `high` gave zero improvement over `off` (both
    perfect) at ~5x latency (~5.5 s vs ~1.05 s warm). Reasoning trace is never
    read into the annotation regardless.
  - **Attribution is fixed by the instruction, not the input format.** A
    24-cell A/B (format LABEL vs JSONL x instruction base vs +attribution x
    EN/RU, reasoning off) found the "assistant's claim flattened into a bare
    user fact" failure was *Russian-plus-base-instruction* specific (0/3 in all
    English cells, 3/3 in LABEL/RU/base). A JSONL source block did **not** fix
    it (2/3) and cost ~10% more tokens and bled structure into the output; the
    explicit attribution clause drove flattening to 0/3 in both formats. So
    `format_source_block` keeps the delimited label block, and the default
    instruction carries the attribution clause. This is the generation-side
    quality lever; the hard guarantee is downstream (annotations are stored and
    surfaced as `GENERATED`/`author`/target-anchored derived data, never raw
    user fact - story decision 5, finalized by task 23). Live summarization
    quality beyond these traps remains a human judgment; the objective checks
    and raw outputs are archived, the faithfulness sign-off is evidential only.
- **Annotation retrieval, API, and UI, 2026-08-07 (task v1.8.0-23).** Makes the
  derived annotations (task 21/22) retrievable and editable without ever
  confusing them with raw history. The store deliberately shipped no text-only
  retrieval resolver, so this card designs the provenance-preserving contract.
  Owner-approved model:
  - **Separate derived projections, one retrieval surface.** Annotation text is
    indexed into its own lexical (FTS, pymorphy-normalized like events) and
    semantic (passages keyed by `annotation_id`) projections, physically
    distinct from the event corpus/FTS/semantic tables - annotation rows never
    enter the event projections, so a retrieved annotation can never replace a
    raw event or range read. `HistoryRetrievalService` remains the single hybrid
    surface: it queries the event and annotation lexical and semantic sources,
    fuses them into one ranked result, and reuses the single per-turn query
    embedding across both semantic indices (added live-path cost is one more ANN
    lookup, not a second forward pass). The reuse is realized by wiring one
    `CachingQueryEmbeddingProvider` (`semantic.py`) as the shared `query_embedder`
    of both indices: they embed the identical `query_prefix + query` string back
    to back, so the second call hits the last-request cache. The cache holds only
    the last `(key, value)` tuple, assigned atomically, so a concurrent turn can
    at worst force a recompute, never return a vector for the wrong text. A fully
    separate annotation retrieval API was rejected (duplicated stack, contradicts
    "annotations join the retrieval corpus", second surface against decisions
    10/11).
  - **Typed candidates.** A retrieval candidate is a discriminated identity: an
    event (`JournalEventRef` -> `read_events`) or an annotation (`annotation_id`
    + `AnnotationTarget` -> `AnnotationOverlayRepository`). An annotation carries
    `kind=annotation`, `source` (`GENERATED`/`EDITED`), and its target, and is
    surfaced as delimited derived data, never as a user/assistant turn; the raw
    range it summarizes stays independently readable and byte-untouched. This is
    how derived text is distinguished from raw by construction. Implemented
    (slice 2): `HistoryRetrievalCandidate` carries `kind`, a `reference`
    (event, else `None`), and an `AnnotationCandidateIdentity` (annotation, else
    `None`); the same discriminator rides `RetrievedHistoryPassage` into the
    working-context payload and the `search_history` tool output, so annotation
    passages render with `kind=annotation`, target, and source instead of a
    `reference`/`role`. Annotation candidates hydrate from
    `AnnotationOverlayRepository.read_annotation`, and a since-deleted or
    now-dismissed annotation is dropped during hydration. Fusion no longer
    truncates before hydration: the fully ranked list is walked in chunks
    (each bounded by the `read_events` reference ceiling so event hydration stays
    one batch), events hydrated per chunk and annotations read lazily, filling up
    to `limit` from the candidates that survive hydration. A stale dropped row
    therefore never consumes a slot a valid lower-ranked candidate should hold -
    even one ranked past the first chunk - and a missing event ref becomes
    fillable rather than slot-consuming. The event-centric
    `roles`/`sources` filters are deliberately not forwarded to annotation
    sources (different provenance vocabulary); annotation projections reporting
    UNAVAILABLE/TIMEOUT contribute nothing and never fail event retrieval.
  - **Eligible for automatic and explicit retrieval.** Annotations are not
    filtered out of automatic pre-turn retrieval (a session summary is a
    high-density source-framed signal a bounded context wants). Anti-pollution
    ranking is selector policy (card 16), validated by the card-26 regression,
    not suppression at the surface.
  - **Lifecycle-owned reprojection.** Add/edit/delete publishes
    `AnnotationOverlayChanged`; `HistoryProjectionLifecycle` reprojects only that
    annotation's lexical and semantic rows off-thread, mirroring
    `TranscriptOverlayChanged`. `AnnotationHistoryProjection.project_event` stays
    a no-op. Session deletion also clears the annotation lexical/semantic
    projections (decision 12). Both the transcript and the annotation
    read-then-write re-projection are serialized against session-projection
    deletion under one shared lock, so a deletion racing an in-flight
    re-projection of either kind cannot resurface a deleted session's rows
    (transcript path serialized 2026-08-14; the annotation path had it first).
    Unlike the transcript path (where the API layer publishes), the generation
    service publishes on a successful write - it is the production writer, so
    co-locating the publish keeps a generated annotation retrievable regardless
    of caller; the API edit path publishes for edits.
  - **API/UI.** Authenticated read/list/edit/generate endpoints keyed by session
    and `annotation_id` (generate by whole-session or event range), same
    `_require_http_token` + Hidden-mode suppression pattern; edits store
    `AnnotationSource.EDITED`, generate runs the task-22 service. The Journal UI
    shows session/range annotations with source references, editable, Hidden mode
    suppresses them, and there is no automatic background generation. Full
    contract in `story-v1.8.0` decision 5. Implemented (slice 3):
    `UiTransportServer` serves `GET /api/journal/annotations/{session}` (list),
    `GET|PUT .../{session}/{annotation_id}` (read/edit), and
    `POST .../{session}/generate`
    (whole-session with no body, or event range via `{start_position,
    end_position}`; a reversed range `start > end` is a 400 in the parser, so a
    request violating the `AnnotationTarget` invariant never reaches the
    generator). Edit is text-only (owner decision 2026-08-08) and forces
    `AnnotationSource.EDITED`; read/edit are session-scoped (an `annotation_id`
    whose target session does not match the path is a 404). Mirroring the
    divergence noted above, the API edit path publishes `AnnotationOverlayChanged`
    itself, while generate relies on the generation service's own publish. There
    is no hard-delete endpoint - the card lists only read/list/edit/generate, and
    `DISMISSED` is the audit-preserving hide (a future edit-surface extension, not
    this slice). Implemented (slice 4): a session-scoped Journal panel
    (`journalAnnotationToggle`/`journalAnnotationPanel`), mirroring the Memory
    panel's toggle shape rather than the Transcript panel's per-event shape,
    since an annotation is session/range-scoped, not tied to one event position.
    Loads the session's annotation list on open and on every session switch
    while open (`_reloadJournalAnnotationsIfOpen`), closes and clears on Hidden
    or session-content invalidation (`_clearJournalContent`), same as Memory.
    Each card shows the target (whole session, or `Events {start}-{end}` with a
    click-to-jump into the feed via the existing `_highlightJournalContextEvent`)
    and the source (Generated/Edited, plus a dismissed marker), edits via PUT
    with the response's own annotation applied back to the card (badge included)
    with no extra GET, and generation (whole-session button or an explicit
    start/end range form, client-rejecting a reversed range before the request)
    reloads the full list on success since a new annotation has no card to patch.
    The panel note states explicitly that annotations are derived and not the
    original conversation - the direct implementation of the stop condition
    "UI must not make generated annotations look authoritative." Hidden
    suppression is inherited from the existing `.journal-sessions`/
    `.journal-feed-pane` display:none rule (same CSS containers as Memory); the
    toggle handler's own Hidden check is defense in depth, matching Memory's.
    Generate concurrency is token-guarded, not just flag-guarded: clearing the
    panel (Hidden) resets the in-flight flag and re-enables the buttons
    immediately so a reopened panel is not stuck disabled, but the abandoned
    fetch is still running server-side; `_journalAnnotationGenerateToken`
    (bumped on every new generate call and on every clear) lets each call's
    completion recognize whether it is still current before touching the
    shared flag/buttons/message, so a late completion from an abandoned call
    can never clobber a newer, still-running generate call's state.
- **Derived read model is eventually consistent, 2026-08-08 (task v1.8.0-23).**
  The raw JSONL journal and the overlay stores (transcript, annotation) are the
  authoritative record; every retrieval-facing projection (corpus/FTS, semantic,
  annotation lexical/semantic) is a derived read model kept current by
  `HistoryProjectionLifecycle` off-thread. Append, overlay edit, generate,
  dismiss, and delete publish a change signal; reprojection runs asynchronously,
  serialized and coalesced per key. Reads therefore observe the projections at a
  slightly earlier version than the authoritative stores during the reprojection
  window - this is a deliberate eventual-consistency contract, not a defect. It
  is convergent (the queue drains to an exact reflection) and safe (a stale row
  is dropped on hydration and never surfaced), and its only visible effect is a
  transient: a query in the window may momentarily miss a just-written row or,
  when many just-dismissed/deleted rows still sit in a projection, underfill a
  result below the requested `limit` because the source fetch window
  (`limit * _LEXICAL_FETCH_FACTOR`) is bounded before hydration. Boundary and the
  rejected pagination fix are recorded in
  `tasks/bug_reports/2026-08-08-annotation-fetch-factor-underfill.md`. Do not
  "fix" this with synchronous reprojection or an inflated fetch factor; the
  convergence guarantee is the design. Future UI consideration (not this card):
  surface a background-operation-queue indicator - foremost for pending
  projection/DB work - so a user can see when the derived model is still catching
  up rather than inferring it from a momentarily thin result.
- **Historical consolidation planner contract (task v1.8.0-24, owner-approved
  2026-08-08).** `ConsolidationPlanner.plan_far_consolidation` in
  `src/jarvis/journal/consolidation.py` is a pure read-only domain service: it
  reads the raw journal (never a derived projection, for the same reason
  `TranscriptionEventSource` does) plus the transcript and annotation overlay
  stores, and returns a `ConsolidationPlan` without writing a file or a
  database row - task 24's stop condition. Scope decided with the owner before
  implementation: the only media action this card plans is a binary
  `MediaAction.KEEP`/`REMOVE` on audio; there is no compression/bitrate-
  reduction candidate, and images/screenshots are entirely out of scope for
  this planner (never listed in a plan, untouched). Audio is a `REMOVE`
  candidate only once `TranscriptOverlayRepository.read_transcript` finds an
  overlay for that exact `JournalEventRef` - deterministic, no guessing
  transcript completeness. File existence on disk is checked before the
  transcript gate, so already-missing media (e.g. a prior partial run) reports
  `ALREADY_ABSENT` and stays `KEEP` rather than being re-offered as
  actionable. A session equal to the caller-supplied `active_session_id` short-
  circuits to `ConsolidationPlanStatus.ACTIVE_SESSION` without reading its
  events; an empty/unknown session short-circuits to `UNKNOWN_SESSION`. A plan
  makes raw text, transcript, annotation, and retrieval impact visible per the
  acceptance criteria even though this planner never proposes to change any of
  them. Three rounds of Codex stop-time review pushed this further each time:
  the first cut had no raw-text field at all; the second added a bare
  `event_count`, correctly rejected as not actually visible (a count cannot be
  independently checked); the third reused `HistoryEventRange` from
  `jarvis.journal.corpus` for a `text_range` field, also correctly rejected -
  that type's home module implies resolving it through
  `HistoryCorpusRepository.read_events`, the derived, eventually-consistent
  corpus projection, which can lag or be stale relative to the raw journal
  this planner itself reads. The fix is `RawTextRange`, defined locally in
  `consolidation.py` (no import from `corpus.py`) and exposed as
  `ConsolidationPlan.raw_text_range`: its own docstring mandates resolving it
  by slicing `JournalStore.read_session`/`JournalHistoryService.read_session`
  - the raw journal - never through the corpus, so an auditor (or the task 25
  executor) can open and verify the exact preserved text against the
  authoritative source rather than a possibly-lagging projection.
  `event_count` stays alongside it as the same quick summary
  `HistorySessionMetadata` already reports for a session. `annotation_count`
  reports how many annotations exist for the session.
  `projection_updates_required` is always empty for this card's only action
  type: removing audio bytes never requires reprojecting corpus/lexical/
  semantic/annotation data, because none of those index audio bytes, only
  text/transcripts/annotations, none of which this planner ever changes - the
  field is still computed explicitly (not hand-waved) so a future action type
  that does touch text has a real field to populate. Execution of a plan
  (actually deleting files, with restart recovery) is task v1.8.0-25, not this
  card.
- **Consolidation executor, archive metadata, API, and UI contract (task
  v1.8.0-25, owner-approved 2026-08-08).** Two design decisions were settled
  with the owner before implementation:
  - **Crash/restart recovery is idempotent re-derivation, not a durable
    step-log.** `ConsolidationExecutor.execute_far_consolidation` in
    `src/jarvis/journal/consolidation_executor.py` always builds a *fresh*
    plan through `ConsolidationPlanner` right before acting, never trusting a
    plan the caller fetched earlier. An already-removed file resolves to
    `MediaActionReason.ALREADY_ABSENT` on that fresh plan, so re-invoking
    execute after a crash, restart, or partial failure simply continues with
    whatever the current state still proposes - no separate "resume"
    operation, no durable in-progress marker that could drift out of sync
    with reality. This also makes the active-session guard unconditional:
    every execution re-checks `active_session_id` against a fresh plan, so no
    stale or tampered plan can bypass it. A per-file failure (permission
    error, disk error, ...) does not abort the run - the remaining files are
    still attempted and the run is reported `PARTIAL_FAILURE` rather than
    raising, which is what makes recovery state honest rather than an
    all-or-nothing guess.
  - **The new archive-metadata store (the story's "archive metadata" derived-
    corpus category, not built until this card) keeps only the latest run's
    result per session, not a history of every attempt.**
    `ArchiveOverlayRepository` (`src/jarvis/journal/archive.py`) upserts one
    `archive_runs` row per session - status (`COMPLETED`/`PARTIAL_FAILURE`),
    per-media outcome (`REMOVED`/`KEPT`/`FAILED` with a reason/detail string),
    `bytes_reclaimed`, timestamps - mirroring the transcript/annotation
    overlay schema pattern but with no `EventReferenceResolver` validation at
    write time (the executor already validated everything through the
    planner before writing the summary). Like annotations, a run is written
    only by the explicit executor, never derived from an appended raw event,
    so `ArchiveHistoryProjection.project_event` (`lifecycle.py`) is a no-op;
    only session deletion fans out to it, registered in
    `HistoryProjectionLifecycle`'s `projections` tuple alongside corpus,
    transcript, and annotation.
  - **API is preview/execute, never a client-supplied plan.** `GET
    /api/journal/consolidation/{session_id}` wraps the task-24 planner
    read-only; `GET .../status` reads the last archive run; `POST
    .../execute` is the only destructive endpoint in the whole transport and,
    per the recovery design above, ignores any plan the client might have
    cached and re-derives its own. All three follow the existing
    `_require_http_token` + Hidden-mode-suppression pattern.
  - **UI requires an explicit confirm before execute** (owner decision): the
    Journal panel always shows the dry-run preview (event/annotation counts,
    per-file action+reason, last run) before the Execute button is enabled,
    and `executeJournalConsolidation()` gates the POST behind
    `window.confirm()` naming the file count. The button starts `disabled` in
    markup and stays disabled until a loaded plan reports at least one
    removable file. Both the plan-load and the execute-call paths carry the
    same token-guard fix already applied to the annotation panel
    (`_journalConsolidationLoadToken`, `_journalConsolidationExecuteToken`):
    an older overlapping response, or a late completion from a call Hidden
    already abandoned, cannot clobber a newer one's DOM state.
  - **Concurrent execute calls for the same session are serialized by a
    per-session lock** (Codex stop-time review, 2026-08-08).
    `ConsolidationExecutor` holds a `dict[session_id, threading.Lock]`;
    `execute_far_consolidation` acquires the session's lock before doing
    anything. Without it, two overlapping HTTP requests (the transport runs
    `execute_far_consolidation` via `asyncio.to_thread`, so this is two real
    OS threads) both plan from the same pre-deletion state, both mark the
    same file REMOVE, and the loser of the `os.unlink()` race gets
    `FileNotFoundError` - a real, just-deleted-by-the-winner file reported as
    a false `PARTIAL_FAILURE`, even though the plan's goal (the file is gone)
    was achieved. The lock makes the second call's fresh re-plan run strictly
    after the first call's deletions commit, so it correctly sees
    `ALREADY_ABSENT` and reports KEEP instead of racing a second delete.
    Different sessions still execute fully in parallel. Regression test:
    `test_concurrent_execute_calls_for_the_same_session_do_not_race` runs two
    real threads against a source whose `delete_media` is deliberately slow,
    and asserts `delete_media` is called exactly once total (not just "never
    overlapping") - the second call must never attempt it at all.
  - **The per-session lock's own wait can go stale on the active-session
    guard** (Codex stop-time review, 2026-08-08, found immediately after the
    lock fix above). A call can wait an unbounded time behind another
    same-session execution; if `active_session_id` had been captured once by
    the caller *before* that wait (transport.py's original pattern:
    `active_session_id=self._journal_active_session_id()` evaluated eagerly
    before `asyncio.to_thread` dispatch), a session could become active while
    the call sat blocked on the lock, and it would still act on the stale
    "not active" snapshot once it finally acquired the lock - bypassing the
    guard through the wait itself, not through a stale plan (the fresh-plan
    design doesn't help here because the plan is built *after* the lock is
    already held, using whatever `active_session_id` value it was handed).
    Fixed by changing `execute_far_consolidation`'s parameter from a value to
    `active_session_id_provider: Callable[[], str | None]`, called only
    *after* the lock is acquired; transport.py now passes the callable itself
    (`self._journal_active_session_id`, already a `Callable[[], str | None]`)
    instead of invoking it eagerly. This went through four review passes on
    the regression test alone. The first two tried to prove call order
    (provider vs. lock) through timing - checking only that the second
    call's *outer* call had started before the session went active (proves
    scheduling ran, not that the provider was blocked), then instrumenting
    the provider with its own event and asserting it stayed unset through a
    generous window while the first call held the lock (still just makes an
    ordering bug *unlikely* to observe, not impossible - a race is not a
    proof). The third switched to a source-text check (`source.index(
    "active_session_id_provider()") > source.index("with self._lock_for(
    ...)")`), correctly rejected too: that only proves textual order, not
    lexical nesting - moving the call to a statement *after* the `with`
    block (no longer holding the lock at all) satisfies the same substring
    check while breaking the actual guarantee. The fix needed Python's own
    parser, not string or timing heuristics:
    `test_active_session_provider_is_evaluated_inside_the_lock_scope` parses
    `execute_far_consolidation` with `ast`, finds the `with
    self._lock_for(...)` statement, and walks only the nodes reachable from
    *inside its body* to build the set of calls genuinely nested there, then
    asserts every call to `active_session_id_provider` in the function is a
    member of that set. A call moved after the block - the exact bug the
    substring check missed - shows up as a call outside the with-body's node
    set and fails deterministically, every run. Combined with
    `test_concurrent_execute_calls_for_the_same_session_do_not_race` (which
    proves at runtime that the lock genuinely serializes same-session calls),
    the two together prove the property no race or substring check could: a
    queued call's active-session check always reflects state after the
    previous call's full critical section. Verified to actually catch both
    the original bug (provider evaluated before the `with`) and the
    substring-check's blind spot (provider called after the `with`) by
    temporarily reintroducing each and confirming the test fails, then
    restoring the fix.
- **Retrieval-quality regression, 2026-08-08 (task v1.8.0-26).** Reran the
  fixed task-8/11 benchmark after transcripts (task 20) and annotations (task
  23) joined the retrieval corpus, per the story's "early gate, then late
  regression" plan (decision 11).
  - **Corpus version.** Base corpus `2026-08-01.1`
    (`tests/retrieval_benchmark/corpus.py`, frozen, unchanged) plus a new
    additive slice `2026-08-08.1`
    (`tests/retrieval_benchmark/multimodal_corpus.py`): a transcript-only
    voice session (raw text empty, effective text from a transcript overlay,
    exactly as task 18-20 shipped it) and three labeled `ACTIVE` annotations
    (whole-session and range, `GENERATED` and `EDITED`) carrying facts absent
    from any raw event, so a hit is attributable to annotation retrieval
    specifically. `RATIFIED_THRESHOLDS` and the task-11 labels are reused
    unchanged, per the card's requirement; no threshold was revised.
  - **Retrieval mode.** Pure deterministic suite only (no live Ollama,
    network, or hardware, per the card's scope): one shared
    `HistoryRetrievalService` over a single `HistoryCorpusRepository` +
    `SemanticPassageIndex` + `AnnotationSearchIndex` + `AnnotationSemanticIndex`,
    all built from the same `JournalStore`, using one shared
    `extended_concept_embedder` (`tests/retrieval_benchmark/semantic.py`) - the
    task-11 concept fixture with transcript/annotation text layered on top -
    so base, transcript, and annotation text share one concept space, mirroring
    how the production backend embeds every source through one model. Real
    e5-large-instruct/embeddinggemma quality is unchanged from the task-8/11
    human-run record; this card does not re-measure it.
  - **Metrics and result: PASS.** All three slices meet `RATIFIED_THRESHOLDS`
    (`tests/test_retrieval_quality_regression.py`):
    - base corpus (rerun with transcripts/annotations sharing its service):
      lexical 1.000, morphology 1.000, semantic 1.000, overall recall 1.000,
      overall precision **0.904** (was 0.921 in the task-11-only run),
      distractor FP 0.000;
    - transcript slice: lexical 1.000, morphology 1.000, semantic 1.000,
      overall recall 1.000, overall precision 1.000, distractor FP 0.000;
    - annotation slice: lexical 1.000, morphology 1.000, semantic 1.000,
      overall recall 1.000, overall precision 1.000, distractor FP 0.000.
    Exact/prefix fallback confirmed separately for literal cases: with both
    the event and annotation semantic stores forced `UNAVAILABLE`, every
    lexical-strength/morphology-tier transcript and annotation query still
    resolves through FTS + pymorphy3 term expansion alone.
  - **The base-corpus precision dip is explained, not a regression.** Query
    `q-id-a2481` ("A-2481", relevant `{B0, B1}`) now also returns `ANN-B` - an
    annotation deliberately written to mention that same order id, ranked
    *above* B0 - because `HistoryRetrievalService` correctly indexes and fuses
    annotation lexical hits for any shared token. This is the concrete
    instance of the anti-pollution scenario story decision 5 named in advance
    ("a dense summary out-ranking the precise raw event that answers a
    query"): the annotation is arguably relevant too, but the task-11 label
    for that query predates annotations existing and does not include it, so
    it counts as a precision miss under the frozen label. `0.904` stays well
    above the `0.85` threshold, so this is a recorded observation, not a stop
    condition; selector-level anti-pollution ranking is card 16's territory
    and out of this card's boundary.
  - **Release decision: proceed.** The final retrieval surface (event +
    transcript + annotation, hybrid lexical/semantic) meets every ratified
    threshold with transcripts and annotations included. v1.8.1 is not
    blocked on retrieval quality; card 30 (v1.8.1 scale/e2e/docs) can proceed.
  - **Deferred check from task 23, closed:**
    `tasks/bug_reports/2026-08-08-edited-annotation-recall-miss-in-new-context.md`.
    `test_annotation_edit_reprojection_race_is_real_and_bounded_by_wait_for_idle`
    confirms the PUT-edit/reprojection race is real today: publishing
    `AnnotationOverlayChanged` only schedules `_run_annotation_reprojection`
    as a background task (`HistoryProjectionLifecycle`), so a query issued
    before that task runs can miss an edit the PUT handler already reported as
    saved; `wait_for_idle()` is the deterministic boundary in the test. An
    unforced repro (no artificial block) found the edit already searchable
    *immediately* after publish, but that only shows the in-process SQLite
    writes are cheap - it says nothing about the live path. This card cannot
    measure that path (pure suite, no live Ollama/network/hardware): the only
    existing figures in this file (~85-235 ms) are the task-8 *query*-embedding
    measurement, a different call site (short benchmark text, retrieval-time)
    from the one this race depends on
    (`AnnotationSemanticIndex.reproject_annotation`, embedding the full
    annotation passage up to the 20,000-char overlay limit, under
    `_projection_write_lock` alongside other pending reprojections). Treating
    that figure as a bound on the reprojection window was an unsupported
    extrapolation and has been retracted from this record. Decision: the race
    is confirmed real (new, solid evidence for explanation 1) and the
    annotation semantic/lexical slices added by this card show no ranking
    defect on their own held-out queries (recall/precision 1.000 above, mild
    evidence against a *systemic* ranking problem, not proof against this one
    incident) - but without a real latency measurement neither explanation is
    formally ruled out for the reported ~1-minute gap. No fix lands here
    either: a properly scoped fix would await only the edited annotation's own
    reprojection, not every pending lifecycle task (a blanket `wait_for_idle()`
    would block the HTTP response on unrelated work, against decision 6's
    predictability goal), and that per-annotation wait is new lifecycle
    plumbing - out of this card's boundary per its own stop conditions. Owner
    then manually replayed the exact original repro (edit via the PUT-backed
    UI, query from a fresh context shortly after) with no code change made in
    between, and confirmed it no longer reproduces; the bug report is closed
    on that basis, with root-cause attribution between the two explanations
    still formally open. Its "Future considerations" section keeps the
    concrete follow-up on record in case it resurfaces: a human-run latency
    measurement of annotation-passage reprojection (mirroring
    `measure_semantic.py`), and a scoped fix task if that measurement shows a
    non-trivial window.
- **v1.8.0 core release verification: scale, recovery, e2e (task v1.8.0-29,
  2026-08-09).** Closes the text-history core slice (cards 8-17) with
  `tests/test_history_core_scale_recovery_e2e.py`: a large synthetic journal
  (up to 16,000 filler events per test) drives real
  `HistoryCorpusRepository`/`SemanticPassageIndex`/`HistoryRetrievalService`
  instances - no live Ollama, network, or hardware; a deterministic tagged
  fixture embedder (one-hot concept buckets, filler hashed into disjoint
  buckets) stands in for the real backend - wired into a real `Orchestrator`
  with a fake chat backend, per the project testing protocol.
  - **Prompt size stays bounded under scale.** The same neutral query against
    journals of 300/3000/12000 filler events produces an identical assembled
    message count and identical estimated prompt tokens at every size -
    automatic retrieval and the working-context assembler cap output
    regardless of corpus size.
  - **Semantic retrieval carries a paraphrase with provenance.** A garage-code
    fact and its paraphrase query share zero lexical tokens (verified: no
    common word or pymorphy lemma) and are connected only through the fixture
    embedder's shared concept bucket; the retrieved fact and its
    `session_id`/`event_position` reach the final backend-bound messages,
    with no filler note or unrelated fact alongside it.
  - **Lexical/exact fallback retrieves a literal identifier.** With the
    semantic candidate source forced `UNAVAILABLE`, a bare identifier query
    (`"XK4821PLM"`) still resolves through FTS alone to the event that
    contains it.
  - **Automatic retrieval degrades correctly, and the two failure modes are
    distinguishable.** A semantic candidate source that raises
    `httpx.TimeoutException`-equivalent (`SemanticCandidateStatus.TIMEOUT`)
    sets `retrieval_lexical_by_timeout=True`; one that reports `UNAVAILABLE`
    sets `retrieval_lexical_by_unavailable=True` with the timeout flag false,
    and in both cases generation still dispatches (the backend is called
    exactly once) rather than the turn stalling on the semantic path.
  - **Projection rebuild recovers from a simulated crash.** Deleting the
    corpus and semantic SQLite files out from under a live index, then
    calling `rebuild()` on each, fully restores both lexical search and
    semantic retrieval of the same fact from the untouched raw journal.
  - **Deletion cannot be resurrected by rebuild.** Deleting a session (raw
    journal directory removed, then corpus and semantic projection rows for
    that session removed) followed by a full `rebuild()` of both projections
    leaves the deleted session absent from `list_sessions()`, lexical search,
    and semantic retrieval - the raw source is gone before any rebuild can
    run, so there is nothing left to resurrect from.
  - **Retrieval and rebuild never touch raw journal bytes.** A byte-for-byte
    snapshot of every session's `events.jsonl` is unchanged after a live
    turn, a direct retrieval call, and two full projection rebuilds.
  - **Semantic hot-path latency: measured, real, and accepted as a known
    limit at personal-journal scale - not fixed here.** Confirms
    `tasks/bug_reports/2026-08-02-semantic-hot-path-scan-remains-unbounded.md`
    with a live measurement, not just structural reading:
    `SemanticPassageIndex._read_candidate_rows()` issues an unfiltered
    `SELECT ... FROM semantic_passages` with no `LIMIT`, and `query()` then
    computes a Python cosine for every returned row before sorting - `
    timeout_seconds` only wraps the query-embedding HTTP call, not this scan.
    Measured on a synthetic corpus (dimension 16, fixture embedder, no live
    Ollama): 500 events -> 7.0 ms, 2,000 -> 21.8 ms, 8,000 -> 82.6 ms,
    20,000 -> 208.6 ms average `SemanticPassageIndex.query()` time - an
    almost exactly linear relationship (~10.3-10.9 microseconds/row once
    warmed up), reproduced again inside this card's own
    `test_semantic_scan_latency_stays_within_a_generous_regression_guard`
    (500/4,000/16,000 events through a real `Orchestrator` turn). This is
    the literal condition of card 29's own stop condition ("stop if scale
    behavior grows linearly in ... turn latency"); prompt *size* stays
    bounded (see above) but semantic-path turn *latency* does not have a
    ceiling independent of corpus size. **Owner decision, 2026-08-09:**
    document as a known, accepted limit for the personal-journal scale this
    project targets, and continue the release rather than fixing the scan
    now - fixing it (a bounded candidate prefilter, an ANN index, or a real
    whole-path deadline around the scan itself, not only the embedding call)
    is out of card 29's boundary (no backend/feature change) and stays open
    as the bug report's tracked follow-up. The card's own latency test is a
    regression guard against a *worse* (e.g. quadratic or effectively
    unbounded) blowup, not an assertion that growth is absent.
  - **Voice limitation, reconfirmed, not reopened.** Voice turns remain
    non-retrievable in this release (automatic retrieval's default source
    filter admits only `source="text"`; voice events still store empty text
    per the story's "current system facts"). This is the pre-existing,
    already-documented v1.8.0/v1.8.1 boundary, not a new finding - closed by
    transcription in v1.8.1 (cards 18-20).
  - **Release decision: proceed.** `python -m pytest` (1953 passed, 1
    skipped), `ruff check .`, and `ruff format --check .` are green. The
    v1.8.0 core (cards 8-17) is verified at scale and through recovery paths;
    the only open item is the documented, owner-accepted semantic-latency
    characteristic above.
  - **v1.8.0 manual handoff (human-run, unchanged tooling, no new
    hardware-dependent surface added by this card):**
    1. Live semantic quality: rerun the task-8/11 handoff command against a
       live Ollama endpoint (PowerShell, from the repo root; the module uses
       relative imports, so it must be run with `-m` and `PYTHONPATH` set to
       `tests`, not as a bare script path):
       ```powershell
       $env:PYTHONPATH = 'tests'
       python -m retrieval_benchmark.measure_semantic `
           blaifa/multilingual-e5-large-instruct --hybrid --separation 0.05 `
           --query-prefix 'query: ' --passage-prefix 'passage: '
       ```
       and confirm recall/precision are unchanged from the recorded
       human-run figures.
       **Done (owner-run, 2026-08-09).** Matches the task-8 record almost
       exactly: semantic recall@k 0.562 (recorded 0.562), lexical-strength
       precision@k 0.905 (recorded 0.905), distractor FP 0.000, overall
       recall@k 0.816 / precision@k 0.907 (both above `RATIFIED_THRESHOLDS`),
       query-embedding latency mean 117.1 ms / p95 120.7 ms (within the
       recorded ~120-140 ms), resident VRAM 335 MB via `ollama ps` (matches
       the recorded figure exactly). No drift since the task-8 spike; item 1
       closed.
    2. Real-scale semantic latency sanity check: with a real or copied large
       Journal directory, drive a few ordinary turns through the running app
       and read `retrieval_elapsed_ms` from the existing prompt-budget
       telemetry (Status Console / logs). At the real embedding dimension
       (1024, versus this card's 16-dimension fixture) and real HTTP latency,
       confirm the semantic path still degrades to lexical-only within its
       configured `history.semantic.timeout_seconds` budget when expected, and
       that turn latency stays practically acceptable at the owner's actual
       journal size - not a hard threshold (see the accepted-limit decision
       above), a lived-experience check.
       **Blocked (owner-run, 2026-08-09), and a real finding, not a
       measurement.** Startup semantic rebuild against the owner's real
       journal (274 events) failed:
       `httpx.HTTPStatusError: 500 Internal Server Error` from
       `/api/embeddings`, caught by `_mark_unavailable()`, leaving the
       projection `UNAVAILABLE` for the whole session - so `mode=full_hybrid`
       was never exercised this run and item 2's latency figure could not be
       collected. The degradation contract itself worked correctly in
       production as a side effect: the next turn correctly reported
       `mode=lexical-by-unavailable`, `elapsed=387ms`, and generation
       dispatched normally with no user-visible failure. Leading (unconfirmed)
       cause: a structural scan of the owner's journal (lengths only) found a
       15,997-character `source="text"` passage, while `ollama ps` showed the
       loaded embedding model at `CONTEXT 512` tokens - `rebuild()` embeds
       full uncapped passage text (`src/jarvis/journal/semantic.py:284-304`,
       no `max_source_chars`-style cap unlike the annotation generator) and
       aborts the *entire* index on any one passage's embedding failure.
       **Whole-index abort fixed (branch
       `fix/semantic-rebuild-passage-resilience`, 2026-08-13); root-cause 500
       still open as a separate handoff.** `rebuild()` on both the event and
       annotation index now embeds the batch optimistically and, on any
       backend failure, falls back to per-passage embedding: a passage the
       backend rejects is skipped (one content-free warning: label plus
       `text_length` and the error's type name, never passage text or the
       backend message), survivors are kept, and only a *total* failure still
       degrades to `UNAVAILABLE`. Recovery semantics: a partial index reports
       `ENABLED` but persists a `complete=0` marker, so a normal restart
       re-runs `rebuild()` and retries the skipped passages; failed live
       single-item updates (`project_event`, `reproject_annotation`) likewise
       withhold the `complete` marker. Pre-flag databases read as complete.
       So a partial index is usable-but-incomplete within the session and
       self-heals on the next startup rather than staying silently degraded.
       **Root cause resolved (same branch, 2026-08-13).** A live-Ollama sweep
       pinned it exactly: `HTTP 500 {"error":"the input length exceeds the
       context length"}` from the legacy `/api/embeddings` endpoint, which has
       no truncation option and rejects any prompt over the model context. For
       `multilingual-e5-large-instruct` (512-token context) the ceiling is
       about 3,000 chars of dense text; on the owner's real journal 17 of 189
       passages (9%) exceeded it. Raising `num_ctx` was tested and does *not*
       help - `/api/embeddings` ignores it for this model.
       Fix: `OllamaEmbeddingProvider._embed_with_client` now calls the newer
       `/api/embed` endpoint with `truncate: true` (payload `input` instead of
       `prompt`, response `embeddings[0]` instead of `embedding`), so an
       over-context passage is embedded from its leading tokens rather than
       500ing. Verified end to end against live Ollama: a 24,000-char passage
       that previously 500ed now returns a 1024-dim vector. The resilience
       fix above remains the safety net for any other embedding failure.
       **Embedding-model decision (do not re-litigate without new evidence):**
       a three-model mini-bench on the owner's real 189-passage corpus plus the
       curated recall fixture kept `multilingual-e5-large-instruct` as the
       backend - best semantic recall (0.562 vs 0.500 for the alternatives) and
       fastest query-embedding latency (~120 ms), with `/api/embed`+`truncate`
       lifting its whole-passage coverage from 91% to 100%. `embeddinggemma:300m`
       (2K context, dim 768) fits 99.5% of passages whole but scores lower
       recall and would force a dimension change plus a full re-benchmark; it
       stays a possible future option only if whole-passage representation of
       the long tail becomes a requirement. **`bge-m3` is rejected as a working
       alternative and must not be reconsidered without new evidence:** its
       per-query embedding p95 latency (~2,000 ms) breaks the 1 s
       `history.semantic.timeout_seconds` budget - the semantic path would
       degrade to lexical on slow turns - and it recorded a 1.0 distractor
       false-positive rate under the shared relative gate (it matched the
       negative control). See
       `tasks/bug_reports/2026-08-09-semantic-rebuild-500-on-long-passage-context-window.md`.
    3. Resource check: watch VRAM/CPU (Task Manager or `nvidia-smi`) during a
       short burst of ordinary turns to confirm the embedding model's
       resident-vs-per-query behavior matches decision 10's expectation and
       does not destabilize concurrent Ollama generation.
       **Partially done (owner-run, 2026-08-09).** GPU snapshot during the
       session: 0% utilization, 13.1/31.5 GB GPU memory, 11.4/16.0 GB
       dedicated, 37degC - no sign of destabilization, but item 2's blocker
       meant the semantic path was never actually active (`UNAVAILABLE` the
       whole session), so this reading reflects the lexical-only path's
       resource cost, not the embedding-active case item 3 was meant to
       observe. Worth re-checking once item 2 is unblocked.
- **v1.8.1 voice and annotation release verification (task v1.8.0-30,
  2026-08-09).** Closes the voice/annotation slice (cards 18-23, 26) with
  `tests/test_voice_annotation_release_e2e.py`: real
  `TranscriptOverlayRepository`/`AnnotationOverlayRepository`/
  `AnnotationSearchIndex`/`AnnotationSemanticIndex` instances plus the same
  `HistoryCorpusRepository`/`SemanticPassageIndex`/`HistoryRetrievalService`
  stack from task 29, wired through a real `HistoryProjectionLifecycle`
  (matching `app.py`'s production wiring) and a real `Orchestrator` with a
  fake chat backend - no live Ollama, network, or hardware.
  - **Voice is retrievable, but only through explicit search, not
    automatic retrieval - a real, load-bearing finding, not an oversight.**
    A transcribed voice event (`source="voice"`, `role="user"`) is fully
    retrievable with `text_is_transcript=True` framing and provenance
    through an unfiltered `HistoryRetrievalQuery` (the same path the
    `search_history` tool and the Journal search box use). But
    `Orchestrator._resolve_automatic_retrieval()`
    (`src/jarvis/app.py:842-894`) builds its query via
    `build_automatic_retrieval_request()`, whose `sources` default is
    `_DEFAULT_SOURCES = ("text",)` (`src/jarvis/history/automatic_retrieval.py:29`)
    with no override at that call site - so a voice transcript never enters
    the *automatic*, pre-turn retrieval block by default, only explicit
    search. Both directions are tested:
    `test_voice_transcript_reachable_through_explicit_unfiltered_retrieval`
    and `test_voice_transcript_is_not_reached_by_automatic_retrieval_by_default`
    (the latter is a regression guard on the limitation itself, not a bug
    report - the default is deliberate: automatic retrieval stays scoped to
    what the user is currently saying/typing as text). README.md/README.ru.md
    updated to state this precisely instead of a blanket "voice is now
    retrievable" claim.
  - **Annotations reach automatic retrieval, unlike voice - because they
    are not filtered by role/source at all.**
    `HistoryRetrievalService._annotation_lexical_candidates()`/
    `_annotation_semantic_candidates()` (`retrieval.py:432-498`) deliberately
    do not forward `request.roles`/`request.sources` (annotation provenance
    and event role/source are different vocabularies), so a relevant
    annotation surfaces in an ordinary automatic-retrieval turn with no
    override needed. Confirmed end to end through a real
    `Orchestrator.submit_text_input()` call
    (`test_annotation_reachable_through_automatic_retrieval_with_typed_framing`):
    the assembled prompt's retrieved-history block contains
    `"kind":"annotation"`, the annotation id, its target session id, and
    `"source":"generated"`. Amended 2026-09-30 (v2.0 task 2): the exception
    is an annotation of a session that contains an `mcp_canvas` event - it is
    an `external_annotation` and never reaches automatic retrieval (see
    Architecture v2.0).
  - **Editable and traceable.** Updating an annotation's text
    (`AnnotationSource.EDITED`) and reprojecting it replaces the retrievable
    content immediately - the old text is gone, the new text is retrieved,
    and the candidate's `AnnotationCandidateIdentity` still carries the exact
    source session and whole-session/range target
    (`test_annotation_edit_is_reflected_and_traceable_to_its_target`). Size
    caps (20000 chars text, 200 annotations/session, etc.) are already
    exhaustively covered at the store level by `tests/test_annotation_overlay.py`
    and were not re-tested here.
  - **Incremental reprojection confirmed against the real production stores,
    not just a spy.** Wrapping the real `HistoryCorpusRepository`,
    `SemanticPassageIndex`, `AnnotationSearchIndex`, and
    `AnnotationSemanticIndex` with call-counters and driving one transcript
    upsert (`TranscriptOverlayChanged`) and one annotation edit
    (`AnnotationOverlayChanged`) through a real `HistoryProjectionLifecycle`
    - mirroring exactly how `src/jarvis/ui/transport.py`'s edit/generate
    handlers publish those events in production - shows zero `rebuild()`
    calls and exactly one single-item `project_event()`/`reproject_annotation()`
    call each, with an unrelated session's corpus rows provably byte-for-byte
    unchanged before/after
    (`test_transcript_and_annotation_edits_reproject_incrementally`).
  - **Deletion cannot be resurrected by rebuild, extended to all four
    transcript/annotation stores** (beyond task 29's corpus/semantic
    coverage): deleting a session removes its transcript overlay row,
    annotation overlay row, and annotation lexical/semantic projection
    rows; a subsequent full `rebuild()` of every store leaves them all
    absent, since the raw journal source is gone first
    (`test_deletion_prevents_rebuild_resurrection_of_transcript_and_annotation`).
  - **Card 26 retrieval-quality regression: already closed, cited not
    rerun.** Per its own PASS record above (base/transcript/annotation
    slices all meet `RATIFIED_THRESHOLDS`, no threshold weakened) - this
    card's job was to confirm that record stands, not repeat the benchmark.
  - **v1.8.1 manual handoff (human-run; existing task-19/22 tooling, no new
    scripts needed):**
    1. Live transcription fidelity:
       `python -m manual.manual_check_transcription_service --latest`
       (or `--list` first to pick a specific recorded voice event) against a
       real recorded utterance; confirm the transcript is a faithful verbatim
       match, consistent with the day-0 fidelity check already on record.
    2. Live annotation quality:
       `python -m manual.manual_check_annotation_generator --session <id>`
       against a real session; confirm the summary only reflects the cited
       material and correctly attributes assistant statements (never
       presenting them as the user's own facts).
    3. Live retrieval sanity with real data: after step 1, ask Jarvis a
       question whose answer exists only in that transcript through the
       Journal search box or a tool-using turn (explicit path); after step
       2, ask an ordinary follow-up touching the annotated topic and confirm
       it surfaces through automatic retrieval - both matching the
       documented explicit-vs-automatic split above.
  - **Release decision: proceed.** `python -m pytest` (1959 passed, 1
    skipped), `ruff check .`, and `ruff format --check .` are green. The
    v1.8.1 slice (cards 18-23, 26) is verified; no new stop condition was
    hit (unlike card 29's semantic-latency finding, which remains that
    card's own open item, not reopened here).
- **v1.8.2 final integrated release verification, with consolidation (task
  v1.8.0-27, 2026-08-09).** Closes the whole story's implementation arc
  (cards 8-26, depends on 24, 25, 30) with
  `tests/test_consolidation_release_e2e.py` (4 tests): the real
  `ConsolidationPlanner`/`ConsolidationExecutor`/`ArchiveOverlayRepository`
  stack, wired exactly as `jarvis/app.py` wires it, added to the same real
  corpus/semantic/transcript/annotation/retrieval stack from cards 29-30.
  Consolidation's own crash-recovery, partial-failure, and per-session-lock
  behavior are already thoroughly covered by task v1.8.0-25's own suite
  (`tests/test_consolidation_executor.py`) and were not repeated here; this
  card's job was the integration delta only.
  - **Correction to the story's "near/far" terminology, confirmed by
    reading the code, not assumed.** There is no age-based near/far window
    or `[consolidation]` config section anywhere in the shipped system
    (grepped `src/jarvis/core/config.py`, both `config*.toml` files - zero
    matches). "Near" is the story's conceptual name (decision 6) for "a
    session nobody has explicitly far-consolidated yet"; the only
    mechanism is `ConsolidationPlanner.plan_far_consolidation`/
    `ConsolidationExecutor.execute_far_consolidation`, called one session
    at a time, entirely explicitly, exactly matching decision 6's
    "consolidation starts only through an explicit user or UI command." A
    session becomes far-eligible the moment it has audio media *and* a
    transcript overlay for that exact event - not by age.
  - **Structural guarantee confirmed: consolidation touches media bytes
    only, never text/transcript/annotation/provenance stores.**
    `ConsolidationExecutor`'s constructor holds only `planner`, `source`,
    `archive` - no reference to `JournalStore`, `HistoryCorpusRepository`,
    `SemanticPassageIndex`, `TranscriptOverlayRepository`, or
    `AnnotationOverlayRepository` - and its only mutation call is
    `source.delete_media(...)`, a plain filesystem unlink of one named
    file. `test_consolidation_removes_audio_but_retrieval_stays_unaffected`
    proves this end to end: a session's transcript is retrieved with
    identical text and provenance before and after consolidation removes
    its `.wav` file - the only observable difference is the file's absence
    from disk. (Already separately regression-tested at the byte level by
    task 25's own `test_execution_never_mutates_the_raw_journal`.)
  - **Active-session protection holds at integration scale, alongside a
    sibling session that *is* eligible.** Executing far-consolidation on
    the active session returns `ConsolidationExecutionOutcome.ACTIVE_SESSION`,
    `executed=False`, and its audio file is untouched, while a
    simultaneously-eligible non-active session in the same journal executes
    normally
    (`test_consolidation_never_touches_the_active_session`).
  - **Archive run metadata joins the deletion-cannot-resurrect guarantee.**
    Deleting a session that was previously far-consolidated also clears its
    `ArchiveOverlayRepository` run record via `ArchiveHistoryProjection`'s
    fan-out, and a subsequent full rebuild (including
    `ArchiveOverlayRepository.rebuild()`, a schema-only operation - a run is
    never derived from a raw event, so there is nothing to resurrect from)
    leaves it absent
    (`test_deletion_after_consolidation_clears_archive_run_and_rebuild_cannot_resurrect`).
    Codex stop-time review caught this test (and, on inspection, the
    equivalent deletion tests already merged from cards 29/30) constructing
    deletion by calling each store's `delete_session_projection()`
    individually instead of the real production path -
    `JournalHistoryService.delete_session()` through a real
    `HistoryProjectionLifecycle` matching `app.py`'s actual wiring. That
    hand-rolled substitute could pass even if production forgot to register
    a store (verified concretely: temporarily dropping
    `ArchiveHistoryProjection` from the lifecycle and re-running the old
    assertion style left the archive run silently present after "deletion").
    All three cards' deletion tests (27, and retroactively 29 and 30) now
    route through the real service.
  - **Fully integrated proof.** A 3000-filler-event synthetic journal with
    one far-consolidated session and one separate annotation, driven
    through a real `Orchestrator.submit_text_input()` turn, shows the
    annotation still reaching automatic retrieval with its typed
    `"kind":"annotation"` framing exactly as task 30 proved - completely
    unaffected by the unrelated session's consolidation having already run
    (`test_annotation_reachable_via_automatic_retrieval_after_consolidation`).
  - **Fork, blank-context, interrupted-turn, time-context, reasoning-prompt,
    and current-media behavior**: not re-tested here (no orchestration code
    changed by this card), and continue to hold per the existing
    `tests/test_main.py` suite staying green in the same `python -m pytest`
    run - the same reasoning card 29 already applied to this requirement.
  - **Manual handoff: none new.** Consolidation itself calls no live model
    and touches no hardware (pure local file and SQLite operations,
    confirmed by the constructor/mutation-surface reading above), so there
    is nothing live-dependent to hand off beyond what cards 8/11 (embedding
    quality) and 19/22 (transcription/annotation quality) already cover.
    The one remaining human-run check is visual: the Journal UI's
    consolidation preview/execute controls, via a live WebView session -
    the same "usual human-run handoff" already named in task 25's own
    completion note, not a new script.
  - **Release decision: proceed.** `python -m pytest` (1963 passed, 1
    skipped), `ruff check .`, and `ruff format --check .` are green. This
    is the final implementation-arc verification; card 28 (final docs and
    release reconciliation across the whole story, including flipping
    README's "consolidation is later work" framing now that it is
    verified) is the one remaining card.
- **v1.8.2 final documentation and release verification (task v1.8.0-28,
  2026-08-09).** Closes the whole story. No code changed - documentation
  reconciliation only, per the card's own boundary.
  - Added the consolidated "Architecture v1.8.0-v1.8.2 (unlimited
    conversation history)" section (below the Working agreements section)
    as the stable summary for a future reader, alongside the chronological
    per-card entries which stay as the detailed audit trail.
  - `README.md`/`README.ru.md`: flipped consolidation from "later, separately
    released work" to a documented, shipped feature (explicit, per-session,
    media-only, no age policy); added an explicit local-only-retrieval and
    exact-fallback callout per this card's release-notes acceptance
    criterion; closed the stale "no retention policy" Known Issues bullet -
    the policy is now "explicit-only by design," not an open question.
  - Closed `tasks/bug_reports/2026-07-17-journal-retention-policy.md`: its
    own stated closure condition ("stays open until that pipeline ships")
    is met by tasks 24/25/27.
  - Config examples: confirmed unchanged and already accurate (`[history]`,
    `[history.semantic]`, `[history.transcription]`, `[history.annotation]`)
    - no new settings were introduced by cards 24-27, matching tasks 29/30's
      earlier findings for the core/voice slices.
  - Consolidated every live/hardware-dependent manual handoff command from
    across the whole story into one list (see the architecture section
    above) so a human does not have to hunt the chronological log.
  - Task-card statuses reconciled: all 30 cards (1-27, 29, 30) already
    correctly filed in `tasks/done/`; this card and the story card itself
    are the last two to move.
  - **Release decision: proceed - story complete.** `python -m pytest`
    (1963 passed, 1 skipped, unchanged - this card touched no test or
    production code), `ruff check .`, and `ruff format --check .` are
    green.
- Manual TTS spike on 2026-07-08, using `backend.flash_attention = true` and
  `backend.kv_cache_type = q8_0`: backend wall 3.68 s, load 3.47 s,
  prompt_eval 0.12 s, eval 0.08 s, eval_count 6; Silero speaker `baya`
  loaded in 0.52 s. Measured prompt classes were `russian`, `english`,
  `mixed_latin`, `numbers`, `short_answer`, and `code_like`, with
  first-audio / total times of 1.24 / 4.50 s, 0.99 / 4.87 s, 0.37 / 4.67 s,
  0.32 / 5.98 s, 0.24 / 2.75 s, and 0.39 / 4.39 s respectively. The run
  reported `peak_vram_delta_mib = 0` across those Silero prompts. This is a
  q8_0 profile was later compared by the human against f16 across Gemma4 and
  gpt-oss at large contexts. Any accuracy loss was not detectable on the
  owner's tasks, while q8_0 improved speed by 10-20%. Decision: prefer q8_0
  for large-context local use.
- Piper follow-up for English TTS: `python -m pip install piper-tts` succeeded
  as a one-command install, and the human judged the tested English voice as
  subjectively higher quality and lower perceived latency than the current
  Silero Russian baseline. This is a promising usability signal for a simple
  Silero/Russian + Piper/English route, not a matched benchmark or final engine
  decision, because the comparison crossed languages.
- Owner's fine-tuned gemma4 variant **lost audio capability** during tuning
  (unified weights — text-only tuning shifts audio pathways). It is parked.
  Do not use it. Behavioral customization goes into the system prompt instead.
- Screenshot OCR: use high visual token budget (1120) for screen text; if
  small fonts garble, use region-select capture at full resolution rather
  than raising the budget.
- **Initial camera spike, Logitech C920 USB, 2026-07-20:**
  `python -m manual.manual_check_camera_spike --usb-index 0 --label c920`
  captured a 640x480 frame successfully and sent it through the existing
  `/api/chat` `images` path to local Ollama `gemma4:12b-it-qat`.
  Capture latency was not acceptable yet: `open_seconds = 9.628`,
  `open_to_frame_seconds = 10.084`. Model answer quality was good for
  general scene description (accurately described the person, phone,
  headphones, sofa, wall art, lamp/equipment, and bottle) and partially
  useful for visible text (identified likely shirt text "LIFE" but smaller
  text was indistinct). Object counting was not reliable: the answer
  overcounted several categories while correctly expressing high
  uncertainty. Decision: USB camera quality is promising enough to continue
  the spike, but the default OpenCV backend latency is a blocker for in-turn
  UX until a backend-specific rerun (for example DirectShow) proves faster.
  Follow-up run
  `python -m manual.manual_check_camera_spike --usb-index 0 --label c920-1080p --opencv-backend dshow --frame-width 1920 --frame-height 1080 --fourcc MJPG`
  requested and received a 1920x1080 frame through DirectShow/MJPG.
  Capture latency improved to `open_seconds = 2.636`,
  `open_to_frame_seconds = 3.254`; model probe wall times were 7.82 s
  for scene description, 0.90 s for OCR, and 1.94 s for counting.
  Image quality was materially better: the model read "Hard Rock CAFE"
  correctly from the shirt and produced a more accurate room description.
  Counting remained weak: it returned only three prominent items, included
  odd bounding-box-like coordinates, and missed obvious objects. Decision:
  the USB C920 path is a go for task 2 using DirectShow + MJPG + requested
  1920x1080 as the first Windows target. General scene description and OCR
  are useful; precise object counting is not a v1.6.2 guarantee. The Imou
  RTSP path remains pending until that hardware is available.
- **Camera implementation scope, 2026-07-20:** v1.6.2's first implementation
  sprint is USB-only. The camera is a local, off-by-default builtin sensor;
  the Control Center's per-tool switch is its non-delegable privacy control.
  `capture_camera_image` returns image media separately from its text result;
  `ToolAwareDialog` attaches that media only to the current tool-loop turn,
  never conversation history. Imou RTSP is deferred pending the hardware
  spike. Tapo was rejected for hardware reasons and is not part of the
  product; neither camera path contacts a cloud API.
- **USB camera release verification, 2026-07-20:** the owner confirmed the
  C920 end-to-end path: model-initiated capture returned a useful scene
  description, the audit panel reported the local builtin call, and the
  camera cue played. With the device physically disconnected, enabling the
  camera now reports camera failure and keeps the capture tool unavailable;
  reconnecting it and requesting the camera-chip reset restores ready state.
  A capture tool request while the privacy toggle is off does not capture.
- **LAN camera spike, Imou Ranger Dual (IPC-S2XP-6M0WED), 2026-07-22:** the
  camera is a go for the deferred RTSP half of v1.6.2. Verified on the
  owner's LAN at a static `192.168.1.108`, both lenses reachable as
  independent Dahua-style channels:
  `rtsp://<credentials>@192.168.1.108:554/cam/realmonitor?channel=1&subtype=0`
  and the same URL with `channel=2`. Each returned 2560x1440.
  `open_to_frame_seconds` was 1.869 (channel 1) and 1.888 (channel 2) -
  faster than the tuned C920 USB path's 3.254, because the network camera's
  sensor is already streaming while a USB capture pays sensor start-up on
  every open. The story's "too slow for a synchronous in-turn capture" stop
  condition does not trigger.
- **The two Imou lenses are genuinely distinct optics, not one view.**
  Channel 2 shows pronounced barrel distortion and a lower vantage; channel 1
  is geometrically flatter and framed higher. Distortion is a lens property
  rather than a pan/tilt pose, so the channels are separately addressable
  cameras. A future wide-plus-detail capture design is therefore possible;
  it is not part of v1.6.2.
  The lenses differ in kind, not only in framing (owner, 2026-07-22):
  channel 1 is the upper lens, motorized on two axes; channel 2 is the
  lower fixed wide-angle lens, and it carries an illuminator that the
  motorized lens does not. Consequence for the source registry: the wide
  lens is a reproducible source, while the motorized one shows wherever it
  was last aimed - or wherever auto-tracking moved it - so its description
  must say so rather than implying a predictable view. Config names the
  sources for what they are ("wide", "detail"), never by channel number.
- **Motor control is out of v1.6.2 scope and gated behind its own opt-in
  when it arrives (decision, 2026-07-22).** Steering the lens is not the
  model acting on its own initiative - it would happen while carrying out
  the user's own request - but it is still a different class from reading
  a frame, for two reasons. It widens the scope of consent: "look at the
  camera" agrees to the view currently framed, whereas a steerable lens
  turns "look around the room" into a survey of corners the user never
  aimed at, and the lens direction is exactly what anchors the user's
  sense of what the camera can see. And it mutates physical state that
  does not roll back: the lens stays where Jarvis left it, affecting the
  next capture and the owner's own use of the camera. It is the product's
  first tool that changes the world rather than reading it, which is
  reason enough to separate world-changing tools from reading ones by
  default. v1.6.2 reads frames only; motor control, if built, is an
  explicit per-capability permission distinct from the camera on/off
  switch. The wide lens's illuminator falls in the same class and is
  covered by the same decision: switching it on emits light into a real
  room, which is a physical act with an audience, not a read. See
  `tasks/backlog/camera-world-changing-controls.md`.
- **Vision OCR fails by confabulation, not by abstention.** On the same
  physical shirt, `gemma4:12b-it-qat` read "SONY" from the channel 1 frame,
  where the text is small, and "BOSS" - the correct text - from the channel 2
  frame, where it is larger. The model did not report low confidence on the
  wrong reading. This sharpens the softer USB-spike wording ("smaller text
  was indistinct"): the real failure mode is a confident plausible invention
  that scales with the text's apparent size in frame. Object identity fails
  the same way - the same white keyboard was called a laptop on one channel
  and an electronic keyboard being played on the other. Consequence for the
  product: scene description is a supported answer; reading text and counting
  objects are not v1.6.2 guarantees and must not be presented to the user as
  fact. Not a model-selection decision; revisiting the vision model is
  explicitly deferred (owner, 2026-07-22).
- **The Imou exposes no HTTP snapshot path; RTSP is the only local video
  interface.** Port 80 accepts a TCP connection but never answers an HTTP
  request - neither `/` nor the Dahua-conventional
  `/cgi-bin/snapshot.cgi?channel=1` - so the consumer firmware has no web
  server behind the open port. A single-frame HTTP GET design, which would
  have avoided RTSP session setup entirely, is not available. Related
  diagnostic fact: the camera answers `401` to a DESCRIBE on any path,
  including one that cannot exist, so a wrong stream path is indistinguishable
  from wrong credentials until valid credentials are in hand.
- **LAN camera credentials are configured as separate fields, never as one
  RTSP URL (decision, 2026-07-22).** A password containing `#` silently
  destroyed the URL: `#` opens the fragment component, so ffmpeg parsed the
  authority as `admin:<password prefix>` and failed with
  `Failed to resolve hostname admin`. Every one of `# / @ : ? &` breaks a
  hand-written RTSP URL the same way, and the resulting error names neither
  the password nor the real cause. Config therefore takes host, port, user,
  password, and path as separate keys and the code assembles the URL with
  percent-encoding, so the password is always written literally. The cost is
  that a ready-made URL from camera documentation cannot be pasted as one
  line; that is accepted deliberately to remove the whole class of failures.
- **The camera module addresses named sources, not one implicit device
  (decision, task v1.6.2-6).** `[camera]` carries a list of named sources;
  USB is an ordinary entry in that list rather than a special case, so a
  caller selects by name and never by device kind. Names are human labels a
  person types and a model repeats back from a description, not code
  identifiers, so they match case- and whitespace-insensitively and config
  rejects two names differing only that way. An absent or empty list
  resolves to the single implicit `usb` source that `usb_device_index`
  already described, which is why configs written before this change keep
  working unedited. Frame geometry stays section-level: it is USB capture
  tuning, not source identity, and a LAN stream's resolution is whatever
  the camera publishes. A LAN capture reports `DataBoundary.LAN` and a USB
  one `LOCAL`, decided by the source's own kind. Two invariants back the
  credential rule above: the RTSP URL is assembled in exactly one function
  with percent-encoded credentials, and nothing else may build one; and a
  source is identified to logs, events, and errors only through
  `describe_source()`, which names the source and `host:port` and never the
  credentials. An OpenCV/FFMPEG failure is re-raised unchained for the same
  reason - its own message can quote the stream URL. RTSP is forced over
  TCP so blocked UDP fails instead of stalling, and the capture budget is
  applied through OpenCV's `CAP_PROP_OPEN_TIMEOUT_MSEC`/
  `CAP_PROP_READ_TIMEOUT_MSEC` rather than ffmpeg's `timeout` capture
  option: verified on 2026-07-23 against an unreachable host, the ffmpeg
  option was ignored and OpenCV's 30 s default kept the capture thread
  alive about 25 s past the asyncio timeout, which can abandon a thread but
  never cancel it. Plain-text storage of the password remains accepted and
  documented for v1.6.2; the owner reopened it as a design question on
  2026-07-23 as a project-wide question, not a camera one, and it is
  captured in `tasks/backlog/secret-storage.md`.
- **Media from a tool result travels in its own message, bound to that
  result (decision, task v1.6.2-7).** The v1.6.0 contract appended a tool
  result's frames to the turn's last `user` message, found by searching
  backwards. Under the default `native` strategy tool results have role
  `tool`, so the search skipped them and landed on the original user
  message: two camera captures arrived as an unlabeled pair of images with
  nothing tying either to the result naming its camera, and the model could
  attribute them only by order. Each result's media now travels in its own
  message appended immediately after that result, repeating the result's
  own text. The message is `user`, not `tool`, because role `user` carrying
  `images` is the verified media path and image support on a `tool` message
  is model-template-dependent; repeating the result text keeps the binding
  even if a template flattens roles. The rule is general for any
  media-producing tool, not a camera special case, and the current-turn-only
  guarantee is unchanged - none of it reaches history.
- **A tool call's data boundary may be widened by its arguments (decision,
  task v1.6.2-7).** `capture_camera_image` reads a USB device or a LAN
  stream depending on the source asked for, so a single registered boundary
  would understate one of them. A result may therefore carry its own
  boundary, and reporting takes the wider of the two - never the narrower,
  so no call can talk its declared reach back down. The axis is recorded
  from the finished call as well as the started one, because which source
  ran is not known until then; recording stays monotonic within a turn, so
  a mixed turn reports LAN and a later local capture cannot pull it back.
- **An unreachable camera degrades the module rather than disabling it
  (decision, task v1.6.2-7).** Enabling the camera probes every configured
  source. All answering is OK; none answering refuses to turn on, exactly
  as an unplugged USB device does today; some answering enables the module
  with a DEGRADED chip and a warning naming the unreachable sources. A LAN
  camera can be configured, enabled, and simply not responding - a state a
  USB device does not have - and a laptop away from the home network must
  not lose its USB camera because of it.
- **The tool-call budget stays at 3 for camera captures (decision, task
  v1.6.2-7).** Two cameras in one turn cost two calls and fit. A three-
  camera survey exhausts the budget and gets the existing explicit
  "budget exhausted" message rather than a silently dropped frame. The
  budget is a general safeguard against runaway tool loops, not a camera
  setting, and raising it for one scenario would weaken it everywhere.
- **LAN camera release verification, 2026-07-24 (owner-run, closes
  v1.6.2).** All three sources capture by name through the module - the
  C920 as `local` in about 3.8 s, both Imou lenses as `lan` in 2.1 and
  2.3 s. With `[camera].enabled = false` no frame is obtainable at all,
  and the model does not reach for the camera unprompted when it is on.
  Attribution holds on real hardware: asked about a named camera, Jarvis
  captures that camera, and the events panel shows the call with its
  source argument and the right boundary. The partial-reachability rule
  behaves as designed with one working camera out of three - the chip
  stays DEGRADED instead of being cleared by the successful capture. Wrong
  credentials fail in about 0.12 s and an unreachable host at the capture
  timeout, neither exposing the password. Documentation of the LAN path,
  its clear-text credentials, and the vision limits landed in both READMEs
  and `config.example.toml` in the same card.
- **Camera OCR remains poor on real hardware and is documented as such,
  not treated as a defect (owner, 2026-07-24).** The release check
  confirmed the 2026-07-22 spike finding at product level: the model
  failed to read even relatively large text from a camera frame. This is
  a vision-model limitation rather than an integration one, so it does not
  block the release; revisiting the vision model stays deferred. Scene
  description is the supported answer and both READMEs say so, including
  that the failure mode is a confident wrong reading rather than an
  admission of doubt.
- **The native `RegisterHotKey` provider works globally without elevation.**
  Verified live on 2026-07-10: from a non-Administrator PowerShell process,
  `Ctrl+Alt+Q` fired while another application had focus. A second process
  attempting the same combination received the expected clear `HotkeyError`,
  and `Ctrl+C` cleanup unregistered the binding without a traceback. The old
  `keyboard` provider's elevation requirement does not apply to the native
  provider; the startup elevation warning has been removed.
  Full migration verification completed on 2026-07-11 from a
  non-Administrator session with another application focused: full-screen
  capture, region capture, clipboard submit, microphone sleep/wake, thinking
  on/off, and shutdown all passed. This closes v1.2.6. Region-overlay
  threading and DirectX capture behavior remain separate capture concerns,
  not hotkey-provider failures.
- **`sounddevice`'s `play()`/`wait()` convenience functions share one
  implicit default output stream per process.** Two concurrent calls
  don't mix - the second stops/replaces the first. Verified live as the
  cause of audible crackling and tempo artifacts: a sound cue and a
  spoken TTS sentence landing on the device at the same time. Fix: any
  code that plays audio through this convenience API must serialize
  against every other such caller in the process via a shared
  `asyncio.Lock` (main.py's `build_app()` wires one lock into both
  `TtsOutput` and `SoundCuePlayer`) - never assume a second, independent
  `sd.play()` caller is safe to add later without sharing that lock.
- **A genuinely cold Ollama start exceeds httpx's ~5 s default timeout.**
  Verified live: the day-0 "load ~0.3 s warm / 4.2 s cold" figures were
  themselves measured on an already-touched model, not a true first
  request after boot - the real cold case took long enough to trip
  `httpx.ReadTimeout` on main.py's warm-up call. `config.backend.
  read_timeout_seconds` (default 120 s) fixes this; do not remove or
  shrink it without re-measuring a true cold start.
- **Silero's v3_1_ru symbol set has no Latin characters at all** (only
  Cyrillic + limited punctuation - see `model.symbols`). Verified live:
  asked to say "gemma4" aloud, the digit was spoken (`normalize_numbers`)
  but "gemma" was silently dropped, same root cause class as the digit-
  stripping bug. `tts_silero.py`'s `transliterate_latin()` does a best-effort
  phonetic Latin-to-Cyrillic conversion before synthesis (e.g. "gemma" ->
  "гемма") - crude, not linguistically rigorous, but strictly better than
  silence.
- **v1.2.8 speech-markup prompt contract is not stable enough yet.**
  Human-run `python manual_check_speech_markup_contract.py` on 2026-07-09
  against Ollama 0.31.2, `gemma4:12b-it-qat`, `think: false`,
  `num_ctx: 65536`, `flash_attention: True`, `kv_cache_type: q8_0`, and all
  other generation knobs unset showed that normal prompts violate the flat
  `<speak>` / non-nested `<lang>` contract. `russian_only` passed, but
  `english_only`, `mixed_identifiers`, and `long_nuanced_pressure` produced
  nested `<lang>` spans; `quotes_and_slashes` and `punctuation_heavy` kept
  non-nested tags but left speakable text outside a complete final `<lang>`
  span. This is a model-output contract failure, not a parser unit-test
  failure. Do not treat task-3's prompt wording as verified stable until the
  bug report `tasks/bug_reports/gemma4-speech-markup-contract-instability.md`
  is resolved and the manual check passes.
- **Decision after that failed check: v1.2.8 runtime language routing uses
  charset segmentation, not LLM language tags.** For the supported v1 pair
  (`ru`/`en`), Cyrillic and Latin alphabets are sufficiently disjoint to split
  plain model text deterministically: Cyrillic routes to `ru`, Latin routes to
  `en`, and digits/punctuation/whitespace attach to neighboring text. The
  system prompt now explicitly tells the model not to add language markup.
  This avoids relying on the model to maintain a flat XML-like grammar during
  streaming.
- **v1.2.8 charset segmentation manual check passed.** Human-run
  `python manual_check_speech_markup_contract.py` on 2026-07-09 against
  Ollama 0.31.2, `gemma4:12b-it-qat`, `think: false`, `num_ctx: 65536`,
  `flash_attention: True`, `kv_cache_type: q8_0`, and all other generation
  knobs unset produced plain speakable text for all six fixed cases
  (`russian_only`, `english_only`, `mixed_identifiers`, `quotes_and_slashes`,
  `punctuation_heavy`, `long_nuanced_pressure`). No `<speak>`/`<lang>` tags or
  Markdown fences appeared. `language_segments.segment_by_charset()` routed
  Cyrillic prose to `ru` and Latin terms/identifiers such as `parse_user_id`,
  `JSONDecoder`, `APIClient`, `pull/push`, `request/response`, `REST`,
  `HTTP/2`, `WebSocket`, `real-time`, `latency`, `observability`, and
  `failure mode` to `en`. Mixed forms such as `CRUD-операций` split into an
  English `CRUD-` segment followed by Russian `операций`, which is acceptable
  for the current two-language TTS-routing contract.
- **No echo cancellation in v1.0: audio_in.py's microphone can pick up
  Jarvis's own TTS output from the speakers.** Verified live: after
  Jarvis finished speaking, it "heard" itself and responded to its own
  voice as if it were a new user question (a hallucinated-looking reply
  to nothing the human said). Root cause: audio_in.py buffers
  continuously with no notion of "Jarvis is currently speaking," and
  needs its own `config.vad.request_end_pause_seconds` of silence after
  Jarvis stops before it decides a self-heard "utterance" is finished and
  publishes it - by which point main.py's busy flag had already cleared.
  Mitigation (not a full fix): `Orchestrator.finish_turn()`'s cooldown
  keeps busy `True` for `request_end_pause_seconds` after speech ends, so
  a self-heard tail is rejected by the existing busy-guard. This narrows
  the window but does not eliminate the risk (e.g. unusually long room
  reverb could still exceed the cooldown); true echo cancellation would
  be the complete fix, and is not attempted in v1.0.

  Task-10 (v1.1) layers a second mitigation on top, using task-09's mic
  sleep/wake primitive: `Orchestrator` now pauses `AudioInput` the moment
  a turn starts actually speaking (`on_response_token`'s first token) and
  resumes it after `finish_turn()`'s existing cooldown - the mic is not
  merely ignored during this window, it stops capturing at the device
  level, same as the user-triggered privacy sleep. This does not replace
  the busy-cooldown (still the fallback for anything the pause misses,
  e.g. a turn that produces no speech at all) and still is not full echo
  cancellation - room reverb after the cooldown/wake could still be
  picked up. Explicit human decision (2026-07-05, task-10): implement
  this now rather than defer, given task-09's primitive already existed
  and the implementation cost was low.

  Stale-buffer-replay fix (2026-07-10, verified live with a hardware-muted
  mic; see tasks/bug_reports/stale-audio-buffer-replay-after-mic-stall.md):
  the pause above used to take effect only when `stream.read()` returned,
  so a device that stops delivering frames (hardware mute, USB stall) left
  the loop blocked in `read()` with a stale buffer that replayed as a
  fresh utterance when frames resumed - the log signature is `listening ->
  thinking` within tens of milliseconds, impossible for fresh audio (the
  `still_extending` guard needs `request_end_pause_seconds` of buffered
  trailing silence first). Now entering pause/sleep actively stops the
  stream (interrupting a blocked read, same mechanism as shutdown) and
  sets a buffer-invalidation flag; the loop discards the buffer plus any
  read that straddled the pause boundary, and treats a read exception
  while paused as the interruption, not a device failure. Consequently
  `finish_turn()`'s cooldown no longer needs to mirror
  `request_end_pause_seconds`: it is a short grace period before capture
  resumes, `config.vad.resume_cooldown_seconds` (default 1.0 s).

  MME wake recovery (2026-07-11, see
  `tasks/bug_reports/microphone-wake-portaudio-restart-failure.md`): the
  affected Windows device rejected `start()` on an `InputStream` that had
  been stopped for sleep/pause. `run_microphone_loop()` now closes the
  paused stream context and creates a fresh stream through `StreamFactory`
  for every resume, including the automatic speech-pause path. The old
  stream is never restarted; buffer invalidation and pause-spanning read
  discard remain unchanged. Human verification confirmed repeated
  sleep/wake capture on the MME device without the PortAudio restart error.

  Privacy guard, redesigned after a human review caught two real bugs in
  the first version (which tracked a single `Orchestrator`-side
  `_mic_paused_by_us` boolean plus a single `AudioInput.is_awake` bit):
  (1) pressing the privacy hotkey while `Orchestrator`'s auto-pause was
  active could be misread as "wake" instead of the user's actual "sleep"
  request, since the hotkey callback decided which action to take from
  the same bit the auto-pause was also flipping; (2) `finish_turn()`
  could wake a mic the user had put to sleep independently (e.g. a
  clipboard turn submitted while asleep, then answered aloud). Fixed by
  moving this composition into `AudioInput` itself, which now tracks two
  independent flags ANDed into the actual capture state: the user's own
  requested state (`toggle_user_sleep()`, the only method that publishes
  `MicSleepToggled`/drives the privacy cues) and `Orchestrator`'s
  auto-pause (`auto_pause_for_speech()`/`auto_resume_after_speech()`,
  silent - not a user-visible privacy action, so it must not sound like
  one on every spoken response). `Orchestrator` now calls the auto-pause
  methods unconditionally around a turn's speech and no longer needs to
  reason about the user's state at all.

  The same review also caught a related hotkey race (two rapid presses
  could both read a stale pre-toggle state and schedule the same action
  twice instead of toggling twice): the decision now happens entirely
  inside `toggle_user_sleep()` on the event loop, never in the hotkey
  callback thread. All three fixes have regression tests confirmed to
  fail without the fix and pass with it.
- **Microphone device matrix post-mute finding (2026-07-18):** the earlier
  distorted-capture class reproduced through PortAudio MME on both a USB Yeti
  X and a Bluetooth TicPods ANC headset during task-v1.5.1-4's human-run
  matrix. Sequence in both cases: several clean chunks, hardware mute on the
  microphone for about 3 minutes, hardware unmute, wait for the device's ready
  signal, then immediate dictation. The first post-unmute wav was low quality
  (`utterance-007.wav` for USB, `utterance-003.wav` for Bluetooth); the next
  chunk recorded immediately afterward, without settings changes or another
  user action, was clean like the initial chunks. Initial waveform inspection
  found no clipping in either degraded wav, so this is not classified as
  amplitude saturation. Evidence is preserved locally under
  `manual_check_microphone_devices_out/20260718-214650-1-Microphone_Yeti_X/`
  and
  `manual_check_microphone_devices_out/20260718-215925-4-Headset_TicPods_ANC/`.
  The defect is tracked in
  `tasks/bug_reports/2026-07-18-microphone-post-mute-first-capture-degraded.md`.
  No capture-path change is made in v1.5.1 task 4; a fix requires a dedicated
  capture-path task.
- **Silero VAD full-buffer re-scan exceeds the capture loop's real-time
  budget at roughly a 35-40 s buffer (measured 2026-07-18, dev machine,
  CPU).** `get_speech_timestamps` cost scales linearly with buffer length:
  about 0.25 s for a 30 s buffer, 0.5 s at 60 s, 1.5 s at 180 s, against the
  loop's 0.3 s block budget. Before the silence-trim fix
  (`tasks/task-fix-mic-silence-buffer-vad-overload.md`), the capture buffer
  grew unboundedly during speech-free stretches because trimming only
  happened after a published utterance; a 3-minute silent stretch therefore
  pushed the loop several times slower than real time, PortAudio's input
  ring overflowed (the overflow flag was silently discarded), and the first
  post-silence capture was published from spliced, degraded audio. This is
  the identified root cause of the post-mute degraded-capture finding above:
  the hardware mute merely supplied the silence. The loop now bounds the
  buffer to the in-progress utterance plus a 1.0 s lead-in (or 1.0 s of
  tail during pure silence) and logs input overflows.
- **Graded Ollama `think` values `"low"`, `"medium"`, and `"high"` are all
  accepted alongside `false` (story-v1.3.1 task 1).** Human-run
  `python -m manual.manual_check_graded_reasoning` on 2026-07-13 against
  Ollama **0.31.2**, `gemma4:12b-it-qat`, `num_ctx: 65536`,
  `flash_attention: true`, `kv_cache_type: q8_0` (all other generation
  knobs unset) sent all four top-level `think` values — `false`, `"low"`,
  `"medium"`, `"high"` — across a short deterministic calculation prompt
  and a multi-step reasoning prompt (3 runs each per level) plus one
  reproducible 4-quadrant image prompt (1 run per level): 28/28 requests
  returned a `done` chunk with no transport error. With `think: false`, no
  `message.thinking` chunks appeared for any prompt (thinking char count
  0). With `"low"`/`"medium"`/`"high"`, `message.thinking` carried
  reasoning text and `message.content` held only the clean final answer in
  all 28 cases — no `<think>`/`<thinking>` markers or other reasoning
  leaked into `content` at any level. This confirms the isolation rule
  already established for boolean `think` extends unchanged to the graded
  string values.
  Token volume and `message.thinking` length were **not monotonic across
  low -> medium -> high** in this run (e.g. calculation prompt eval_count
  averaged ~487/~798/~551 for low/medium/high respectively — medium
  exceeded high). Per this task's own caution, three runs per level is not
  enough to claim a stable ordering; do not treat eval_count or thinking
  length as a monotonic proxy for reasoning quality without a larger,
  dedicated measurement.
  Anecdotal accuracy signal (small sample, not a benchmark): with
  `think: false` the calculation prompt (`47 * 63 - 129`, correct answer
  2832) was answered incorrectly in all 3 runs (2856, 2856, 2886), and the
  multi-step train prompt (correct answer 4) was wrong once (6); with
  `"low"`, `"medium"`, and `"high"`, both text prompts were answered
  correctly in all 9 runs each. The image prompt (four colored quadrants)
  was answered correctly at every level, including `off`.
- **Tool-calling reliability spike (story-v1.4.0 task 1) chose native
  `tools` as the default presentation strategy.** Human-run
  `python -m manual.manual_check_tool_calling` on 2026-07-14 against Ollama
  **0.32.0**, `gemma4:12b-it-qat`, over a fixed 6-scenario task set (a
  single typed-argument tool call in Russian and English, a no-tool-call
  false-positive check, a choice between two available tools, an
  adversarial ambiguous-arguments stress case designed to provoke
  malformed/extra arguments, and a two-step tool-result round trip), 3
  runs per scenario per strategy (18 first-hop requests per strategy, plus
  up to 3 second-hop requests per strategy for the two-step scenario):
  - **Native `tools` field: 1.00 correct-call rate, 0.00 false-positive
    rate, 1.00 argument schema validity rate (including under the
    adversarial ambiguous-arguments scenario), 0.00 format-error rate,
    1.00 two-step no-spurious-call rate. Zero transport errors** - Ollama
    0.32.0 accepted the `tools` field for this model/template exactly per
    documented behavior; no stop condition triggered.
  - **Prompt-based JSON contract: 0.87 correct-call rate, 0.00
    false-positive rate, 0.85 argument schema validity rate, 0.11
    format-error rate, 1.00 two-step no-spurious-call rate** (the last
    computed only over runs whose first hop actually produced a tool
    call). All schema-validity failures were concentrated in the
    adversarial ambiguous-arguments scenario: 2 of 3 runs omitted the
    required `units` argument, where native got city+units right in all 3
    runs of the same scenario. One run each of `tool_choice` and the
    two-step scenario's first hop returned an empty, unparseable response
    body under the prompt contract (`invalid JSON: Expecting value: line 1
    column 1 (char 0)`), with no equivalent native-strategy failure
    anywhere in this run. One anecdotal answer-quality artifact outside
    these metrics: prompt/`no_tool_needed`/run 3 substituted a stray
    non-Latin token mid-sentence into an otherwise-English answer ("a
    programming செயல் that calls itself...").
  - **Decision: native `tools` is the default tool-presentation strategy
    for story-v1.4.0** (task 3/4 wire it) - it strictly dominated the
    prompt-based contract on every measured axis in this run, with zero
    errors of any kind. Prompt-based declaration remains the documented
    fallback per the story's own architecture for templates/models that
    do not support native tools; it is not exercised as a production path
    until such a model is actually in use.
  - Caveats: 3 runs per scenario is a small sample (matches this task's
    own scope, following the graded-reasoning spike's precedent), so
    treat the exact rates as directional, not a tight confidence interval
    - the qualitative gap (native: zero errors across 21 requests; prompt:
    errors concentrated specifically under adversarial input) is the
    load-bearing finding, not the third decimal place. The very first
    request of the whole run paid a cold-start Ollama load cost (8.13 s
    vs ~0.6-0.8 s warm), consistent with the existing cold-start facts
    above, not a per-strategy latency difference - both strategies
    otherwise measured near-identical wall time (~0.6-0.8 s) per request,
    so latency was not a factor in the decision. This run's script
    tolerates the native `tool_calls[].function.arguments` field being
    either a dict or a JSON-encoded string, but the run's own output did
    not distinguish which shape Ollama 0.32.0 actually returned - task 3's
    real parser should confirm this directly against a live call rather
    than assume either shape.
- **Audio attachment format-gate (task-v1.6.0-1, verified 2026-07-19
  against the project's actual `.venv`: `soundfile 0.14.0`,
  `torchaudio 2.8.0+cpu`, no new package installed for the check).**
  MP3 decodes with the already-declared stack: libsndfile 1.1+ (bundled by
  `soundfile`) has a native MP3 decoder/encoder -
  `soundfile.available_formats()` lists `MP3`, and a synthetic tone
  encoded to MP3 with `sf.write(..., format="MP3")` round-tripped
  successfully through both `sf.read()` and `torchaudio.load()`
  (torchaudio's Windows backend is soundfile itself,
  `torchaudio.list_audio_backends() == ['soundfile']`). M4A/AAC does not:
  `MP4`/`M4A`/`AAC` are absent from `available_formats()`, and both
  `sf.read()` and `torchaudio.load()` raised `LibsndfileError: Format not
  recognised` against a real AAC-in-MP4 fixture
  (`audio/sample.m4a`, built once with PyAV as an incidental
  authoring-machine tool, not a project dependency). Decoding M4A would
  need either PyAV (bundles a full static FFmpeg build, a large new
  runtime dependency) or `pydub` plus an external `ffmpeg` executable
  (its own Windows install/PATH story) - both hit
  task-v1.6.0-1's stop condition. Decision: MP3 is supported for v1.6.0
  file attachments with no new dependency; M4A is explicitly deferred,
  and task-v1.6.0-5 is blocked from implementing M4A decode until a human
  decides to accept one of those dependencies. Full policy (formats,
  numeric limits, chunking/truncation/rejection rules) is in
  `tasks/attachment-policy-v1.6.0.md`; proof is
  `tests/test_audio_decoder_formats.py`.

## Verified experiment (2026-09-03): short Gemma 4 audio is request-shape-sensitive

The earlier single-clip investigation incorrectly promoted a request-shape
correlation to a universal "audio attention suppressor" and recommended a
two-pass design before controlling the model or testing independent clips.
The corrected human-run experiment is recorded in
`2026-09-01-request-shape-suppresses-audio-attention.md`; its harness is
`manual_check_audio_request_shape.py`.

- Ollama 0.33.3 ran 126 deterministic cells: three explicitly named and
  digest-recorded models, six independent WAV files, and seven request shapes.
  Five WAVs had human-supported reference text; the sixth was diagnostic only.
  Every trial retained the sanitized request and raw response. The schema-v2
  record proves `options.num_gpu=99` in every payload and records the same
  effective value for each model.
- Clip duration/identity dominated the result. Across the six audio-bearing
  shapes, the two 1.1/1.3 s clips produced an exact or <=0.10 WER transcript in
  6/36 cells. The three scored 4.8/6.8/9.5 s clips did so in 50/54 cells. An
  unscored 12.5 s clip produced clearly audio-derived content in all
  18/18 audio-bearing cells, including system-plus-tool shapes; its three
  no-media controls refused instead.
- Neither a system message nor a tool declaration is an independently
  sufficient universal suppressor. Adding one no-op tool to the bare shape
  degraded 2/15 scored model/clip pairs and changed no pass/fail result in the
  other 13. Adding the same tool to the configured-system shape degraded 0/15,
  improved 3/15, and left 12 unchanged. Empty, short, and configured system
  messages likewise helped some short model/clip pairs and hurt others while
  long clips generally remained decodable.
- Model identity matters. The bare transcription shape was usable on 5/5
  scored clips for `gemma4:12b-it-q4_K_M`, but only 3/5 for
  `gemma4:12b-it-q8_0` and `gemma4-12b-jarvis-free-mm:latest`; both short clips
  failed for the latter two. `/api/show` confirmed that the custom model is
  Q8_0 and carries a baked English system prompt, while the two stock model
  records have no baked system prompt. This records correlation, not a causal
  attribution to quantization or the baked prompt.
- The 15 scored no-media controls produced 0 exact or <=0.10 WER matches and
  refused the absent recording. This makes the successful long-clip outputs
  evidence of audio decoding rather than text-only guessing.
- The prior 2026-09-02 run used the same fixtures and model digests, but did
  not explicitly set `num_gpu`; its custom model alone declared `num_gpu 99`
  in its Modelfile. Its 0.33.2 server and uncontrolled GPU placement make it a
  legacy record, not the primary comparison. It differs from the controlled
  rerun in 27/126 raw response strings, but the concurrent server upgrade and
  one trial per cell prohibit attributing those differences to GPU layers or
  estimating repeat variance.
- No internal "attention" mechanism was measured. The supported description
  is short-clip fragility with model/clip/request-shape interactions. The bare
  transcription pass is not reliable across the three tested models, so the
  previous two-pass recommendation is withdrawn. No production architecture
  change follows from this experiment.
- Repetitions of one clip do not substitute for independent fixtures. Future
  audio claims must record model digest/template/system/options, retain raw
  outputs, use task-valid scoring, and separate repeat variance from variation
  across clips. The effective model must be recorded because `config.ui.toml`
  can override `[backend].model` from `config.toml`.

## Verified experiment (2026-11-25): Silero v5_6_ru intonation markers

Human-run, one listener, `manual/manual_check_silero_v5_question_intonation.py`
(rounds 1-3, model `v5_6_ru`, voices xenia, eugene, baya, aidar). The record and
the decisions are in `tasks/done/story-silero-v5-emphasis-markers.md`.

- The marker `*word*` (announced for the question model of Silero v5, which the
  announcement ties to `v5_4_ru`) works on `v5_6_ru` in questions and in
  statements. Two marked single words in a question ("a meaningful word + the
  last word") sound most natural, but only when the first word is the natural
  focus; one marked word sounds correct but stiff. In a statement one marked
  word only: two make it sound like a question.
- An unpaired marker or one pair around two words gives a sharp rise, a smooth
  fall and no emphasis. xenia and eugene carry the emphasis best, baya is
  acceptable, aidar is the weakest.
- Live check through the MCP `speak` path (2026-11-26, same listener, `v5_*_ru`
  with `emphasis` on): the two-marker question pattern was clearly audible
  against an unmarked control. One marked word in a statement was barely
  audible in every variant tried (a time adverb, the verb, a particle added,
  contrastive "not X but *Y*" pairs); kept as is by the owner decision. Treat
  statement markers as a weak hint, not a reliable emphasis tool.
- Not tested: wh- and alternative questions as a pair pattern, exclamations,
  several sentences per call, the interaction with `put_accent`/`put_yo`, a
  literal `**bold**`, and whether `*` is silent on `v3_1_ru`.

## Open questions (unverified - do not assume an answer)

- **Resolved (v1.2.5 human follow-up): prefer q8_0 KV cache for large
  contexts.** Comparisons across Gemma4 and gpt-oss found no task-detectable
  accuracy loss and a 10-20% speed improvement over f16.
- **Resolved (task-07, human decision): history is text-only in v1.0.**
  Media (audio, screenshot) is attached only to the current turn's
  message; conversation history carries text only, never resent media.
  This sidesteps the previously-open questions below entirely (never
  verified whether `gemma4:12b-it-qat` attends to media on a non-final
  message; no prefill-growth risk from accumulated screenshots in
  history). Deliberately designed to extend later: main.py's
  `ConversationHistory`/`Turn` already carry a `media_b64` field that
  v1.0 code simply never populates, so a future release can start
  resending media in history without restructuring the abstraction -
  only the retention policy and the non-final-message-media question
  (still genuinely unverified against live Ollama) would need
  resolving then.
- **OCR of dense screenshots confabulates.** Verified live: a 4K IDE
  screenshot produced fluent, structurally correct, factually invented
  text (not the real file contents). Usage pattern must be targeted
  questions about screen regions, not bulk extraction. Region
  highlighting is the v2.x roadmap answer (see Roadmap after v1.0).

## Architecture v1.0

Background process, no GUI. Hotkeys + sound cues only. Python 3.11, asyncio.

Modules (each an event-bus participant; no direct module-to-module calls):

- `bus.py` — asyncio event bus (pub/sub). The extension point for everything
  later (emotion side-channel, Discord bridge, etc.). Keep it trivial.
  Handlers must return quickly (enqueue onto the module's own queue and
  return); publish() awaits all handlers, so inline heavy work in a handler
  would serialize the streaming pipeline.
- `config.py` — settings home: model name, hotkeys, VAD/TTS parameters;
  loaded once at startup.
- `backend.py` — Ollama adapter: streaming `/api/chat`, media via `images`,
  latency metrics on every call. Thin interface so the backend can be swapped
  (llama-server / LiteRT-LM) with one config line. Uses an explicit,
  generous read timeout (`config.backend.read_timeout_seconds`, default
  120 s) rather than httpx's own ~5 s default, which is too short for a
  genuinely cold Ollama start (see Verified facts). `chat()` always
  publishes `ResponseComplete` once its stream ends, even if the stream
  never sent a `done: true` chunk (zeroed `LatencyMetrics` in that case,
  plus a logged warning) — `Orchestrator.finish_turn()` (main.py) only
  clears the busy flag off the back of that event, so a stream that
  silently ended without `done: true` would otherwise wedge the process
  busy forever (v1.2.3, see
  `tasks/done/story-v1.2.3-task-1-backend-stream-completion.md`).
  `BackendSettings` also carries optional model-load knobs
  `flash_attention` and `kv_cache_type`, sent with every request. Per-request
  generation options (`temperature`, `top_p`, `top_k`, `min_p`,
  `repeat_penalty`, `repeat_last_n`, `seed`, `num_predict`, `stop`,
  `draft_num_predict`) are `GenerationOptions`, chosen per request kind from
  `[generation]` profiles and passed into every `build_payload/iter_chat/chat`
  call (see "Architecture: generation profiles"); unset options are omitted
  so the current runtime contract stays unchanged unless a config file
  explicitly sets them. The one exception is `num_predict`, which defaults
  to 16384 so no request is unbounded (2026-09-26, see "Architecture:
  generation length cap and truncated turns").
- `audio_utils.py` — shared wav-encoding helper. No project-module
  dependencies, used by both `audio_in.py` and `tts.py` so neither input
  nor output depends on the other for it.
- `language_segments.py` — pure Russian/English charset segmenter. This is not
  general language detection: it deliberately covers the v1.2.8 pair with
  non-overlapping primary alphabets. `CharsetLanguageStream` is incremental for
  streamed tokens; `segment_by_charset()` is the one-shot helper for manual
  checks and tests. Neutral characters (digits, punctuation, whitespace) attach
  to the nearest language run so code identifiers, `HTTP/2`, `WebSocket`, and
  slash-separated English examples stay usable for TTS routing.
- `audio_in.py` — microphone capture + silero-vad; end-of-utterance detection;
  chunks <= 30 s; publishes wav chunks to the bus. `AudioInput.stop()` is the
  cooperative shutdown path for the microphone loop: it sets the loop's stop
  flag, wakes any sleep wait, and stops the active sounddevice stream so a
  blocking `stream.read()` running inside `asyncio.to_thread()` can return
  before `run_until_shutdown()` awaits all background tasks. Do not replace
  this with a teardown timeout that leaves background tasks alive.
  Since task-v1.5.1-1, `stop()` is terminal: it waits unconditionally
  until the loop (and its blocking read worker) has actually exited, so
  after `stop()` returns the microphone code can submit no further
  executor job, and a loop started after `stop()` exits immediately
  without opening a stream (the loop no longer resets the stop flag on
  entry). There is deliberately no timeout: `stream.stop()` interrupting
  a blocked read is verified device behavior (stale-buffer-replay fix);
  a driver whose read never returns even then would need its own
  explicit degraded-shutdown design, not a silent WARN-and-continue.
  Related process-lifecycle fact (verified 2026-07-18 against pywebview
  6.2.1 source): `webview.start(func)` runs `func` in a plain thread it
  never joins and can return before that thread is even scheduled, so
  `run_with_status_console()` owns the engine lifetime through a
  `concurrent.futures.Future` completed by the engine callback (result
  or exception) and blocks on it after `webview.start()` returns -
  otherwise interpreter shutdown races the engine teardown and in-flight
  `asyncio.to_thread()` submissions raise; an engine exception now
  propagates to the caller instead of dying in the unjoined thread (see
  `tasks/bug_reports/2026-07-17-shutdown-microphone-executor-race.md`).
- `tts.py` - common TTS contracts, response buffering, language routing,
  ordered playback, and health events. Silero remains the compatible
  default when no explicit bilingual routing table is configured; configured
  routes may select Silero or Piper independently for each supported language.
  `TtsOutput` owns sentence buffering and ordered playback orchestration;
  synthesis sits behind the `TtsEngine` protocol - the constructor's only
  synthesis seam (the earlier parallel `synthesize=` callable seam was
  removed in the 2026-07-09 entropy review). The protocol is
  `synthesize(text, language="ru") -> bytes` (wav-encoded; the wav header
  carries the sample rate, so playback needs no side channel - the
  earlier `SynthesisResult` wrapper duplicated the header's sample rate
  and was dropped). `language` is a routing hint, not a fixed engine mapping;
  `tts_silero.py` owns `SileroEngine`, lazy Silero loading, and the legacy
  Russian normalization/transliteration applied only when the configured
  model language is `ru`. `tts_piper.py` owns `PiperEngine` (v1.2.9 task 2,
  generalized in v1.2.15), the production adapter for local Piper `.onnx`
  voices: it imports `piper-tts` lazily and uses Piper's chunk API to write a
  complete wav header itself. Model/config path resolution and voice loading
  happen on first synthesis, not during app construction. v1.2.9 task 3 wires
  configured
  language routes through `BilingualTtsEngine`: `tts_factory.py` is the
  composition layer, and `build_tts_engine()` preserves
  the existing Silero-only default when only the built-in `ru -> silero`
  route is present, and otherwise composes one child engine per configured
  language (`ru`/`en`) with clear failure for unsupported language hints.
  A non-default routing table must cover both `ru` and `en` (charset
  segmentation emits both regardless of configuration). Since v1.2.15 each
  route is a typed Silero/Piper settings object: config shape, required fields,
  types, unknown parameters, and general sanity are validated at startup;
  model identifiers are not project-allowlisted. Model files and concrete
  engine/model/parameter compatibility are checked by lazy loading on first
  synthesis. A synthesis failure at runtime is logged
  and its unit skipped: `OrderedPlayback` requires every index to arrive,
  so submitting `None` for the failed index is what keeps one bad sentence
  from silently stalling all later speech in the session. The
  Silero-specific model loading, Russian number normalization, Latin
  transliteration, and `apply_tts` call live in `SileroEngine`. Since the
  v1.2.8 pivot, `TtsOutput` streams tokens through `SpeechUnitBuffer`
  (under `[tts].language_mode = "dynamic"`, the default - see "Architecture:
  TTS language mode" for the single-language modes):
  charset language segmentation happens BEFORE sentence buffering
  (`CharsetLanguageStream`, incremental), so language routing no longer
  depends on the model emitting XML-like control tags. A language switch is an
  additional flush boundary alongside sentence boundaries, and a short
  connective remainder at a switch (<= 3 word chars, no sentence punctuation -
  e.g. the Russian "и" between two English words) is carried into the following
  segment instead of becoming a standalone synthesis call - but ONLY while
  every configured route uses one engine (the Silero-only default, whose
  transliteration voices either language). With distinct per-language engines
  the carry is disabled: verified live in the v1.2.9 task-4 handoff, a
  carried Russian "Для" reached Piper, which has no Cyrillic phonemes and
  spelled it out letter by letter ("Missing phoneme from id map" warnings).
  The segment language reaches `TtsEngine.synthesize()` as the routing hint
  (ignored by the default Silero runtime).
  Production route verified live (2026-07-10, v1.2.9 task-4 handoff via
  `manual/manual_check_bilingual_tts_production.py`, which exercises the
  real load_settings -> build_tts_engine -> TtsOutput wiring and prints the
  engine per synthesized unit): `ru -> silero v3_1_ru (baya)`,
  `en -> piper .local-models/piper/en_US-ryan-low/en_US-ryan-low.onnx`,
  with correct ordering and no cross-language units.
  Sentence-level streaming is mandatory: buffer LLM tokens to sentence
  boundary -> synthesize -> play, while generation continues. Target end-to-end response start:
  within ~3 s of audio_in.py publishing the finished utterance (i.e. after VAD's
  request_end_pause_seconds confirm-delay - not from the literal instant
  speech physically stopped), covering audio prefill + first-sentence
  generation + TTS synthesis of that sentence. `request_end_pause_seconds`
  (`config.vad`) is a separate, tunable cost paid before this window
  starts: 2.0 s is a deliberately conservative value for the development
  stage; production is expected to tighten it to ~1.0-1.5 s once
  request-boundary behavior is validated (see task-04's audio_in.py).
  The final default-playback TTS unit gets a 1.0 s silent WAV post-roll before
  reaching `sounddevice.play()`: human testing across Silero and Piper heard
  final phrase endings clipped, and padding the last unit keeps the output
  device alive long enough to drain the audible tail without adding gaps
  between streamed sentences. Which unit is final is decided at play time
  ("no later unit scheduled yet"), not at synthesis time against an index
  recorded by `ResponseComplete`: the completion event can arrive after the
  last sentence (flushed mid-stream by a trailing ". ") has already finished
  synthesizing, so the synthesis-time check lost that race and the clipping
  returned intermittently (observed live). The play-time rule always holds
  for the true final unit; a mid-stream unit can also match during slow
  generation, where the extra tail is masked by waiting for the next
  sentence anyway.
  Loading the Silero TTS model requires network on first use (like
  `ollama pull` for the backend model) - a one-time setup step via
  `setup_tts_model.py`, run once before the offline runtime starts; not
  part of runtime behavior. `tts_silero.py` checks the local cache
  explicitly and raises a clear error instead of silently reaching for
  the network if the one-time setup hasn't been run. `transliterate_latin()`
  converts Latin-script text to a crude phonetic Cyrillic approximation
  before synthesis, since Silero's symbol set has no Latin characters at
  all (see Verified facts) - applied after `normalize_numbers()`.
- `speech_markup.py` — experimental pure scanner for Jarvis's small SSML-inspired speech
  markup subset. It accepts plain text as default Russian, optional `<speak>`,
  and `<lang xml:lang="ru|en">` routing tags (including common region variants
  normalized to `ru`/`en`). Rewritten in the 2026-07-09 entropy review from
  an `html.parser` subclass (which silently swallowed ANY tag-like text -
  "List<String>", "<div>" - a real content-loss risk for code answers) to a
  dedicated scanner that treats exactly the four known control tokens as
  markup and preserves everything else as literal spoken text.
  `SpeechMarkupStream` is incremental (feed()/close(), holds language state
  and unterminated-tag tails across chunks) so the TTS buffering integration
  can parse markup BEFORE sentence buffering during token streaming, using a
  closing `</lang>` as an extra flush boundary - see
  `tasks/story-v1.2.8-task-2-tts-buffering-integration.md` for that
  recorded design decision. It is no longer used by the runtime TTS path after
  the charset-segmentation pivot, but stays in the repo with tests as a
  preserved experiment and possible future repair/interop helper.
  `parse_speech_markup()` is the one-shot wrapper
  (cleans whitespace, merges adjacent same-language segments, smooths
  punctuation-only fragments, soft-drops malformed control tags without
  speaking them). Malformed known control fragments, missing language
  attributes, unsupported language codes, and unmatched `</lang>` closers
  log warnings through standard `logging`; `app.py` configures logging at
  startup, so those warnings reach stderr and, since v1.6.4, the rotating
  file log. This is not full SSML compatibility.
- `speech_emphasis.py` - pure per-sentence policy for Silero v5 intonation
  markers (`*word*`): `normalize_emphasis` keeps at most two markers in a
  question (the first and the last) and one in a statement; a marker is one
  word with a letter or a digit, so `**bold**`, `*two words*` and unpaired
  asterisks lose their asterisks; `strip_emphasis` removes every `*`;
  `strip_stress_marks` removes the `+` stress marks a Silero `ru` route alone
  uses (see "Architecture: project pronunciation"). Engine
  boundary: `SileroEngine` applies `normalize_emphasis` only when the route has
  `emphasis = true` (default off) and `strip_emphasis` otherwise, after the ru
  route's number and Latin conversion; `PiperEngine` always strips. Provenance: only the MCP
  caller's `spoken_text` is trusted (`TextReply.emphasis_trusted`, set by
  `VoiceGuideService` for `SpeechOrigin.CALLER`); `ReplayPlayer` and
  `TtsOutput.on_token` strip every other text before it reaches an engine, so a
  new producer through `TextReply` or `ResponseToken` is safe by default. Known
  limits: journal replay voices a caller's text without markers; in dynamic
  language mode a Latin run splits the sentence, each part is normalized and
  voiced on its own, so a marker at the switch loses its asterisks and the
  Russian part before the Latin run stops being a question (verified with
  `SpeechUnitBuffer`: "Ты *читал* про *Python*?" becomes "Ты *читал* про *" and
  "Python*?"); the two-marker question pattern holds for an all-Cyrillic
  sentence. Story: `tasks/done/story-silero-v5-emphasis-markers.md`.
- `capture.py` — mss screenshots; hotkey-triggered; modes: full screen and
  region select; publishes png to the bus for inclusion in the next request.
- `sound_cues.py` — synthesizes placeholder cue tones (pure math, offline,
  no assets committed) if `config.sound_cues`' paths don't already exist,
  and plays them; fire-and-forget so a cue never adds latency to the
  request it signals about.
- `main.py` — wiring + system prompt (since v1.2.12 the prompt text lives
  in config.py's PromptSettings, `[prompts]` section). System prompt must
  enforce SHORT
  conversational answers (latency ∝ answer length), Russian by default, and
  plain speakable text. It tells the model not to use Markdown unless asked and
  not to add language markup; English terms, API names, identifiers, short
  English phrases, and quotes can appear as ordinary text where useful.
  Conversation history is text-only in v1.0 (see Open questions); media is
  attached only to the current turn. Assistant history stores the plain
  accumulated `ResponseToken` text. Warms Ollama up with a throwaway
  request before subscribing anything to the bus, so the response isn't
  spoken or recorded. Native global hotkeys do not require Administrator
  elevation (see Verified facts).
  `Orchestrator.finish_turn()`'s cooldown (`config.vad.
  resume_cooldown_seconds` after speech ends, default 1.0 s; historically
  `request_end_pause_seconds` until the 2026-07-10 stale-buffer-replay fix
  made the mic pause deterministic - see Verified facts) is a short grace
  period before capture resumes - not a substitute for real echo
  cancellation, which is still not attempted.

## Architecture v1.1 (controlled input)

See [tasks/done/story-v1.1-controlled-input.md](tasks/done/story-v1.1-controlled-input.md).
Task-08 landed first:

- `clipboard_input.py` — reads clipboard text via `pyperclip` (not
  Tkinter: reusing Tkinter here would repeat the thread-safety hazard
  already caught live in capture.py's region-select overlay, see
  `tasks/bug_reports/capture-region-select-tkinter-thread-safety.md`) and
  builds a `ClipboardSubmitted` event. No hotkey-listening code lives
  here yet - the real global hotkey is task-10's job (see the story
  card's task split). `config.clipboard.max_chars` (default 20000
  characters, ~5000 tokens at a rough 4 chars/token estimate) caps
  clipboard length; text over the cap is truncated with a visible
  in-band marker, never silently cut or rejected - an accidental huge
  paste (e.g. a log file) is a real risk to local-context latency, and a
  silent cut would let the model reason from an incomplete document
  without anyone knowing.
- `main.py`'s `Orchestrator` gained a shared `_start_turn()` path used by
  both audio (`on_utterance`) and clipboard (`on_clipboard`) turns,
  instead of a second parallel implementation. Clipboard turns record the
  *real* submitted text in `ConversationHistory` (the first non-
  placeholder user text in v1.0/v1.1) and never attach the pending
  screenshot from `capture.py` - a screenshot taken "for" a voice
  question should not silently attach to an unrelated pasted-code
  question that happens to arrive first (see the story's Open decisions).
- `config.sound_cues` gained `clipboard` (clean submission) and
  `input_error` (truncated or empty clipboard - distinct from the
  existing generic `error`, which covers backend/TTS failures) fields.
  The real `SoundCuePlayer`/`ensure_generated()` don't reference these
  yet and `config.example.toml` doesn't list them - that wiring is
  task-10's job.

Task-09 landed second:

- `AudioInput` gained `sleep()`/`wake()` (backed by an internal
  `asyncio.Event`) and a `stream_factory` constructor seam (defaults to
  the real `sd.InputStream`, injectable for tests) - no hotkey-listening
  code lives here either, matching task-08's pattern; the real global
  hotkey binding is task-10's job. (Superseded by task-10's review: see
  below - `sleep()`/`wake()` were replaced by `toggle_user_sleep()` plus
  the separate `auto_pause_for_speech()`/`auto_resume_after_speech()`
  pair, since a single awake bit could not represent the user's privacy
  intent and the internal echo-mitigation pause independently.)
- The original task-09 implementation reused the *same* `sd.InputStream`
  across sleep/wake cycles via `.stop()`/`.start()`. That behavior is
  superseded by the MME wake-recovery fix: `run_microphone_loop()` now closes
  the paused stream context and creates a fresh stream through
  `StreamFactory` on each resume, while still blocking on
  `self._awake.wait()` instead of busy-polling.
- The accumulated capture buffer is dropped on the sleep transition.
  Without this, audio captured but not yet confirmed as a complete
  utterance when sleep is triggered could still be sitting in the
  buffer when new audio arrives after wake, and the VAD/merge pipeline
  could stitch the two together into one utterance spanning a real gap
  where nothing was actually being captured. Consequence: any
  unconfirmed audio in the buffer at the moment sleep triggers is
  discarded, not published - sleep is a privacy pause, not a "flush
  first" action. Verified via a fixture test (speech, sleep before
  confirmation, wake, different speech) that the reset is what prevents
  the two from merging (test fails without the reset, passes with it).
- `config.hotkeys` gained `mic_sleep_toggle` (default `ctrl+alt+m`) and
  `config.sound_cues` gained `mic_sleep`/`mic_wake` fields. As with
  task-08's new sound cue fields, nothing wires these to the real
  hotkey listener or `SoundCuePlayer` yet, and `config.example.toml`
  doesn't list them - task-10's job.

Task-10 landed third, wiring task-08/task-09 end to end:

- `clipboard_input.py` gained `run_hotkey_listener()`, binding the new
  `hotkeys.clipboard_submit` (default `ctrl+alt+v`) - mirrors
  `capture.py`'s listener shape (config-driven binding, injectable
  provider/`read_clipboard`). This listener now uses `HotkeyProvider`;
  `keyboard_module` describes the historical v1.1 test seam.
- `audio_in.py` gained `run_hotkey_listener()` for `hotkeys.
  mic_sleep_toggle`, calling `AudioInput.toggle_user_sleep()` on every
  press, and a `MicSleepToggled(is_awake: bool)` bus event that method
  publishes (only that method - see the Verified facts entry above for
  why the internal auto-pause deliberately does not). `main.py`'s
  `wire()` subscribes to it and plays `mic_sleep`/`mic_wake` - the same
  "input module publishes, main.py decides what to do about it" split
  already used for every other cue, so `audio_in.py` still has no
  dependency on `SoundCuePlayer`.
- `main.py`'s `wire()` now also subscribes `ClipboardSubmitted ->
  orchestrator.on_clipboard` (task-08 built the handler but never
  wired it) and the new `MicSleepToggled` handler. `run()` starts both
  new hotkey listeners as background tasks alongside the existing
  audio/capture ones, cancelled/awaited on shutdown the same way.
- `sound_cues.py` gained tone generators and `_paths`/`_GENERATORS`
  entries for `clipboard`/`input_error`/`mic_sleep`/`mic_wake` - these
  config fields existed since task-08/task-09 but `SoundCuePlayer`/
  `ensure_generated()` never referenced them, so `sound_cues.play(...)`
  for any of them was silently a no-op (logged a warning) until now.
- `config.example.toml` gained entries for every new v1.1 field
  (`hotkeys.clipboard_submit`, `hotkeys.mic_sleep_toggle`,
  `clipboard.max_chars`, the four new `sound_cues` paths).
- System prompt left unchanged: pasted clipboard text arrives as an
  ordinary user message (task-08's `on_clipboard()` already sends the
  real text, not a placeholder), so the model does not need to be told
  the input came from the clipboard rather than speech to answer it
  well - there is nothing input-modality-specific for it to react to.

Human manual-testing review of task-10 found two more issues, both fixed:

- **No logging was configured anywhere in the process** (verified: a
  grep for `basicConfig`/`setLevel` across every module found nothing).
  Every existing `logger.info(...)` call project-wide (e.g. the busy-
  guard "ignoring ..." messages) was silently dropped - Python's logging
  module only auto-prints WARNING+ without configuration. This is what
  made the `input_error` cue issue below hard to diagnose from the
  console. Fixed: `run()` now calls `logging.basicConfig(level=INFO,
  format="%(asctime)s %(levelname)s %(name)s: %(message)s")` at
  startup, and `SoundCuePlayer.play()`/`_on_mic_sleep_toggled()` now log
  an INFO line naming the cue/state so cue-related activity is visible
  with a timestamp, as requested during review. *Superseded by v1.6.4:*
  the bare `basicConfig()` became
  `core/log_config.py::configure_logging()`, which keeps this stream
  handler and adds the rotating file sink. The reasoning above still
  holds - v1.6.4 only extends it from "visible in a terminal" to
  "recoverable after the fact".
- **The `input_error` cue was not reliably audible.** Its original tone
  (a single 240 Hz, 0.1 s blip) was quieter/shorter than every other
  v1.1 cue (all multi-segment). Fixed: redesigned as two same-pitch
  blips separated by a silent gap (`sound_cues.py::_cue_input_error()`),
  clearly longer and rhythmically distinct from the generic two-tone
  *falling* `error` cue. Since `ensure_generated()` only creates a cue
  file if it does not already exist, anyone who already ran task-10's
  build must delete their stale `sounds/input_error.wav` for the new
  tone to take effect on next launch.

## Architecture v1.2 (thinking mode)

**Superseded by Architecture v1.3.1 (graded reasoning mode) below.** Kept
as history of the original boolean design; `ThinkingModeState`,
`ThinkingModeToggled`, and `thinking_enabled` no longer exist in the
codebase - do not use this section as a current API reference.

See [tasks/done/story-thinking-mode.md](tasks/done/story-thinking-mode.md). Built on
the day-0 spike recorded in this file's Verified facts (top-level `think`
param; `message.thinking` isolated from `message.content`). Task-11 landed
the backend contract, task-12 the runtime state/hotkey, task-13 the final
`main.py` wiring:

- Default mode is **off**. Thinking mode is an explicit, user-controlled
  tool for occasional harder questions, not a new default answer style -
  the spike measured substantially more generated tokens with thinking
  enabled (media eval_count 161 vs 10; text 163 vs 13), and Jarvis's voice
  UX depends on short latency.
- `config.hotkeys.thinking_toggle` (default `ctrl+alt+t`) toggles the
  mode. `config.sound_cues.thinking_on`/`thinking_off` are the distinct
  feedback tones (`sound_cues.py::_cue_thinking_on()`/
  `_cue_thinking_off()`) - not to be confused with the existing
  `sound_cues.thinking` field, which is the unrelated per-turn "request in
  flight" cue played on every turn regardless of this mode.
- State owner: `thinking_mode.py`'s `ThinkingModeState`, holding a single
  `is_enabled` bit and publishing `ThinkingModeToggled` on
  `toggle()`. Mirrors `audio_in.py`'s `AudioInput.toggle_user_sleep()`
  race-avoidance shape - `toggle()` reads and flips state with no `await`
  in between, so two rapid hotkey presses (scheduled via
  `run_coroutine_threadsafe` from the hotkey provider's own thread) can
  never both observe the same stale value and schedule the same
  transition twice instead of toggling twice.
- `main.py`'s `Orchestrator._start_turn()` is the sole consumer: it reads
  `ThinkingModeState.is_enabled` synchronously (no `await` before the
  value reaches `OllamaBackend.chat()`'s argument list) at the start of
  each accepted turn and passes it as `thinking_enabled`. This is
  deliberately **sampled at turn start, not the live stream** - a hotkey
  press during an in-flight response affects only the next accepted turn.
  Changing a live Ollama stream mid-response was explicitly out of scope
  (cancellation/partial-output questions unrelated to this feature).
- Exact backend parameter: `OllamaBackend.build_payload()`/`chat()` accept
  `thinking_enabled: bool`, setting the top-level `think` field verified
  by the spike.
- **Hard reasoning-token isolation rule**: `message.thinking` is never
  read by `backend.py`'s stream loop - only `message.content` becomes a
  `ResponseToken`. This is enforced at the same point regardless of
  `thinking_enabled`, so there is no separate code path that could leak
  a reasoning chunk into `ResponseToken`, history, or TTS. A regression
  test (`tests/test_main.py::
  test_thinking_chunks_never_reach_tts_through_real_bus_wiring`) exercises
  this through the real bus/`wire()` wiring, not just `backend.py` in
  isolation.
- `wire()` subscribes `ThinkingModeToggled`, plays the on/off cue, and
  logs "Thinking mode enabled"/"disabled" at INFO level - the same
  publish-then-main-decides split used for every other cue-driving event
  (`MicSleepToggled`, etc.).
- Reasoning traces are not displayed, logged, or otherwise exposed
  anywhere in this story - out of scope by design (see the story card's
  Open decisions). A later GUI/debug-console feature would need its own
  story for the privacy/logging/transcript implications.
- **Manual end-to-end verification (2026-07-06, human-run against a live
  Ollama endpoint): passed.** Hotkey toggled thinking mode globally,
  `thinking_on`/`thinking_off` cues were audible and distinct, the
  console logged "Thinking mode enabled"/"disabled" on each toggle, and
  reasoning was confirmed to never reach the spoken answer with thinking
  on (voice, clipboard/text, and screenshot input) - the human explicitly
  confirmed "поток рассуждения в голосовой ответ не лезет, тут всё ок."
  The process stayed offline aside from the local Ollama endpoint.
  One unrelated anomaly was observed during the same session (an extra,
  unprompted turn on the same topic) and is tracked separately - see
  [tasks/bug_reports/thinking-mode-mic-window-before-autopause.md](tasks/bug_reports/thinking-mode-mic-window-before-autopause.md).
  It is not a regression in the reasoning-token isolation guarantee above;
  it concerns `audio_in.py`'s pre-existing, already-documented lack of
  full echo cancellation (see this file's other Verified facts entry on
  that topic), which thinking mode measurably widens the risk window for
  but does not itself cause.

## Architecture v1.3 (Status Console UI)

See [tasks/done/story-status-console-ui.md](tasks/done/story-status-console-ui.md).
Task-ui-01 landed first, defining the backend-to-UI contract before any
screen is built:

- `ui_contract.py` — pure data module (enums + frozen dataclasses), no bus
  wiring, no GUI framework dependency: `RuntimeState` (six states, including
  `WARMING` as a runtime activation state, not a privacy/cloud indicator),
  `ModuleId`/`HealthStatus`/`ModuleHealth` for the five module chips
  (backend, microphone, TTS, memory, vision), `EventLevel`/`SystemEvent` for
  the system events panel, and `VisibilityMode`/`DataLocality` as two
  independent axes (system visibility vs. where inference runs - v1.0 only
  ever reports `DataLocality.LOCAL`).
- No new bus events are published yet. `tasks/done/task-ui-01-state-and-
  event-contract.md` maps existing events (`ResponseToken`,
  `ResponseComplete`, `MicSleepToggled`, `ThinkingModeToggled`,
  `ScreenshotCaptured`, `ClipboardSubmitted`) onto this contract and lists
  the events that do not exist yet and are required by later task cards
  (turn-lifecycle event for `THINKING`/`LISTENING`, a warm-up event for
  `WARMING`, a structured error event, and hardware/model availability
  signals for microphone/TTS/backend/vision) - none of it implemented here,
  to keep this task card scoped to the contract itself.

Task-ui-02 landed second: the desktop shell itself, still with no live bus
wiring.

- **GUI framework decision (human, this task's stop condition):**
  `pywebview` over a local HTML/CSS/JS front-end, not a native widget
  toolkit. Windows backend is WebView2 (pre-installed on Windows 11); a
  future Linux backend would be QtWebEngine via PySide6 - a `pywebview`
  GUI-backend argument, not a UI rewrite. Chosen because it lets the
  existing `.planning/UI/mock-ups/jarvis_status_console_v1.html` visual
  language become the real UI with minimal rewrite while keeping every
  asset local. The UI stays a thin client over engine state delivered
  through `pywebview`'s own in-process `evaluate_js` bridge; a networked
  WebSocket transport is deferred to whichever later task needs cross-
  device delivery (task-ui-06's touchstrip, if it runs on a separate
  device) - `bus.py` itself is unaffected either way.
- `status_console_ui/` — the front-end: `index.html` (production shell:
  orb, five module chips, data-locality badge, disabled placeholders for
  the Think toggle/reset button/system-events panel that task-ui-04/03
  wire for real), `style.css` (system font stack only - Segoe UI/Consolas,
  no Google Fonts/CDN/bundled font files - and the responsive rule below
  720px width), `app.js` (pure DOM-update functions keyed to
  `ui_contract.py`'s JSON shapes: `applyRuntimeState`/`applyModuleHealth`/
  `applyDataLocality`/`applyModelLabel`). `demo.html`/`demo.js` are a
  dev-only QA harness (buttons exercising every state/health/locality
  value against the same markup) - not part of the production surface,
  reused by task-ui-07's manual QA pass.
- `status_console.py` — `StatusConsoleWindow` launches the `pywebview`
  window (injectable `window_factory`, mirroring `audio_in.py`'s
  `InputStreamLike` pattern, so tests need no real WebView2 install) and
  exposes `push_runtime_state()`/`push_module_health()`/
  `push_data_locality()`/`push_model_label()`/`push_system_event()`, each
  translating a `ui_contract.py` value into JSON and calling the matching
  `app.js` function via `evaluate_js`.
- `WARMING`'s color is a distinct amber shade (`--amber-warm`) from
  `SPEAKING`'s `--amber`, plus its own dashed/faster ring animation and an
  explicit "(локально)" qualifier in the label text - so it cannot be
  misread as a cloud/data-locality warning even though v1.0 has no cloud
  indicator to confuse it with yet (this task's acceptance criterion).
- `manual_check_status_console.py` — hardware-dependent handoff (real
  window, real WebView2): pushes `config.py`'s real `backend.model` (no
  hardcoded model name), cycles every `RuntimeState`, and publishes sample
  `SystemEvent`s through a real bus + `system_log.publish_system_event()`
  for visual review, per CLAUDE.md's testing protocol.

Task-ui-03 landed third: real system events, still with no live
`StatusConsoleWindow` subscribed inside `main.py`'s actual `run()` (see
below for why that remains deliberately out of scope).

- **Stop Condition, resolved:** "if logs and bus events diverge as
  competing sources of truth, stop and define which layer owns UI-visible
  events." Resolution: `system_log.py`'s `publish_system_event(bus,
  logger, source, level, log_message, ui_message, correlation_id=None)`
  is the *only* place that decides a user-facing system event happened -
  it always logs via the given logger AND publishes `ui_contract.py`'s
  `SystemEvent` on the bus in the same call, so the console/file log and
  the events panel can never disagree about whether something fired.
  `log_message` (English, technical - matches this project's existing
  console-log convention) and `ui_message` (Russian, matches the Status
  Console's other user-facing text) are two different strings by design,
  not one string forced to serve both audiences - see `system_log.py`'s
  docstring.
- `main.py`'s `warm_up()` (now takes `bus: EventBus`), `_on_mic_sleep_
  toggled()`, and `_on_thinking_mode_toggled()` all call
  `publish_system_event()` at their existing log call sites (source
  `WARMUP`/`HOTKEY`) - this is safe today even though nothing in `main.py`
  constructs a `StatusConsoleWindow` yet, since `bus.py` treats publishing
  with zero subscribers as a no-op.
- **Deliberately not done here:** wiring an actual `StatusConsoleWindow`
  into `main.py`'s `App`/`run()`. `pywebview`'s `webview.start()` runs its
  own GUI loop (typically expected on the main thread) alongside this
  process's asyncio loop (`asyncio.run(run())`, also wanting the main
  thread) - reconciling the two is a separate, larger concurrency question
  than "system events panel," not assigned to any task card yet. Until
  that lands, `manual_check_status_console.py` is the only place a real
  `StatusConsoleWindow` and a real bus meet.
- `status_console_ui/index.html`'s events panel (`#logList`) renders newest
  first (`app.js`'s `appendSystemEvent()`, `Element.prepend()`), is capped
  at `MAX_LOG_ENTRIES = 200` DOM nodes, and wraps long messages
  (`overflow-wrap: anywhere`) instead of overflowing the panel.
  `demo.html`/`demo.js` gained buttons for each `EventLevel` plus a
  "+50 events" stress button for this.

Task-ui-04 landed fourth: the Think toggle and reset controls, and the
first JS -> Python direction of the bridge (`pywebview`'s `js_api`,
`evaluate_js`'s counterpart).

- **Stop Condition, resolved:** "if a module has no lifecycle/reset API,
  do not fake success in UI. Stop and record the missing engine
  capability." No module (backend, microphone, TTS, memory, vision) has
  one today. Resolution, directly answering the story's own open question
  ("should reset module actions start as log-visible requests only?"):
  yes - `StatusConsoleApi.reset_module()` always publishes a `WARN`
  `SystemEvent` honestly reporting "no engine reset API exists yet" for
  every module, never a fake success. Only the two controls that *do* have
  a real, small engine capability are fully wired: the Think toggle
  (`ThinkingModeState.toggle()`, already existed) and the global context
  reset (`ConversationHistory.clear()`, added by this task - a genuinely
  implementable, narrowly-scoped capability, not blocked by the Stop
  Condition).
- At task-ui-04 time, `status_console.py` gained `StatusConsoleApi`, exposed
  to the front-end as `window.pywebview.api` (`js_api=` on
  `webview.create_window()`). Each public method was a plain sync callable
  scheduling its real async work via `asyncio.run_coroutine_threadsafe()`
  onto a given loop because pywebview invoked `js_api` methods from its GUI
  thread. The optional-loop construction order existed to bind that object
  before `webview.start()` created the real asyncio loop. This direct bridge
  was removed in v1.2.10. Task-v1.5.1-2 confirmed that no `create_window()`
  site binds `js_api` anymore and removed the API layer's silent
  warn-and-return guards for unknown enum values. Membership validation now
  lives in `UiTransportServer`'s control dispatch as `ProtocolError`s, while
  a direct programmatic call with a bad value raises `ValueError`.
  `_schedule()` remains because the native pywebview GUI-thread `on_closed`
  hook still drives `request_shutdown()` across the thread boundary and must
  never receive a closed-loop exception.
- At task-ui-04 time, the front-end deliberately did not optimistically flip
  the Think switch: `toggleThinking()` called the `js_api`, while the visual
  changed only through `applyThinkingMode()` after a real
  `ThinkingModeToggled` event. The v1.2.10 transport migration preserved this
  authoritative-state rule while replacing direct `window.pywebview` calls
  with WebSocket control messages and state updates.
- Global context reset requires confirmation before the destructive
  action (`showResetConfirm()`/`hideResetConfirm()` are pure local UI
  state; only `confirmContextReset()` calls `reset_context()`). Per-module
  reset buttons (chip `⟲` icons) have no confirmation step, since they
  never do anything destructive yet.
- `main.py`'s `ConversationHistory` gained `clear()` (drops every recorded
  turn; does not touch `Orchestrator`'s own busy/pending-screenshot state,
  which is unrelated to conversation history).

Task-ui-05 landed fifth: the `Open`/`Hidden` system visibility mode toggle.

- **Open Question, resolved (human decision):** the story's own open
  question ("does `Hidden` mute TTS globally or only for UI-triggered
  turns?") and task-ui-05's own blocking question ("should Hidden suppress
  spoken TTS from ordinary voice turns?") are both answered the same way:
  **neither - in v1, `Hidden` only changes what the Status Console UI
  itself displays.** It never touches `audio_in.py`/`tts.py`/
  `Orchestrator`; ordinary voice turns speak normally regardless of Open/
  Hidden. `tasks/task-ui-privacy-and-touchstrip-requirements.md`'s earlier
  "TTS muted/text-only" line was early UI planning, not this decision -
  that file has been corrected to match.
- `visibility_mode.py` - `VisibilityModeState`/`VisibilityModeChanged`,
  mirroring `thinking_mode.py`'s shape (bus-publishing state owner) but
  with no hotkey listener (task-ui-05's Scope only asks for a UI-level
  control) and a `set_mode(mode)` two-state setter rather than a binary
  `toggle()` - redundantly setting the already-active mode is a real,
  expected UI input (clicking "Open" while already Open) and is a no-op
  (no publish), not a spurious "changed" event.
- `status_console.py`'s `StatusConsoleApi` gained `set_visibility_mode
  (mode_value)`, the same `js_api`/`run_coroutine_threadsafe` pattern as
  `toggle_thinking()`/`reset_context()`. It publishes an `INFO` `SystemEvent`
  only when the mode actually changes (mirroring `VisibilityModeState`'s
  own no-op-on-redundant-call rule, so the two can't disagree about what
  counts as "changed").
- Front-end: a two-button `Open`/`Hidden` toggle in the topbar (`--cyan`
  for Open, `--violet` for Hidden - never `--amber`, which is reserved for
  warning/cloud/warmup-adjacent states per the privacy doc, so Hidden can
  never look like a cloud/error indicator) sits next to, but visually
  distinct from, the data-locality badge - clicking it never touches
  `#localityBadge`/`applyDataLocality()` (task-ui-05 AC: "Hidden does not
  imply cloud/offline status"), verified both structurally (a test parses
  `app.js`'s `applyVisibilityMode()` body) and live via the Preview tools.
  The one concrete Hidden behavior implemented: the vision/screen chip's
  detail text is replaced with a generic placeholder while Hidden is
  active (last real value remembered, restored on Open) - the only surface
  in the current UI that could carry a sensitive screen-capture detail.
- **Review finding, fixed:** `manual_check_status_console.py`'s first
  version subscribed `SystemEvent`/`ThinkingModeToggled` but never
  `VisibilityModeChanged`, so a real click in the actual window would have
  updated state and logged an event while leaving the toggle/vision-chip
  text unchanged - the manual handoff would not have proven what it
  claimed to. Fixed by adding the missing subscription;
  `tests/test_manual_check_status_console.py` now exercises this file's
  bus-wiring directly (fake console, real bus, no window) so a future
  missing subscription here fails an automated test.

Task-ui-06 landed sixth: the touchstrip glance surface, a second window
sharing the desktop window's engine state.

- **Stop Condition, evaluated:** "if the chosen GUI framework cannot
  support this surface without a separate process or large architecture
  change, stop and split the touchstrip work into its own story." Not
  triggered - `pywebview` supports creating multiple windows in one
  process before a single `webview.start()` call, so `TouchstripWindow`
  needed no new process or architecture change.
- `status_console.py`'s `StatusConsoleWindow` gained constructor
  parameters (`title`/`url`/`width`/`height`/`min_size`/`resizable`,
  all defaulting to the existing desktop values) so `TouchstripWindow`
  could subclass it with different defaults
  (`status_console_ui/touchstrip.html`, ~900x230, non-resizable - a real
  touch-strip device does not resize) instead of duplicating every
  `push_*()` method. `TouchstripWindow` overrides only
  `push_system_event()`, which raises `NotImplementedError` - Scope
  explicitly excludes a dense event log from this surface, and
  `touchstrip.js` has no `appendSystemEvent()` to call.
- **Both windows can share one `StatusConsoleApi` instance** (`pywebview`
  allows binding the same `js_api` object to more than one
  `create_window()` call) - toggling Think mode or Open/Hidden on either
  surface is one real engine state change, not two independently-tracked
  copies. `manual_check_status_console.py` now opens both windows this
  way.
- `status_console_ui/contract.js` - the `RUNTIME_STATES`/`MODULE_IDS`/
  `HEALTH_STATUSES`/`EVENT_LEVELS`/`VISIBILITY_MODES` arrays, extracted
  out of `app.js` and loaded before both `app.js` and the new
  `touchstrip.js` (task-ui-06's AC: "Same state contract as desktop
  Status Console is reused" - now structurally true at the JS layer too,
  not just because `ui_contract.py` is the one Python source). Color CSS
  custom properties were *not* extracted the same way (kept duplicated in
  `touchstrip.css`) - they are static constants with no behavior to drift,
  unlike the JS validation arrays that actively gate rendering.
- `touchstrip.js`/`touchstrip.html` expose the same `applyRuntimeState()`/
  `applyModuleHealth()`/`applyModelLabel()`/`applyDataLocality()`/
  `applyThinkingMode()`/`applyVisibilityMode()` function names as `app.js`,
  so `status_console.py`'s `push_*()` methods work against either window
  unmodified - only the rendering differs (two paginated glance/actions
  screens, module status as small dots instead of chip cards, model label
  and data locality combined into one line, no event log). Context reset
  requires a 1s pointer hold (`RESET_HOLD_MS`) instead of the desktop's
  tap-then-confirm-row, matching a touch glance surface where a modal
  confirm dialog would be too much chrome; releasing early cancels
  cleanly. The Open/Hidden badge on the glance page is itself tappable
  (calling the same `set_visibility_mode()`), unlike the desktop's
  separate two-button toggle - a deliberate touch-surface simplification,
  not a second implementation of the same control.
- Deferred, per Scope's own wording ("optional... after warmup story
  lands"): an activation trigger through the orb/touch affordance. The
  activation/warmup story was moved to `tasks/backlog/` for v1.4.0 or later.
  It is explicitly not a prerequisite for v1.3.0 Control Center or v1.4.0
  file attachments. Cold starts after idle periods and the absence of
  push-to-talk/orb activation remain accepted UX debt until it lands.

Task-ui-07 landed seventh and last: consolidated visual/manual QA across
every prior task-ui-0X card together, closing
tasks/done/story-status-console-ui.md.

- **Real bug found and fixed:** `demo.html`'s inline `<style>` block set
  `body{grid-template-areas}` to the wide "main log" two-column layout
  unconditionally, which won the CSS cascade over `style.css`'s own
  `@media (max-width: 720px)` override (equal selector specificity,
  declared later in the document - the inline `<style>` tag follows
  `style.css`'s `<link>`). `demo.html` never actually exercised the
  responsive stacked layout at narrow widths - `.main` was silently
  squeezed to ~83px wide instead of stacking full-width. `index.html` (the
  real product surface) was unaffected and verified correct independently.
  Caught by measuring live layout geometry via the Preview tools during
  this task's consolidated pass, not by the existing "no horizontal
  overflow" checks (which this bug did not trip - a cramped column is not
  the same failure as literal overflow).
- `tests/test_ui_qa.py` (new) adds the checks that only make sense with
  every surface built: a directory-scan network-asset check covering every
  file in `status_console_ui/` at once (so a future new file can't skip
  the "no CDN" rule by never getting its own test), all six `RuntimeState`
  colors present on *both* `style.css` and `touchstrip.css`, and that the
  two files agree on every color (caught `touchstrip.css` inlining
  `WARMING`'s hex literally instead of referencing a named
  `--amber-warm` token - same color, but a real duplication smell fixed
  during this pass).
- **TTS/Hidden manual check (Scope item) is moot**, per task-ui-05's
  already-recorded human decision: `Hidden` never touches audio output in
  v1, so there is nothing to manually verify there.
- **Global hotkey interaction** was not re-tested against a live `main.py`
  process during task-ui-07 because `main.py` and the Status Console windows
  still did not share a process then (see task-ui-03's "deliberately not
  done" note). That became the separate task-ui-08 follow-up below.

Task-ui-08 is the follow-up live integration task for the already-completed
Status Console story.

- `python -m jarvis --status-console` launches Jarvis and the Status Console in
  one process using the same `pywebview.start(callback)` ordering verified by
  `manual_check_status_console.py`: windows and their shared
  `StatusConsoleApi` are created before `webview.start()`, then the callback
  creates the real `asyncio` runtime and calls `StatusConsoleApi.set_loop()`.
  The headless launch path remains `python -m jarvis`; `--no-touchstrip`
  opens only the desktop console.
- Live wiring intentionally pushes only state with an authoritative source:
  model label from config, `DataLocality.LOCAL`, current Think state, current
  Open/Hidden visibility state, `SystemEvent`s, and coarse runtime states
  (`WARMING`, `LISTENING`, `THINKING`, `SPEAKING`, `ERROR`). It does not
  invent module health snapshots - the story's deferred question about the
  authoritative `ModuleHealth` source remains deferred.
- The desktop console receives `SystemEvent` entries; the touchstrip shares
  Think/Open-Hidden/runtime state through the same `StatusConsoleApi` but still
  has no dense event log, matching task-ui-06's boundary.

## Architecture v1.2.4 (Status Console control plane)

See `tasks/done/story-v1.2.4-status-console-control-plane.md`. Task-1 landed
the guarded Shutdown control:

- `status_console.py`'s `StatusConsoleApi` gained `request_shutdown()`/
  `set_shutdown_event()`, the same `js_api`/`run_coroutine_threadsafe`/
  chicken-and-egg-ordering pattern as `set_loop()` (constructed before
  `main.py`'s `run()` creates the real `asyncio.Event`, wired up once it
  exists). `request_shutdown()` does no teardown itself: it publishes an
  `INFO` `SystemEvent` ("Shutdown requested via Status Console") and then
  sets the *same* `shutdown_event` the existing `Ctrl+Alt+Q` hotkey already
  sets - `run_until_shutdown()` remains the single clean-shutdown
  implementation (cancels background tasks, awaits pending TTS/sound cues,
  unsubscribes bus handlers, unregisters every hotkey listener) regardless
  of which trigger fired it, per the story's Boundary ("Shutdown must use
  the same clean path as the existing shutdown hotkey").
- `main.py`'s `run()` now creates `shutdown_event` before
  `wire_status_console()` runs (previously created later, only for the
  hotkey) and calls `live_console.api.set_shutdown_event(shutdown_event)`
  before that wiring, so both triggers reach the identical `asyncio.Event`.
- Guarded, not a bare button: the desktop shell requires a click-then-
  confirm row (`showShutdownConfirm()`/`confirmShutdown()` in `app.js`,
  same shape as the existing context-reset confirm), and the touchstrip
  requires a 2-second pointer hold (`onShutdownHoldStart()`/
  `SHUTDOWN_HOLD_MS` in `touchstrip.js`) - deliberately twice the existing
  1-second context-reset hold, and colored `--red` rather than reset's
  `--amber` on both surfaces, since stopping the whole engine is a
  strictly bigger, easier-to-regret action than clearing conversation
  history (human decision, task-1: touchstrip gets a shutdown action too,
  made hard to trigger accidentally, per the story's own "decide" framing
  rather than leaving the two surfaces' capabilities to drift apart).
- Entropy review (2026-07-09, human-requested) hardened this control plane:
  - `StatusConsoleApi` now schedules all JS-API work through one private
    `_schedule()` (replacing eight copies of the guard/`run_coroutine_
    threadsafe` pattern): it also closes the check-then-schedule race left
    by the original `_loop_is_usable()` fix (loop closing between the check
    and the call raised the same `RuntimeError` in pywebview's JS thread),
    logs exceptions from scheduled coroutines instead of dropping them with
    the discarded future, and rejects invalid `ModuleId`/`VisibilityMode`
    strings with a warning instead of raising in the JS dispatch thread.
  - A Shutdown click before `set_loop()`/`set_shutdown_event()` complete is
    remembered and dispatched once wiring finishes, never silently dropped -
    the front-end disables its Shutdown button on first click, so a dropped
    early request would have made UI shutdown permanently unreachable.
  - Closing the desktop console with the title-bar X is now a shutdown
    trigger through the same clean path (window `closed` event ->
    `api.request_shutdown()`); previously the engine kept running headless
    and every later push hit a destroyed window. Any closed window (either
    surface, any cause) marks itself closed so `push_*()` becomes a safe
    no-op. Closing only the touchstrip does not stop the engine.
  - `LiveStatusConsole` deduplicates runtime-state pushes: `SPEAKING` was
    pushed on every streamed `ResponseToken` - two blocking `evaluate_js`
    round-trips per token inside `bus.publish()`, violating bus.py's own
    handler contract. Only real transitions reach the windows now. The
    broader runtime-state ownership question is recorded in
    `tasks/backlog/task-runtime-state-tracker.md`; the `TouchstripWindow`
    `NotImplementedError` capability holes in
    `tasks/backlog/task-touchstrip-capability-composition.md`.
  - `status_console.py` no longer imports `httpx`/`sounddevice` at module
    level (only the two default option sources need them, now imported
    lazily) - the UI bridge module must be importable without pulling in
    the audio/network stacks.
- The hotkey and the Status Console's Shutdown control both close the live
  `pywebview` window(s) after the clean engine teardown completes.
  `StatusConsoleApi.request_shutdown()` still does not destroy windows or
  cancel tasks itself; it only sets the shared shutdown event. The lifecycle
  boundary lives one layer up: `main.py` awaits `run_until_shutdown()` first
  (background tasks, pending TTS/sound cues, bus subscriptions, hotkeys), then
  calls `LiveStatusConsole.close()`, which destroys the desktop and touchstrip
  windows. This makes "Завершить работу" mean the application exits, not just
  that the engine stops behind an inert UI.

Task-2 landed the configuration layering contract - `config.py`'s
`load_settings()` now merges three sources, lowest to highest precedence:

- Built-in defaults (each `*Settings` dataclass's own field defaults) <
  `config.toml` (the human-edited file, unchanged from v1.0) <
  `config.ui.toml` (a new, optional file - written only by the Status
  Console, never by a human; added to `.gitignore` alongside `config.toml`
  since both are machine-local, not committed).
- Precedence is **per key, not per file**: `load_settings(path, ui_path)`
  reads and independently validates both files' raw TOML (same
  unknown-section/unknown-key/wrong-type `ConfigError` rules as always,
  attributed to whichever file actually contains the offending key - not
  a looser or differently-validated second source of truth), then merges
  each section as `{**base_section, **ui_section}` before building the
  dataclass. A key present in `config.toml` but absent from
  `config.ui.toml` still applies - `config.ui.toml` overriding one field
  in a section does not reset the rest of that section to built-in
  defaults.
- `config.ui.toml` is entirely optional; `load_settings()`'s existing
  single-file behavior is unchanged when it is absent (the common case
  today, since nothing writes it yet - that is task-3's job).
- **Restart-to-apply, by construction, not by extra code:**
  `load_settings()` runs exactly once at startup (`main.py`'s `run()`/
  `run_with_status_console()`). Writing `config.ui.toml` while Jarvis is
  already running has no live effect until the process is restarted -
  there is no file-watching, polling, or hot-reload anywhere in this
  path, matching the story's Boundary ("Do not implement live
  reconfiguration"). No new mechanism was needed to guarantee this; it
  falls directly out of `load_settings()` already only ever being called
  once per process lifetime.
- Menu UI, and the actual model/microphone fields `config.ui.toml` writes
  in practice, are deliberately out of this task's scope (task-3's job) -
  this task only proves the layering mechanism generically, exercised in
  `tests/test_config.py` against the already-existing `backend.model`/
  `backend.num_ctx` fields.

**Code-review finding, fixed:** `load_settings()`'s `ui_path` originally
defaulted to the independently cwd-relative `DEFAULT_UI_CONFIG_PATH`
constant, not anything derived from `path`. A test (or any caller)
loading a base config from one directory while a real `config.ui.toml`
happened to sit in the process's actual working directory - exactly the
state the repo root is left in after following story-v1.2.4-task-4's
manual handoff - would silently pick up that unrelated file instead of
getting pure defaults. Fixed: `ui_path` now defaults to
`path.with_name("config.ui.toml")` (same directory as `path`, not the
cwd); production's real zero-argument call (`load_settings()`) is
unaffected, since `DEFAULT_CONFIG_PATH.with_name(...)` resolves to the
exact same path as the old constant did. The two tests loading
`config.example.toml` (whose own directory *is* the real repo root) now
explicitly pass a guaranteed-nonexistent `ui_path`, since no directory-
relative trick can isolate them from a real file that could legitimately
exist right next to that particular path. Regression test:
`tests/test_config.py::test_default_ui_path_sits_next_to_the_given_base_path`
(monkeypatches `cwd` to a decoy directory with its own `config.ui.toml`
to prove cwd is never consulted at all; confirmed failing against the
old default, passing against the fix).

Task-3 landed the configuration menu itself (model + microphone,
restart-to-apply):

- `config.py` gained `MicrophoneSettings` (`device: str = ""`, ""
  meaning sounddevice's default input device) and `write_ui_config()`
  - the full-snapshot write-side counterpart to `load_settings()`. It always
  rewrites the whole file with the configuration-menu selection and never
  opens `config.toml` - structurally unable to overwrite the human-edited
  file regardless of what path it is given. Values are `json.dumps()`-
  escaped into TOML basic strings (stdlib `tomllib` is read-only). The only
  other writer is v1.4's narrow `update_ui_config_mcp_enabled()`, which
  preserves the existing UI layer and changes only `[mcp].enabled`.
- `audio_in.py` gained `stream_factory_for_device(device)` - binds
  `config.microphone.device` into a `StreamFactory` via
  `functools.partial`, so `_default_stream_factory`'s new `device`
  parameter never has to leak into `AudioInput`'s constructor or the
  `StreamFactory` type every existing fake-injecting test already relies
  on. `main.py`'s `build_app()` uses it whenever `audio_input` is not
  injected - this is what makes microphone selection genuinely
  restart-to-apply rather than a setting nothing reads. Model selection
  needed no equivalent wiring: `backend.model` already flowed from
  `load_settings()` into `OllamaBackend` before task-2 even existed.
- `status_console.py`'s `StatusConsoleApi` gained
  `request_model_options()`/`request_microphone_options()`/
  `save_config_selection()`. Enumeration uses injectable async sources
  (real defaults: local Ollama's `GET /api/tags` with a short 3 s timeout;
  `sounddevice.query_devices()` off-loop via `asyncio.to_thread()`) and
  degrades to just the current configured value on any exception - never
  live Ollama or real devices in a pure test, and enumeration failure
  never blocks the caller (Stop Conditions). Results never reach a window
  directly from this class - matching every other piece of state here,
  they are published as bus events (`ModelOptionsAvailable`/
  `MicrophoneOptionsAvailable`) that `main.py`'s `wire_status_console()`
  turns into `push_model_options()`/`push_microphone_options()` calls.
  `save_config_selection()` writes via `write_ui_config()` and publishes
  `UiConfigSaved`, which `wire_status_console()` turns into
  `push_pending_restart(True)`.
- **Desktop-only, by Scope decision**: the config menu (and its three new
  `push_*()` methods) has no touchstrip equivalent - `TouchstripWindow`
  overrides all three to raise `NotImplementedError`, the same pattern
  already used for `push_system_event()`. The touchstrip glance surface
  stays narrow by design; a settings menu does not fit its "glance/
  actions only" boundary.
- Front-end: `index.html`/`app.js`/`style.css` gained a collapsible
  "⚙ Настройки" panel (cyan, not amber/red - saving here is not itself
  destructive, only ever touching `config.ui.toml`, applied on next
  restart). `toggleConfigMenu()` re-fetches both selectors' options every
  time the panel opens (never on close); an empty-string microphone
  option renders as "(системный микрофон по умолчанию)" in the dropdown,
  matching `MicrophoneSettings.device`'s own "" sentinel. A saved config
  shows an amber pending-restart banner immediately (no engine
  confirmation to wait for, unlike every other control here - nothing in
  the running process actually changes until the next start).

**Code-review finding, fixed:** both `<select>`s start empty (no
`<option>`s) until `request_model_options()`/
`request_microphone_options()` resolve, and "Применить" had no guard
against being clicked before then - doing so read `modelSelect.value` as
`""` and saved an empty `backend.model` into `config.ui.toml`, breaking
the next restart. Fixed on both sides: `app.js`'s `#btnConfigApply`
starts `disabled` in markup and only re-enables once both selectors have
actually loaded real options since the panel was last opened (re-armed
to disabled on every open, not just the first, since a fast reopen-then-
click could otherwise race a fresh refetch); `style.css` gives the
disabled state a visibly distinct look (dimmed, `cursor: not-allowed`) -
a technically-inert button that looks identical to an enabled one gives
no signal why clicking does nothing. `status_console.py`'s
`_save_config_selection_async()` also rejects an empty/blank model as a
Python-side backstop independent of the front-end guard (publishes a
WARN `SystemEvent`, does not write); an empty microphone device is left
unguarded, since `""` is `MicrophoneSettings.device`'s own legitimate
"system default" sentinel, never invalid. Regression tests:
`tests/test_status_console.py::test_save_config_selection_rejects_an_empty_model`,
`::test_save_config_selection_allows_an_empty_microphone_device`, plus
structural checks that the button starts disabled and only re-enables
once both selectors report loaded.

**Human manual-testing review of task-1's shutdown control found a real
bug, fixed (2026-07-07):** before live-window lifecycle closing existed,
clicking the desktop Shutdown control the first time stopped the engine but
left the `pywebview` window open and inert. From the outside this looked like
nothing had happened, and the human's follow-up second click hit an
unguarded case: `StatusConsoleApi._loop` still held a
reference to the now-closed loop (nothing ever clears it), and every
public method only ever checked `self._loop is None`, not whether it was
*closed*. `asyncio.run_coroutine_threadsafe()` on a closed loop raises
synchronously inside `call_soon_threadsafe()`, crashing pywebview's own
JS-API dispatch thread with `RuntimeError: Event loop is closed` (visible
in the terminal) instead of failing safely. Fixed by replacing every
`if self._loop is None` guard (`toggle_thinking()`, `reset_context()`,
`reset_module()`, `set_visibility_mode()`, `request_shutdown()`,
`request_model_options()`, `request_microphone_options()`,
`save_config_selection()`) with a shared `_loop_is_usable()` check
(`self._loop is not None and not self._loop.is_closed()`) - any control
clicked after the engine has already shut down is now a safe no-op
everywhere, not just for shutdown specifically. As a cosmetic layer on
top (not a substitute for the real fix above), `confirmShutdown()`
(app.js) disables the desktop Shutdown button immediately on click, and
`onShutdownHoldStart()` (touchstrip.js) ignores further holds via a
`_shutdownRequested` flag, since there is no "shutdown complete" event to
drive a real state change and a confused repeat click/hold is a real,
observed failure mode. Regression test:
`tests/test_status_console.py::
test_api_methods_are_a_safe_no_op_after_the_loop_has_closed` (confirmed
failing against the pre-fix guard, reproducing the exact live traceback,
before passing against the fix).

**Second human manual-testing finding, same session (2026-07-07): the
orb stayed stuck on `SPEAKING` ("Отвечаю") forever after the very first
turn**, even though the engine kept handling later turns correctly in
the background - the terminal log showed several complete listening ->
thinking -> speaking cycles (audible cues, successful `/api/chat` calls)
while the desktop orb never visually changed. Root cause: `wire_status_
console()` pushes `RuntimeState.SPEAKING` on a turn's first
`ResponseToken`, but nothing ever pushed the orb back afterward -
`_on_full_response_complete()` already plays `sound_cues`' own
"listening" cue correctly on every turn, but the equivalent Status
Console push was simply never written when task-ui-08 wired runtime
states live. Not related to the closed-loop crash above, and not a
regression from this story's own work - a pre-existing gap in the
already-completed Status Console UI story that this session's manual
testing happened to surface. Fixed: `wire()`'s `on_full_response_
complete` closure (`main.py`) now pushes `RuntimeState.LISTENING`
("Готов слушать") right after `_on_full_response_complete()` completes,
mirroring the same push already used right after `warm_up()` at startup.
Regression test: `tests/test_main.py::
test_wire_pushes_listening_state_after_response_complete` (confirmed
failing without the fix, passing with it).

The same report also mentioned a quick duplicate/repeated answer
immediately before the stuck orb was noticed - this matches the already-
documented, deliberately deferred self-hearing/no-echo-cancellation gap
(see this file's Verified facts, and `tasks/bug_reports/thinking-mode-
mic-window-before-autopause.md`), tracked as Roadmap item 7. No code
change made for that part; this session's fix is scoped to the stuck-orb
symptom only.

## Architecture v1.2.10 (UI transport)

v1.2.10 replaces the in-process pywebview UI bridge with one local transport
owned by the engine's asyncio loop:

- `ui_transport.py` runs an `aiohttp` HTTP+WebSocket server on `127.0.0.1`
  and port `0` (an ephemeral port). Startup issues one process-local token;
  the initial UI URL carries it and each WebSocket URL presents it again.
- Protocol v1 uses the envelope `{protocol, channel, type, payload}`.
  `control/hello` declares client identity and capabilities; the server
  replies with `control/hello_ack` and a complete `state/snapshot`.
  Subsequent state changes are `state/delta` messages. The implemented
  channels are `state` and `control`; the envelope reserves channel
  multiplexing for later audio work.
- The state projection contains runtime state, module health, data locality,
  model label, recent system events, thinking mode, visibility mode, and the
  existing configuration-menu values. Control commands call the existing
  `StatusConsoleApi` paths; the transport does not add engine behavior.
- `status_console_ui/transport.js` is the shared browser client. The desktop
  console identifies as `status-console`; the touchstrip identifies as
  `touchstrip`. `pywebview` now remains only a window shell that opens the
  server URL; all UI state and controls use the WebSocket.
- Listening on loopback is local IPC, not outbound network access. This
  remains true under the two-tier locality contract (see the top of this
  file, revised by story-v1.4.0 task 2): the UI transport is part of core,
  not a per-component external capability, so it stays covered by the
  unconditional local guarantee regardless of MCP's later per-component
  exceptions.

## Architecture v1.2.11 (UI localization)

The Status Console and Touchstrip UI chrome is localized; English is the
default UI language.

- `[ui].language` in config.py selects the UI language: `en` (default) or
  `ru`. Any other value is a ConfigError. Restart-to-apply like every other
  setting.
- Boundary: this governs UI chrome only. The dialog language - the Russian
  system prompt, the warm-up prompt, TTS output, and speech markup - is
  runtime data and is not affected by `[ui].language`.
- `ui_text.py` is the single Python-side catalog of UI-visible runtime
  strings (runtime-state labels, substatus lines, module labels, microphone
  details, `ui_message` texts). No module hardcodes UI-visible prose.
  config.py repeats the supported set/default as literals because it must
  stay free of project-module imports; a test pins the two together.
- The transport state projection carries `ui_language`; the web layer
  (`status_console_ui/strings.js`) holds the en/ru dictionary for static
  markup (`data-i18n` attributes) and JS-produced strings, defaults to
  English before the snapshot arrives, and re-stamps on snapshot.
- The demo/QA harness pages are plain English and do not use the `data-i18n`
  mechanism.
- v1.2.11 also unified the user-muted microphone detail: ui_transport.py
  previously pushed "усыплён" on live MicSleepToggled while main.py seeded
  "не используется"; both now resolve the same catalog key, keeping the
  v1.2.10 wording decision ("не используется" / "not in use").

## Architecture v1.2.12 (external dialog prompts)

The system prompt and the warm-up request text are configuration, not
source literals:

- `[prompts].system` and `[prompts].warmup` in config.py's PromptSettings
  (since the 2026-09-26 generation profiles the warm-up text is
  `[generation.warmup].prompt`);
  defaults are the previous main.py literals verbatim (Russian prompt,
  "Привет"), so a missing config keeps v1.2.11 behavior byte-identical.
- Both must be non-empty strings; empty values are a ConfigError.
- This is the dialog-language counterpart to `[ui].language` (v1.2.11):
  the two are independent. Switching the assistant's spoken language means
  replacing `[prompts]` (and, if needed, adjusting TTS routes); it does not
  touch UI chrome, and `[ui].language` does not touch prompts.
- No separate config.llm.toml: the existing layered loader already gives
  type checking, unknown-key detection, and per-key precedence; a second
  file would add a second loader for two strings.

## Architecture v1.3.0 (Control Center)

Task 2 (configuration iteration 2) landed first after the accepted IA
document (`tasks/done/control-center-v1.3.0-ia.md`):

- `ui/config_selection.py` is the single validation authority for what
  the config menu may write: `UiConfigSelection` + `validate_selection()`
  with sanity ranges for VAD (threshold exclusive (0,1), max chunk
  1-120 s, request-end pause 0.1-10 s, resume cooldown 0-10 s). The
  command handler checks payload shape/types (ProtocolError), the API
  validates semantics before writing, and the front-end mirrors the same
  ranges from snapshot data - three layers, one authority.
  - TTS routes are all-or-nothing by contract: `build_tts_engine` requires
  a customized `[tts.languages]` to cover every routed language, so the
  UI writes either both ru+en routes or nothing (Silero-only default).
    Each route form is a projection of the selected engine's complete typed
    config contract. Field types, nullable/required state, defaults, and
    numeric/non-empty constraints come from dataclass metadata shared with
    TOML validation. Silero model identifiers are not allowlisted; model/file
    compatibility still surfaces honestly at lazy load through TTS health.
  - `write_ui_config()` gained optional `[ui]`, `[vad]`, and
    `[tts.languages.*]` sections; None omits a section so the layered
    loader falls through. It remains the only config writer and still
    never touches config.toml.
    A UI TTS route containing the discriminator `engine` replaces that
    language's base variant as a unit; otherwise changing engine would mix
    fields from two dataclasses, and omitted nullable fields could not be
    cleared. A route override without `engine` retains normal per-key merge.
- The snapshot gained a `config_values` section
  (`config_values_payload()`): current values, option lists, and the
  validation ranges. The front-end renders selectors and range-checks
  from this data instead of hardcoding a second copy of the contract.
- Everything stays restart-to-apply with the existing pending-restart
  indicator; `[prompts]` editing is deliberately out of the panel.
  - The supported-set constants (`SUPPORTED_UI_LANGUAGES`,
    `SUPPORTED_TTS_LANGUAGES`, `SUPPORTED_TTS_ENGINES`) were made public
    in config.py for the selection module and payload builder.

## Architecture v1.2.14 (UI state foundation)

Task 1 (RuntimeStateTracker) landed first:

- `core/lifecycle.py` defines the engine lifecycle events: `WarmupStarted`/
  `WarmupCompleted` (published by `warm_up()`), `TurnAccepted` (published by
  `Orchestrator._start_turn()` behind its own busy guard, carrying
  `TurnSource.VOICE`/`TEXT`), and `TurnCompleted` (published by
  `_on_full_response_complete()` after `finish_turn()`'s cooldown, so
  LISTENING is never announced while the turn's speech may still be
  audible).
- `ui/runtime_state.py`'s `RuntimeStateTracker` is the single owner of
  RuntimeState transitions: it subscribes to the lifecycle events plus
  `ResponseToken`/`SystemEvent` and publishes `RuntimeStateChanged` with a
  `substatus_key` (ui_text catalog key, localized by the renderer) or
  `substatus_text` (literal, e.g. an error message). SPEAKING is only
  entered from THINKING - the warm-up request streams `ResponseToken`
  through the same bus, and the tracker is subscribed before `warm_up()`
  runs, so unguarded tokens would have shown SPEAKING during WARMING.
- Rendering is one handler in `wire_status_console()`: RuntimeStateChanged
  -> `ui_text` resolution -> transport push. `wire()`'s closures lost all
  push logic and busy-guard duplication (`not orchestrator.is_busy` is
  gone from wiring); `transport.py` no longer decides SPEAKING on tokens
  or ERROR on error system events - it projects what it is told.
- The WARMING shown at startup is the UiStateStore's initial snapshot
  value (set at construction in `run_with_status_console()`), not a
  pushed transition; the tracker takes over from `WarmupStarted` on.
- The busy-rejection contract is now testable end to end: a turn rejected
  by the Orchestrator publishes no `TurnAccepted`, so the tracker never
  announces THINKING (`test_rejected_busy_turn_does_not_render_thinking`).

Task 2 (module health events) landed second:

- `ui/module_health.py`'s `ModuleHealthTracker` is the single owner of
  module-health projection, publishing `ModuleHealthChanged(module,
  status, detail_key)`; the transport resolves the detail via `ui_text`
  in its own language and folds it into the snapshot. The transport's own
  `MicSleepToggled` health handler is gone - one mechanism for every
  module.
- Sources are strictly existing signals, no polling or probes:
  - backend: `WarmupCompleted(succeeded)` -> OK/ERROR;
    `BackendRequestFailed` (new, published by `Orchestrator._start_turn`'s
    except path) -> ERROR; `ResponseComplete` -> OK (recovery; per-module
    dedup keeps the steady state quiet);
  - TTS: `TtsSynthesisResult(language, succeeded)` (new, published by
    `TtsOutput._synthesize_and_submit` on both branches) -> OK on
    success, DEGRADED on a failed unit (playback continues, the unit is
    skipped - so not ERROR); the next success recovers;
  - vision: `ScreenshotCaptured` -> OK; `CaptureFailed` (new, published
    by `CaptureInput` where the capture exception is now caught -
    previously that exception died silently inside the hotkey thread's
    `run_coroutine_threadsafe` future) -> ERROR;
  - microphone: `MicSleepToggled` -> OK/UNAVAILABLE with the settled
    v1.2.10 wording keys.
- "Unknown before first signal" is honest by construction: the tracker
  publishes nothing until a signal arrives, and the module chips' markup
  default is `data-status="unavailable"`. Memory published nothing here;
  superseded 2026-11-27, see "Architecture: Memory chip health".
- Deliberate deviation from the task card's letter: the microphone seed
  in `wire_status_console()` still calls `set_module_health` directly -
  it is the initial snapshot value (mirroring task 1's WARMING seed
  decision), not a transition; every transition goes through the
  tracker.

## Architecture v1.2.15 (configurable TTS routes)

- `TtsSettings.languages` contains a discriminated union of
  `SileroTtsSettings` and `PiperTtsSettings`; there is no untyped parameter
  bag. The selected `engine` determines the exact accepted TOML fields.
- The global `[tts].voice` field moved to each Silero route as `speaker`.
  The unused global `[tts].rate` field was removed. Either legacy field now
  raises `ConfigError` with migration guidance instead of being silently
  ignored.
- Startup parsing validates required fields, types, unknown keys, non-empty
  identifiers/paths, and broad numeric sanity only. It deliberately does not
  allowlist model identifiers or probe files.
- Both engines load lazily on first synthesis and cache a terminal load
  failure for the rest of the process. Silero's checked-in manifest is used to
  locate the selected local package/JIT asset before calling `silero_tts`, so
  a missing model cannot trigger that library's implicit network downloader.
  Piper resolves its model/config paths at the same lazy boundary.
- `TtsEngineLoadFailed(language, engine, model, message)` is the raw route
  failure signal. `ModuleHealthTracker` maps it to TTS `ERROR`; ordinary
  `TtsSynthesisResult(succeeded=False)` remains `DEGRADED`, preserving the
  distinction between an unavailable route and one skipped synthesis unit.
  The original exception is logged with its traceback at the TTS boundary;
  repeated units do not repeat the load attempt or error signal.
- Piper routes expose the installed loader options plus every field of
  `piper.config.SynthesisConfig`. Silero routes expose model language, package
  identifier, synthesis speaker/sample rate, and optional accent/yo controls.
- Runtime remains offline and restart-to-apply. `setup_tts_model.py` accepts
  `--language`/`--model` for the explicit one-time network-enabled setup step.
- TTS modules follow an inward dependency direction: `tts.py` contains only
  common contracts and orchestration, `tts_silero.py` and `tts_piper.py`
  contain concrete adapters, and `tts_factory.py` is the composition layer
  that imports both adapters. `TtsOutput` requires an already-built
  `TtsEngine`; `app.build_app()` is the production composition root.
- Human hardware verification passed on 2026-07-12 after the configurable
  route implementation and SRP module split.

## Architecture v1.2.16 (model request composition state)

- `Orchestrator` owns one metadata-only lifecycle event emitted immediately
  before each accepted `OllamaBackend.chat()` call. It is the authoritative
  statement that a backend request has begun, not a claim that inference or a
  response succeeded.
- The event carries local wall-clock timestamp, input kinds included in the
  exact current request, and total voice-audio duration where applicable. It
  never carries content, audio/image bytes, filenames, dimensions, byte
  counts, waveform samples, or retention history.
- A screenshot is listed only when its pending capture is attached to the
  accepted voice request. Clipboard is listed only for an accepted clipboard
  request. Empty and busy-rejected inputs produce no request-composition
  state.
- The UI transport projects the latest event as `last_model_request`. The
  Control Center renders the timestamp first, followed by source metadata;
  microphone awake/asleep remains module health, not request composition.
- This narrow latest-state projection is deliberately not an interaction log.
  A later metadata-only model-interaction log may reuse this event stream but
  requires its own retention, privacy, and UI decisions.

## Architecture v1.3.1 (graded reasoning mode)

See [tasks/done/story-v1.3.1-graded-reasoning-mode.md](tasks/done/story-v1.3.1-graded-reasoning-mode.md).
Replaces Architecture v1.2's boolean thinking mode (`ThinkingModeState`/
`ThinkingModeToggled`/`thinking_enabled`) end to end. Task 1 verified the
graded Ollama contract, task 2 built the typed core, task 3 wired hotkey/
logs/cues/transport, task 4 replaced the UI and completed live handoff.

- **State owner:** `thinking_mode.py`'s `ReasoningLevelState`, one instance
  constructed in `build_app()`'s composition root and shared by every
  trigger. `ReasoningLevel` is a four-value enum (`off`/`low`/`medium`/
  `high`); the state always starts at `off` and is never persisted across
  restart. `set_level(level, source=...)` (direct selection) and
  `cycle_level(source=...)` (cycling) both read-decide-write synchronously
  with no `await` in between, so a hotkey cycle issued immediately after a
  direct UI selection continues the `off -> low -> medium -> high -> off`
  order from the selected level, not from wherever cycling last left off -
  verified live and by `tests/test_status_console.py::
  test_hotkey_cycle_after_a_direct_control_center_selection_continues_from_it`.
- **Backend mapping:** `OllamaBackend.build_payload()`/`chat()` take a typed
  `reasoning_level: ReasoningLevel`. `off` sends top-level `think: false`;
  `low`/`medium`/`high` send the same-name string (`think: "low"` etc.) -
  the exact contract verified live in task 1 (Ollama 0.31.2,
  `gemma4:12b-it-qat`; see this file's Verified facts). `Orchestrator.
  _start_turn()` samples `ReasoningLevelState.level` once, synchronously,
  before the backend call - a level change during an in-flight response
  affects only the next accepted turn, never the current stream.
- **Controls, all sharing the one state owner:**
  - the existing global hotkey (`config.hotkeys.thinking_toggle`, default
    `ctrl+alt+t`) calls `cycle_level()`;
  - the desktop Control Center offers a four-option segmented control
    (Off/Low/Medium/High) that calls the `set_reasoning_level` control
    command with the clicked exact level - the selected button changes
    only from the authoritative snapshot/delta (`applyThinkingMode()`),
    never optimistically on click, and the static markup preselects
    nothing (a real bug caught live: preselecting "Off" in the HTML made
    reopening the console while running at a non-off level flash a false
    selection until the real snapshot corrected it);
  - the touchstrip keeps one compact Thinking action that calls the
    `toggle_thinking` protocol-v1 compatibility command (also
    `cycle_level()`), displaying the exact current level text.
- **Event source tagging:** `ReasoningLevelChanged(level, source)` - `source`
  is a required field (no default), set to `"HOTKEY"` by the hotkey
  callback and `"UI"` by both `StatusConsoleApi` entry points
  (`toggle_thinking()`/`set_reasoning_level()`). A live human check on
  2026-07-13 caught every caller hardcoding `"HOTKEY"` even for a Control
  Center click; the System Events panel now attributes each change to the
  channel that actually triggered it.
- **Sound feedback**, `main.py`'s single `_on_reasoning_level_changed`
  handler on every `ReasoningLevelChanged` regardless of source: `off`
  plays `thinking_off` once; `low`/`medium`/`high` play `thinking_on`
  1/2/3 times in sequential order (no new sound-cue config fields - same
  `thinking_on`/`thinking_off` files as v1.2's boolean mode). The same
  handler logs `"Reasoning level: <off|low|medium|high>"` at INFO and
  publishes a matching localized `SystemEvent` (catalog keys
  `reasoning_level_off/low/medium/high`).
- **UI transport payload:** the `thinking` state key is
  `{"level": "<value>", "is_enabled": <bool>}` - `is_enabled` is `false`
  only for `off`, kept as a derived protocol-v1 compatibility field. No UI
  surface infers the level from `is_enabled`; both surfaces read `level`
  directly.
- **Isolation rule unchanged and reverified for all four levels:**
  `message.thinking` is never read by `backend.py`'s stream loop - only
  `message.content` becomes a `ResponseToken`. Task 1's live spike (28/28
  requests) and the existing real-bus regression test
  (`tests/test_main.py::test_thinking_chunks_never_reach_tts_through_real_bus_wiring`)
  both confirm no reasoning data reaches `ResponseToken`, history, TTS, or
  any UI/log surface at any level.
- **Manual end-to-end verification (2026-07-13, human-run against a live
  Ollama endpoint): passed.** Direct selection of all four levels in
  Control Center, cycling by hotkey and touchstrip, a hotkey/touchstrip
  cycle right after a direct Control Center selection continuing from the
  selected level, audible 1/2/3 `thinking_on` sequences and the single
  `thinking_off` cue, one accepted request at each level, a level change
  mid-response applying only to the next turn, no spoken or displayed
  reasoning across text/voice/screenshot turns, and restart returning the
  level to `off` - all confirmed. The same session's review also caught
  and fixed the two bugs recorded above (source tagging, optimistic
  initial selection).

## Architecture v1.7.3 (reasoning-mode prompt sections)

Optional `[prompts].reasoning_low`, `reasoning_medium`, and `reasoning_high`
provide level-specific system-prompt material. `off` intentionally has no
matching field and uses the base prompt only. Since the 2026-09-26 generation
profiles these are `[generation.dialog.low|medium|high].prompt`; the `@file`
grammar below applies to every profile `prompt`.

- Each optional field is either non-empty literal text or a prompt-only
  `@file-path` reference. References are always resolved under the base
  config's `./.jarvis/` directory; a leading slash remains inside that root,
  `..` is rejected before resolution, and unreadable, non-UTF-8, directory, or
  blank targets fail startup with `ConfigError`. `@` always denotes a
  reference, so a literal beginning with it is unsupported.
- `MemoryFileLoader` remains responsible only for the session-sampled base
  prompt and its `self.md`/`memory.md` material. At an accepted turn,
  `Orchestrator` samples `ReasoningLevel` once, uses that same value for the
  Ollama `think` request and for selecting the optional section, then appends
  the section after the session prompt. Therefore a level change cannot alter
  an in-flight request, while a context reset still resamples the base and
  memory prompt material as before.

## Architecture v1.3.2 (current-turn time context)

See [tasks/done/task-v1.3.2-time-context.md](tasks/done/task-v1.3.2-time-context.md).
Gives the model situational awareness of local date/weekday/time on every
turn. Deliberately unrelated to the not-scheduled heartbeat/proactive mode
(dual-context architecture is that feature's blocker - see the 2026-07-13
project memory note); this task is current-turn only.

- **New pure module:** `time_context.py`'s `format_time_context(epoch:
  float) -> str`, no bus wiring, no project-module dependencies - same
  shape as `language_segments.py`/`speech_markup.py`. Format:
  `"{weekday_ru}, {isoformat}"`, e.g.
  `понедельник, 2026-07-13T14:35+01:00`. `datetime.fromtimestamp(epoch)
  .astimezone()` attaches the local system tzinfo; `.isoformat
  (timespec="minutes")` renders an explicit numeric UTC offset. The weekday
  name comes from a hardcoded Russian table indexed by `dt.weekday()`, not
  `strftime("%A")`/`%Z` - both depend on the OS locale/timezone-abbreviation
  table, unreliable on Windows.
- **Why an explicit numeric offset, not a bare local time or raw epoch:**
  during a DST fall-back transition the local wall clock genuinely repeats
  an hour (e.g. in the UK, 01:30 BST is chronologically before 01:15 GMT
  even though "01:30" > "01:15" as bare numbers). An explicit offset keeps
  the two instants distinguishable; a raw epoch would too, but pushes exact
  calendar/weekday arithmetic onto the model, which `gemma4:12b-it-qat` is
  not expected to do reliably.
- **Injection point:** `Orchestrator._start_turn()` (`app.py`) appends the
  formatted string as a second `system`-role message, immediately before
  the turn's `user` message (closest to the query, not buried ahead of a
  potentially long history block). `self._current_turn_history_text` stays
  exactly `history_text`; the time-context string never reaches
  `ConversationHistory.add()` - current-turn only, mirroring the existing
  `media_b64` pattern applied to time instead of images. Every turn source
  (voice, clipboard) gets this for free since both already funnel through
  `_start_turn()`.
- **Clock source:** the existing `Orchestrator._clock` constructor seam
  (`Callable[[], float] | None`, defaults to `time.time`), already used for
  `ModelRequestStarted.timestamp` - no new seam needed.
- **Known accepted limitation, not fixed here:** because history storage
  never records the time-context string, no two turns' timestamps are ever
  compared directly by the model. The one indirect leak: if a turn's spoken
  answer states a time in words (e.g. "сейчас 01:30") and that literal
  answer text is later resent as accumulated assistant history, a later
  turn taken within the same DST fall-back hour could show an
  apparently-earlier time next to that older spoken answer. Narrow window
  (once a year, one hour, only if the user is discussing time-of-day
  exactly then) - accepted as-is, the same way the project already accepts
  a documented, narrowed-but-not-eliminated echo risk elsewhere (see this
  file's Verified facts entry on echo mitigation).
- **No config toggle in this first cut.** Always on.
- **Test-fixture note:** `tests/test_main.py`'s pre-existing
  `Orchestrator` tests used tiny placeholder epoch values (e.g. `123.0`)
  for `clock=` before this task. Since `_start_turn()` now runs every
  turn's epoch through `datetime.fromtimestamp(epoch).astimezone()`, those
  tiny values broke on Windows: `datetime.astimezone()` on a naive
  datetime near the epoch resolves through the CRT `mktime()`, which
  rejects local times that convert to a pre-1970 UTC instant (`OSError:
  [Errno 22] Invalid argument`, reproduced directly against
  `datetime.fromtimestamp(123.0).astimezone()`) - never an issue for real
  `time.time()` values. Fixed by switching those fixtures to realistic
  large epoch values; not a `format_time_context()` bug.
- **Verification status:** automated suite green
  (`tests/test_time_context.py` plus `tests/test_main.py`'s new
  time-context tests). The DST fall-back test forces `Europe/London` via
  `time.tzset()` (POSIX-only) and is skipped on the Windows dev machine;
  it is expected to run on cloud CI. **Human live-Ollama verification:
  passed.** The human confirmed Jarvis correctly answers date/weekday/time
  questions against the real backend - this was also the first real test
  of the Stop Condition's open question (whether Ollama/
  `gemma4:12b-it-qat` honors a second `system`-role message in one
  `/api/chat` call the way a single combined system message would be
  honored): it does, no fallback to concatenating onto the single existing
  system message was needed.

## Architecture v1.4.0 (MCP host core)

See `tasks/done/story-v1.4.0-task-3-mcp-host-core.md`. `src/jarvis/tools/`
is the host side of MCP: client management, tool registry, the single
interception point every tool call goes through, and the switchable
module state. No model wiring, no UI - task 4 wires the registry into the
dialog path, task 5 wires a Control Center switch.

- **Persistent controller, human-approved revision (2026-07-14).** The
  task card originally intended `McpHost` to be omitted entirely from
  `App` when `[mcp].enabled` is false. Implementation review found this
  left nothing for a later live toggle (task 5's Control Center switch)
  to call - by the time the object doesn't exist, there is no `enable()`
  to invoke. `jarvis.app.build_app()` now always constructs `McpHost`,
  regardless of config. `McpHost` genuinely is a client manager - it owns
  `_client_factory`, `_clients`, and the connect/disconnect loop, not
  merely a passive state flag. The revised, narrower invariant "off
  equals the capability does not exist" rests on: at rest (status `OFF`)
  it holds no client objects and has spawned no subprocess -
  `client_factory` is invoked only from inside `enable()`. A
  config/app-construction-level test asserts exactly this: `McpHost`
  exists immediately after `build_app()` but `status == OFF`; after
  v1.6.1 the shared registry may still contain local builtin tools, which
  are not MCP clients and do not spawn subprocesses.
- **Status model: `OFF` / `CONNECTING` / `ON` / `DEGRADED` /
  `DISCONNECTING`**, not a bare enabled bool. `McpModuleStatusChanged` is
  published on every transition - the typed, authoritative signal task 5
  needs; a generic `SystemEvent` alone is not fine-grained or
  guaranteed-ordered enough for a UI to reconstruct engine state from.
  `DEGRADED` covers four distinct causes, all deliberately folded into
  one status rather than given separate states: a configured, enabled
  server that failed to connect; a canonical adapter that does not match
  the provider's discovered name/schema; a tool rejected as a name
  collision with a different, already-registered provider's tool (see
  collision policy below); and a previously-healthy provider whose
  `call_tool()` raised mid-session (a transport/session failure,
  distinguished from the provider's tool merely reporting `isError: true`
  in a normal result - only the former pulls that provider's tools from the
  registry and marks the module degraded).
- **Admission gate, not a bool read directly by `dispatch()`.**
  `McpHost` tracks `_admitting`/an in-flight count/an `asyncio.Event`
  drain signal. `disable()` closes admission synchronously (no `await`
  between the status check and the flip) before doing anything else, so
  no concurrently-running `dispatch()` call can observe a stale "open"
  gate; only after every already-admitted call finishes does teardown
  touch a client. `enable()`/`disable()` are additionally serialized by
  one `asyncio.Lock`, so two concurrent toggles (a config-driven startup
  enable racing a UI click, or two rapid clicks) cannot both run the
  connect/disconnect loop at once.
  Status-event ordering was fixed to match the gate exactly, after a
  human review round caught it publishing out of order: `enable()` opens
  admission *before* publishing `ON`/`DEGRADED` (otherwise a subscriber
  reacting to the event the instant it fires could dispatch and see "MCP
  is disabled" despite the status it just received); `disable()` closes
  admission and publishes `DISCONNECTING` *before* awaiting the drain
  (otherwise `.status` would read a stale `ON`/`DEGRADED` for the entire
  drain window even though admission was already closed).
- **Tool-name collision policy: reject, not last-write-wins.** If two
  providers declare the same tool name, the later registration is
  rejected outright and the earlier provider keeps the name - tool names
  are the model-facing namespace (task 4's flat presentation), so
  last-write-wins would make identity depend on connection order and a
  later disconnect could delete a name a different, still-connected
  provider still legitimately owns. The rejecting server is marked
  `DEGRADED`, not disconnected - its other, non-colliding tools still
  register normally.
- **Canonical provider adapters (task 6, human-approved 2026-07-14).** A
  server may declare per-process `env` and a `tool_adapters` table. An empty
  adapter table preserves the generic MCP pass-through behavior; a non-empty
  table is an allowlist keyed by upstream tool name. Each entry maps that
  provider-specific declaration to one stable public name, may replace its
  description, exposes only selected model arguments, and may inject fixed
  provider arguments. The projected public JSON schema removes fixed and
  hidden arguments and rejects additional properties. Dispatch validates the
  public arguments before publishing `ToolCallStarted`, calls the upstream
  name with fixed arguments applied, and records the actual outbound arguments
  in the typed audit event. A configured upstream tool that is absent or has
  an incompatible schema marks the module `DEGRADED`; it is never reported as
  a healthy empty capability. This keeps DDGS's `search_text` and Qdrant's
  `qdrant-find` names below the model-presentation layer.
- **DDGS reviewed multi-backend launcher (human-approved and verified
  2026-07-15).**
  Human live testing of pinned DDGS 9.14.4 showed its DuckDuckGo text backend
  returning `DDGSException('No results found.')` for a normal query. The same
  command failed outside Jarvis, isolating the problem to the provider. DDGS
  hardcodes `POST` for that backend even though its base search engine already
  supports `GET`; the upstream GET change (`deedy5/ddgs#460`) was closed
  without merging.
  `examples/mcp/ddgs_get_mcp.py` therefore changes only that text engine's
  process-local `search_method` to `GET` before starting DDGS's standard MCP
  stdio server. The GET-only retry still returned an error in human testing.
  The approved follow-up uses the explicit set from `deedy5/ddgs#390`:
  `duckduckgo,wikipedia,brave,mojeek,yahoo,yandex`. This is DDGS aggregation,
  not a strict ordered fallback: DDGS may query multiple engines, merge their
  results, and stop after satisfying `max_results`. The launcher validates
  that every reviewed engine exists, accepts a future upstream DuckDuckGo
  `GET` as a no-op, and fails explicitly if the expected backend or method
  contract disappears. It never edits the provider environment or enables
  DDGS `auto`.

  Human live verification on 2026-07-15 confirmed this fixed multi-backend
  profile working end-to-end through Jarvis. Three voice-triggered
  `web_search` calls completed with `error=False` for an English live-score
  query, a Russian exchange-rate query, and an English weather query; measured
  provider times were 1.05 s, 10.88 s, and 1.42 s. Each call was followed by a
  successful model request and spoken answer. This establishes DDGS as an
  acceptable keyless demonstration provider, not as a production-reliability
  guarantee: the upstream search contracts are unofficial and availability
  may vary. If the fixed set breaks in later use, record the concrete failure
  in a bug report; self-hosted SearXNG remains the documented replacement
  candidate.
- **Task-6 live-verification boundary (human decision, 2026-07-15).** The
  owner previously verified read-only local Qdrant end-to-end and verified the
  DDGS success path above on the same host. Those are the required live checks
  for the initial demonstration. The optional LAN profile is a reviewed
  configuration example, not a claim that a separate LAN topology was tested.
  Transport failure, `DEGRADED` state, disconnect/toggle-off races, and the
  `local`/`lan`/`internet` projection contract are verified by the pure
  automated suite with test doubles; they are not additional required
  hardware drills. This split is deliberate: v1.4.0 claims a working initial
  read-only tool demonstration and deterministic host lifecycle behavior, not
  production availability of third-party providers. Any later live mismatch
  is handled as a focused bug report rather than pre-emptively expanding the
  task-6 hardware matrix.
- **Localization.** Every `ui_message` published by `jarvis/tools/`
  goes through `jarvis.ui.text`'s catalog under the existing
  `[ui].language` contract (see Architecture v1.2.11) - `ui_language` is
  threaded from `settings.ui.language` into `McpHost`/`ToolDispatcher` at
  construction. No hardcoded prose in either module; rejection reasons in
  particular are dedicated catalog keys per reason (disabled/unknown-tool/
  tool-disabled/provider-not-connected), not a raw English string
  interpolated into a localized sentence.
- **Cancellation is handled explicitly.** `asyncio.CancelledError` does
  not subclass `Exception`. Once `ToolCallStarted` has been published,
  cancellation at any later await - including the human-readable start
  event before `call_tool()` - completes exactly one correlated outcome
  (`ToolCallFinished` + `SystemEvent`) before re-raising. Outcome
  publication itself is shielded from caller cancellation, so a partial
  pair cannot be left behind. Cancellation during server discovery also
  disconnects the just-connected client before re-raising, rolls back any
  earlier connections from the same enable attempt, clears the registry,
  and returns the host to `OFF`; a connected subprocess can never be lost
  before it reaches `_clients`.
- Typed, correlated contract for watchdog/audit consumers
  (`tasks/backlog/mcp-egress-watchdog.md`): `ToolCallStarted`/
  `ToolCallFinished` carry a shared `correlation_id`, also attached to the
  paired `SystemEvent` - a consumer must never have to parse the
  localized `ui_message` string to recover which tool, provider, or
  duration a call involved.
- **Declared MCP data boundaries (human-approved 2026-07-14).** Each
  `[mcp.servers.<name>]` declares a default `data_boundary` of `local`,
  `lan`, `internet`, or `unknown`; optional
  `[mcp.servers.<name>.tool_boundaries]` entries override that default for
  mixed-boundary servers. Omission resolves to `unknown`, never silently
  to `local` or `internet`. `McpHost` resolves the effective value while
  registering each tool, and both `ToolCallStarted` and
  `ToolCallFinished` carry it as typed `DataBoundary` data. The value is a
  declared maximum authorized reach, not evidence from packet monitoring;
  the separate egress-watchdog story may later enforce or observe it.
  Task 5's data-source projection treats `local` as on-device, `lan` and
  `internet` as leaving the machine, and `unknown` as explicitly
  unclassified. If a turn uses several tools, its display precedence is
  `internet > lan > unknown > local`; inference locality remains the
  independent `DataLocality` axis.
- `StdioMcpClient` wraps the official MCP Python SDK (`mcp>=1.28`, added
  to `requirements.txt`), imported lazily inside the connection-owner
  task started by `connect()` (matching `tts_piper.py`'s precedent) so the
  package's own dependency tree
  (starlette, uvicorn, cryptography, ...) is never pulled in while MCP is
  disabled. `list_tools()` follows `ListToolsResult.nextCursor`
  pagination; `CallToolResult.structuredContent` is preserved through to
  `ToolDispatchResult`, not dropped - both verified against the installed
  SDK's actual field names (`mcp` 1.28.1), not assumed from documentation.
- **One connection-owner task per active stdio client.** The official
  `stdio_client()` transport enters an AnyIO task-group cancel scope, which
  must exit in the same asyncio task that entered it. Startup `enable()`
  and Control Center lifecycle actions run in different tasks, so storing
  an `AsyncExitStack` in the caller and closing it later is invalid.
  `StdioMcpClient` now starts a dedicated owner task on `connect()`; that
  task enters and exits both SDK contexts, while public `connect()` and
  `disconnect()` only start, signal, and await it. This preserves the
  existing host API and makes cross-task runtime toggles safe.
- **`McpTransportError` boundary (added after a human review round caught
  the original code treating every exception from `call_tool()` as fatal
  transport death).** Read against `mcp.shared.session.BaseSession.
  send_request()`'s actual source (installed `mcp` 1.28.1): a JSON-RPC
  error reply and a request that timed out waiting for a reply are both
  raised by the SDK as `mcp.McpError` - the session is provably still
  alive in both cases, only that one request failed. A genuinely broken
  transport instead surfaces as one of anyio's own stream exceptions
  (`BrokenResourceError`/`ClosedResourceError`/`EndOfStream`) on the
  memory-object streams `stdio_client()` pumps the subprocess through.
  `StdioMcpClient.call_tool()` catches exactly that family (plus a bare
  `OSError` as a safety net) and re-raises as `McpTransportError`; every
  other exception, including `McpError`, propagates unchanged.
  `ToolDispatcher` only calls `on_transport_error()` (which degrades the
  module and pulls the provider's tools in `McpHost`) for
  `McpTransportError` specifically - a normal per-call failure now fails
  only that call (`SystemEvent` level `WARN`), while `McpTransportError`
  still gets `ERROR` and the host-level reaction. This is a best-effort
  boundary based on reading the SDK's source. Per the task-6 verification
  decision above, broken-transport degradation is covered by the automated
  host/dispatcher suite and has not been claimed as a live broken-pipe fact.
- Verified via 89 tests across `tests/test_tools_registry.py`,
  `tests/test_tools_interception.py`, `tests/test_tools_host.py`, and
  `tests/test_tools_mcp_client.py` (plus dedicated `[mcp]` config-parsing
  coverage in `tests/test_config.py` and app-construction coverage in
  `tests/test_main.py`), all with fake MCP clients/SDK transport objects -
  no real subprocess or network. Includes direct reproductions of every
  race a human review round found live (concurrent `enable()`, dispatch
  admitted mid-`disable()`, stale status during the drain window).
  `python -m pytest` passes.

## Architecture v1.4.0 (model presentation layer)

See `tasks/story-v1.4.0-task-4-model-presentation-layer.md`. The dialog path
now presents task 3's registry to Ollama and owns the bounded, current-turn
tool round trip; MCP clients remain reachable only through
`ToolDispatcher.dispatch()`.

- `[mcp].presentation_strategy` selects `native` (the measured default) or
  `prompt`; `[mcp].max_tool_calls_per_turn` is a positive integer with default
  `3`. Multiple native calls returned together execute sequentially and
  consume the same per-turn budget.
- `dialog/tool_presentation.py` owns both model-facing strategies. Native
  presentation maps each enabled `RegisteredTool` to Ollama's flat `tools`
  namespace and preserves its JSON schema verbatim. Prompt presentation adds
  a system-role declaration plus an exact one-call-or-final-answer JSON
  contract; its result follow-up uses the user role, matching the task-1
  measured fallback contract. Disabled tools are not offered.
- `OllamaBackend.iter_chat()` is the transport-only raw-chunk seam. It may
  carry a tools payload prepared by the presentation layer but never chooses
  declarations, parses calls, or dispatches. The legacy `chat()` path now
  consumes the same seam and preserves its prior payload and event behavior.
- Off/empty identity is structural: when the registry has no enabled tools,
  `ToolAwareDialog.chat()` delegates directly to the legacy `backend.chat()`
  with the original messages, media, and reasoning level. No `tools` key and
  no prompt addition exists on that path.
- Native final-answer text remains streamed to `ResponseToken` consumers as
  chunks arrive. A native response whose first semantic data is a tool call is
  buffered and never published; tool metadata and any accompanying content
  therefore cannot reach history, visible response text, or TTS. If answer
  text starts first, that response is committed as the final-answer stream and
  any later malformed tool-call metadata is ignored rather than retroactively
  turning already-spoken text into a tool round trip. Prompt-strategy JSON is
  necessarily buffered until its envelope can be parsed; only the extracted
  `final_answer` is published.
- Tool results and errors are appended only to the in-memory message list for
  the current turn. **Current-turn media must survive every stateless tool-loop
  request (human-approved correction, 2026-07-14).** Live DDGS/Qdrant testing
  disproved the original first-request-only rule: after a tool call, the next
  `/api/chat` request contained only the `[голосовое сообщение]` placeholder,
  so the model could correctly complain that it had not received audio.
  `ToolAwareDialog` now materializes media once on the original user message
  in its loop-local message copy. Every tool-result or forced-final follow-up
  therefore carries the same user media, while no media is attached to the
  assistant/tool/system messages or persisted to `ConversationHistory`. The
  repeated payload and media evaluation cost are accepted: Ollama's API is
  stateless, so dropping the originating request changes the meaning of the
  turn.
- Budget exhaustion, malformed calls, and dispatch failure append honest
  context and trigger exactly one request with native tools removed and an
  explicit no-more-tools instruction. A failed real dispatch stops that
  response's batch immediately: every later requested call is represented in
  model context as not executed, but never reaches `ToolDispatcher`. If the
  model still returns a call or a malformed response, the layer emits a short
  deterministic failure answer and completes the turn; arbitrary model output
  cannot extend the loop.
- Intermediate tool-request responses never publish `ResponseComplete`.
  Exactly the final answer does, including the existing zero-metrics fallback
  when its stream ends without `done: true`, preserving the v1.2.3 turn-
  termination guarantee.

## Architecture v1.4.0 (Control Center MCP surface)

See `tasks/done/story-v1.4.0-task-5-control-center-mcp-surface.md`. The existing
local WebSocket `state`/`control` channels now expose MCP without adding a
second transport or allowing the browser to infer engine state.

- `McpModuleStatusChanged` is the only live toggle-state authority. The UI
  sends a target boolean but does not update optimistically; snapshots and
  deltas render `off`, `connecting`, `on`, `degraded`, or `disconnecting`.
  `off` always carries an empty tool list. `on`/`degraded` may carry the
  registry's read-only tool snapshot; transition states mark entries
  unavailable.
- `StatusConsoleApi` calls `McpHost.enable()`/`disable()` on the engine loop,
  then persists the host's confirmed `enabled` result to `[mcp].enabled` in
  `config.ui.toml`. `update_ui_config_mcp_enabled()` preserves every existing
  UI override and, when the file is absent, creates only the MCP section; a
  toggle cannot materialize effective model, microphone, UI, VAD, or TTS
  values as new overrides. This is a narrow live-lifecycle exception to the
  general restart-to-apply config rule; there is still no file watcher or
  generic runtime config reload.
- The turn data-source projection resets to `local_only` on
  `ModelRequestStarted` and consumes only typed
  `ToolCallStarted.data_boundary`. Its precedence is
  `internet > lan > unknown > local`; rejected calls that never publish
  `ToolCallStarted` cannot falsely mark a turn as off-machine.
  `VisibilityMode` and inference `DataLocality` remain independent state
  fields and are never mutated by this projection.
- Tool call/outcome `SystemEvent` messages continue through the existing
  event panel. No separate audit window or untyped parsing path was added.

## Architecture v1.5.0 (dialog journal)

See [tasks/done/story-v1.5.0-dialog-journal.md](tasks/done/story-v1.5.0-dialog-journal.md).
The journal is a local, append-only record parallel to the model-facing
conversation history. It is not fed back into model context.

- Each session is stored as a JSONL event log. Events preserve source,
  timestamp, text, media references, and a reserved nullable `transcript`
  field. Voice audio and screenshots remain binary files beside the log;
  they are never embedded in JSONL.
- Each successfully parsed raw event has a derived `JournalEventRef` of its
  event `session_id` and zero-based position among valid lines in that log.
  Corrupt lines are counted but do not consume a position. References travel
  through replay and append notifications only; they are not serialized into
  or added to immutable JSONL events.
- `JournalRecorder` queues writes away from the turn-critical path. The
  journal store and its SQLite FTS5 index are rebuildable from the raw logs.
  The index covers assistant answers only; user turns, system provenance
  events, and future transcripts are not searchable in v1.5.0.
- The journal is not passively fed back into model context. The explicit
  exception introduced by v1.5.3 is user-initiated session fork: Jarvis starts
  a new session with a verbatim, text-only tail seed from the selected source
  session, plus deterministic provenance. The source journal log is not
  appended to or rewritten.
- Search accepts an answer query and an optional date range. Russian search is
  exact/prefix matching only because SQLite FTS5 has no Russian stemming;
  morphology and semantic search remain later work.
- The Status Console exposes sessions, feeds, media, and search through the
  existing authenticated local HTTP transport. Live `journal_event` updates
  use the existing state WebSocket channel. Journal media is served through
  that transport, never through `file://` URLs.
- The Journal view is a second Status Console view with a live,
  bottom-anchored feed, HTML5 audio tiles, date/query search, safe snippet
  highlighting, and jump-to-session-context. Hidden mode replaces the whole
  view with a neutral placeholder; transport endpoints and live pushes are
  suppressed as a second privacy boundary.
- v1.5.0 ships without automatic journal retention or pruning. Logs, audio,
  and screenshots therefore grow until the user removes them manually. The
  disk-growth/privacy policy remains an explicit open question, recorded in
  [tasks/bug_reports/2026-07-17-journal-retention-policy.md](tasks/bug_reports/2026-07-17-journal-retention-policy.md).
- A separate release-preparation edge case remains open: microphone shutdown
  can race a blocking executor read. It is recorded in
  [tasks/bug_reports/2026-07-17-shutdown-microphone-executor-race.md](tasks/bug_reports/2026-07-17-shutdown-microphone-executor-race.md)
  and is outside the journal data/UI contract.

## Architecture v1.5.2 (Journal UX pack)

See [tasks/done/story-v1.5.2-journal-ux-pack.md](tasks/done/story-v1.5.2-journal-ux-pack.md).
The Journal view is now an action surface on top of the v1.5.0 journal, while
the journal's append-only normal-operation contract remains intact.

- `POST /api/journal/input` accepts typed text through the existing
  authenticated local HTTP transport. Hidden mode is enforced in the
  transport before the text reaches the orchestrator. Accepted text enters
  the shared `_start_turn()` path as `TurnSource.TEXT_INPUT`, records as a
  `dock` user journal event, and never consumes a pending screenshot.
  Empty, busy, and over-limit submissions return structured rejections; typed
  over-limit text is rejected, not truncated. The length cap reuses the
  configured clipboard cap, but clipboard semantics remain truncation with a
  marker because the source is external.
- The Journal input dock sends by button or Enter, keeps text on rejection,
  and relies on live `journal_event` pushes for the feed update. Shift+Enter
  inserts a newline. Hidden mode suppresses the whole dock with the rest of
  the Journal view.
- Assistant answers expose a UI-only copy control that copies the recorded
  answer text. Arbitrary fragments remain normal browser/WebView text
  selection plus Ctrl+C; no transport path or custom selection model exists.
- A voice turn that consumes a pending screenshot records both the WAV and
  the exact PNG bytes sent to the model on the same user journal event.
  Thumbnails render those image media references through the existing
  authenticated media endpoint; no `file://` URLs or backend resizing are
  introduced.
- `JournalStore` reports total and per-session disk usage and can delete a
  whole existing session directory. Deletion is manual, per-session, and
  explicit; no retention schedule or automatic cleanup exists in v1.5.2.
  The active-session guard lives in the transport, using the recorder's
  current session id, while the store remains a file store with no runtime
  dependency.
- The SQLite FTS index is kept consistent by targeted deletion of the
  deleted session's rows. A full rebuild remains a recovery path, not the
  routine deletion path.
- Privacy and locality boundaries are unchanged: every new endpoint uses the
  existing token-authenticated local transport and returns `hidden` while
  Hidden is active. No new network capability is added.

## Architecture v1.5.3 (Memory layer A)

See [tasks/story-v1.5.3-memory-layer-a.md](tasks/story-v1.5.3-memory-layer-a.md).
The Journal view now provides the first explicit memory-across-sessions
surface while preserving the append-only journal invariant.

- Session continuation is a fork, not in-place continuation. `POST
  /api/journal/sessions/{session_id}/fork` validates the selected source
  session through the authenticated local transport, rejects Hidden/busy/
  unknown/oversize cases structurally, clears the live model-facing history,
  and seeds a new session from the selected source session's verbatim text-only
  tail. Oldest turns are dropped first to fit `[memory].fork_seed_max_chars`;
  once a turn no longer fits, every older turn is dropped too, so the seed is
  never a middle-holed selection. A fork is rejected for oversize only when the
  newest seedable turn itself exceeds the budget. No turn is split,
  summarized, or generated.
- The fork prepends one deterministic system history line stating that this
  session continues an earlier conversation and giving the source session's end
  timestamp in the same weekday + ISO 8601 format as the current-turn time
  context. The source session log is never appended to or rewritten.
- The new journal session records exactly one `role="system"`,
  `source="fork"` provenance event with `metadata.continued_from` and the seed
  drop report. The seed report separates `skipped_events` (events with no
  model-facing text) from `excluded_events` (intentional provenance exclusions).
  Seeded user/assistant turns are not replayed aloud and are not re-recorded as
  fresh journal events.
- When forking a session that already contains provenance, `source="fork"`
  system events are retained as part of the seed chain, but
  `source="context"` blank-context markers are skipped because they only
  describe the UI boundary and do not carry source conversation content; these
  markers are counted as `excluded_events`, not `skipped_events`. Amended
  2026-09-30 (v2.0 task 2): `source="mcp_canvas"` events are excluded and
  counted the same way, so forking an MCP-only session yields an empty seed
  with an honest drop report.
- Blank context creation is also explicit. `POST /api/journal/context/new`
  clears the live model-facing history, resamples the session-start system
  prompt/memory snapshot, and creates a new journal-visible session
  immediately with one `role="system"`, `source="context"` provenance event
  carrying `metadata.kind = "new_context"`. The next typed/voice turn appends
  to that session; no source journal session is mutated.
- `memory/self.md` and `memory/memory.md` are local UTF-8 curated files by
  default, configurable through `[memory].root`, `self_file`, `memory_file`,
  `self_max_chars`, and `memory_max_chars`. Missing or empty files inject
  nothing. Over-cap files are truncated for prompt injection only with a
  warning; the disk file is not modified by loading.
- System prompt composition is sampled at session start: process start,
  explicit blank context creation, context reset, and fork. The base
  `[prompts].system` comes first, then `self.md`, then `memory.md`, each
  inside fixed delimiters. Mid-session edits do not affect the live session
  until the next session start.
- The Journal view exposes both files through fixed-id authenticated
  `GET`/`PUT /api/memory/files/{self|memory}` endpoints and a plain-text
  memory panel. Writes are explicit, exact, cap-checked, and atomic
  temp-file-plus-replace operations; the API never accepts arbitrary paths and
  never silently writes truncated content. The local v1.5.3 write contract is
  last-write-wins across multiple clients: there is no version check or
  cross-window conflict resolution. The UI preserves edits typed into the same
  textarea while a save request is in flight.
- Share memory only through a directory link to the memory root (for example
  an NTFS junction), never a file link to `memory.md` or `self.md`. The
  temp-file-plus-replace write (`_atomic_write_text`, `memory/files.py`)
  replaces the link itself, so a file-linked copy silently diverges after the
  first write.
- Hidden mode suppresses fork and memory-file surfaces in the transport and
  clears memory editor DOM content in the UI. Runtime locality is unchanged:
  all new work is local files plus the existing authenticated local transport,
  with no new network capability.

## Architecture v1.6.0 (file attachments)

See [tasks/done/story-v1.6.0-file-attachments.md](tasks/done/story-v1.6.0-file-attachments.md).
File attachments extend the Journal input dock's local turn-submission surface;
they do not add a second chat surface, hotkey, cloud upload path, or `file://`
access.

- `POST /api/journal/input` keeps the v1.5.2 JSON body contract for typed
  text and additionally accepts `multipart/form-data`. Multipart requests use a
  `text` field for optional typed text and file parts for uploaded attachments.
  Text-only multipart requests fall back to the same text-input submitter and
  return the same accepted/rejected result shape with `files: []`.
- The endpoint is local and token-authenticated like the rest of the Status
  Console transport. Hidden mode is enforced before parsing the request body,
  so hidden typed text and hidden attachment bytes cannot reach the attachment
  planner or orchestrator.
- Transport owns only the streaming guards that must happen before file bytes
  are retained in request state: total attachment bytes and attachment part
  count. File bytes count against `MAX_TOTAL_UPLOAD_BYTES_PER_TURN`; the
  multipart `text` field does not. Per-class limits, supported formats,
  text-file truncation, audio probing, and human-readable rejection reasons
  remain the attachment planner's contract.
- Uploaded filenames are treated as untrusted metadata. The transport reduces
  them to basenames before constructing `AttachmentUpload`; the planner and
  orchestrator never receive client directory paths.
- Multipart responses return final turn state at top level:
  `status: accepted|rejected` and `reason`. `files` is always present on the
  multipart path and contains one result per uploaded file with
  `status: accepted|warning|rejected`, `filename`, `class`, `warnings`, and a
  rejection `reason` when applicable. Transport-level count rejections use the
  same human-readable sentence style as planner rejections.
- The Journal input dock is the only v1.6.0 upload UI. It exposes an Attach
  button, drag-and-drop target, selected-file list with remove controls, and
  per-file result rows after the API answers. It does no client-side policy
  enforcement beyond collecting browser `File` objects; supported formats,
  byte caps, truncation, audio duration, and rejection messages remain server
  contracts. Hidden mode clears any selected files and blocks submission before
  file bytes can be sent. A document-level file drag/drop guard also prevents
  the WebView's default file-navigation behavior, including while the Journal
  dock is hidden.
- The first-iteration supported upload classes are text (`.txt`, `.md`,
  `.csv`, `.json`, `.log`), image (`.png`, `.jpg`, `.jpeg`), and audio
  (`.wav`, `.mp3`). Text is decoded as UTF-8 and capped at 20000 model-facing
  characters with an explicit truncation marker. Images are sent as-is after a
  PNG/JPEG signature sniff, with no resize/recompression dependency. Uploaded
  audio is decoded through the existing `soundfile`/`torchaudio` stack,
  normalized to 16 kHz mono WAV clips, and split into deterministic <= 30 s
  chunks up to the 90 s per-file cap.
- Human release verification on 2026-07-20 confirmed the v1.6.0 attachment
  paths through the Status Console Journal against local Ollama: text
  attachments, a real JPG image, and uploaded speech audio are accepted and
  reach the model through the intended local media path; unsupported files are
  rejected without starting a model turn; text truncation, audio chunking, and
  audio size/duration controls are visible to the user.
- Accepted image media and normalized uploaded-audio clips use the same
  current-turn `images` payload list as screenshots and microphone audio.
  Images are ordered before audio clips within an attachment turn. Attachment
  media is not stored in `ConversationHistory` and is not written as journal
  binary media; the journal records the composed text with source
  `attachment`.
- Oversize request paths for `/api/journal/input` return JSON `413`:
  `status: rejected`, `reason: request_too_large`, `actual_bytes`,
  `max_bytes`, and `files: []`. The outer aiohttp request-size guard and the
  streaming attachment-byte guard are both mapped to this JSON shape.
- The orchestrator attachment entry point returns structured
  `accepted`, `busy`, or `no_accepted_content` results. The transport maps that
  result to HTTP response state and does not inspect the orchestrator's busy
  flag directly.

## Architecture v1.6.1 (builtin tools and delegated control)

See [tasks/story-v1.6.1-builtin-tools-delegated-control.md](tasks/story-v1.6.1-builtin-tools-delegated-control.md).
Builtin tools extend the existing v1.4.0 tool path with in-process local
providers. They do not add network capability, subprocesses, or a second
dispatch path.

- Builtin tools register in the same `ToolRegistry` as MCP tools under the
  reserved provider name `builtin`. `[mcp.servers.builtin]` is rejected during
  config parsing so an external MCP server cannot claim that identity.
  `RegisteredTool.provider_kind` distinguishes `builtin` from `mcp` for the
  Control Center without changing the flat model-facing tool namespace.
- `ToolDispatcher.dispatch()` remains the single interception point for every
  model-requested tool call. It resolves the registered provider, applies a
  provider-specific admission gate, publishes the same correlated
  `ToolCallStarted` / `ToolCallFinished` audit events, and emits the paired
  localized `SystemEvent`. Builtin calls use `data_boundary = local` and
  dispatch to an in-process object; MCP calls still require an enabled MCP
  provider client.
- MCP off still means no MCP clients, no MCP server processes, and no external
  tool capability. It no longer means the shared registry is empty: builtin
  tools stay registered and callable while `McpHost.status == OFF`. MCP
  enable/disable/degraded transitions clear only MCP providers' tools and do
  not drop or duplicate builtin registrations.
- The Control Center tool list projects the shared registry. Builtin tools are
  visible with a distinct provider label, remain available when MCP is off,
  and use the same per-tool enable/disable path as MCP tools.
- Delegation is strictly allowlisted. The model may only delegate these local
  changes: set the reasoning level, append/replace `memory.md`, and
  append/replace `self.md`. Privacy-relevant controls are not delegable:
  microphone sleep, Open/Hidden visibility mode, MCP module toggles, and MCP
  server enablement remain user controls only.
- `set_reasoning_level` accepts exactly `off`, `low`, `medium`, or `high`.
  It calls the single state owner, `ReasoningLevelState.set_level(...,
  source="TOOL")`. The existing sampled-at-turn-start contract is unchanged:
  the change applies from the next accepted turn, while the current turn's
  confirmation is a normal tool round trip. UI honesty still comes from the
  existing `ReasoningLevelChanged` event.
- Memory writes use one builtin `remember` tool with explicit `file`
  (`memory` or `self`), `mode` (`append` or `replace`), and `content`
  arguments. Writes go through `MemoryFileRepository`; no tool path accepts
  arbitrary paths or bypasses the per-file caps. Append joins
  non-empty files with a deterministic blank-line separator. Successful
  replace writes first save the previous file content to the same directory as
  `memory.md.bak` or `self.md.bak`; this is a single previous-version slot,
  overwritten by the next successful replace, and reported in the tool result
  content plus structured content. Over-cap and empty-content requests return
  normal tool errors and leave the file and backup unchanged. Mid-session
  writes become part of the injected system prompt only at the next session
  start, matching the v1.5.3 memory sampling contract.

## Architecture v1.6.3 (Status Console three-tab layout)

See [tasks/done/story-v1.6.3-status-console-ui-reorg.md](tasks/done/story-v1.6.3-status-console-ui-reorg.md).
A layout story: no new engine state, no transport changes. It replaces the
accumulated scatter of buttons and inline forms with three tabs and records
the criterion that decides where a future control goes.

- **Placement is decided by the nature of the data, not by widget type.**
  `Status` is live engine state and controls that act immediately.
  `Journal` is the conversation surface. `Settings` is cold configuration,
  rarely touched. A new control is placed by that rule, not by taste or by
  which tab has room. The MCP module toggle and tool list are runtime and
  belong on Status even though they look like configuration; the model and
  microphone selectors are cold configuration and belong on Settings even
  though they sit next to runtime chips historically.
- **A status line may only be rendered over the things it governs
  (decision, 2026-07-25).** The tool list applied that placement rule to
  data but not to chrome: builtin tools sat inside the card headed
  "External tools (MCP)" whose status read "Off", so ticking a row there
  enabled the camera under a heading claiming it was off. Tools are now
  grouped by provider kind in `mcp_state_payload()` - `tools` and
  `local_tools` - and rendered as two cards, so the MCP status and its
  button cannot be read as describing anything local. Grouping lives in
  the payload rather than in markup because the honesty claim is the
  engine's to make, not the template's. The camera row additionally
  carries `is_privacy_switch`: it drives camera state rather than mere
  availability, and cross-cutting rule 9's non-delegable privacy controls
  are only genuinely held by a user who can read them correctly.
- **A tool row states only what its checkbox cannot (decision,
  2026-07-25).** Writing "on"/"off" beside a checkbox duplicates it, and
  that duplication was the original defect: one word covered both "the
  user switched this off" and "the provider cannot serve it", so a
  perfectly available builtin tool read as unavailable. Only
  unavailability is written now - the checkbox refuses to move and cannot
  say why. The same review rejected a color accent on the camera row: a
  tinted row reads as decoration or as a state and cannot say what makes
  it different, so meaning belongs in the words. Toggling republishes the
  whole registry through `ToolEnablementChanged`, which deliberately
  carries no payload and fires even for a toggle the engine rejects as
  stale, because the click has already moved the box in the browser.
- **The console carries two vocabularies on purpose (decision,
  2026-07-25).** The tool list is a list of permissions, so its rows name
  capabilities in the interface language - "Camera access", not
  `capture_camera_image`. The events panel keeps printing raw identifiers,
  because it records what actually ran and an audit trail must not be
  paraphrased. A mouse-only tooltip carrying the identifier and the tool's
  description is the bridge between the two, rather than a reason to
  rename either surface. Only tools Jarvis ships get a curated label:
  inventing a friendly name for a third-party MCP tool that reaches the
  network would be worse than showing an ugly true one - the same honesty
  axis as the data-source badge - so a missing label falls back to the
  real name and never to a guess.
- **A tool's `description` now has two audiences, accepted deliberately
  (decision, 2026-07-25).** It is written for the model, which reads it to
  decide when to call the tool, and it is also what a human sees on hover.
  A separate `ui_description` field was rejected as ceremony for a
  single-user product whose owner writes his own config. The boundary that
  keeps this honest: the text stays optimized for the model and the
  tooltip shows whatever that happens to be. It never becomes the
  accessible name either, or a screen reader would read a paragraph of
  model instructions aloud. If the two audiences ever genuinely conflict,
  the answer is the second field - never a rewrite of the model-facing
  string into UI copy.
- Tabs are an unpersisted `data-view` attribute on `<html>`, the same
  mechanism the v1.5.0 journal switch already used. There is no stored tab
  preference and no engine-side view state.
- The global header - brand, `LOCAL`, `LOCAL SOURCES`, and Open/Hidden - is
  visible on every tab. The honesty axis never disappears behind tab
  switching.
- Entering Settings re-fetches model and microphone options, preserving the
  v1.2.4 fresh-on-open contract without a Settings button. The form stays
  restart-to-apply; nothing about `config.ui.toml` changes.
- Context reset exists only as the Journal's explicit "Новый контекст"
  (task-v1.5.3-8). The console's duplicate was removed; the underlying
  `reset_context` command is untouched and the Touchstrip still uses it.
- MCP *server* configuration stays in `config.toml`. The story was drafted
  assuming it was part of the inline settings form and only needed
  relocating; it never had a UI. Building one is feature work, not layout.
- **"Last request to model" is not a Journal duplicate.** The Journal labels
  each message with its source, but has no equivalent for
  `last_request_screenshot` and never shows audio duration, so this record
  is the only place the UI answers "was a screenshot sent to the model". It
  is compressed to a chip strip under the orb state, not deleted. It is
  current state from the state snapshot, not history: it survives reconnect
  and answers "what is true now", which a bounded scrolling log cannot.
- The Status column fits the default 900 px window by density, not by window
  height. The MCP tool list is bounded at 180 px with its own scroll so
  v1.6.1's builtin tools cannot displace Shutdown; raising the window
  instead would have failed on a 1080p display and would not have survived
  the next tool added.
- **The action row is deliberately not bottom-pinned.** A bottom-pinned row
  absorbs the confirmation panel's height out of the column's free space, so
  opening the confirmation moves the Shutdown button up by its own height.
  story-v1.2.10-task-5's guarantee that a confirmation never moves a primary
  action wins over the cosmetics of pinning. Do not re-add `margin-top:
  auto` here.
- `.main` scrolls, so its children carry `flex-shrink: 0`. Without it an
  overflowing column steals height from the orb while its absolutely
  positioned ring keeps its size, producing a round ring around an ellipse.

## Architecture v1.6.4 (two logs: system log and user-facing record)

See [tasks/done/story-v1.6.4-observability-and-logging.md](tasks/done/story-v1.6.4-observability-and-logging.md).
`publish_system_event()` has always taken two texts - a detailed English
`log_message` and a `ui_message` - but only half the wiring existed: logging
had no file handler, so the detailed stream lived on stderr and died with the
process, and `ui_message` never passed through the UI language catalog. This
story finishes the split rather than blurring it. **Place future logging work
by the rule below, not by which surface is easier to reach.**

- **Two logs, two audiences, and neither substitutes for the other.**
  - The *system log* is detailed, English, on disk, rotating, and is not a
    UI surface. It is what a user attaches to a problem report.
  - The *user-facing log* is the console's events panel, in the interface
    language, and it answers "what has Jarvis been doing" for the person
    using it.
- **English is correct for the system log and is not a localization gap.**
  It is an engineering artifact, on the same terms as identifiers, commit
  messages, and technical documentation. Translating it would help no one:
  the audience reading it is the audience reading the source.
- **A UI panel is not a diagnostic tool.** The events panel holds 200
  entries in memory, is cleared on every reconnect, and does not exist yet
  when a startup crash happens. Diagnosis is the file's job. This is why the
  panel's bounded budget is not a defect to be fixed by growing it.
- **Content rule, binding on both logs:** record kinds, counts, durations,
  and sizes - never payload content. No transcript text, no clipboard text,
  no image data, no attachment file contents. File names are
  payload-adjacent and stay out of the user-facing log; the system log may
  carry one only as a deliberate, documented decision in the relevant task
  card, never as a default. Automated tests pin this for the paths the story
  added, including one that pins the request payload's exact key set so a
  future content-carrying field fails rather than ships.
- **Log location and bounds are configuration, not a guessed platform
  path.** `[logging].directory` (default `logs`) follows the
  `JournalSettings.root`/`MemorySettings.root` precedent exactly.
  `max_bytes = 2000000` at roughly 90 bytes per INFO line is on the order of
  20000 lines - a long session without a rotation mid-diagnosis - and
  `backup_count = 5` caps the set near 10 MB: small enough to attach to a
  report, bounded so a long session cannot fill a disk. The setting is the
  directory, not the file name; rotation owns file naming.
- **A failure to open the log degrades to stderr with a warning.** Jarvis
  must not fail to start because it could not write a log file.
- **Locality is untouched.** A local file sink opens no socket, so under the
  two-tier runtime locality contract at the top of this file it is not a
  network capability and does not appear on the data-source axis. There is
  no log shipping, no telemetry, and no upload path; sending a log anywhere
  is always an explicit human act of attaching a file.
- **The model-request record is a typed event, not a formatted string.** The
  engine emits the modality kind and, where it has one, the duration; the UI
  localizes from the existing `last_request_*` keys. Pre-rendering engine
  side would either lose the translation or force the engine to know the
  interface language. It is a sibling payload of `system_event_payload()`
  discriminated by an `entry` field, not an extension of `SystemEvent`, so
  no existing producer changes shape.
- **One `ModelRequestSummary`, three projections, no derived duplicates.**
  The chip strip answers "what is true now" and survives reconnect; the
  panel entry answers "what happened" within a bounded history; the system
  log answers "what happened then" and survives process exit. The chip strip
  from task-v1.6.3-4 is not replaced by the panel entry - they answer
  different questions.
- **The system log's request line does not go through
  `publish_system_event()`**, and this is deliberate. That function's
  guarantee is that one occurrence reaches both sinks together; here the
  panel already has a typed localized entry, so sharing the call would
  render every turn twice - once localized, once as a raw diagnostic. The
  formatter therefore lives in its own `core/model_request_log.py` rather
  than inside `system_log.py`, whose docstring promises the opposite
  invariant. Do not "simplify" it back into the shared helper.
- The request line is written *before* the backend call, because a request
  that hangs or crashes the backend is exactly the case the file exists for.
- **Hidden mode is unchanged.** The events panel has no
  `data-visibility="hidden"` rule and stays visible, which is acceptable
  only while its entries carry modality names and nothing else. If an entry
  ever needs to say something more specific, the Hidden rules must be
  revisited first - that is a stop-and-ask, not an inline decision.

## Architecture (microphone device identity and capture failure)

Added 2026-07-25 by `tasks/done/story-microphone-device-identity.md`, closing
`tasks/bug_reports/2026-07-24-microphone-device-name-ambiguous-across-host-apis.md`.
Two decisions, one per half of that report.

- **A device name is not an identifier; the pair (name, host API) is.**
  Windows exposes one physical microphone once per host API and PortAudio
  lists each copy under the same `name`, so asking PortAudio to resolve a
  name raises `ValueError` on a machine where the user owns a Yeti. The
  product now resolves identity itself, in `audio/devices.py`, and passes
  PortAudio an index. No code path may hand a device *name* to
  `sd.InputStream` again - that is the defect, not the symptom.
- **Config carries two fields, not one encoded string.** `[microphone]`
  keeps `device` and gains `host_api`, defaulting to `""`. Empty host API
  means "resolve by name, and fail if that is ambiguous": it keeps every
  pre-existing configuration working untouched wherever the name is
  unique, which is why no migration exists. Rejected alternatives: a
  delimited single string (the delimiter can occur inside a device name)
  and a PortAudio index (stable only within one enumeration).
- **A device has a name and a label, and only the name is identity.**
  Windows hands PortAudio the raw MMDevice resource string for Bluetooth
  hands-free endpoints - `Headset (@System32\drivers\bthhfenum.sys,#2;%1
  Hands-Free%0\n;(Galaxy Buds Live (2A04)))`, embedded newline included.
  `InputDevice.label` is a derived property, never a stored field, so
  what is shown can never drift from what is opened: the selector, the
  manual check's listing, and every resolution error message use the
  label, while config and PortAudio keep the raw name. A label is
  therefore not accepted as a config value - the name is what the driver
  answers to, and one string with two meanings is how this whole class of
  bug started. If hand-writing a Bluetooth name into `config.toml` ever
  becomes a real complaint, the answer is accepting the label as an alias
  with its own ambiguity rules, not blurring the two.
- **Resolution never picks among candidates.** An ambiguous name, an
  unknown name, and a host API that matches nothing are all errors naming
  what was found. Silently taking the first match would choose a host API
  on the user's behalf, and host API choice is not cosmetic here: the
  2026-07-11 wake-recovery fix and the 2026-07-18 post-mute
  degraded-capture finding are both MME-specific.
- **Resolution runs per stream creation.** The loop opens a fresh stream
  for every active period (the MME wake constraint), and a PortAudio index
  is only valid within one enumeration, so resolving once at startup would
  reintroduce staleness on the first reconnect.
- **An unresolvable microphone degrades the module; it does not stop
  startup.** This deliberately departs from the bug report's own
  suggestion of a startup config error. The remedy is the Settings tab,
  which lives inside the console a startup abort would prevent from
  opening. The failure is instead made loud: `MicrophoneCaptureFailed`
  moves the chip to ERROR, one `publish_system_event()` at ERROR from
  source `STT` reaches both the events panel (localized, with the remedy)
  and the system log (the driver's own reason). The device name stays out
  of the panel entry under the v1.6.4 content rule and appears only in the
  file log.
- **There is no retry, and the error state is latched.** A capture loop
  that quietly reopens a device would hide exactly the signal this
  reporting exists to produce; a failed microphone stays failed until
  restart. Sleep/wake does *not* restart it - `toggle_user_sleep()` only
  sets an event that a loop which already exited will never observe - but
  it does keep publishing `MicSleepToggled`. `ModuleHealthTracker`
  therefore latches the failure and ignores later sleep/wake signals for
  the microphone, or an unmute would repaint a dead microphone as
  "listening" and restore the very lie this work removed. The latch is
  per tracker instance, so a restart clears it by construction.
- **There is no "muted but available again" state, and that is what
  settles the sleep toggle's feedback.** Pinned by tests rather than
  argued: a failed loop never re-enters the stream factory on wake, and
  no sleep state is persisted anywhere (`MicrophoneSettings` has exactly
  `device` and `host_api`), so the only transition from unavailable to
  available is a restart, which always comes back awake. A mute pressed
  while the microphone was dead therefore cannot survive to the moment it
  works again - there is nothing to preserve. `AudioInput.capture_failed`
  exposes the latch, and the sleep toggle answers a keypress with the
  stopped-microphone notice (WARN, source `HOTKEY`) plus the sleep cue in
  both directions, because "not capturing" is true either way. The
  original failure keeps its single ERROR report; repeating ERROR per
  keypress would turn the panel into noise.
- A related consequence, verified the same way: muting *before* the first
  stream open defers the whole failure. Capture only proves a device
  broken at the moment it opens one, so a session that starts muted
  reports nothing until the first wake. The error chip can therefore
  appear long after startup, which is honest rather than late - nothing
  was being captured in between.
- **Cancellation is not failure.** `CancelledError` is a `BaseException`,
  so the loop's `except Exception` cannot swallow the shutdown path, and
  reads interrupted by `stop()` or by sleep keep their existing quiet
  returns. A clean shutdown must never announce a microphone failure.

## Architecture v1.7.0 spike (interrupting Jarvis: hotkey default, voice barge-in parked to headphones-only)

Added 2026-07-26 by `tasks/done/task-v1.7.0-1-aec-spike.md` (spike) and
`tasks/story-v1.7.0-barge-in.md` (story, revised the same day after the
spike's result). Roadmap: `tasks/done/roadmap-v1.5.1-v1.8.0.md`, v1.7.0 section.

**Spike verified facts**, human-run on the owner's machine
(`manual/manual_check_aec_spike.py`, `tasks/aec-spike-handoff.md`):

- **Bluetooth headphone playback leaks essentially nothing into the
  microphone.** Eight runs (4 room/distance conditions x silent/interrupt
  scenario) played back through BT headphones - the owner's normal daily
  listening setup - showed near-zero far-end/near-end cross-correlation
  in every run (peaks 0.01-0.05, no stable lag; a real echo path shows
  peaks in the 0.15-0.3+ range with a stable positive lag). Self-hearing
  is already a non-issue for that output path, with no echo cancellation
  of any kind.
- **Desktop speakers on this machine (PC -> NVIDIA HDMI -> TV -> HDMI ARC
  -> soundbar) carry 310-335 ms of far-end/near-end delay**, consistent
  across all four conditions - device/chain buffering latency, not
  acoustic travel time. The spike script's first NLMS implementation
  assumed near-zero latency (a fixed 1024-tap/64 ms window with no delay
  compensation), so it could not see an echo arriving 300+ ms later and
  reported negative "suppression" - a measurement bug in the check
  script, not necessarily a property of the candidate. Fixed by adding a
  cross-correlation delay estimate (`estimate_delay_samples()`) that
  aligns the adaptive filter's window to the true delay before it starts
  adapting.
- **Even after that fix, and after a tuning sweep (taps up to 8192, mu
  down to 0.1), the pure-numpy NLMS candidate suppressed desktop-speaker
  echo inconsistently (-11.29 to +8.37 dB across conditions) and Silero
  VAD still fired on self-heard TTS in all four desktop-speaker
  conditions with no exceptions.** No-go for this candidate on this
  hardware chain. Not retested with a production-grade AEC library
  (e.g. WebRTC's AEC3) - the architectural decision below made that
  unnecessary for this story, not because the candidate was proven to be
  the ceiling of what is achievable.

**Architectural decision (2026-07-26, owner), replacing this story's
original AEC-hard-gate premise:**

- **A hotkey becomes the primary interruption mechanism**, not
  voice-triggered barge-in. It is deterministic and hardware-independent:
  it does not care about acoustics, room, or microphone/speaker
  combination, and needs no echo cancellation of any kind.
- **Voice-triggered interruption is deferred to backlog.** The headphone
  finding still justifies investigating a future opt-in, default-off,
  headphones-only experimental path, but task 4 was deferred on 2026-07-29
  before implementation. There is no voice-barge-in setting, warning, or
  release verification in v1.7.0's hotkey-only slice.
- **General-hardware AEC is parked, not pursued further**, for reasons
  beyond this one candidate's result: unlike a commercial smart speaker
  (fixed, lab-characterized hardware its detector is tuned against),
  this project ships to arbitrary user hardware with no equivalent
  calibration lab, and ambient noise (a washing machine, traffic, birds)
  compounds with imperfect echo cancellation into a strictly harder joint
  problem than noise alone - it does not reduce to the project's existing
  not-currently-speaking noise-robustness problem even when AEC nominally
  "works," because real AEC residual carries its own artifacts. If
  revisited, the natural next step is a production-grade AEC library
  against real hardware, not further tuning of the pure-numpy NLMS spike.

**Implemented hotkey architecture (tasks v1.7.0-2 and v1.7.0-3):**

- `HotkeySettings.interrupt` defaults to `ctrl+alt+i`. Its listener publishes
  `InterruptRequested`; it does not decide engine state from the hotkey
  callback thread. The hotkey is a no-op while no turn is active.
- `Orchestrator.cancel_active_turn()` and `_cancel_current_turn()` are the
  single cancellation path. They stop the backend task and call
  `TtsOutput.cancel()` before resolving the turn end, so queued speech and
  unfinished sentence state cannot leak into a later turn. `claim_turn_end()`
  makes the completion bookkeeping single-owner when normal completion,
  backend failure, and interruption race. This is the path a future voice
  trigger must reuse rather than duplicate.
- An interrupted turn is retained rather than silently dropped. History gets
  the user's turn, any text actually streamed as an assistant turn, and a
  system outcome note; the journal gets the matching assistant record with
  `outcome: interrupted`. Hard backend failures use the same additive shape
  with `outcome: failed`. Per-turn state and journal ordering guards ensure
  an outcome record belongs to its own user entry and cannot be written twice
  or attributed to a later turn.

## Architecture v1.8.0-v1.8.2 (unlimited conversation history)

Closes `tasks/done/story-v1.8.0-unlimited-conversation-history.md` (30 task
cards). Full decision-by-decision detail, benchmarks, and per-card owner
approvals live in the chronological "Verified facts" entries above (search
for "task v1.8.0-") and in the story card itself; this section is the stable
summary a future reader needs without replaying the whole log.

**The four-layer architecture.** (1) The raw journal - append-only JSONL per
session plus original media - is never rewritten by any feature in this
story. (2) Rebuildable typed read projections (`HistoryCorpusRepository`)
normalize raw events into a queryable form. (3) Rebuildable lexical
(SQLite FTS5 + `pymorphy3` morphology) and semantic (local embedding)
retrieval projections index that same corpus. (4) A finite working context
(`assemble_working_context`) is assembled fresh per turn from a bounded
recent-history tail, a bounded set of retrieved passages, and the current
request - never a copy of the journal, never itself long-term storage. Every
layer is disposable and rebuilds from the layer below it except the raw
journal itself.

**Hybrid retrieval, and why it is hybrid.** A morphology-aware lexical
baseline was measured and shown insufficient for Russian paraphrase/synonym
recall before any embedding layer was added (task 8's spike: FTS5 alone
scores 0.00 on semantic recall; `pymorphy3` fixes word-form/name recall but
not paraphrase). The shipped design is `pymorphy3` lexical +
`blaifa/multilingual-e5-large-instruct` semantic, fused by
`HistoryRetrievalService`, with a per-query relative gate (not a fixed
cosine threshold) rejecting weak semantic matches. Every retrieved candidate
is hydrated back through the typed read API before reaching a prompt or tool
result - a vector or FTS hit is never itself authoritative content.

**Exact/prefix fallback is unconditional, not best-effort.** If the semantic
projection is disabled, unbuilt, backend-mismatched, or times out on its
query-embedding call, retrieval degrades to lexical-only automatically and
silently (from the user's perspective) - literal names, dates, identifiers,
and numbers stay findable with no semantic layer involved at all. The two
degradation reasons (timeout vs. unavailable) are reported distinctly in
`ModelRequestStarted.prompt_budget` telemetry, not collapsed into one flag.

**Automatic vs. explicit retrieval are not the same reach.** Automatic
(implicit, pre-turn) retrieval is deliberately narrow: it defaults to
`sources=("text",)`, so it only ever surfaces typed/spoken-as-text
user/assistant turns and annotations (annotations are never filtered by
role/source at all - a different vocabulary, per task 23's design). A
transcribed voice turn (`source="voice"`) is fully retrievable, but only
through explicit search - the Journal search box, or the model's own
`search_history` tool - both of which query unfiltered. This split is by
design, confirmed structurally in task 30, not a gap to be closed by a later
card.

**Projection lifecycle is incremental and owned outside the UI.**
`HistoryProjectionLifecycle` performs one full rebuild at startup and then
reprojects single events/annotations/transcripts as they change - an
appended event, an edited transcript, an edited annotation - without ever
re-deriving a whole session. None of this depends on `UiTransportServer` or
the Journal view being open.

**Deletion is irreversible by construction, not by convention.**
`JournalHistoryService.delete_session()` removes the raw session directory
*before* fanning out to every derived store (corpus, lexical, semantic,
transcript overlay, annotation overlay, annotation lexical, annotation
semantic, archive run). Because the raw source is gone first, a subsequent
full rebuild of any derived store has nothing left to resurrect a deleted
session from - proven, not assumed, by tests that delete through the real
production service, rebuild every store, and query each one directly
(not only through the retrieval service, whose candidate hydration can mask
a stale row left behind in a derived store it doesn't itself read from).

**Voice and annotations are explicit-only, source-grounded, and audited.**
Local transcription and annotation generation both run only on an explicit
user/UI command, never automatically, and both are strictly source-grounded
- an annotation summarizes only its cited event range, with an explicit
attribution instruction so an assistant's own claim cannot be silently
presented as the user's fact. Annotations are size-capped (20000 chars text,
200 per session), visible, editable, and always traceable back to their
exact source session or event range; edits reproject incrementally, not via
a whole-session rebuild.

**Consolidation touches media bytes only, and only on explicit command.**
There is no age-based near/far policy or `[consolidation]` config section
anywhere in the shipped system - "near" and "far" are the story's
conceptual names for "not yet explicitly far-consolidated" vs. "explicitly
far-consolidated" via `ConsolidationExecutor.execute_far_consolidation`,
called one session at a time. A session's audio becomes a removal candidate
only once a transcript exists for it; the executor's constructor holds no
reference to any text/transcript/annotation store, so it is structurally
incapable of touching them - confirmed by tests that consolidate a session
and then retrieve its (still-present) transcript text with unchanged
provenance. The active session can never be consolidated; the guard is
evaluated inside the per-session lock specifically so a session cannot
become active while a call was queued waiting for that lock.

**Known accepted limitation: unbounded semantic-scan latency at scale.**
`SemanticPassageIndex.query()` does a brute-force cosine scan with no
candidate cap; per-turn latency grows near-linearly with corpus size
(measured: ~500 events -> 7ms, ~20,000 -> 209ms at a small fixture
dimension). The query-embedding call itself is time-bounded and degrades to
lexical-only on timeout, but the scan after it is not separately bounded.
Owner decision (task 29, 2026-08-09): accept this as a known limit at the
personal-journal scale this project targets rather than block the release;
tracked in `tasks/bug_reports/2026-08-02-semantic-hot-path-scan-remains-unbounded.md`.

**Everything else in the story's boundaries held with no exceptions**: raw
JSONL is never rewritten by any feature added in this story; runtime
inference, storage, indexing, and retrieval stayed fully local throughout
(no cloud dependency was introduced); fork, blank-context, interrupted-turn,
time-context, reasoning-prompt, and current-turn media behavior were
preserved unchanged (verified by the existing `tests/test_main.py` suite
staying green alongside every new test this story added, never by
re-implementing those contracts).

**User-visible limitations, stated once, for a reader who wants the summary
without the architecture:** semantic retrieval quality depends on the
configured local embedding model and is not perfect on hard paraphrase
cases (measured `RATIFIED_THRESHOLDS`, not 100%); voice transcripts are not
found by ordinary conversation unless explicitly searched for; per-turn
retrieval latency is not capped at very large local journal sizes (accepted
limitation above); and consolidation only ever removes audio bytes for
sessions the user explicitly consolidates - nothing is deleted or archived
automatically.

**Consolidated manual handoff (task v1.8.0-28), every live/hardware-
dependent check this story ever needed, in one place - each already run
and recorded at its own release boundary above, listed here so a human does
not have to hunt through the chronological log to re-run one:**

1. Live semantic embedding quality/latency/VRAM (task 8/11, reconfirmed at
   task 29, 2026-08-09 - no drift):
   ```powershell
   $env:PYTHONPATH = 'tests'
   python -m retrieval_benchmark.measure_semantic `
       blaifa/multilingual-e5-large-instruct --hybrid --separation 0.05 `
       --query-prefix 'query: ' --passage-prefix 'passage: '
   ```
2. Real-journal-scale semantic retrieval sanity check (task 29): drive a few
   ordinary turns through `python -m jarvis --status-console` against a real
   Journal and read `retrieval_elapsed_ms` from the request telemetry.
3. Live transcription fidelity (task 19/22/30):
   ```powershell
   python -m manual.manual_check_transcription_service --latest
   ```
4. Live annotation generation quality (task 19/22/30):
   ```powershell
   python -m manual.manual_check_annotation_generator --session <id>
   ```
5. Live retrieval sanity with real transcribed/annotated data (task 30):
   confirm a transcript surfaces only through explicit search (Journal
   search box or a tool-using turn) and an annotation surfaces through an
   ordinary automatic-retrieval turn, matching the documented
   explicit-vs-automatic split above.
6. Journal UI consolidation controls, visual/WebView check (task 25/27 - no
   script, consolidation itself calls no live model or hardware): preview
   and execute a real far-consolidation from the Journal panel and confirm
   the UI's preview/execute separation and confirmation flow behave as
   documented.

Live e5-large-instruct/embeddinggemma quality, real Ollama transcription/
annotation fidelity, and real-journal retrieval latency were all confirmed
by the owner during tasks 29 and 30 with no drift from their originally
recorded figures; nothing above is a *known-failing* check waiting on the
next release - it is the standing re-verification list for whenever the
embedding model, Ollama version, or host changes.

## Architecture v1.9.0 (response modes: text canvas and spoken commentary)

Mode 3 (`text_voice`) is not "the same answer in two media." It is a two-layer
turn contract: the first pass creates the canonical text canvas, and the
second pass creates a spoken commentary/log over that canvas.

- **The text canvas is authoritative.** The first-pass assistant `event.text`
  is the content of the turn for provenance, retrieval, memory, annotation
  source material, and future reasoning. It is the thing Jarvis claimed.
- **The spoken derivative is a rendering of that canvas.** The second pass
  runs with reasoning off over the exact shown text and may compress,
  prioritize, or verbally navigate visible blocks ("as in the table above").
  It is persisted additively in the same assistant event metadata as
  `spoken_derivative`, not as a new turn and not as raw event text.
- **Derivative text is intentionally excluded from retrieval/memory.** It is
  not indexed by the history corpus, FTS, semantic passages, automatic
  retrieval, or memory surfaces. If the derivative and canvas diverge, the
  canvas is authoritative and the derivative is a rendering defect.
- **This is a deliberate quality-for-latency trade.** Mode 3 spends an extra
  local backend pass after the screen answer completes. That makes it
  alternative to lowest-latency voice output, not an optimization of it. Mode 1
  and Mode 2 remain the low-latency/single-pass choices; Mode 3 is the richer
  "show the object, then talk me through it" experience. (Owner-approved
  interpretation, 2026-08-30.)
- **First-pass TTS suppression is a localized mode-keyed gate, not the global
  mute.** The mechanism is a per-turn playback directive
  (`speak_streaming`, threaded through `ModelRequestStarted` from the same
  seam that snapshots `reasoning_level`); `TtsOutput` honors the latched
  directive and learns nothing about modes, and the sentence-buffering
  contract shared with modes 1 and 2 is untouched (a later per-pass
  `speech_language` directive can select single-language buffering; see
  "Architecture: TTS language mode"). Mode 3 is therefore two
  ordinary dispatches - a silent first pass, then a derivative dispatch that
  speaks through the unchanged path - not a mode branch inside `TtsOutput`.
- **Persisted mode, live toggles.** The mode is a three-valued persistent
  setting (`[response].mode`, default `text`) seeded at startup and written
  back only by the Settings tab's Apply (`config.ui.toml`). The hotkey
  (`Ctrl+Alt+O`), the Status-tab buttons, and the voice-intent command all
  change the same live `ResponseModeState` session-only, never persisting -
  the reasoning-level toggle's shape with the one addition reasoning lacks:
  startup persistence through the Settings write-back.
- **Future search note.** A user may remember the spoken phrase rather than the
  canonical canvas wording. A future v1.9.1 indexer change may add a
  locator-only search surface for `spoken_derivative`, but it must return the
  owning assistant event and hydrate/display the canonical `event.text`; it
  must not feed derivative text into model memory as standalone knowledge.
  (Delivered by story-v1.9.1, 2026-08-31 - see the next section; the model-
  facing exposure decision there is UI-only.)

## Architecture v1.9.1 (provenance-aware indexing and the spoken-derivative locator)

Settled facts from story-v1.9.1 (do not re-litigate; detail lives in the
story cards under `tasks/done/`).

- **Provenance is one typed descriptor for the retrieval/tool boundary.**
  `src/jarvis/journal/provenance.py` defines
  `ProvenanceSourceKind` (`raw_event` / `transcript` / `annotation` /
  `spoken_derivative` / `external_canvas` / `external_annotation` /
  `proxy_request` / `proxy_answer` / `proxy_notice` - nine kinds;
  the two external kinds were added by v2.0 task 2, 2026-09-30, the three proxy
  kinds by v2.1.0 task 10, 2026-10-22) with the eligibility
  axis encoded once on the enum
  (`AUTO_RETRIEVAL` / `MODEL_SEARCH` / `JOURNAL_UI` / `LOCATOR_ONLY`) and a
  frozen `ProvenanceDescriptor` (source kind, eligibility, target,
  `is_canonical`). Every hybrid-retrieval candidate and `search_history`
  result maps onto it at read time; consumers read provenance through it
  instead of re-deriving meaning from `text_is_transcript` / candidate-kind
  bits. `HistoryRetrievalCandidate` carries the descriptor computed at
  construction; serialization reads it and fails loudly when it is missing
  (no re-derivation fallbacks). The Journal UI canonical search path still
  labels hits with the task-4 `kind` string ("canonical"/"locator") rather
  than the descriptor - that payload consolidation is not owed by the story
  (task 5 notes).
- **The spoken derivative is locator-only, physically separate.** Mode-3
  derivatives are indexed in a dedicated FTS5 table
  (`history_corpus_derivative_fts` in `history_corpus.db`) that never shares
  a `MATCH` with the canonical `history_corpus_event_fts` - a shared index
  needing post-filtering is treated as a leak, not an implementation detail.
  A locator hit returns the owning assistant `JournalEventRef` with the
  canonical `event.text` hydrated as the only authoritative content; the
  derivative appears only as a human-recognition snippet. The derivative
  never enters automatic retrieval, the model-facing `search_history`, or
  memory (model-facing exposure decided UI-only, story v1.9.1 task 4).
- **The archive overlay is a non-text surface.** The archive overlay stores
  audio-removal outcome metadata (bytes reclaimed, per-file KEEP/REMOVE) -
  there is no indexable prose in it and no surface to invent for it without
  a new scope decision.

## Architecture: Windows tray launcher (2026-10-16)

`story-windows-tray-launcher.md` adds an optional stdlib-only supervisor:
`JarvisLauncher.cmd` / `.venv\Scripts\pythonw.exe -m jarvis.launcher` starts
idle, without importing `app.py`, models, audio, or the Status Console.
Right-click order is Assistant, MCP, separator, Show Touchstrip, Settings,
separator, Exit. Show Touchstrip sends the same private `touchstrip` visible
command without changing the saved preference and is grayed out (and a no-op)
when no owned runtime is running.
The launcher has its own `Local\Jarvis.Launcher.SingleInstance` mutex; all
runtime starts still use the unchanged `Local\Jarvis.SingleInstance` guard
in `main()`. Neither mode replaces or terminates an existing run.

Settings chooses one Jarvis Home Folder: an existing source installation
with `.venv` and the launcher runtime module. The selected home's Python
starts `jarvis.launcher.runtime` with that home as cwd. This is installation
selection by the supervisor, not runtime path rebasing or workspace support;
the pending installer/workspace story's two-root work remains pending.
Preferences are atomically saved to
`%LOCALAPPDATA%\JarvisLauncher\settings.json` (Home and Touchstrip, default
Touchstrip on). Home cannot change while the owned runtime is alive.

The private inherited stdin pipe accepts only touchstrip visibility and
shutdown JSON commands. It exposes no network endpoint and requires no
shared control file. The runtime uses the existing `main()` guard and the
existing Status Console orderly-shutdown API. EOF requests orderly shutdown
after supervisor death. Touchstrip is created hidden when configured off;
show/hide commands keep the same window. For launcher-owned windows, its X
hides the touchstrip and keeps it available to the tray's Show Touchstrip
item (the saved Settings preference is not changed, and no child-to-launcher
back channel exists); the Status Console X
still shuts down the runtime. Exit requests shutdown and waits, without a
timeout kill. An independently started runtime is refused, never controlled.

Opt-in autostart writes only HKCU
`Software\Microsoft\Windows\CurrentVersion\Run` value `JarvisLauncher`,
containing the launcher's absolute `pythonw.exe -m jarvis.launcher` command,
with no runtime mode. Settings reports enabled only for that exact command.
`create_launcher_shortcut.ps1` creates a desktop link to the same entry point,
with local multi-resolution icon assets. The native tray owns a Win32 message
loop thread; Tk owns Settings and dialogs on the launcher main thread.
`runtime.log` in the preferences directory holds the latest child's startup
output; before each launch it is rotated to `runtime.previous.log` (one
backup, replaced each time; no size bound within one session).
`launcher.log` holds launcher diagnostics, capped at about 1 MB with one
backup. The tray refreshes its tooltip only when the text changes. The
existing `Jarvis.cmd` and CLI behavior remain available. Windows UI, logon, and live runtime
verification is human-run in `tasks/done/manual-check-windows-tray-launcher.md`.

Owner confirmed successful manual verification of the launcher and About
repository link on 2026-10-16 and authorized commit and merge into main.
The launcher story and delivery card are completed under `tasks/done/`.

## Architecture: path resolution (2026-11-29)

Story `tasks/story-installer-and-workspaces.md`, task 2
(`tasks/done/task-installer-2-path-resolution.md`). Jarvis no longer depends on the
directory it was started from. This supersedes every earlier statement here
that a path "is relative to the working directory" (for example
`[mcp_mode].token_file` in the v2.0 notes below).

- **App home.** `app_home()` in `src/jarvis/core/config.py` is the installation
  that holds the package (`Path(__file__).resolve().parents[3]`, the editable
  checkout made by `install.cmd`), never the cwd. It is the only place that
  derivation lives; Silero, the brand renderer, and the launcher call it.
- **Config directory.** `Settings.config_dir` is the directory of the base
  config that was loaded (`load_settings(path)` sets `path.parent.resolve()`;
  `Settings()` built in code defaults to the app home). It is the owning root
  of every relative path value. `load_settings()` and `load_brand()` with no
  argument read `default_config_path()` = `<app home>/config.toml`, and the UI
  layer `config.ui.toml` sits next to the base config.
- **Raw values stay raw.** `Settings` keeps path strings exactly as the user
  wrote them, so saving `config.ui.toml` never persists a resolved absolute
  path. The resolved view is a separate object: `runtime_paths(settings)` in
  `src/jarvis/core/runtime_paths.py` returns `RuntimePaths` (journal root,
  memory root, log directory, MCP token file, the project grant store, personal-proxy topics and
  public-names files, every sound cue, the per-language Piper paths, the UI
  config file). It is resolved once per run: `run()` needs the log directory
  and the sound cue files before an app can be built, so it resolves the paths
  first (or takes them from an app that is already built) and passes them to
  `build_app()`, which stores them as `App.paths`. Every later consumer reads
  that one object: `build_app` wiring, the MCP token in `_start_mcp_mode`, and
  the personal proxy through `ProxyHost.paths`. Consumers receive resolved
  `Path` objects and never join a configured string against the cwd. A test
  that builds `App(...)` directly has `paths = None`; the MCP and proxy starts
  then refuse with a `RuntimeError`.
- **Rule.** An absolute path is used as given. A relative path resolves against
  `config_dir`. A drive-relative or root-relative Windows path (`C:foo`,
  `\foo`) is a `ConfigError` naming the key; this is the same rule as the
  deployment tool's `_configured_path`, which is left unchanged.
  `[memory].self_file` and `.memory_file` stay relative to the memory root.
- **Silero.** `silero_tts()` has no manifest argument and reads
  `latest_silero_models.yml` from the cwd. `load_silero_model` therefore calls
  it inside `_working_directory(app_home())`, a lock-guarded change of
  directory around that one call, restored in `finally`. A process-wide
  `chdir` is rejected on purpose: it would make every cwd-relative path that
  escaped this contract silently app-home-relative. The offline guarantee is
  unchanged: `ensure_model_cached` still raises `TtsModelNotCachedError` for a
  missing manifest or weights before the library can download anything.
- **Not covered.** A config path passed explicitly to `load_settings(path)` is
  the caller's own location. The launcher keeps its state under
  `%LOCALAPPDATA%` and may keep starting the runtime with `cwd=<home>`; it is
  no longer required to. `[mcp.servers.*].command`/`.args` are opaque argv for
  a stdio child that inherits the process cwd (`tools/mcp_client.py`); who owns
  a relative argument there (app home or a future project) is an open owner
  decision. Task 3 (project manifest) adds the project root as a second owner;
  nothing here assumes there is only one.
- **Verification.** Pure tests with a decoy cwd: `tests/test_runtime_paths.py`
  (resolution, absolute passthrough, ambiguous paths, default config discovery,
  UI saves stay relative), `tests/test_tts.py` (scoped working directory,
  restore on failure, offline rejection), `tests/test_mcp_mode_token.py`.
  Human-run: `tasks/done/task-installer-2-path-resolution-handoff.md`
  (owner: passed, 2026-11-29).

## Architecture: project manifest (2026-11-29)

Story `tasks/story-installer-and-workspaces.md`, task 3
(`tasks/done/task-installer-3-project-manifest.md`). The MCP mode reads a
project per request (see "Architecture: MCP project binding") and the
standalone `--workspace` run holds one for the whole process (see
"Architecture: standalone workspace").

- **Model.** A project is a directory whose root holds
  `.jarvis.local/project.toml`. `ProjectManifest(root, id, name,
  requested_scope)` in `src/jarvis/project/manifest.py` is frozen; `root` is
  the canonical directory (links resolved); `requested_scope` is the
  normalized `[scope]` request (empty without the table) and grants nothing.
- **File format.** One required table, `[project]`, and one optional table,
  `[scope]` (see "Architecture: project grants"); strict like the main config:
  any other table or key is an error naming it (later tasks add their tables
  only with the code that reads them). A file without `[scope]` loads exactly
  as before.

  ```toml
  [project]
  id = "3f2a...e1"   # 32 lowercase hex chars, uuid4().hex, generated once
  name = "Jarvis"    # non-empty, no control characters; default: directory name
  ```

  The name is written with `json.dumps(..., ensure_ascii=False)`, which is a
  valid TOML basic string for every accepted name (the default
  `ensure_ascii=True` would emit surrogate-pair escapes for non-BMP
  characters, which TOML rejects).
- **Create.** `create_project(target, name=None)` refuses when the target is
  not an existing directory, lies inside the app home (or is it), the name is
  invalid, or `.jarvis.local/` already exists in any form (an existing id is
  never regenerated or adopted). It writes `project.toml` and
  `.jarvis.local/.gitignore` containing `*`, so the directory ignores itself
  without touching the project's own `.gitignore` (the venv trick). Creation
  is all-or-nothing, even against a crash: both files are written into a
  temporary sibling `.jarvis.local.tmp-<uuid hex>` in the same parent, which
  is renamed to `.jarvis.local` in one step. An existing path of that name
  (directory, file, or dangling link) is refused before and again at the
  rename. On failure only the temporary directory this call made is removed,
  so a half-written `.jarvis.local/` never exists (only a crash can leave a
  stray `.jarvis.local.tmp-*` sibling).
- **Load.** `load_project(root)` is strict and exact: it reads only
  `root/.jarvis.local/project.toml` and never searches upward. Missing
  directory or file, malformed TOML, a missing or non-string key, a bad id,
  an empty or control-character name, and unknown keys each raise
  `ProjectError` whose message names the file and the key.
- **Find.** `find_project(start)` resolves `start` and walks up to the
  filesystem root, returning the first directory that holds a
  `.jarvis.local/` directory, or None. It returns only the root and does not
  validate; the caller passes it to `load_project`. This is what the MCP
  binding (task 6) uses for a caller working in a project subfolder, while
  a standalone `--workspace <dir>` uses the strict loader (`load_workspace`).
- **Command.** `python -m jarvis.project init <dir> [--name <name>]`
  (`src/jarvis/project/__main__.py`, `main(argv)`): exit 0 and one line with
  root, name, and id on success; exit 1 and `error: ...` on stderr on
  failure. It takes no single-instance guard and touches no journal, memory,
  or config.
- **Verification.** Pure tests on tmp directories: `tests/test_project_load.py`,
  `tests/test_project_create.py`, `tests/test_project_find.py`,
  `tests/test_project_cli.py`.

## Architecture: project grants (2026-11-29)

Story `tasks/story-installer-and-workspaces.md`, task 4, decisions 3, 4, 5
(`tasks/task-installer-4-grant-store.md`). A project asks for the files Jarvis
may read and the tools it may use; the owner approves the request on the
command line; the approval lives in the app home. A cloned repository cannot
grant itself access by shipping its own `project.toml` (the `direnv allow`
model). This task is pure logic and a CLI; the standalone `--workspace` run
(see "Architecture: standalone workspace") is the first consumer of the store
and of `may_use_tool`.

- **Request.** Optional `[scope]` table of `.jarvis.local/project.toml`, both
  keys optional, strict (unknown keys refused):

  ```toml
  [scope]
  read = ["src/**/*.py", "docs/*.md", "README.md"]
  tools = ["search_history", "read_history"]
  ```

  A pattern is a non-empty string of at most 260 characters, relative and
  `/`-separated: no backslash, no `:` (so no drive), no leading `/`, no
  empty, `.` or `..` segment (so no trailing `/` either), no control
  characters (Unicode `Cc`, `Cs`), and `**` only as a whole segment. At most
  200 patterns. A tool name is a non-empty string of `[A-Za-z0-9_.-]`, at most
  128 characters, case-sensitive; at most 100 names. A duplicate entry is
  refused. Every error names the file and the key or entry
  (`<path>: key 'scope.read[2]' must not have a '..' segment, got '../x'`;
  `... key 'scope.tools[3]' repeats 'scope.tools[0]'`). The manifest keeps both
  lists sorted (`RequestedScope` in `project/scope.py`, rules in
  `project/scope_validation.py`).
- **Pattern language** (`project/patterns.py`). A pattern matches the file's
  path relative to the canonical root, `/`-separated. `*` matches any run of
  characters inside one segment (dot files included), `?` exactly one
  character, a segment that is exactly `**` zero or more whole segments;
  everything else is literal (`[`, `+`, `(` have no special meaning). Matching
  is case-insensitive per character (Python `re.IGNORECASE`, no full case
  folding). Files only: a pattern that names a directory matches nothing
  inside it (`src` does not match `src/a.py`; write `src/**`). `docs/**` also
  matches a file whose whole path is `docs`, since `**` may match zero
  segments. Matching walks sets of pattern positions, so repeated `**` cannot
  blow up.
- **Always denied** (`project/deny_list.py`, fixed constant, not
  configurable): any path with a `.jarvis.local` or `.git` segment (at any
  depth, so a nested repository or a vendored checkout is covered too; a file
  called `.git`, the pointer a worktree has, counts), and any file whose name
  matches `.env*`, `*.pem`, `*.key`, `id_rsa*`, `*.pfx`. Case-insensitive;
  name-based only (no `.gitignore` handling, no content inspection). No
  pattern and no approval overrides it. A directory named `.env` is not
  denied, only files called `.env*`.
- **Request hash** (`project/scope_hash.py`). SHA-256 (hex) of
  `json.dumps({"format": 1, "read": sorted(set(read)), "tools":
  sorted(set(tools))}, sort_keys=True, separators=(",", ":"))`. Order in the
  file does not change it; any added, removed or edited entry does (a
  pattern differing only by case is a different entry). Changing the format
  bumps `REQUEST_FORMAT_VERSION`, which invalidates every stored approval.
- **Store.** `project_grants.json` in the config directory (the app home in
  production), resolved as the `RuntimePaths.project_grants_file` field of
  `runtime_paths(settings)`; there is no config key. It is listed in
  `.gitignore`. Format (`project/grant_store.py`, file access in
  `project/grant_store_file.py`):

  ```json
  {"version": 1, "projects": {"<project id>": {
    "root": "<canonical project root>", "request_hash": "<64 hex>",
    "read": ["README.md"], "tools": ["read_history"],
    "approved_at": "2026-11-29T12:00:00+00:00"}}}
  ```

  One record per project id: the canonical root, the hash of the approved
  request, the approved (sorted) patterns and tools, the approval time (UTC).
  Writing goes to a temporary sibling and `os.replace`, so a reader sees the
  old file or the new one. A missing file is an empty store. An unreadable or
  invalid file (bad JSON, unknown version or key, a relative root, an invalid
  pattern or tool, unsorted lists, a hash that does not match the approved
  lists) is a `GrantStoreError` naming the file and the record, and is never
  treated as empty; the commands leave such a file untouched. Every change
  (`update_grant_store`) holds an exclusive cross-process lock around the
  whole read, change and write, so concurrent `grant` and `revoke` commands
  serialize and a stale copy can never overwrite a newer one (for example
  resurrect a record that a concurrent `revoke` just removed). The lock
  (`project/grant_store_lock.py`) is an operating-system byte-range lock
  (`msvcrt.locking` on Windows, `fcntl.flock` elsewhere) on the dedicated
  file `project_grants.json.lock` next to the store, not the existence of
  that file: the system releases it when the holding process dies, so a
  crash cannot leave a stale lock that blocks later commands (the empty lock
  file may stay on disk and is listed in `.gitignore`). A writer waits up to
  10 seconds, then fails with a `GrantStoreError` naming the lock file. A
  reader needs no lock because a write is one `os.replace`.
- **Effective grant** (`project/grants.py`). `effective_grant(manifest, store)`
  returns an `EffectiveGrant` with one state: `APPROVED` (carries the approved
  patterns and tools), `NOT_APPROVED` (no record for the id), `CHANGED` (the
  request hash differs; `changes` lists patterns and tools added and removed
  relative to the approval), `MOVED` (the stored root differs from the
  canonical root; `approved_root` carries the old one). When both differ the
  state is `MOVED` and `changes` is filled too. Deny by default: the approved
  scope of any state but `APPROVED` is empty. Reordering entries keeps the
  approval.
- **Read check** (`project/read_check.py`). `may_read(grant, path)` returns a
  `ReadDecision` (truthy only when allowed; `.resolved` is the link-followed
  file to read; a refusal has a `ReadRefusal` and a message naming the path and
  the reason). A relative path is relative to the project root, never to the
  working directory. Order: grant not `APPROVED`; resolve with `Path.resolve`
  (follows symbolic links and Windows junctions; an unresolvable path is
  refused); not inside the canonical root (also via a link or `..`); not a
  regular file (directory, missing, special file); always denied; matches no
  approved pattern. The always-deny and pattern checks use the path the link
  resolves to, so a link to `.env` is denied and a link inside the root is
  judged as its target. The check runs per read: files added later that match
  are covered, a link added later that points out is refused. A consumer
  must read the decision's `resolved` path, not the path it asked about.
  Outside the threat model (decision 4 is about a cloned repository granting
  itself access): hard links inside the root (a name inside the root that
  shares its data with a file elsewhere) and a check-then-open swap by a
  local process that replaces a file or link between the check and the read;
  such a process can already read the files without Jarvis.
- **Tool check.** `may_use_tool(grant, name)` is true only for an approved
  name of an `APPROVED` grant. Rule for the consumers that come later: inside
  a project a tool is usable only if it is globally enabled in the Control
  Center AND granted here; a grant never turns on a tool that is off. The
  standalone `--workspace` run enforces it for MCP tools (see "Architecture:
  standalone workspace").
- **Commands** (`project/grant_commands.py`, `python -m jarvis.project`).
  `grant <dir>` loads the project strictly, scans it (`project/grant_scan.py`)
  and prints the name, id, canonical root, each pattern with the number of
  files it matches now (files removed by the always-deny list are not counted),
  the files the deny list excluded (first 20), the tools, and, when an approval
  exists, its time and what differs (added and removed patterns and tools,
  moved root). If a pattern reaches a file or directory link that resolves
  outside the root (symbolic link or junction; a directory link counts when a
  pattern could match something below it), `grant` refuses, names each such
  path and its target on stderr, and stores nothing. Otherwise it asks to type
  `yes`: only a line that is exactly `yes` (surrounding whitespace ignored,
  lowercase) stores the approval; anything else, including end of input,
  stores nothing. There is no flag that skips the question. `revoke <dir>`
  removes the record (and reports when there was none). `status <dir>` prints
  the effective state and, when it is not `APPROVED`, why. Exit codes: 0
  success (`status` reports every state with 0), 1 error or refusal, 2
  approval declined. The scan walks real directories only; a reparse point
  that redirects nowhere (a cloud placeholder) is treated as an ordinary file
  or directory. The commands need the app home's store path, so they call
  `load_settings()` (the default config, `<app home>/config.toml`) and
  `runtime_paths`; `init` does not touch the settings. A broken config is an
  error, not a fallback. Input, output, the store path and the clock are
  injectable (`main(argv, stdin=, stdout=, stderr=, grants_file=, now=)`).
- **Verification.** Pure tests on tmp directories:
  `tests/test_project_scope.py`, `test_project_patterns.py`,
  `test_project_deny_list.py`, `test_project_grant_store.py`,
  `test_project_grants.py`, `test_project_read_check.py`,
  `test_project_grant_scan.py`, `test_project_grant_cli.py`. Tests that need a
  symbolic link skip when the environment may not create one (Windows without
  the privilege); junction tests run on Windows.

## Architecture: session project label (2026-11-29)

Story `tasks/story-installer-and-workspaces.md`, task 5
(`tasks/done/task-installer-5-session-project-label.md`). The journal stays one
journal; a session may carry one project id, and search prefers that project's
sessions. Production sets a label in three places: fork inheritance, the MCP
project binding (task 6), which labels a new session before its first
external canvas, and the standalone `--workspace` run (see "Architecture:
standalone workspace"), which labels every session it starts.

- **Label.** Key `project` in `<journal>/<session>/session.json`, value the
  32-hex project id (validated with `id_problem` from `jarvis.project.manifest`).
  Absent means unlabelled. `SessionMetadata.project` carries it; a stored value
  that is not a valid id reads as unlabelled and is left untouched by rewrites
  (it stays in `extra`), like every unknown key. No format version bump.
  `JournalStore.label_session_project(session_id, project_id)` writes it
  atomically through the existing metadata writer, keeping title and unknown
  keys. The label is set once: the same id again is a no-op, a different id
  raises `SessionProjectError(project_already_set)`, an invalid id raises
  `SessionProjectError(project_invalid)`. The session may have no events yet, so
  a session starts labelled when the label is written before its first event.
- **Recorder.** `JournalRecorder.label_session(project_id)` labels the current
  session and starts one when none is current. `start_fork_session` reads the
  source session's label and writes it for the new session before the fork's
  first event (decision 2); `start_blank_session` does not inherit. A written
  label is announced on the bus as `SessionProjectLabeled(session_id,
  project_id)`.
- **Projection.** `session_projects.db` in the journal root (table
  `session_projects(session_id PRIMARY KEY, project_id NULL)`, one row per known
  session, NULL for unlabelled) behind `SessionProjectRepository`, maintained by
  `HistoryProjectionLifecycle` through `SessionProjectHistoryProjection`: full
  rebuild at startup from the `session.json` files, `INSERT OR IGNORE` of a
  session on its first appended event (never clears a label), upsert on
  `SessionProjectLabeled`, delete on session deletion (same fan-out as the other
  projections). The label handler runs before the bus publish returns, so the
  session that was just labelled is already labelled for the next search. It is
  disposable and rebuilds from the raw journal (four-layer rule). A search never
  scans session directories.
- **Scope rule.** `SessionProjectScope.session_ids_for(current_session_id)`
  derives the limit from the current session's own label on every call, never
  from process-global state (story decision 11): a session labelled P sees the
  sessions labelled P plus unlabelled sessions; an unlabelled session, an
  unknown session, or no session is not limited (`()`, today's behavior). A
  labelled session is always part of its own set, so a limit is never empty.
  The set goes through the existing `session_ids` filter; no retrieval leg
  changed its matching logic. Automatic retrieval (`Orchestrator`) and
  `search_history` apply it; Solo mode is narrower and wins (a Solo search is
  the current session only, whatever the label or `all_projects`). The Journal
  search box is unchanged: a human search covers the whole journal (decision 1).
- **`search_history`.** Optional boolean `all_projects` (default false) asks for
  the whole journal. The result reports `project_restricted` (the project limit
  was applied) and `project_widened` (all_projects widened a search that would
  have been limited; false from an unlabelled session), and the summary says so
  in words. Sessions the model names in `session_ids` are intersected with the
  project set; naming only sessions outside it returns no matches rather than an
  unlimited search.
- **Large scopes.** SQLite caps bound parameters (32766 in the bundled build). A
  scope naming every session of a large journal would exceed it, so an `IN` list
  longer than 500 values is bound as one JSON array and read with `json_each`
  (`journal/sql_in_filter.py`; used by the corpus event and locator searches and
  the annotation search). The two semantic legs filter by a set, not a tuple.
- **Verification.** Pure tests: `tests/test_session_project_label.py` (label
  write, refusal, preservation, recorder, fork inheritance),
  `tests/test_session_project_projection.py` (rebuild, update, delete,
  lifecycle, scope), `tests/test_session_project_search_scope.py` (all four
  retrieval legs on real projections, and a scope above the bind limit),
  `tests/test_sql_in_filter.py`, the scope tests in `tests/test_history_tools.py`
  and `tests/main_split/test_main_journal_typed_turns.py`.

## Architecture: MCP project binding (2026-11-29)

Story `tasks/story-installer-and-workspaces.md`, task 6
(`tasks/task-installer-6-mcp-project-binding.md`), decisions 2, 3, 11. The MCP
`speak` call carries the caller's project as a value for that one call;
nothing in the process holds a "current project".

- **Verified fact (probe 2026-11-29): Claude Code exposes MCP roots.** Claude
  Code 2.1.321 as an HTTP MCP client declares `capabilities.roots =
  {listChanged: true}` and answers `roots/list` during a tool call with one
  root, the `file:///` URI of its working directory. It works with
  `json_response=True` (what `build_speak_mcp` uses) and without it. The SDK
  call is `await ctx.session.list_roots()` (`mcp` 1.30.0). Other clients were
  not probed; a client may declare no roots capability. Do not re-litigate.
- **Context.** `ProjectContext(id, name, root)` (`src/jarvis/project/context.py`)
  is a frozen value built from a loaded `ProjectManifest`. It travels in
  `VoiceGuideRequest.project` and in the `project` argument of
  `JournalRecorder.record_external_canvas`; `None` means no project.
- **Resolution** (`src/jarvis/mcp_mode/project_binding.py`,
  `resolve_project`), run in the `speak` handler after the argument checks:
  the client's declared `roots` capability is checked first
  (`session.client_params.capabilities.roots`), then `list_roots()` is asked
  with a 2 second timeout (`ROOTS_TIMEOUT_SECONDS`), on every call, never
  cached (the caller may change directory). The first root whose URI is
  `file://` on this machine becomes a local path; `find_project` walks up from
  it and `load_project` validates the result, in a thread. A path that is not
  an existing absolute directory gives no project, so a missing folder below a
  project is not mistaken for that project. Every failure gives `None`: no
  capability, timeout, error, no usable root, no project found, invalid
  manifest. An invalid manifest is logged as a warning naming the file; the
  rest at debug level. The call is never refused because of its project (story
  open question 4: a caller outside any project gets an unlabelled session).
- **Fallback argument (decision 2).** `speak` takes an optional `project`: an
  absolute path of a directory inside the caller's project. It is used only
  when no usable root exists (no capability, failed or slow `roots/list`, no
  `file://` root); the same lookup then runs from that path. With a usable
  root the argument is ignored, even when that root is outside any project,
  and the result says `project_arg_ignored: true` (like `guidance_ignored`). A
  relative, non-existent, file, or project-less path gives no project, not an
  error. A blank argument counts as absent. Longer than `[mcp_mode]
  max_project_chars` (default 1024) is refused with `project_too_long`, before
  any roots request.
- **Result.** The queued result always carries `project`: `{"id", "name"}` or
  `null`; `root` is not reported.
- **Routing in MCP mode (decision 1).** For an external canvas the recorder
  starts a new session whenever the canvas's project differs from the current
  session's project; "no project" is a value of its own. A new session for
  project P is labelled (`label_session_project`, and the
  `SessionProjectLabeled` event) before its first event, as forks are.
  Consecutive canvases of one project share a session; callers in two
  projects interleaving produce alternating sessions. The recorder tracks the
  project id of its current session (set when the label is written, cleared by
  `end_session` and by every new session, including forks and blank contexts),
  and one lock covers the decision and the label write so concurrent canvases
  of one project cannot race into two sessions or write an event ahead of the
  label. If the label write fails, the call fails like any journal failure and
  the session it had opened is dropped, so the next canvas, of any project or
  none, opens a fresh session. The single current
  session, the deletion guard, and the Journal "active session" are
  unchanged; other recorder methods (typed and voice turns, proxy events) do
  not route by project and behave as before, and the label rules of the
  session-label section hold (set once, forks inherit, blank sessions do not).
  A resolved project costs one roots round trip before a call is enqueued, so
  calls of different callers can enter the queue in a different order than
  they arrived.
- **Boundary.** Not here: standalone `--workspace` (story task 13, see
  "Architecture: standalone workspace"), grants,
  notes, index, voice dictionary, Status Console surface. `root` is carried
  for the voice dictionary task; nothing reads project files here. No
  relabelling and no migration. `find_project` has no app-home boundary
  (story open question 7, decision 4).
- **Verification.** Pure tests: `tests/test_mcp_mode_project_binding.py`
  (fake session: capability, timeout, error, roots, argument),
  `tests/test_mcp_mode_server.py` (real MCP client with a roots callback),
  `tests/test_mcp_mode_speak.py`, `tests/test_journal_project_routing.py`
  (routing, label before first event, forks, blank, `end_session`),
  `tests/test_voice_guide.py`. Human handoff:
  `manual/installer-6-mcp-project-binding-handoff.md`.

## Architecture: project pronunciation (2026-11-29)

Story `tasks/story-installer-and-workspaces.md`, task 10 (decisions 9, 11;
`tasks/task-installer-10-project-pronunciation.md`). A project may ship the
terms it uses and how to say them; the MCP voice guide applies them to what it
speaks for a request bound to that project (see "Architecture: MCP project
binding" for the binding).

- **File.** `<project>/.jarvis.local/pronunciation.toml`, optional, written by
  hand (no creation command, no UI). One table, strict like `project.toml`:

  ```toml
  [terms]
  "Kubernetes" = "кубернетис"
  "замок" = "зам+ок"
  ```

  Any other top-level key is an error naming it; a file without `[terms]`
  (empty, or comments only) is an empty dictionary. Keys and values are
  non-empty strings without control characters (Unicode categories `Cc`,
  `Cs`); a key is at most 100 characters, a value at most 200, the table at
  most 500 entries, the file at most 64 KiB (counted in bytes, read UTF-8).
  Keys that are equal after `str.casefold()` are a duplicate and refused. A `+`
  in a value is allowed only as a stress mark (see below). A missing file is
  an empty dictionary; an unreadable, oversized, BOM-prefixed (UTF-8 byte order mark), malformed or invalid one
  raises `PronunciationError`, whose message names the file and, for an entry,
  the term (`<path>: term 'Jarvis': the spoken form ...`).
- **Code.** `src/jarvis/project/pronunciation.py`: `PronunciationDictionary`
  (the terms and `apply(text)`) and `PronunciationError`.
  `src/jarvis/project/pronunciation_loading.py`: `load_pronunciation(root)`
  (reads the file, applies the size cap, a missing file gives the empty
  dictionary) over the pure `parse_pronunciation(text, path)`. The parser
  borrows the stress rule from `jarvis.audio.speech_emphasis`, the one
  dependency of the project package on the audio package.
- **Applying.** `apply(text)`: every whole-word occurrence of a key is
  replaced by its value. Whole word means not preceded or followed by a
  letter, digit or underscore (`\w`), so `*Kubernetes*`, `(Kubernetes)` and
  `Kubernetes,` match and `Kubernetesy`, `my_Kubernetes` do not. Matching is
  case-insensitive on the casefolded text (the replaced span is mapped back to
  the original, since casefold can lengthen a character). One regex pass,
  longest key first at each position: a replacement is never matched again.
  Keys may contain non-word characters (`C++`, `node.js`, phrases).
- **Seam.** `VoiceGuideService._speak` (`dialog/voice_guide.py`) takes the
  text from `_text_to_speak` (all three origins: caller `spoken_text`, verbatim
  canvas, local guide derivative) and, when `request.project` is not `None`,
  runs `load_pronunciation(project.root)` in a thread
  (`asyncio.to_thread`), then `apply`, before the `TextReply` is built. The
  loader is the injectable `pronunciation_loader` constructor argument
  (default `load_pronunciation`). The file is read again for every request, so
  an edit applies to the next call without a restart; nothing is cached. An
  invalid file logs a warning (`Pronunciation dictionary not applied: <error>`)
  and that request is spoken as given; speech is never refused because of it: any other exception from the loader or `apply` is logged with its traceback, naming the project root, and the text is likewise spoken as given.
  The language of the `TextReply` is decided from the canvas before the
  replacement, as before. The journal event, the stored spoken derivative
  (`item.derivative`, built from the request and the guide text, not from the
  replaced text) and the canvas keep the original text. The guide pass prompt
  does not mention the dictionary.
- **Stress mark.** `strip_stress_marks` in `audio/speech_emphasis.py`, next to
  `strip_emphasis`: a stress mark is a `+` directly before a Russian vowel
  (`аеёиоуыэюя`, either case) that stands right after a Cyrillic letter
  (`зам+ок`) or at the start of a word (`+окна`; not after a letter, digit,
  `_` or `+`). `C++`, `2+2`, `a+b`, `зам+к` and a trailing `+` are not marks.
  The parser accepts a value only if removing its stress marks leaves no `+`.
  The mark is passed to the model on a Silero route whose `language` is `ru`
  (after `normalize_numbers` and `transliterate_latin`, which do not touch
  `+`; a mark inside an emphasis marker `*зам+ок*` follows the emphasis
  policy of the route). Every other route removes exactly the marks before
  synthesis: `SileroEngine` with a non-`ru` `language`, and `PiperEngine`
  (which then strips emphasis markers as before). The speech unit buffers
  treat `+` as neutral punctuation: a mark neither splits a word nor ends a
  sentence (tests in `tests/test_stress_mark_boundary.py`).
- **Verified fact (owner, 2026-11-29, human check
  `manual/installer-10-project-pronunciation-handoff.md`, Silero `v5_6_ru`,
  speaker `xenia`).** Silero v5 stresses the marked vowel and does not voice
  the `+`: `з+амок` was heard as ZA-mok and `зам+ок` as za-MOK, and a Latin
  term was spoken in its dictionary form. Only marks after a Cyrillic letter
  were checked; a word-initial mark (`+окна`) is accepted by the rule but not
  heard yet.
- **Trust (decision 3).** No grant: the file lives in Jarvis's own
  `.jarvis.local/`, changes only what is spoken, and is capped and validated.
- **Replay gap (decision 4).** Journal replay and personal-proxy speech do not
  use the dictionary; standalone dialog speech of a `--workspace` run does (see
  "Architecture: standalone workspace"). Replaying an MCP canvas
  would need the project's path, and the journal keeps only the project id;
  revisit when task 4 stores project paths in the app home. A replayed
  derivative therefore still contains the original terms (never a stress
  mark: the stored text is the unreplaced one).
- **Not here.** Project voice defaults (language, verbosity, default `speak`
  guidance) are a separate later card (story task 14).
- **Verification.** Pure tests: `tests/test_project_pronunciation.py` (each
  schema rule, apply rules, file reading), `tests/test_speech_emphasis.py`
  (`strip_stress_marks`), `tests/test_stress_mark_boundary.py` (Silero `ru` and
  non-`ru`, Piper, unit buffers), `tests/test_voice_guide.py` (seam, journal,
  invalid file, edit, thread). Human handoff:
  `manual/installer-10-project-pronunciation-handoff.md`.

## Architecture: shared Russian stress (2026-12-22)

The optional `app_home() / "pronunciation.toml"` is local to the installation.
It uses the same UTF-8 `[terms]` parser, size limits and whole-term matcher as
the project dictionary. Each Russian `SileroEngine` reads it once when created.
A missing file means no changes. An invalid or unreadable file produces one
warning per engine without logging the text or terms. The project loader
retains its own error contract and per-request lifetime.

For each Russian unit, `tts_silero.py` applies shared terms after number
normalization and Latin transliteration, before the emphasis policy and
speaker-specific SSML. Words containing a plus and sentence breaks delimit
the spans that can match. Explicit stress from callers and projects therefore
survives, even before a word's first vowel. Closing quotes and brackets
after sentence punctuation stay with it. Explicit and shared marks reach
the Russian model independently of `put_accent`, which continues to control
automatic stress where supported. Project terms still run at their
original boundary. The shared rules also cover ordinary dialog and text
replay without a project path. The journal and recorded audio stay unchanged.
See `test_stress_mark_boundary.py` for both speakers and both readings of
"голоса".

The owner confirmed both Xenia and Eugene on 2026-12-22 with Silero
`v5_6_ru`. The isolated engine prepared "Дж+арвис", "высот+ы г+олоса" and
"голос+а актёров" in context. The running MCP service voiced that prepared
text. Automatic loading in the installed process takes effect on restart.

## Architecture: untrusted-text gate (2026-11-30)

Story `tasks/story-installer-and-workspaces.md`, task 7, decision 8
(`tasks/done/task-installer-7-untrusted-text-gate.md`). Resolves story open
question 6. Text Jarvis did not write can carry instructions. Once a turn has
fed such text to the model, the rest of that turn may not write memory and may
not call a tool that can reach beyond the machine: a memory write can be
rolled back from `.bak`, data sent out cannot. Standalone mode only; the MCP
mode has no tool loop and is unchanged.

- **Declarations (at registration, never by the model).** `RegisteredTool`
  (`src/jarvis/tools/registry.py`) has two flags. `taints_turn`: the tool's
  result is untrusted text. `gated_when_tainted`: the tool is refused in a
  tainted turn. Left unset, an MCP tool has `taints_turn = true` and
  `gated_when_tainted = true` unless its `data_boundary` is `local`; a
  builtin tool has both `false`. Only `remember` declares
  `gated_when_tainted = true` (`src/jarvis/tools/builtin.py`); the only
  builtin tools that declare `taints_turn` are the two project file tools
  (see "Architecture: project file index"). The history tools
  (`search_history`, `read_history`) are not a source: journal history,
  external canvases and personal-proxy text are excluded (decision 3).
- **Lifetime.** `TurnTaint` (`src/jarvis/tools/turn_taint.py`) is created by
  the tool loop (`ToolAwareDialog.chat`) when a turn starts and passed to every
  `ToolDispatcher.dispatch` of that turn. It records the first tool that
  tainted the turn; the turn stays tainted until it ends, and the next turn
  gets a fresh object. Nothing at module or process level holds it. A dispatch
  made without a turn (no tool loop) gets a fresh taint of its own: never
  gated, never tainting anything else. One `chat()` call is one turn for this
  purpose. The mode-3 spoken-derivative pass carries no tools: the
  Orchestrator sends it straight to the transport (`toolless_backend`), never
  through the tool loop, so a user turn has exactly one tool-bearing `chat()`
  and its taint covers the whole turn. Under `presentation_strategy = "prompt"` the derivative
  pass therefore no longer carries the JSON tool contract and streams plain
  text (before, a non-JSON derivative reply could fall back to the
  forced-answer line).
- **When a call taints.** A call of a `taints_turn` tool marks the turn once it
  has been sent to its provider, before the result comes back, and whatever
  comes back (a result, an error result, or the text of an exception) is
  untrusted. A call rejected before reaching the provider (unknown or disabled
  tool, provider unavailable, bad arguments, or the gate itself) taints
  nothing.
- **Rule.** In `ToolDispatcher.dispatch`, after the existing checks and before
  `ToolCallStarted`: a tainted turn plus a `gated_when_tainted` tool is
  refused with the typed reason `tool_call_rejected_untrusted_turn`. The model
  gets one sentence naming the blocked tool and the tainting tool and saying
  the owner can ask again in a new turn. Nothing is sent to the provider and
  nothing is written. As with every failed call, the tool loop then stops the
  rest of the round and asks for a text answer. The Control Center per-tool
  switches are unchanged; the gate never enables anything and has no switch.
- **Markers, one set per refusal.** One WARNING log line (blocked tool,
  tainting tool, the `summarize_outbound` of the arguments cut at 200
  characters, never the result text). One `UntrustedTurnRefusal` bus event
  (`src/jarvis/tools/interception.py`: correlation id and the two tool names,
  no arguments), which `wire()` turns into a journal event of the current
  session: role `system`, source `gate`, metadata `blocked_tool` and
  `tainting_tool`, text a one-sentence English note
  (`src/jarvis/journal/gate_refusal.py`,
  `JournalRecorder.record_gate_refusal`). The Journal renders it as a system
  line, localized from the metadata (`journal_source_gate`,
  `journal_gate_refusal` in `strings.js`). A fork does not seed from it. One
  localized `SystemEvent` for the Status Console (`ui_text` key
  `tool_call_rejected_untrusted_turn`, en and ru).
- **Not here.** No confirmation flow or voice confirmation (block only), no
  project tool grants (story task 13 enforces them, see "Architecture:
  standalone workspace"), no file reader of its own (the file tools of story
  task 9 are its first source, see "Architecture: project file index").
- **Verification.** Pure tests: `tests/test_untrusted_text_gate.py`
  (declarations, admission rule, taint sources and lifetime, markers, journal,
  fork seed), `tests/test_tool_presentation.py` (one taint per turn, the
  refusal read by the model, the next turn clean),
  `tests/main_split/test_main_derivative_pass_has_no_tools.py` (the derivative
  pass never enters the tool loop),
  `tests/main_split/test_main_untrusted_text_gate_journal.py` (the `wire()`
  subscription), `tests/test_journal_view_ui.py` (Journal rendering).

## Architecture: standalone workspace (2026-12-03)

Story `tasks/story-installer-and-workspaces.md`, task 13
(`tasks/done/task-installer-13-standalone-workspace.md`), key decision "Explicit
selection", decisions 2, 4, 11. `python -m jarvis --workspace <dir>` runs
standalone Jarvis inside one project for the whole process. Without the flag
every path behaves as before. There is no runtime switching, no "last used"
project and no picker; the tray launcher and Deployment Wizard shortcuts are
unchanged (CLI flag only).

- **Flag.** `--workspace DIR` (`parse_args`, `src/jarvis/app.py`) names the
  project root: exactly that directory, loaded with the strict
  `load_project` through `load_workspace` (`src/jarvis/project/workspace.py`),
  never searching upward and following links. The argument is validated in
  `main()` right after `parse_args`, before the single-instance guard (as the
  personal-proxy settings check is), by `workspace_launch_options`
  (`src/jarvis/app_project.py`). A project that cannot be loaded (missing
  directory, missing `.jarvis.local/` or `project.toml`, invalid manifest, a
  blank argument) prints one line `Cannot start with --workspace: <message>`
  to stderr, the message naming the directory or file at fault and the
  problem, and exits with `WORKSPACE_STARTUP_FAILED_EXIT_CODE = 6` (3 is the
  guard, 4 MCP mode, 5 the proxy). `--workspace` with `--mcp-mode` or
  `--personal-proxy` is an argument error (exit 2, `parser.error`): MCP mode
  binds a project per request and the proxy does not route by project.
  Because the keyword is added to the calls of `run`, `run_with_status_console`
  and `build_app` only when the flag is given, every existing call is made
  with exactly its old arguments. `build_app(project=...)` refuses a run mode
  other than the standalone one.
- **One context, passed.** `main()` creates one `ProjectContext` and passes it
  down explicitly (`run`/`run_with_status_console` -> `build_app`), which hands
  each component what it needs: the recorder gets the project id, tool access
  and the speech rule get the context. `App.project` and `App.project_access`
  carry it for `run()`. There is no module- or process-level "current
  project"; two apps built in one process keep their own projects
  (`tests/main_split/test_main_workspace.py`).
- **Session labels.** `JournalRecorder(process_project_id=...)`
  (`src/jarvis/journal/recorder.py`): every session the recorder begins (the
  first one, the one after `end_session`, a blank session) is remembered as
  awaiting the label, and `_append_event` writes the label (idempotent
  `label_session_project`, `SessionProjectLabeled` on the bus) before the
  session's first event; a failed label write fails that event write (logged
  by the recorder's task handler) and is retried by the next event, so no
  event of such a session is ever written unlabelled. When the label write
  fails, that event is not journaled (the label-before-first-event invariant
  wins over keeping the event) and the next event of the session retries the
  label. A session the recorder leaves (`end_session`, or a new session
  replacing it) stops being remembered as awaiting its label once the events
  already scheduled for it have run, so a session whose label never gets
  written is not kept forever. No empty session is created at start-up.
  Forks: a source session that carries a label passes it on, as before, even
  when it is another project's (owner decision, 2026-12-03: a fork keeps a
  foreign project's label); a fork of an unlabelled source gets the process
  project, so the process never starts an unlabelled session.
  Retrieval scoping follows from the existing `SessionProjectScope`; nothing
  in retrieval changed.
- **Grant state.** `read_project_grant(project, grants_file)`
  (`src/jarvis/project/grant_reading.py`) reloads `project.toml` and the grant
  store from the app home (`RuntimePaths.project_grants_file`, the file
  `python -m jarvis.project grant` writes) and returns a `GrantReading`: an
  `EffectiveGrant` or a problem text. A project or store that cannot be read, or
  a project file that now carries another id than the one the process started
  with, gives no grant, which means not approved (deny by default).
  `ProjectToolAccess` (`src/jarvis/tools/project_access.py`) keeps the last
  reading. It is read at start-up (`refresh()`, logged by the start-up
  report) and again at the start of every tool-bearing turn
  (`ToolAwareDialog.chat` calls `begin_turn()` before listing tools), in a
  thread, so a `grant` or `revoke` run in another terminal, or an edit of the
  project's scope, takes effect on the next turn without a restart. An
  unreadable grant logs a WARNING for that turn; a changed state logs one INFO
  line.
- **Tool enforcement (decision 1).** Only MCP tools are filtered: inside the
  project a tool with `provider_kind != "builtin"` is usable only if it is
  globally enabled AND `may_use_tool(grant, tool.name)`. Builtin tools (camera,
  memory, history, thinking) stay as globally configured, except a builtin
  that declares `requires_approved_project` (the project file tools, see
  "Architecture: project file index"): it is permitted only while the grant
  is `APPROVED`. The same
  `ToolAccess.permits` check runs in two places: `ToolAwareDialog` leaves a
  tool out of the offered list (the model never sees it), and `ToolDispatcher`
  refuses a call naming it, in `_refusal_of_unusable_tool` next to the
  disabled check, with the model-facing error `Tool not granted for this
  project: '<name>'`, a `ToolCallFinished` with that error, and the
  localized system event `mcp_call_rejected_tool_not_granted`. A granted tool
  that is disabled stays refused as disabled. The check sits after the provider
  admission gate and before the client lookup, the taint gate and any send.
  `McpHost` receives the access as `tool_access` and builds the dispatcher with
  it. **Which name the grant matches: the registry name** (`RegisteredTool.name`,
  the name the model sees and the Control Center shows; for a provider with a
  `tool_adapters` table it is the adapter's public name), not `upstream_name`.
  A project asks for the name its owner sees; the upstream name is a server
  detail that an adapter may hide or change
  (`tests/test_project_tool_access.py`,
  `test_the_grant_matches_the_public_name_not_the_upstream_name`). A grant
  covers the whole request: the approval records the request hash, so editing
  `[scope].tools` after approval makes the state `CHANGED` until approved again.
- **Not approved (decision 2).** `NOT_APPROVED`, `CHANGED`, `MOVED` or an
  unreadable store: Jarvis starts, labels sessions, applies the dictionary, and
  offers no MCP tool inside the project.
- **Start-up lines.** `run()` calls `report_project_startup` right after
  logging is configured and the app is built. It logs one INFO line, `Project
  '<name>' (id <id>) at <resolved root>: grant <approved | not approved |
  changed since approval | moved since approval | unreadable>`, and for any
  state but approved one WARNING naming the state, the root, the problem when
  there is one, and the exact command `python -m jarvis.project grant <root>`
  (quoted when the root has spaces); text in
  `src/jarvis/project/startup_report.py`. The Status Console surface for the
  project is story task 11.
- **Pronunciation (decision 3).** `ProjectPronunciation`
  (`src/jarvis/project/spoken_pronunciation.py`) is the one component that
  reads a project's dictionary (in a thread, fresh each time) and applies it
  with the plain-speech fallback and the log texts; the voice guide
  (`VoiceGuideService._with_project_pronunciation`, `apply` on the whole canvas
  before segmenting) and the standalone run share it, only the hook points
  differ. For the standalone run it gives `TtsOutput` a per-reply
  speech rule. Hook point: `TtsOutput.on_request_started` awaits
  `spoken_text_rule()` for every `ModelRequestStarted` whose `speak_streaming`
  is true (so mode 3's muted first pass reads nothing and its spoken derivative
  pass reads once). That event is awaited before the reply streams, so the rule
  is in place for every unit. The file is read in a thread for each reply
  (`load_pronunciation`, nothing cached); an invalid file logs `Pronunciation
  dictionary not applied: <problem>`, any other failure is logged with its
  traceback, and the reply is then spoken as written, as in the voice guide.
  The rule is applied in `TtsOutput._schedule_voiced`, to each speech unit after
  sentence buffering and language segmentation (`audio/spoken_rule.py`), so a
  term split across tokens still matches. The rule returns the unit as
  pieces (`core/spoken_text.py`), marking the ones it wrote. A unit it changes
  is split again by script when the speech language is charset routing; in a
  single-language answer only the replaced pieces go to the route of the script
  they are written in and the rest of the unit keeps the unit's language
  (`segment_pieces`). Either way a Latin term replaced by a Cyrillic
  form reaches the Russian route, not the English one, and the neutral
  characters inside a replaced piece (a leading `+` stress mark) stay with it. The voice guide
  replaces before segmenting, so it gets this only under charset routing; with
  a single-language mode its whole canvas still goes to one voice (open
  defect, not fixed by this hook). The `+` stress mark
  needs no handling here: the units go to the same engines as the voice
  guide's, where a Silero `ru` route passes the mark and every other route
  strips it. Only the speech changes: the tokens the Status Console shows, the
  history and the journal keep the text as written. Journal replay
  (`ReplayPlayer`), the voice guide path and the personal proxy are untouched
  by this hook. A phrase key that spans two sentences is not matched, because
  each unit is replaced alone. Known cost: a term at the start of a reply that
  becomes its own unit is voiced as a separate synthesis, exactly as it would
  without the dictionary.
- **Not here.** No project file reading or index (task 9, see
  "Architecture: project file index"), no notes (task 8),
  no voice defaults (task 14), no Status Console surface or approval UI
  (task 11), no runtime switching. MCP mode, its per-request binding and the
  untrusted-text gate are unchanged.
- **Verification.** Pure tests: `tests/test_project_workspace.py` (loading,
  reading the approval, start-up text), `tests/test_project_tool_access.py`
  (the rule, offered list, dispatcher, re-read per turn, name choice),
  `tests/test_journal_process_project.py` (labels), `tests/test_spoken_rule.py`
  (speech rule, per-reply dictionary), `tests/main_split/test_main_workspace.py`
  (arguments, exit code, wiring, start-up lines, shown and journaled text
  unchanged), `manual/tests/test_installer_13_probe_mcp_server.py`. Human
  handoff: `manual/installer-13-standalone-workspace-handoff.md`.

## Architecture: project file index (2026-12-07)

Story `tasks/story-installer-and-workspaces.md`, task 9, decisions 4, 5, 6, 8,
11 (`tasks/done/task-installer-9-project-file-index.md`). Inside a standalone
`--workspace` project the local model can search the project's granted files
and read one of them. Search returns a few short hits, each a structural piece
of a file with its path, line range and a label such as
`StorageTest.veryLongTest:16001`. The index is a deletable cache that is
brought up to date at search time. Everything either tool returns is untrusted
text and taints the turn. Code: `src/jarvis/project_files/` (index, queries,
reading) and `src/jarvis/tools/project_files.py` (the two tools).

- **Where the tools exist.** `build_app` registers them only when it is given a
  project (`--workspace`, standalone run): `project_file_tool_provider`
  (`src/jarvis/app_project.py`) builds the provider and `build_app` registers
  it as a builtin client under the reserved provider name `project_files`
  (`PROJECT_FILES_TOOL_PROVIDER_NAME`, `src/jarvis/core/config.py`, so no MCP
  server may take it). Without the flag, and in MCP and personal-proxy modes,
  nothing is registered. They are builtin tools, so `[scope].tools` does not
  name them; the files they reach are `[scope].read`. The global Control
  Center per-tool switch applies as for every builtin.
- **Access rule (how `ToolAccess` learns it).** `RegisteredTool` has a
  declaration `requires_approved_project` (default false), set by the two
  tools at registration like `taints_turn`. `ProjectToolAccess.permits`
  (`src/jarvis/tools/project_access.py`) returns true for such a tool only
  when the grant of the turn is `APPROVED` AND (the tool is builtin OR
  `may_use_tool` grants it), so the flag never widens MCP access; every other
  builtin is still permitted, every other MCP tool still needs
  `may_use_tool`. The same `permits` runs
  in both places as before: `ToolAwareDialog` leaves the tools out of the
  offered list and `ToolDispatcher` refuses a call naming one with `Tool not
  granted for this project: '<name>'`, under `NOT_APPROVED`, `CHANGED`,
  `MOVED` and an unreadable store, and a grant change applies from the next
  turn (the grant is re-read at the start of every tool-bearing turn). Chosen
  over a hard-coded name list in the access class because the declaration sits
  next to the tool it describes, so a later project-bound builtin (notes, task
  8) needs no change in the access class, and over a second `ToolAccess`
  because the dispatcher and the dialog take exactly one. The provider also
  refuses a call when the grant it reads (`ProjectToolAccess.grant`, the one
  the turn was offered) is not `APPROVED`.
- **Tools.** `search_project_files(query, limit?)`: at most 10 hits by default,
  at most 20 (a larger `limit` is lowered to 20). A hit carries `path`
  (relative, `/`-separated), `start_line`, `end_line`, `label`, `revision` and
  a snippet (at most 240 characters, one line). The answer is a one-line
  summary plus the hits in `structured_content`.
  `read_project_file(path, start_line?, line_count?, expected_revision?)`:
  lines of one granted file from `start_line` (1-based, default 1). The text is
  the content; `structured_content` carries `path`, `revision`, `start_line`,
  `end_line`, `total_lines` and `next_line`. `[project_files].max_read_chars`
  caps the file text of the answer; the continuation note is appended after
  that text and is not counted in the cap. A cut answer ends with `[Cut at the
  N character limit after line L. Continue with start_line=L+1.]`; a single
  line longer than the cap is cut and the note says the rest of that line is
  not readable through this tool (plus the next line to read). When
  `expected_revision` is given, it is compared with the fingerprint taken right
  after `may_read`, before the file is read or classified: a difference refuses
  with "changed since the search" and says to search again, whatever the file
  has become (a binary file included). Only then the consistent read runs, and
  if that read yields another revision the file is changing and nothing is
  returned; this comparison comes before any binary, non-UTF-8 or oversized
  refusal, so a file that turned unreadable after the pre-check is reported
  as changing. The tool takes `path` and `start_line`; it never parses a label.
  Refusals are one sentence naming the path the model asked for (not the
  resolved target of a link) and the reason (`'x' cannot be read: no approved
  pattern matches.`). Both declare `taints_turn`
  and not `gated_when_tainted`, so after either runs `remember` and non-local
  MCP tools are refused for the rest of the turn.
- **Every path is checked now.** The read tool calls `may_read` and reads the
  decision's `resolved` path. Search checks candidate hits with `may_read` in
  ranked order and drops a refused one before the limit is applied (one verdict
  per file), so a stale index entry can neither expose a file the current
  grant does not cover nor hide a permitted hit.
- **Index store** (`index_store.py`): `<project>/.jarvis.local/index/files.db`
  (SQLite), created on first search. Deleting it loses nothing and is the way
  to force a full re-index. `index_metadata` holds `index_format_version`
  (`INDEX_FORMAT_VERSION`, a code constant: bump it whenever piece cutting,
  identifier splitting or the stored shape changes), `max_piece_lines` and
  `max_file_bytes`; any mismatch with the running code or config deletes the
  database and builds it again, nothing else invalidates the whole index.
  `files` has one row per file the refresh looked at (relative path, resolved
  path, `mtime_ns`, size, identity as text because Windows file ids exceed
  signed 64 bits, state `indexed`, `skipped_binary`, `skipped_encoding` or
  `skipped_size`, revision), so an unchanged skipped file is not opened again.
  `pieces` (path, line range, qualified name) and an FTS5 table of the same
  row ids. The database is valid only when its `sqlite_master` rows (type,
  name, SQL) are exactly those a fresh database made by the same
  `_create_schema` has (so the object kinds, the constraints and the FTS5
  definition are proved, and the FTS5 shadow tables need no list: they are
  read from the reference database), the metadata matches, and every stored
  row loads (any `TypeError`, `ValueError`, `OverflowError` or
  `sqlite3.Error` while loading counts as invalid). A file that is not SQLite,
  has an extra or missing object, or holds a row that cannot be loaded is
  deleted and built again, not repaired. Safety net: when an `sqlite3.Error`
  comes from the index during one search (refresh or match), the search
  closes it, deletes the database and its sidecars and builds it again once,
  then retries the search once; a second failure is a tool error. The delete
  goes through the same location check as `open_index` (`discard_index`), so
  it never deletes through a link. Every connection is forced to
  `PRAGMA journal_mode=DELETE` right after opening, and the mode SQLite
  reports must be `delete`; otherwise the index is invalid and is rebuilt. WAL
  persists in the database file and is invisible to `sqlite_master`, so an
  index left in WAL mode by someone else would make SQLite write `-wal` and
  `-shm` next to it; the rollback journal is kept (not `MEMORY` or `OFF`)
  because the per-file transaction needs it. The search opens its own connection in a worker
  thread and closes it. Writes go only to `.jarvis.local/index/`
  (`.jarvis.local` is on the always-deny list, so the index never indexes
  itself). Before anything is created, opened or deleted, `open_index`
  resolves `.jarvis.local`, `.jarvis.local/index`, `files.db` and its
  sidecars `files.db-journal`, `files.db-wal` and `files.db-shm` (when they
  exist, a dangling link included); if any of them resolves anywhere but its
  own place under the canonical project root (a symlink or junction), it raises
  `IndexLocationRefused`, the search is a tool error, and nothing is written
  or deleted. The index directory is created only after `.jarvis.local` was
  found to be in place.
- **Refresh at search time** (`refresh.py`, decision 2026-12-03). Every search
  first lists the files the grant covers: `list_scope_files`
  (`src/jarvis/project/grant_scan.py`), the walk and filters of the `grant`
  scan (approved patterns, always-deny list, a file link inside the root is
  listed as the file it points to, a directory link is never entered), then
  `may_read` for each name. Each file's fingerprint (`fingerprint.py`:
  `mtime_ns`, size, `st_ino`, resolved path) is compared with the stored one.
  New or changed: read, classified, cut, and its old pieces replaced together
  with its row in one transaction. A file that became binary, non-UTF-8 or too
  large loses its pieces in the same way. A path that is no longer listed
  (deleted, renamed, no longer granted) loses its row and pieces. A file whose
  fingerprint differs before and after its read, or that cannot be read now, is
  not recorded in this refresh; the next search tries again. Each file is its
  own transaction, so an interrupted refresh leaves every file at its old or
  at its new state. **Freshness limit (accepted):** a file replaced by one with
  the same `mtime_ns`, size, identity and target (some restores from a backup)
  is not noticed until it changes again or the index is deleted. Hashing every
  file on every search was rejected: it reads every file each time. No
  background process, no watcher. Known cost: the walk enters every real
  directory of the project (`.git` and dependency folders included, as the
  `grant` scan does) before the patterns filter the names; its time is in the
  log line.
- **Only current pieces are returned.** `RefreshReport.current` maps the path
  of every file whose stored row equals the state this refresh observed to its
  revision; a search keeps only pieces whose file is in it with the same
  revision. A file that changed during its read, could not be read, or was
  otherwise left behind contributes no hits to that search even when old
  pieces of it remain in the database. The guarantee is "matches the file as
  of its last check in this refresh"; the file may change afterwards (while the
  other files are walked, or before the model reads it), which is not checked
  again or locked against: the hit's `revision` carries the checked state and
  `expected_revision` on the following read detects a later change.
- **Revision and consistent read** (`fingerprint.py`, `file_content.py`).
  `revision` is the first 16 hex digits of a SHA-256 of the fingerprint.
  Indexing and the read tool share one protocol: fingerprint, read,
  fingerprint again; when the two differ the result is thrown away (the refresh
  does not record the file; the read tool returns no content and says the file
  is changing). Otherwise the revision comes from that fingerprint, so the
  content and the revision a read returns always belong together.
- **Which files.** UTF-8 text of at most `[project_files].max_file_bytes`
  (default 1 MiB), with or without a byte order mark (the mark is not part of
  the text). A file with a NUL byte or invalid UTF-8 is skipped; skipped files
  are counted in the log line and never shown as content. The read tool
  refuses them with one sentence.
- **Pieces** (`file_pieces.py`). One definition of a line (`lines.py`: `\n`,
  `\r\n`, `\r`, as `ast` counts). Pieces of a file never overlap and cover every
  non-blank line. Python (`.py`, `python_pieces.py`, standard library `ast`):
  every function and method is a piece named by its qualified name
  (`StorageTest.veryLongTest`, nested functions `outer.inner`); a decorator
  belongs to its definition; the lines of a class outside its methods are
  pieces named by the class; a function's lines around a nested function are
  pieces of that function; lines outside any definition are unnamed; a file
  that does not parse falls back to line runs. Markdown (`.md`,
  `markdown_pieces.py`): an ATX heading line starts a piece that runs to the
  next heading of any level, named by its heading path (`Architecture: project
  grants > Store`); text before the first heading is an unnamed piece; fenced
  code blocks (backtick or tilde fences) hide their lines from heading
  detection; only ATX headings (`#` to `######` followed by text) are
  recognised, a setext heading (a line underlined with `===` or `---`) is
  ordinary text, and an empty ATX heading (`#`, `# `, `###`) is not a heading
  either: its line stays in the piece it is in. Any other file: runs of
  lines. A piece longer than `[project_files].max_piece_lines` (default 60) is
  cut into consecutive runs that keep its name (pieces are cut exactly so,
  nothing is merged). Then any piece whose lines are all blank is not stored
  (`piece_shaping.py`), so a gap between definitions, or a long run of blank
  lines, never becomes a hit that matches a name or path and shows nothing;
  blank lines inside a piece stay in it. `INDEX_FORMAT_VERSION` was raised to
  2 with this rule and to 3 with the normalization below.
- **Labels** (`labels.py`). `<name>:<first line of the piece>`:
  `Application.main:1`, `StorageTest.veryLongTest:16001`; the next run of a cut
  piece `StorageTest.veryLongTest:16061`; an unnamed piece `<module>:<line>`.
  Built when a hit is returned, never stored in a searchable column, so line
  numbers never become search terms. The line is what follows the last `:`.
- **Unicode normalization** (`identifiers.normalized`). Piece text, names and
  paths are indexed in NFC form and a query is turned into NFC before it is
  cut into words, so canonically equivalent spellings (a letter plus a
  combining mark, or the precomposed letter) match each other in both
  directions; ranking compares NFC forms too. The read tool returns the
  file's text as written; a search snippet comes from the indexed text, so it
  may show the NFC form.
- **Identifier splitting** (`identifiers.py`). One function for indexing and
  queries (on NFC text): split on every non-letter-or-digit (`_`, `.`, `/`,
  `-`, spaces, brackets) and at case changes (`veryLongTest` -> `very long test`,
  `HTTPServer` -> `http server`) and between letters and digits (`utf8` ->
  `utf 8`), lower-cased.
- **Searchable columns.** FTS5 `unicode61` (which treats `_` as a separator and
  does not split CamelCase: `veryLongTest` stays one token) over three columns:
  the piece text; the qualified name as the original plus its split parts; the
  file path as the original plus its split parts (so `read_check.py`,
  `PROJECT.md` and `src/jarvis/project` are found).
- **Query** (`match_query.py`). The query text is never passed to FTS5 as
  syntax. It is cut into words where `unicode61` cuts text (a word is a run of
  letters, digits and combining marks; every other character, `_` included,
  separates: a decomposed `e` + accent is one word), each word becomes one
  group,
  groups are joined by `AND` as in journal search, every term is quoted and a
  prefix. A word that splits into several parts (a case change, or a letter
  next to a digit) is `("whole"* OR ("part"* AND "part"*))`: the whole word
  matches a call such as `storage.veryLongTest()` in a body, which `unicode61`
  keeps as one token; the parts match the split name and path columns. Any
  other word is its `Pymorphy3Normalizer.forms` joined by `OR` (the same
  normalizer instance as journal retrieval). Mixed Russian and English gives
  groups of both scripts. `AND`, `OR`, `NEAR`, quotes, brackets, `-`, `*` in the
  query are words or nothing, never operators. A query with no word is refused
  with one sentence and nothing is searched. Observed with real FTS5 (pinned
  in `tests/test_project_files_search.py`): a decomposed word (`e` + U+0301,
  or Cyrillic `e` U+0435 + U+0308) matches the same word with or without the
  mark; a precomposed Cyrillic `yo` (U+0451) in a file is found by a query with
  U+0451, and by a query with plain U+0435 only through the `e`-to-`yo` forms
  of the morphology (FTS5 `unicode61` alone does not fold a precomposed U+0451
  into U+0435).
- **Order** (`search.py`). By tier, then by score, then by path and
  `start_line`: tier 1 the whole query (lower-cased, trimmed) equals the
  piece's path or qualified name; tier 2 it equals the file name or the last
  part of the qualified name (`veryLongTest`; in Markdown the last heading);
  tier 3 everything else by FTS5 bm25 with weights text 1, name 5, path 3.
  Tiers 1 and 2 are guaranteed; inside tier 3 a name or path match is only
  preferred. All matching pieces are ranked in memory before `may_read` and
  the limit are applied.
- **Log lines.** One INFO line per search (`jarvis.project_files.search`):
  `query_chars`, `hits`, and the refresh counts `checked`, `indexed` (files
  read again), `removed`, `skipped` (files in a skipped state), `unreadable`,
  `changing`, `walk_ms`, `index_ms`; and one per successful read
  (`jarvis.project_files.reading`): project id, relative path, line range.
  File content and query text are never logged. A dedicated access log is story
  task 11.
- **Config.** `[project_files]` (`ProjectFilesSettings`): `max_read_chars`
  (16000), `max_file_bytes` (1048576), `max_piece_lines` (60), each a positive
  integer; unknown keys and other values are a `ConfigError`.
  `max_file_bytes` and `max_piece_lines` rebuild the index when changed.
- **Not here.** No call graph or symbol relations, no embeddings, no writes to
  project files, no notes (task 8), no Status Console surface or access log
  (task 11), no `.gitignore` handling beyond the patterns and the deny list. MCP
  mode, the personal proxy, journal retrieval and the gate's rule are unchanged.
- **Verification.** Pure tests on tmp directories:
  `tests/test_project_files_identifiers.py`, `test_project_files_pieces.py`,
  `test_project_files_fingerprint.py`, `test_project_files_refresh.py`,
  `test_project_files_index_store.py` (structural validation, index location),
  `test_project_files_search.py`, `test_project_files_reading.py`,
  `test_project_files_tools.py` (declarations, access, gate, calls),
  `test_config_project_files.py`, `test_project_grant_scan.py` (the listing),
  `tests/main_split/test_main_project_files.py` (registration per run mode,
  dispatch). Tests that need a symbolic link skip where the environment may
  not create one; junction tests run on Windows. Human handoff:
  `manual/installer-9-project-file-index-handoff.md`.

## Architecture: deployment (2026-11-24)

The Deployment Wizard CLI is `deploy.cmd -Target <dir> -Mode clean|copy`.
The command prepares a new app home from an explicit application inventory and
runs the existing installer there. The destination Python environment is built
at its final path. When the source has no ready `.venv`, the deployment
bootstrap uses the same Python 3.11 discovery and installation flow as
`install.cmd`. Both interpreter paths expose the current source package through
`PYTHONPATH` for the deployment process only. The destination installer runs
with that variable cleared.

`.jarvis-deployment.json` binds preparation to a canonical destination and
records `preparing`, `ready`, or `complete`. `-Resume` can run the installer
from `ready` without reading or recopying source files. A per-destination
mutex serializes deployment attempts within the Windows logon session.
Copy holds the existing runtime mutex while reading and transferring the
source, then releases it before starting the installer. Copy mode snapshots
the effective journal and memory roots by value, including junction roots.
Nested links in copied trees stop the snapshot. The deployment tool rebases
supported path scalars in both TOML layers, preserves comments and formatting,
and uses `tomllib` to verify that only the selected keys changed. The installer
runs after both layers and the effective destination settings are validated.
Fresh logs, MCP mode token and Piper download paths are local to the copy.
Shared Piper model references produce one copied asset across the two layers.
Missing local Personal Proxy inputs retain their missing-file behavior in the
copy. When the source has no `config.toml`, the installer creates it from the
validated example.
Active MCP tool providers block Copy because the deployment tool cannot verify
their store isolation.

`DeploymentWizard.cmd` opens a native WPF window backed by the shared deployment
command. Its background worker streams process output and uses a read-only
preview for review and resume. The wizard asks before allowing winget to install
Python. A completed deployment's shortcut targets its `Jarvis.cmd` directly
with the destination as its working directory; its file name and icon come from
the destination's resolved brand (see "Architecture: instance branding"). Brand
options, Copy inheritance and the icon-generation stage are described there too.

## Architecture: instance branding (2026-11-26)

`tasks/done/story-instance-branding.md` lets one installation carry its own display
identity. Task 1 (settings and runtime consumption) defines the contract; task 2
adds icon generation and the launcher identity; task 3 integrates deployment
(flags, `[brand]` rewrite, icon stage, shortcut); task 4 adds the wizard
Identity step. Task 5 (`tasks/done/task-instance-rebrand-existing-home.md`) lets the
owner change the identity of an existing home in place; task 6 documents the story.

- Source of truth: the optional `[brand]` section of `config.toml` with keys
  `name`, `monogram`, `accent`, `icon`. It is rejected in `config.ui.toml`
  because the Settings form rewrites that file wholesale. Without the section
  every name and shape is exactly as before the story. Restart-to-apply.
- `core/config.py` `BrandSettings` holds validated final values (defaults
  `Jarvis`, `J`, `#3FE0D0`, no icon). `name`: NFC, stripped, 1 to 32
  characters, no control, invisible or non-space separator characters; markup
  and quotes are allowed because the name is only ever rendered as text.
  `monogram`: exactly one Latin or Cyrillic letter or ASCII digit, upper-cased;
  absent means the first character of `name` (an unsupported first character
  requires an explicit monogram). `accent`: `#RRGGBB`, stored upper-case; it
  colours only the Status Console brand mark and the generated icon, never the
  theme; the default equals `--cyan` in both stylesheets (a test pins it).
  `icon`: optional PNG path relative to the app home (no drive, no `..`);
  only the path shape is validated at load, PNG content and existence belong
  to the icon pipeline. Errors are `ConfigError`s naming the key.
  `load_brand()` reads only `[brand]` for callers that need the identity alone.
- `core/brand.py` resolves `<home>/brand/brand.png` and `brand.ico` over the
  tracked `launcher/assets/jarvis.*` defaults, per file; path logic only.
- UI delivery: `brand` is a process-fixed key of the state snapshot
  (`{name, monogram, accent, is_default}`, `is_default` is equality with the
  default `BrandSettings`), set in `UiStateStore` like `debug` and `run_mode`.
  No delta and no protocol change. Native window titles are built from the
  settings when the windows are created (`"<name> - Status Console"`,
  `"<name> - Touchstrip"`).
- Web layer: `strings.js` `applyBrand()` writes only text (`textContent`,
  `document.title`, one CSS custom property); `{brand}` in a catalog string is
  replaced in one pass with a function replacer, so the name is inserted
  unchanged (never declined in Russian, `$&` and `{x}` are not expanded). The
  placeholder is `{brand}` because `{name}` already means a file name in the
  attachment strings. A string holding `{brand}` holds no other placeholder.
  The mark is a rounded square for the default brand and a circle for any other
  (`data-brand`), mirroring the generated monogram icon; the header name is
  shown upper-case through CSS, so the default still reads `JARVIS`.
- The already-running message box takes its title from `load_brand()`, read
  only on the refusal path after the guard decided (fallback `Jarvis` on an
  unreadable config). Its body stays "Jarvis is already running..." because the
  mutex is per user: the running instance may belong to another home with
  another brand. Mutex names, exit code and acquisition order are unchanged.
- Out of this contract: technical identifiers (mutexes, `JarvisLauncher`,
  autostart value, package name), the persona, system prompt and `self.md`.

Icon generation and the launcher identity (task 2):

- `core/brand_icon.py` (stdlib-only, pure) validates a user `[brand].icon` PNG
  before any image library sees it: real PNG signature, IHDR and chunk CRCs,
  image data that inflates to exactly the size the header promises (GDI+ draws a
  corrupt stream as a blank image without an error), file at most 8 MiB, shorter
  side at least 64 px, longer side at most 2048 px, aspect at most 2:1, path
  inside the home. Transparency is accepted and preserved. A non-square image is
  scaled to fit a 512x512 transparent canvas and centred, never cropped or
  stretched. Messages name `[brand].icon` and the configured value. It also
  verifies ICO files (container, PNG frame headers); the ICO writer stays in
  `tools/build_launcher_icon.ps1`.
- `core/brand_render.py` makes every art decision (disc = accent, letter colour =
  graphite `#0A0D14` or white by WCAG contrast, glyph at most 50% of the disc
  height and 62% of its width) and runs `tools/generate_brand_icons.ps1`, a
  System.Drawing drawing tool, through Windows PowerShell 5.1. It renders a
  512x512 `brand.png`, builds `brand.ico` (nine PNG frames, 16 to 256 px) with
  `build_launcher_icon.ps1`, verifies both in a staging directory inside
  `<home>/brand/` and replaces the published files with `os.replace`; a failure
  leaves the old files untouched. The icon is a filled disc, the Status Console mark
  an outline circle: the same shape, accent and letter, intentionally not the same
  fill (an outline plus a same-colour letter is muddy at 16 px on an unknown
  taskbar colour). The two scripts are in the deployment inventory.
- Regeneration is always a user action; nothing regenerates by itself and there is
  no manifest. Entry points: `python -m jarvis.core.brand_render --home <dir>`
  (deployment reuses `regenerate_home_icons`) and the `Regenerate icons` button in
  the launcher Settings window (not the Status Console Settings view, because
  `[brand]` is `config.toml`-only). The button runs the generator for the saved
  home on a worker thread at once, then reloads the launcher identity. It needs no
  runtime-state gating: the runtime reads `brand.ico` only once, when it starts its
  windows, never reads `brand.png`, and files are replaced atomically. A default brand answers "Default identity:
  nothing to generate" and deletes nothing. After a hand edit of `[brand]` the tray
  icon stays stale until the button or the CLI is used (accepted).
- `launcher/identity.py` gives the launcher `LauncherIdentity(name, icon)` from the
  selected home's `config.toml` through `load_brand` (the launcher imports only
  stdlib and `jarvis.core`, never the engine). It never raises: any failure, or a
  default brand, gives the packaged identity (a default brand ignores a stale
  `<home>/brand/`); a corrupt `brand.ico` keeps the name and falls back to the
  packaged icon. It is reloaded at launcher start, after a home change, before
  each mode start and after the button, so a home switch updates the tray tooltip
  and icon at once. The tray swaps its icon handle on `WM_REFRESH`
  (`WindowsTray.set_identity`). Instance texts (tooltip, window titles and
  headers, "stopped unexpectedly") use the name; product and other-instance texts
  (About, "already running", the launcher-already-running dialog) keep "Jarvis".
- The Status Console and touchstrip windows use the same identity icon, passed as
  `webview.start(icon=...)`. pywebview documents it as GTK/QT only, but its 6.2.1
  WinForms backend applies it; without it the taskbar shows the `python.exe` icon.
  That icon reaches only the title bar: with the Microsoft Store Python the
  taskbar groups every window under the Python package and shows its icon
  (verified 2026-12-16 with two probe windows). `launcher/taskbar.py` therefore
  gives the console, touchstrip and launcher windows their own app id and
  relaunch icon, name and command through the window property store. The app id
  is derived from the icon path, so two brands never share a taskbar button.

Deployment integration (task 3):

- CLI: `deploy.cmd -Target <dir> -Mode clean|copy` takes `-Name`, `-Monogram`,
  `-Accent`, `-Icon <png>`, `-NoIcon` and `-DefaultBrand`. `deploy.ps1` resolves
  `-Icon` against the caller's directory and passes the bound options to
  `tools.deployment` as one JSON object in the environment variable
  `JARVIS_DEPLOY_BRAND` (not as command-line flags: Windows PowerShell 5.1
  silently drops embedded double quotes from native arguments, and a name may
  contain them). The installer subprocess does not inherit the variable. Through
  `deploy.cmd` a name with spaces or `& ^ %` must be wrapped in double quotes
  and an embedded `"` written as `\"`; the wizard has no cmd.exe layer.
- Request rules (`tools/deployment_brand.py`): an option left unset keeps the
  stored value; `-DefaultBrand` cannot be combined with any other option and
  `-Icon` not with `-NoIcon`. There is no per-key clearing: set a default value
  explicitly (the launcher treats a brand equal to the default as the default).
  The merged table is validated with the task-1 rules (`brand_from_table`,
  messages name `[brand].<key>`), and a user PNG with the task-2 PNG rules
  (`validate_icon_file`, the same wording, any path on disk), before the
  destination directory is created. Planning also dry-runs the `[brand]` rewrite
  on the text the destination is made from, so a form the line editor cannot
  rewrite (inline table, dotted keys) is refused naming the source file; an
  inherited icon that is a generated brand file is refused when regenerating. `--preview` validates the same way and adds a
  `brand` object (`name`, `monogram`, `accent`, `icon`, `is_default`, `origin`
  `default`, `inherited` or `requested`).
- Clean: default settings plus the requested `[brand]`. With flags the
  destination `config.toml` is `config.example.toml` plus a `[brand]` table (the
  installer then finds it present and its "Load settings" step re-validates it);
  without flags nothing changes (no `config.toml`, no `brand/`). Clean never reads
  the source config, so a branded source gives a default-brand clean home.
- Copy: the brand is the source `config.toml` `[brand]` table (the effective brand:
  it cannot live in `config.ui.toml`). Without options the copy is faithful: the
  table is copied byte-for-byte with the config, the referenced icon file and the
  whole `brand/` directory by value (a stale or hand-placed `brand.ico` stays; a
  linked or link-containing `brand/` stops the plan). With options only the given
  keys change (comments and layout kept), the source `brand/` is not carried, and
  the icons are generated; `-Icon` replaces an inherited icon, `-NoIcon` drops it,
  `-DefaultBrand` removes `[brand]`, `brand/` and the icon file. The user PNG is
  stored as `brand-source/icon.png` (the convention of `config.example.toml`) and
  `[brand].icon` records that home-relative path; `brand/` stays purely generated.
- TOML: `tools/deployment_toml.py` gained `set_table_strings`, `remove_table` and
  `remove_table_strings`, with the same discipline as the path rebase (plain
  single-line quoted values under an explicit header, `tomllib` equality as proof,
  an error naming `[brand]` and the file otherwise). A `[brand]` in the
  destination `config.ui.toml` stops the deployment.
- Icon stage: after the manifest says `ready` and before the installer.
  `generate_missing_icons` runs when the destination brand is not the default and
  `brand/brand.png` or `brand/brand.ico` is missing; it calls
  `regenerate_home_icons`. The manifest schema is unchanged; the decision is read
  from the disk, so `-Resume` retries a failed generation without recopying
  anything or reading the source, and skips it when the files exist. A failure
  prints `[failed] Generate brand icons: <message>` and the `-Resume` hint, exits 1,
  keeps `ready` and does not run the installer (the wizard offers its Resume page
  for `ready`). A missing destination home is refused before the generator is
  called; a default brand never calls it. `-Resume` with brand options is an error.
- No destination `.venv` is needed: the stage runs in the deployment process (the
  source `.venv` Python or the discovered Python 3.11, `PYTHONPATH=<source>\src`)
  and starts only Windows PowerShell 5.1 with the deployer's own
  `tools\generate_brand_icons.ps1`.
- Shortcut: `tools/deployment_shortcut.py` builds `<brand name> - <folder>.lnk`
  (the default brand gives the former `Jarvis - <folder>.lnk`): characters Windows
  forbids and control characters become `_`, leading spaces and trailing dots and
  spaces go, a device name (CON, PRN, AUX, NUL, COM0-9, LPT0-9, superscript digits,
  CONIN$, CONOUT$) gets a `_` after it, the stem is cut to 120 UTF-16 units, empty
  becomes `Jarvis`. The icon is the launcher's own choice (`load_launcher_identity`),
  mapped to the destination's packaged icon when it is the default. After a
  successful deployment (also a resumed one) the tool prints
  `JARVIS_DEPLOY_RESULT:{target, shortcut_file, shortcut_icon}`; the wizard worker
  parses it (`ConvertFrom-DeploymentResultLine`) and the Create shortcut action uses
  it, falling back to the old literals when no line arrived.
- Not branded: `tools/create_launcher_shortcut.ps1` (`Jarvis Launcher.lnk`). The
  launcher is one per-user supervisor whose identity follows the home selected in
  its Settings at run time, so a shortcut named after one home would mislead.

Wizard Identity step (task 4):

- Placement (`tasks/done/task-instance-branding-4-wizard-identity-step.md`): an opt-in
  page. The first page shows `Identity: default` (Copy: `same as the source`) and a
  `Customize identity...` button; `Review` there skips the page, so the default flow
  has no extra click and sends no brand data. The page opens only through the
  button; its `Review` button runs the same review. `Back` from the review returns
  to the page that started it. The page table, back targets and the review gate are
  pure functions in `tools/install/wizard_pages.ps1`.
- Validation is never re-implemented in PowerShell. `tools.deployment --brand-check`
  (`deploy.ps1 -CheckBrand`, module `tools/deployment_brand_check.py`) runs
  `plan_brand` for the typed request, read-only: no destination, no runtime lock,
  and it never installs Python (it ignores the consent checkbox). It prints one
  `JARVIS_DEPLOY_BRAND_CHECK:` line, `{ok, brand, icon_preview}` or `{ok: false,
  field, message}`; `field` is the first `[brand].<key>` named in the planner's own
  message (null for messages that name none, for example an unsupported source
  form), and the wizard shows the message unchanged next to that field. A rejected
  request is an answer (exit code 0); only a crash exits 1. `icon_preview` says
  what to draw: `monogram` with the renderer's own `MonogramStyle` as `art`,
  `image` with the validated PNG path, or `packaged` for the default brand.
  `deploy.ps1` has three parameter sets (`Deploy` with the mandatory `-Target`,
  `CheckBrand` without it and without `-Resume`, `-Yes`, `-Preview`, and `Rebrand`,
  see "Rebrand an existing home").
- Request rules (`tools/install/wizard_identity.ps1`, pure state): the starting values
  come from a check of the empty request (Clean: the default brand; Copy: the source
  brand, `origin inherited`). Name and accent boxes are prefilled and a key is sent
  only when the text differs from the start (accent compared case-insensitively); the
  monogram box is empty-means-automatic and is sent only when non-empty, so an
  untouched Copy sends nothing and stays a faithful inherit. The two reset
  affordances are the two CLI switches: `Restore default identity` (`-DefaultBrand`,
  alone, Copy only; the fields become read-only because the CLI forbids combining it)
  and `Remove PNG` (`-NoIcon` when the source has an icon). `Discard changes` only
  clears the local edits. A mode change discards edits; a non-empty request for a
  destination whose manifest is `ready` (a resume, which rejects brand options) is
  refused on the first page, never silently dropped.
- Transport: the worker hands `JARVIS_WIZARD_BRAND` (the request as JSON with the
  keys of `JARVIS_DEPLOY_BRAND`, always set so nothing is inherited) and
  `JARVIS_WIZARD_CHECK_BRAND` to `wizard_job.ps1`, which splats them into the
  `deploy.ps1` parameters (`ConvertTo-DeployBrandParameters`); `deploy.ps1` stays the
  only builder of `JARVIS_DEPLOY_BRAND`. The Review page adds `Identity:` and
  `Monogram:` or `Icon image:` lines for a non-default brand only.
- Concurrency: edits restart a 350 ms debounce; at most one check process lives; an
  answer is applied only when its request id is the latest; a check that has not
  answered in 20 seconds is killed; a failed check leaves the page usable (the real
  `--preview` at Review validates the same request).
- Preview match rule (`tools/install/wizard_preview.ps1`): the preview is drawn natively
  in WPF from the answer's `art` (disc, glyph colour, ratios, margin, canvas), so
  PowerShell holds no art constant and no letter, hex or contrast rule; it therefore
  trails typing by about a second. The image is a vector at 96 px and at 32 and 16 px
  on a dark and a light strip. An invisible full-canvas rectangle fixes the image
  extent (without it WPF stretches the disc to the target size). A Windows test
  renders the real GDI+ icon and the WPF drawing offscreen and compares corners,
  disc and glyph colour and the glyph's bounding box (within 2 px). A user PNG is
  shown scaled only after an `ok` answer for that exact path, so the task-2 PNG
  validation stands between a hostile file and the WPF decoder.
- Hostile text: name box limit 100 characters (above the 32-character rule so the
  planner's wording is still reachable), messages are cut at 300 characters and
  control, format, separator and private-use characters become U+FFFD before display;
  everything is assigned as plain text.

Rebrand an existing home (task 5, `tasks/done/task-instance-rebrand-existing-home.md`):

- Decision (owner, 2026-11-27, reversing the story's "edit `[brand]` and restart"): the
  identity of a deployed home can be changed in place, from the CLI and from the wizard,
  with the deployment's own rules and messages. Editing `[brand]` by hand and the
  `Regenerate icons` button keep working and stay the way to rebuild icons alone.
- Entry points: `deploy.cmd -Rebrand -Target <home>` with the six brand options
  (`deploy.ps1` set `Rebrand`: `-Target` mandatory, `-Resume`, `-Yes`, `-Preview` absent;
  no consent flag, it never installs Python) runs `tools.deployment --rebrand`;
  `deploy.ps1 -Rebrand -Target <home> -CheckBrand` runs `--brand-check --target <home>`,
  the read-only answer of the same shape as the wizard's check, with the home as the
  source of the stored brand (Copy semantics). A rejected request is an answer
  (`JARVIS_DEPLOY_REBRAND:{ok: false, message}`, exit 0); a half-applied one is an
  `ERROR:` line and exit 1.
- Eligibility (`tools/deployment_rebrand.py`): the folder exists, has `config.toml` and
  `src/jarvis/core/brand.py`. A home that predates branding is refused with "update this
  home first": an old runtime rejects an unknown `[brand]` section (`config.py`, unknown
  section check), so writing it would stop that home from starting. A `[brand]` in
  `config.ui.toml` is refused. An empty request is refused ("Nothing to change"),
  because regeneration already has its own entry points.
- Write order (all-or-nothing from the owner's view): plan with `plan_brand(home, COPY,
  request)`; render and verify the icons in a staging folder (a new PNG is rendered from
  its validated path, not from a half-written home: `generate_brand_assets(image=...)`);
  only then, through `before_publish`, write `brand-source/icon.png` and `config.toml`
  (both by temporary file and `os.replace`; a chosen file that already is the home's
  `brand-source/icon.png` is not copied onto itself), then publish `brand.png` and
  `brand.ico`. A planner or renderer failure leaves the home byte-identical; a failure
  after the first write raises an error naming `python -m jarvis.core.brand_render --home
  <home>`. A non-default result always renders (the command also repairs stale icons).
  A default result removes `[brand]`, renders nothing and deletes nothing: `brand/` and
  `brand-source/` stay, the launcher ignores them for a default brand.
- The command may run while Jarvis runs: nothing in `src/` writes `config.toml` (the
  Settings form writes `config.ui.toml`) and the runtime never reads the icon files.
  Refresh times: the Status Console and window titles read `[brand]` at runtime start; the
  tray follows at the next mode start or after `Regenerate icons`. A shortcut saved earlier
  keeps its name; its icon changes only if it already pointed at `brand\brand.ico`. After a
  restore to the default such a shortcut keeps showing the old icon because the file stays.
  The answer carries `shortcut_file` and `shortcut_icon` of the new identity for a new one.
- Wizard: the third mode `Change the identity of an existing home` (the destination box
  becomes `Jarvis home folder`, `Customize identity...`, the Python consent and `Launch`
  are hidden). Flow `choice -> identity -> review -> busy -> finish`; the review is built
  from the home check's answer (no preview run), `Apply` runs the job with
  `JARVIS_WIZARD_REBRAND=True`. The Identity page starts from the home's stored brand and
  has the same resets as Copy; `Review` stays off until the check is `ok` (an unavailable
  check does not let a rebrand go on) and until something changed. The state remembers the
  home it was read from; another home, or a failed first read, starts a new state.

## Architecture v2.0 (MCP voice guide)

Facts settled by story-v2.0 tasks 1-7 (the single-instance guard, external
canvas provenance, the voice-guide pipeline, the `--mcp-mode` composition, the
MCP server and its `speak` tool, the Journal and Status Console surfaces, and
the refactoring sweep that left one definition per concept).

- **One Jarvis at a time, in every start mode.** `main()` takes a Windows
  named mutex `Local\Jarvis.SingleInstance` (per logon session, global per user,
  never per workspace) right after `parse_args()` - so `--help` and argument
  errors still work while another instance runs - and before `run()` /
  `run_with_status_console()`, and releases it in `finally`.
  `src/jarvis/core/single_instance.py`: `acquire_single_instance()` returns
  `HeldInstance | AlreadyRunning`, the Win32 calls sit behind the injectable
  `Win32MutexApi` (ctypes `CreateMutexW` / `CloseHandle`, bound lazily so the
  module imports off Windows), and refusal prints
  `ALREADY_RUNNING_MESSAGE` ("Jarvis is already running. Only one instance may
  run at a time.") to stderr, shows it in a `MessageBoxW` when
  `--status-console` is on, and exits with
  `ALREADY_RUNNING_EXIT_CODE` (3). `run()` itself is guard-free, so tests and
  `manual/` scripts are never blocked by a running Jarvis. A named mutex was
  chosen over a lock file because the OS releases it on process death: a crashed
  Jarvis leaves no stale lock to delete.

- **An external canvas is one journal event.** `role="assistant"`,
  `source="mcp_canvas"` (`MCP_CANVAS_SOURCE` in
  `src/jarvis/journal/external_canvas.py`), `event.text` = the canvas. The role
  stays `assistant` so replay, the derivative locator index, and Journal
  rendering work unchanged; provenance, not role, says the text is not
  Jarvis's own claim. `JournalRecorder.record_external_canvas()` writes it.
  Metadata keys: `caller` (`{name, version, transport_session_id}`, always
  present, every field nullable), `speech_origin` (`derivative` / `verbatim` /
  `caller`), `speech_status` (`spoken` / `muted` / `interrupted` / `skipped` /
  `failed`; `muted` = produced and stored but not played because the global
  TTS switch was off), optional `guidance`, and the existing
  `spoken_derivative` / `spoken_derivative_truncated` keys (no derivative for
  `verbatim`; a truncation flag without a derivative is rejected).
- **Two provenance kinds.** `EXTERNAL_CANVAS` (canonical text of its event)
  and `EXTERNAL_ANNOTATION` (an annotation of a session that contains an
  `mcp_canvas` event) both carry eligibility `{MODEL_SEARCH, JOURNAL_UI}` -
  searchable by the model and in the Journal, never `AUTO_RETRIEVAL`.
  `ProvenanceSourceKind.is_external` marks both.
- **Annotation-session probe.** `HistoryRetrievalService` decides
  `ANNOTATION` vs `EXTERNAL_ANNOTATION` with one read-time corpus query per
  session per `retrieve()` call
  (`HistoryCorpusRepository.read_first_event_with_source`), cached within the
  call. No schema change. An MCP session holds only `mcp_canvas` events and an
  ordinary session never does, so the session-level check is exact.
- **Eligibility is enforced twice.** `HistoryRetrievalQuery.required_eligibility`
  makes `retrieve()` drop candidates whose descriptor lacks it before the
  result is cut to `limit`; `to_history_retrieval_query()` sets
  `AUTO_RETRIEVAL`, explicit search leaves it unset. Fetch factors are not
  inflated for this. External annotations still take part in per-leg scoring
  (they count in their leg's lexical rank and can set the top score of the
  annotation semantic gate), so they can lower an eligible annotation's
  relevance or gate it out. The loss is recall only; no external text reaches
  the prompt. Deferred, see
  `tasks/bug_reports/2026-09-30-external-annotations-depress-eligible-recall.md`.
  `select_automatic_retrieval_passages()` is the last line of defense: it
  drops every candidate without `AUTO_RETRIEVAL`, fail-closed (a candidate
  with no descriptor is dropped too), before `candidate_limit` slicing, and
  counts them in `skipped_ineligible_count`. The `("text",)` default sources
  filter is kept as an older, separate pre-filter (voice exclusion); the
  contract holds with `sources=()`.
- **Fork excludes external canvases** (see the v1.5.3 fork facts above).
- **Model-facing labels.** `search_history` items whose provenance is external
  add `caller_name` (`provenance.source_kind` already names the kind);
  `read_history` events with source `mcp_canvas` add `source_kind` and
  `caller_name`; `role` stays `assistant`. The `search_history`,
  `read_history`, and `read_history_ranges` descriptions tell the model that
  such an item is another assistant's text the user was shown, not its own
  past answer.
- **The voice guide runs outside the Orchestrator turn lifecycle**
  (`VoiceGuideService`, `src/jarvis/dialog/voice_guide.py`). The guide pass is
  `OllamaBackend.iter_chat()` with `tools=None` and the `voice_guide`
  generation profile (built-in Russian prompt, reasoning off); `chat()` is not
  used because its `ResponseToken` events would be taken for a user turn.
  Speech goes through the app's shared `ReplayPlayer`. There is no sentence
  streaming: the guide is generated in full first, so the first word comes
  after the whole guide pass.
- **Mode 3 and the guide share only `compose_canvas_speech_messages()`**
  (`src/jarvis/dialog/canvas_speech.py`). System message = profile prompt, then
  the labeled guidance section (if any), then the speech-language contract
  last; user message = the exact canvas. Mode 3's dispatch is unchanged.
- **Queue.** FIFO, one strictly serial worker, no per-item deadline. `enqueue`
  is synchronous and never interrupts the item in flight. Capacity and the
  1-based position count the in-flight item.
- **Control is explicit data, not task cancellation.** Each request records
  what happened to it: its guide pass (a subtask, so its outcome is read from
  that task's state), the `ReplayRun` it started, and whether an interrupt was
  requested for it. One function, `_status_of()`, derives the journal status
  from those facts; nothing infers a status from where a `CancelledError` was
  caught.
- **Interrupt is a per-item signal.** `interrupt()` marks the item in flight
  interrupted, stops its guide pass, calls `cancel()` on the item's own
  `ReplayRun` (a no-op once that run has finished, never touching another
  owner's run), and moves every queued item to the dropped list, which the
  worker journals `skipped` in order. The worker is never cancelled and keeps
  serving later items. Every wait inside an item (guide pass, BUSY wait,
  playback) ends when the signal is set. A `ReplayPlayer.cancel()` from
  outside the service (the interrupt handler, the Journal Stop button) ends
  that run cancelled, so it interrupts only the current item and does not
  clear the queue. A BUSY player (a user's Journal replay) is waited for until
  it ends or the item is interrupted, never cancelled, and a failure of that
  replay is not the guide's failure.
- **Status mapping.** Player `DISABLED` -> `muted` (the derivative is still
  generated and journaled). Own `ReplayRun` ended: cancelled -> `interrupted`,
  raised -> `failed`, otherwise `spoken`; this holds whenever an interrupt or
  shutdown arrived, so a run that finished before `cancel()` reached it is
  `spoken`, not `interrupted`. Player `EMPTY` (nothing speakable), a guide
  pass that raised or produced no speakable text, and an own-playback failure
  -> `failed`. Every `failed` the worker finishes plays the `error` sound
  cue (also during `close()`), then the worker continues. No run because the
  guide pass was stopped, or because an interrupt arrived before playback
  started -> `interrupted`.
- **Lifecycle: `start()` and `async close()`.** `start()` creates the worker
  task (a second call raises). `close()` is the orderly shutdown, idempotent,
  correct whether or not `start()` was called and whether or not the worker
  has run a step: it marks the service closed (`enqueue()` rejects with
  `VoiceGuideRejection.CLOSED`, `interrupt()` does nothing), interrupts the
  item in flight like `interrupt()`, and awaits the worker if it was started;
  the worker finishes and journals that item by the fact rules above,
  journals the dropped requests `skipped`, and returns. `close()` then
  journals `skipped` any dropped request no worker reached (none was
  started), clears the in-flight slot, publishes a final empty
  `VoiceGuideQueueChanged`, and waits for its background tasks. When it
  returns, every request ever accepted has been journaled exactly once.
  Only a crash (process death, an event-loop teardown without `close()`
  before the scheduled journal writes flush, or a worker that ends without
  `close()`, below) loses canvases.
- **A worker that ends without `close()` is a crash** (cancelled from
  outside, or killed by a bug in the middle of an item): the service only
  marks itself closed and logs it, and unfinished canvases, that item's event
  included, may be lost, as the story accepts for a crash.
- **`ReplayPlayer.start_run()` is a plain method that returns a per-run
  `ReplayRun` handle.** It never suspends, so nothing can interrupt the guide
  between starting a run and holding its handle. The guide binds its wait,
  its result, and its cancellation to the run it started: `run.wait()` waits
  for that run only and never passes the waiter's cancellation into it,
  `run.cancelled` is True only if that run ended by cancellation (by the
  handle or by the player-wide `cancel()`), and `run.cancel()` is a no-op
  once the run has finished, so it can never stop a later replay that
  started in its place. The player-wide state (`cancel()`,
  `wait_for_pending()`, `is_active`) keeps its Journal behavior; the guide
  uses it only to wait out a BUSY user replay, never to cancel.
- **Run mode is one value decided in `main()`.** `RunMode` (`NORMAL`, `MCP`;
  `src/jarvis/core/run_mode.py`) comes from `--mcp-mode` and is passed
  explicitly into `run_with_status_console()`, `run()`, and `build_app()`,
  which stores it on `App.run_mode`; `run()` refuses an `App` built for the
  other mode. No global state. Switching modes needs a restart.
- **One policy object refuses input in `MCP` mode.** `RunModePolicy` answers
  per `ControlAction` (every WebSocket control command, named as the command,
  plus the HTTP route groups). `MCP_MODE_VERDICTS` is exhaustive: a new action
  has no verdict until one is written, and construction fails without it.
  The verdict tables are `MappingProxyType`s, so nothing can change a
  verdict at runtime.
  Refused in `MCP` mode: `toggle_thinking`, `set_reasoning_level`,
  `set_response_mode`, `set_mcp_enabled`, `set_solo_session_enabled`,
  `set_tool_enabled` (camera enable included), `reset_context`, Journal input
  and attachments, new context, and fork; everything else is allowed. The
  transport consults it at two seams only: `_dispatch_control()` for WebSocket
  commands (typed `control/error` with `code = "refused"`, `reason`, `action`)
  and the declarative `ROUTES` table, the only way an HTTP route is registered
  (403 `{"status": "rejected", "reason": "mcp_mode", "action": ...}`, after
  the token check). The UI snapshot key `run_mode` (`{mode, refused}`) lets
  the console and touchstrip disable, not hide, every control bound to a
  refused action. There is one policy object per run: `UiStateStore` owns it
  and the transport enforces `state.run_mode_policy`, so the refused list
  the UI shows cannot disagree with what the server refuses.
- **`MCP`-mode composition.** `AudioInput` is still constructed but stays
  inert: the microphone loop is never started, so no input stream opens.
  Only the `shutdown` and `interrupt` hotkeys are bound. `wire()` subscribes
  no user-input event (`UtteranceChunk`, `ScreenshotCaptured`,
  `ClipboardSubmitted`), so nothing published can start a turn and
  `on_turn_start` never fires. `McpHost` is never enabled, whatever
  `[mcp].enabled` says. `build_app()` builds the `VoiceGuideService` (capacity
  and canvas-only speech origin from `[mcp_mode]`); `run()` starts it after
  the server is prepared and before it serves (see "Startup and failure").
  Shutdown order: stop the server task, `await voice_guide.close()`, then the
  existing sequence (task cancellation, then the journal flush). `run()`'s
  `finally` closes the guide and flushes the journal only when that orderly
  shutdown did not complete (a startup failure or a failed teardown), so a
  clean shutdown runs it once. The interrupt handler
  calls `voice_guide.interrupt()` before anything that awaits. A Settings save
  in `MCP` mode persists the configured `[mcp].enabled`, not the host's
  forced-off live state. The microphone chip reads "off in MCP mode".
  The orb rests in `RuntimeState.MCP_WAITING` (`"mcp_waiting"`, green
  `--green` on both surfaces, label "MCP waiting" / "MCP ожидает" from
  `ui/text.py`) where `NORMAL` mode rests in `LISTENING`:
  `RuntimeStateTracker(ready_state=...)` is the single owner, so warm-up
  completion and turn completion both land there.
  The guide moves it too, through the phase of `VoiceGuideQueueChanged`
  (`IDLE` / `PREPARING` / `SPEAKING`; it replaced the older `in_flight` flag,
  which said only that an item was in flight): `PREPARING` is `THINKING` with
  substatus `voice_guide_preparing`, `SPEAKING` is `SPEAKING` with
  `voice_guide_speaking`,
  `IDLE` with an empty queue is back to the ready state. An `IDLE` event that
  still has items queued moves nothing - the next item publishes its own phase,
  and resting in between would blink the orb. The tracker reacts to a queue
  *change* only: it remembers the last event (starting from an empty queue), so
  an interrupt before any request republishes what it already knows and cannot
  declare a server that never came up healthy. Every real change therefore
  also leaves `ERROR`, while a voice-guide server that never came up publishes
  nothing and `ERROR` stays there, which is honest. A failed guide item still
  only cues the error sound. `NORMAL` mode never sees these events, so its
  tracker is unchanged. `verbatim` and `caller` items report `PREPARING` for
  exactly as long as they wait for the player; muted or empty speech never
  reports `SPEAKING`.
- **Journal replay controls act on the Journal's own run.** `App.journal_replay`
  (`ReplayRunSlot`) holds the `ReplayRun` the Journal started last; Stop,
  Pause, and Resume (separate HTTP requests) act on that run only, never on
  whatever the shared player plays by then. The held-open replay request
  waits on the `ReplayRun` handle it started itself, never on the slot, so
  it cannot end with another run whatever lands in the slot meanwhile.
  `ReplayRun` has per-run `pause()` / `resume()`, no-ops once the run has
  finished. In `NORMAL` mode this is observably the same as the player-wide
  calls, because every player run there is a Journal run. A Journal Stop
  while the guide waits on a user replay ends only that replay; the guide
  then speaks. The interrupt hotkey is the way to silence the guide.
- **The MCP server** (`src/jarvis/mcp_mode/server.py`) is a streamable-HTTP
  `FastMCP` app served by `uvicorn` as a task in Jarvis's own event loop
  (main thread headless, engine thread with `--status-console`). Every start
  builds a fresh `FastMCP`: its session manager runs once per instance. It is
  stateful (`stateless_http=True` leaves `clientInfo` and the session id
  `None`) with `json_response=True`. `uvicorn` and `starlette` have lower
  bounds in `requirements.txt` because the module imports them directly.
- **SDK floor `mcp>=1.30,<2`.** 1.30's session manager defaults
  (`session_idle_timeout` 30 min, which never reaps a session with a request
  in flight or an open GET stream, and `max_sessions=10000`) bound session
  growth; Jarvis relies on them and configures neither, and a test asserts
  the exact values (1800 s, 10000) so an SDK default change is visible. The
  idle timeout reaps abandoned real sessions, for example a client that exits
  without a DELETE. Claude Code 2.1.x first sends a protocol `2026-07-28`
  `server/discover` POST, which SDK 1.x answers 400 "Missing session ID"
  before Claude Code falls back to `initialize`; 1.30 keeps no session for an
  opening request answered with a status of 400 or more, so that probe leaves
  nothing behind. 2.x removes `mcp.server.fastmcp`, hence the cap.
- **Localhost bind, fail fast.** `bind_mcp_listener()` binds `127.0.0.1` on
  `[mcp_mode].port` itself and hands the socket to `serve(sockets=...)`;
  uvicorn's own bind would `sys.exit(1)` on a busy port. A busy port raises
  `McpPortUnavailableError` naming the port and `[mcp_mode].port`; there is no
  fallback port, since the client's stored URL would point at nothing. On
  Windows a second bind to a held `127.0.0.1` port fails (errno 10048) with or
  without the holder's `SO_REUSEADDR`.
- **Token.** `load_or_create_token()` (`src/jarvis/mcp_mode/token.py`) reads
  `[mcp_mode].token_file` (relative to the config directory) or, if missing,
  creates it with `secrets.token_urlsafe(32)`. An empty, unreadable,
  non-UTF-8, or uncreatable file is `McpTokenFileError` naming the path and
  the config key, never a silent regeneration; deleting the file rotates the
  token. The token is in no log record, exception message, or UI payload;
  the middleware keeps only its SHA-256 digest.
- **Bearer middleware, not the SDK's OAuth path.** `FastMCP`'s
  `token_verifier` requires `AuthSettings` and turns the server into an OAuth
  resource server (metadata, `WWW-Authenticate` challenges). Our ASGI
  `BearerTokenMiddleware` wraps `streamable_http_app()` instead: it compares
  digests with `hmac.compare_digest` (like `token_matches()` in
  `ui/transport.py`) and answers anything else with a plain 401. Behind it,
  the SDK's DNS-rebinding protection (on by default for `host="127.0.0.1"`)
  rejects a foreign `Host` with 421 and a foreign `Origin` with 403; the test
  sends a valid token so the 401 cannot mask the host check.
- **The GET stream is served; stop terminates sessions first.** Claude Code
  shows a recurring "capabilities not available" toast when the standalone
  GET stream gets 405 (anthropics/claude-code#78193), so it is served. An
  open GET stream makes uvicorn's graceful shutdown wait indefinitely, so
  `McpModeServer` calls the public `StreamableHTTPServerTransport.terminate()`
  on every session in the private `session_manager._server_instances` before
  setting `should_exit`; `timeout_graceful_shutdown=2` is the safety net. A
  test stops the server with an open GET stream and requires under 1 s with
  no ERROR record, so an SDK rename fails CI.
- **Cancellation becomes a graceful shutdown.** A bare `task.cancel()` of
  `uvicorn.Server.serve()` skips `shutdown()` (the port keeps accepting, the
  lifespan never stops). `McpModeServer.start()` creates the `mcp-server`
  task, which shields the serve future; on `CancelledError` it waits for
  startup to finish, terminates the sessions, sets `should_exit`, awaits
  serve, publishes `STOPPED`, and re-raises. Once begun, that shutdown is
  cancellation-proof: further cancels (Ctrl+C after the shutdown hotkey
  cancelling `_stop_mcp_mode`'s gather again) are absorbed until it has
  finished, then the cancellation is re-raised. The task owns the listener:
  a done-callback closes it, so the port is released even when the task is
  cancelled before its first step. The uvicorn subclass makes
  `capture_signals` a no-op (uvicorn would take SIGINT/SIGTERM from Jarvis on
  the main thread) and overrides `startup` for two races: it signals
  "startup finished" only after its last await, because uvicorn skips
  `shutdown()` when `should_exit` is already set as `startup()` returns; and
  when the listener fails after the lifespan started, it shuts the lifespan
  down as uvicorn's own bind-failure path does. Both races have tests.
- **Mid-run failure.** If uvicorn raises, the server logs it at ERROR at
  once, terminates the sessions, runs uvicorn's `shutdown()` (which uvicorn
  skipped, leaving the lifespan up), and publishes `FAILED` once. This holds
  whether or not a stop was already requested (a failure that lands with or
  after the cancel); one helper serves both paths. Without a stop request the
  task ends with that error, otherwise the cancellation propagates. If
  terminating a session raises during a stop, it is logged and the stop goes
  on (`should_exit`, await uvicorn). If uvicorn returns on its own without
  being cancelled, a WARNING is logged and `STOPPED` published.
- **Accepted limitations.** sse-starlette starts one shutdown poller task
  (`_shutdown_watcher`) per event loop on the first SSE response and never
  ends it, so it outlives the server. Argument type or shape errors (for
  example a non-string `canvas`) are rejected by FastMCP's schema validation
  before our code runs, as a tool error without our error codes; the value is
  echoed back to the caller only, nothing is logged.
- **FastMCP's logging is kept out.** `FastMCP()` calls
  `logging.basicConfig()` with a RichHandler, a no-op only if root already
  has a handler. `run()` configures logging before the server is built, and
  `build_speak_mcp()` adds a temporary `NullHandler` when root has none, so
  root logging never changes. uvicorn runs with `log_config=None`,
  `access_log=False`, and `ws="none"`; nothing logs request bodies.
- **The `speak` tool** validates in `src/jarvis/mcp_mode/speak.py`
  (transport-free), enqueues, and returns at once. Its result is a
  `CallToolResult`, never a raised `ToolError`: FastMCP prefixes a raised
  error with "Error executing tool speak:", so the text would not start with
  the code. Success: `{"status": "queued", "position", "speech_origin"}`
  (plus `"guidance_ignored": true` when guidance and spoken_text are both
  given), as JSON text and as `structuredContent`. Errors are `isError: true`
  with text `"<code>: <detail>"` (the detail names limits, never the caller's
  text): `empty_canvas`, `canvas_too_long`, `empty_spoken_text` (a given but
  blank `spoken_text`), `spoken_text_too_long`, `guidance_too_long`,
  `project_too_long`, `unknown_voice`, `queue_full`, and `closed`
  (`VoiceGuideRejection.CLOSED`, a shutdown race).
  Checks run in that order, lengths are `len()`, and a blank guidance counts
  as absent. The caller is `clientInfo` from `ctx.session.client_params` plus
  the `mcp-session-id` request header, all nullable.
  `VoiceGuideAccepted.speech_origin` (from the service's `_origin_of()`)
  gives the result its origin without re-deriving the rule. The model-facing
  description states the configured limits and teaches the intonation-marker
  rule for `spoken_text` (see `speech_emphasis.py`).
- **Per-request voice profiles.** `list_voices` returns `default_voice_id` and
  `voices` with IDs, display names, `languages` with explicit speaker overrides,
  and `effective_languages` including those served by base TTS routes. The built-in
  `default` represents the current routes and has no overrides. Omitting
  `voice` on `speak` is equivalent to passing `default`. Additional profiles
  are restart-bound `[mcp_mode.voice_profiles.<id>]` tables whose `speakers`
  entries select Silero speaker names or Piper integer speaker IDs against
  the effective `[tts.languages.*]` configuration. Startup validates selector
  types. MCP composition also rejects overrides for known JIT-only Silero
  entries using `latest_silero_models.yml` metadata. Missing, unknown, and
  unreadable entries stay on the lazy load path. An unreadable manifest is
  logged and checked again at synthesis. The engine validates the actual
  speaker during synthesis, using the existing playback failure path.
  `speak` resolves the profile before enqueueing. The queue item carries its
  profile to the shared `ReplayPlayer`, which applies the override for each
  synthesis unit's language. Other languages use their current routes. The
  same loaded engine handles both voices, including the base voice, so a
  profile does not load a second copy of the existing model. The queue and
  playback controls are shared across profiles. Journal stores the same
  speech text and replay uses the current base routes.
  The Settings form never saves a config the next start would refuse (for
  example a TTS engine that no longer fits a profile's speaker):
  `replace_ui_config` loads the candidate `config.ui.toml` over `config.toml`
  first, keeps the old file on `ConfigError` and reports the error. The
  MCP-only single-voice JIT check above is not part of that load.
- **Startup and failure.** `run()` calls the injectable
  `prepare_mcp_server(settings.mcp_mode, voice_guide, bus)` (production:
  `prepare_mcp_mode_server`, i.e. token, bind, build) synchronously, then
  `voice_guide.start()`, then `start()` for the `mcp-server` task. An
  `MCP`-mode `App` without a voice guide is a `RuntimeError`, never a silent
  run that serves nothing. On `McpTokenFileError` or `McpPortUnavailableError` the guide is not started,
  and `McpServerStatusChanged(FAILED, reason)` plus an ERROR `SystemEvent`
  (source `MCP_MODE`, localized `ui/text.py` message) are published. Headless,
  the error ends the run through the existing cleanup, and `main()` prints it
  to stderr and exits with `MCP_MODE_STARTUP_FAILED_EXIT_CODE` (4). With
  `--status-console` (decided by `run()`'s explicit `live_console`), Jarvis
  keeps running without a server. A server that fails after startup is not
  supervised or restarted: it is logged at once, its task ends, `FAILED` is
  published, the guide stays up with no requests, and shutdown logs the
  task's exception again.
- **Server status is an event.** `McpServerStatusChanged(state, port, reason)`
  on the bus: `LISTENING` (with the port, once uvicorn has started),
  `STOPPED`, or `FAILED` (with the reason). The Status Console block below is
  its only UI consumer.
- **The Status Console shows both voice-guide blocks, in `MCP` run mode only.**
  Two typed state keys, `mcp_server` (`state` / `port`) and `voice_guide_queue`
  (`length` / `phase`), each with one payload builder
  (`ui/status_console.py`) fed by one bus event, and one rendered block: in
  `NORMAL` run mode there is no server and no queue, so the client creates
  nothing at all. Both start from explicit values (`unknown`, `0` / `idle`), so
  a snapshot never leaves a key undefined. The block carries no failure reason:
  `McpServerStatusChanged.reason` is a raw English log string naming the token
  file's full path, so a `FAILED` block says only "not started, the reason is
  in the event log" and the localized reason stays where the startup report
  puts it - the `ERROR` system event of the same startup report. No block
  payload and no snapshot carries the token or its file path.
  `Hidden` suppresses the queue only - it counts what Jarvis is about to say
  out loud - in the store's push *and* in the snapshot a client receives while
  hidden; the server's own state is process status and stays, like the MCP
  module card. The store always learns the queue, and leaving `Hidden`
  re-pushes the value current then, so a client that dropped the row cannot
  show a stale length.

## Documentation navigation doctrine (2026-08-30)

Project documentation should treat a referenced file's stable filename as its
identity when that filename is unique in the repository. Directory paths in
prose are navigation hints, not architectural authority. If a document says
`tasks/foo.md` but `foo.md` has since moved to `tasks/done/`, an agent should
find the unique file with `rg --files` and continue; it should not spend work
rewriting old prose solely to preserve strict path spelling.

Strict paths still matter when the path itself is part of the contract:
executable commands, config keys or config-file locations, generated artifacts,
runtime storage layout, import/module boundaries, task workflow directories
such as `tasks/bug_reports/`, and any handoff step that a human must run from
its own text. In those cases, keep the concrete path current and literal.

Rationale: task cards and story cards routinely move from `tasks/` to
`tasks/done/`. Treating every prose path as binding creates noisy maintenance
and brittle archival documents, while the project already avoids duplicate
filenames for these navigational references.

## Architecture v1.8.1 (session file operations)

A session-scoped file capability the model can use for any purpose: save a
text file, read text back, view an image, and stat/list files, over the
existing per-session directories (`root/<session_id>/`, `JournalStore`). Do
not re-litigate the locked decisions below without the owner's request.

Loose files, not journal events. A model- or UI-written session file is a
plain file in the session directory, never recorded as a `JournalEvent`: its
content never enters the transcript, derived corpus, or semantic index. It is
therefore discoverable only by its storage name (via `list_session_files` or
the name returned at write/upload time) - it does not contradict the
journal/history locality or corpus guarantees above, it sits beside them.

Generated storage names, create-only for the model. The repository never
writes the requested name directly. It generates a storage name from the
requested label as `stem-<uuid>.ext` (or `stem-<uuid>` for a no-extension
name), checks it does not already exist, and returns the actual storage name;
on the impossible UUID collision it generates another and never touches an
existing file. There is no overwrite, delete, or rename tool exposed to the
model - destructive actions stay in the user's hands (deleting the whole
session). The model-facing write tool is text-only; the repository owns an
internal `write_bytes()` used by non-model callers (the UI upload path, and
later media downloads). Storage-name generation lives only in the repository;
no caller reinvents it.

Write current, read inherited. A continued/forked session is a new session
with its own provenance. Writes always target the current session id. Reads/
list/stat/view use a runtime-injected `SessionFileScope` with a
`write_session_id` and ordered `read_session_ids` (current first, then
inherited ancestors followed live from `metadata.continued_from` provenance in
the raw journal, bounded by a seen-set and depth). Inherited scopes are
read-only and are live pointers, not snapshots: deleting an ancestor session
removes access to its files with no restart. A storage name duplicated across
scopes resolves by scope order (current shadows nearest ancestor) for read/
stat/view; `list` reports every origin so the ambiguity stays visible.

No-active-session invariant. Every file tool returns a typed no-active-session
error unless there is an active current session that is journal-visible
(`JournalStore.read_session(current).records` non-empty). A model file write
does not force session creation, so a files-only directory cannot escape
`usage()`/`delete_session()`. A written file counts in `JournalStore.usage()`
and is removed by `delete_session` for its session.

No model-supplied session id. Session-file scope is ambient runtime context
injected into `BuiltinToolProvider`; no tool takes a `sessionId` argument (a
model-named session id would be a cross-session read/write surface). Read
inheritance is decided only by trusted fork/continue provenance.

Seam. Pure `SessionFileRepository` (`src/jarvis/files/session_files.py`) owns
name validation (reusing `events.validate_relative_media_path` plus a
resolve()/relative_to boundary), storage-name generation, create-only writes,
the write deny-list, size caps, typed read/list/stat, and image-format
validation - it takes a `session_is_visible` predicate rather than importing
`JournalStore`, staying pure. The journal-coupled scope builder
`resolve_session_file_scope` (`src/jarvis/files/scope.py`) reads provenance.
Five builtins (`write_session_file`, `read_session_text`,
`view_session_image`, `stat_session_file`, `list_session_files`,
`data_boundary=local`) are wired in `build_app` with a late-bound scope
provider. Config section `[files]`: `write_ext_blacklist` (fail-open deny-list,
Windows executable/script extensions by default, case-insensitive, writes
only), `max_text_write_chars`, `max_text_read_bytes`, `max_image_view_bytes`.

Persistent UI upload. A user may mark an uploaded attachment "keep in session"
in the Journal input dock; the transport sends a `persist` field (JSON array of
0-based indices in pending-file order). Persistence runs app-side in
`Orchestrator.on_attachment_submission` via an optional `_start_turn`
post-journal hook that fires after the user event is recorded (so the session
is journal-visible, including the first event of a new session) and before
model dispatch: it flushes pending journal writes, writes each marked upload
through `write_bytes` using the upload basename as the label, and appends the
generated storage names to the model-facing text of that same turn without
altering the recorded user event. Only planner-accepted marked uploads are
persisted; a persist failure is reported per file and never aborts the turn.

Shared-directory consequence (intentional). Loose files with journal-media
extensions live in the same session directory as event media, so
`list_session_files` also surfaces the journal's own event media (utterance
`.wav`, screenshots). This is a metadata-only surface (never transcript/corpus)
and was accepted by the owner; see
`tasks/bug_reports/done/session-file-list-surfaces-journal-media.md` for the
declined `list`-filtering alternative and how to revisit it later.

## Architecture v1.8.2 (reply replay)

A Play control on any past assistant reply in the Journal re-listens to it.
See `tasks/story-v1.8.2-replay-tts.md` and its task cards.

- **Re-synthesis, not stored audio (do not re-litigate without new evidence).**
  Replay calls the existing TTS engine on the stored reply text at press time
  (`reply_speech()` + `ReplayPlayer` in `src/jarvis/audio/replay.py`); no
  waveform is ever stored. Chosen over persisting audio deliberately: exact
  acoustic reproduction is not worth the storage weight or the lock-in to the
  TTS settings that were active when the turn first played, and re-synthesis
  under current settings is the more useful behavior (e.g. hearing an old
  reply under a different voice/speed). Consequence: replay honors the current
  `TtsMuteState` and route configuration, not a snapshot.

- **One playback channel, reject-when-busy (no *concurrent* queue, no second
  route).** Replay reuses the single process-wide `playback_lock` shared with
  `TtsOutput`/`SoundCuePlayer`, so it can never physically overlap live speech
  or a sound cue on the device. A replay attempt while speech is active - a
  live turn (`Orchestrator.is_busy`) or another replay (`ReplayPlayer`'s own
  active guard) - is rejected with the `error` cue and a visible `SystemEvent`,
  never queued. "No queue" here scopes to *concurrent* replay - two independent
  replays contending for the device. It does not forbid *self-sequenced*
  playback: v1.8.3's play-from-here walks one session's replies and plays them
  back to back as a single logical replay (one `ReplayPlayer` task, one held
  request, segments that never overlap on the shared lock). That is one channel
  with multiple segments, not a queue of competing replays, so the busy guard
  and the turn-start cancel apply to the whole sequence, and advancing to the
  next segment is never treated as "busy" against the sequence itself. `ReplayPlayer` is a sibling of `TtsOutput`, not a reuse of its
  token-stream entry points, because `TtsOutput.cancel()` resets per-turn
  `OrderedPlayback`/buffer state that a full-text one-shot replay must not
  touch. `Ctrl+Alt+I` (`_on_interrupt_requested`) and disabling TTS
  (`_on_tts_speech_enabled_changed`) both cancel an in-flight replay via the
  same `ReplayPlayer.cancel()`. The rejection is symmetric: a Play press
  during a live turn is refused, and a new live turn starting during a replay
  cancels that replay so its remaining sentences never interleave with the
  turn's speech on the shared lock. The turn-start cancel is wired through
  `Orchestrator`'s `on_turn_start` callback (fired the instant a turn is
  accepted, at `_start_turn`'s `self._busy = True`) -> `ReplayPlayer.cancel()`,
  which also matches the owner's model that a new TTS stream resets replay.

- **HTTP request lifetime = replay lifetime (UI seam).** The transport route
  `POST /api/journal/replies/{session_id}/{event_position}/replay` is held
  open by the handler (`_run_reply_replay` awaits `wait_for_pending()`) for the
  whole replay, so the WebView toggles its Play<->Stop button off the fetch
  promise alone, needing no separate replay-lifecycle event channel. Stop posts
  to `POST /api/journal/replies/replay/stop`, which cancels the replay and thus
  resolves the held request. (v1.8.3 keeps the held-request lifetime but adds
  one push channel for the sequence highlight - see the v1.8.3 note below;
  "no lifecycle event channel" was true for single-reply Play/Stop, where the
  fetch promise carries the whole lifecycle, and is deliberately relaxed once
  the now-playing marker must move across rows the fetch promise cannot name.)

- **Forward seam to v1.9.0 (retarget done 2026-09-29).**
  `assistant_reply_speech()` is the single "speech for this turn" rule, used
  by single-reply replay (`reply_speech()`) and play-from-here
  (`SequencePlayer`) alike: a mode-3 reply speaks its stored
  `spoken_derivative` (a partial derivative as stored, owner decision), any
  other reply its canonical text. The speech language follows the current
  `[tts].language_mode` - see "Architecture: TTS language mode". Card:
  `tasks/done/task-journal-replay-speaks-mode3-derivative.md`.

- **Deferred (not built here).** Pause/resume of a replay (a single global
  playback-position marker, resume-from-position) was explicitly deferred by
  the owner to a later slice; v1.8.2 ships Play/Stop only. Doing pause/resume
  right needs a pausable playback primitive (callback `OutputStream`), which is
  a playback-engine change, not a UI addition. Built in v1.8.3 - see below.

## Architecture v1.8.3 (sequential journal playback)

Play on a reply plays it and every later reply in that session back to back,
pausable, with the now-playing highlight following playback. See
`tasks/story-v1.8.3-sequential-journal-playback.md`. The load-bearing
decisions:

- **Pausable primitive (task 1).** `PausablePlayback` in
  `src/jarvis/audio/replay.py` plays one clip of float32 frames through a
  callback `OutputStream` with a preserved position marker, so pause is
  `stream.stop()` at the current frame and resume is `stream.start()` from it.
  This is the deferred v1.8.2 playback-engine change. PortAudio's
  finished-callback fires on *any* stop, including a pause-stop, so completion
  is keyed on the explicit pause flag, not the position marker: only a
  deliberate pause (`_paused`, not yet at the end) keeps the clip open to
  resume; reaching the end, an explicit `stop()`, or an unexpected early
  device stop mid-clip all complete it. Keying this on the marker instead was
  a bug - an early device stop leaves `pos < len` yet is not a pause, so it
  was mistaken for one and the clip waited forever, hanging the sequence on
  that segment (surfaced when a sequence was started on a voice turn).

- **One task per sequence, not a queue (task 2).** `SequencePlayer` knows the
  journal (walk assistant replies from a start ref forward); `ReplayPlayer`
  owns a single-task playback loop (`replay_many`). Because the whole sequence
  is one `asyncio.Task`, `is_active` spans it, `cancel()` ends all of it, and
  pause/resume target the current segment - the v1.8.2 busy-reject and
  turn-start-cancel semantics apply unchanged at the grain of the sequence.
  Single-reply "play just this one" is the degenerate case: Play on the last
  reply plays only it. This is self-sequenced playback, not concurrent
  queueing - see the re-scoped "no queue" note in the v1.8.2 section.

- **Now-playing highlight = one push channel (task 2).** The highlight must
  move across rows as the sequence advances, which the single held-request
  fetch promise cannot express. So the sequence emits `ReplayProgress(ref)` on
  the bus as each reply begins and `ReplayProgress(None)` when it ends or is
  cancelled; the transport projects these to a `replay_progress` state delta,
  and the WebView moves the Stop/Pause highlight onto that reply's row (or
  clears it). This deliberately relaxes v1.8.2's "no separate replay-lifecycle
  event channel": the held request still bounds the sequence lifetime, but the
  per-segment position is a push the fetch promise cannot carry.

- **Voice user turns play their stored wav directly (task 3).** A voice user
  turn (`role == "user"`, `source == "voice"`) has no reply text - its event
  `text` is empty and the recording lives as a `.wav` media file - so the
  sequence plays that original wav through the same pausable primitive
  (`VoiceReply` decoded to float32), not a re-synthesis: the user hears their
  own voice. This does NOT contradict v1.8.2's "re-synthesis, not stored
  audio" rule - that rule governs *assistant* replies, which have no stored
  audio; a human turn does. `SequencePlayer._play_item` is the "playable
  source for this event" accessor: assistant -> `TextReply` (synthesize; the
  v1.9.0 seam), voice user -> `VoiceReply` (its wav), typed-user/system ->
  None (skip). A voice turn whose wav is missing or corrupt is skipped with a
  warning (no highlight) and the sequence continues. Play-from-here is offered
  on voice user rows too, so a sequence can start at a human turn and the
  now-playing highlight has an anchor there.

## Project verification contract (v1.2.2)

Runtime locality and CI verification are separate guarantees:

- Jarvis's core and inference have no network dependency beyond the
  configured local Ollama endpoint (see the top of this file for the full
  two-tier contract, revised by story-v1.4.0 task 2). This is unconditional
  for core and inference and is not relaxed by anything below. External
  network access exists only as an explicit, off-by-default, user-enabled
  per-component capability (MCP tools) - CI never exercises that capability
  either, per the hardware/live-Ollama exclusions below, so this rule's
  practical meaning for CI is unchanged.
- Cloud CI (GitHub Actions) is allowed, but only for the pure, hardware-free
  automated suite: installing `requirements.txt`, `requirements-dev.txt`, and
  the local package in editable mode; running `python -m ruff format --check .`,
  `python -m ruff check .`, and `python -m pytest`. CI may reach the network to
  install dependencies.
- CI must never run, and must never be extended to run: live Ollama calls,
  model downloads, anything requiring secrets, or hardware-dependent checks
  (GPU/VRAM, WebView visual review, microphone, speakers, global hotkeys,
  screen capture). Those stay human-run manual handoffs, unchanged from the
  Testing protocol in AGENTS.md.
- A green CI run proves the pure automated suite passes on a clean
  dependency install. It does not prove the runtime is free of network
  calls at run time - that remains a code-review/architecture guarantee,
  not something CI measures.

## Quality tooling contract (maintenance)

- Production Python code lives under `src/jarvis`, grouped by responsibility
  (`core`, `audio`, `inputs`, `ui`, plus `app.py`/`__main__.py`).
  `python -m jarvis` is the canonical launch command; tests and manual
  checks import the installed package, with no root-level production
  modules or `sys.path` manipulation remaining.
- Ruff (lint and format) is the enforced deterministic gate: `python -m ruff
  check .` and `python -m ruff format --check .` run in CI alongside
  `python -m pytest` (see the verification contract above). Configuration
  lives in `pyproject.toml`.
- Pyright is advisory, not a CI gate. Evaluated 2026-07-14 against the final
  `src/jarvis` layout: 313 errors across 91 files, later reduced to 274.
  The story-v1.4.0 task-3 branch reports 316 after adding the MCP test
  suite: 29 findings are in the newly added/modified MCP tests (test-double
  and optional-narrowing noise of the already classified kinds below),
  while `python -m pyright src/jarvis/tools` is clean at 0 errors.
  About 61% is structural noise from typing test doubles as concrete
  production classes and from a loosely-typed `JSONValue` union indexed
  positionally in tests; another ~18 findings come from ctypes/Win32 and
  asyncio typeshed limitations that have no practical fix. A further 39
  findings in `core/config.py`/`ui/transport.py` initially looked like a
  real gap in TTS-settings construction, but both files already validate
  every field (`ConfigError`/`ProtocolError`, with test coverage) before
  constructing the dataclass - Pyright just can't trace that generic,
  loop-driven validation statically. These are suppressed with
  `# type: ignore[arg-type]` at the 9 affected sites, matching the
  pre-existing precedent at `ui/transport.py`'s `_parse_vad()`. Run
  `python -m pyright` manually when touching config/transport parsing; it
  stays out of CI because making the remaining findings green requires a
  DI/typing redesign (protocol-based interfaces for the composition root)
  outside quality-tooling scope. Full classification:
  `tasks/done/story-quality-task-8-advisory-tool-evaluation.md`.
- Semdup is rejected. No installable package or locatable source under that
  name exists (checked PyPI and web search, 2026-07-14); this is an
  environmental blocker, not worked around. Independently, Semdup's
  documented purpose - catching semantic logic duplication introduced by
  multiple agents editing the same codebase in parallel - does not match
  Jarvis's sequential, human-supervised development model. Do not reattempt
  installation; revisit duplicate-logic tooling only under a new task card
  proposing a different, resolvable tool.

## Code entropy review practice (maintenance)

Since Semdup (semantic-duplication tooling) was rejected above, duplicated
logic that drifts silently apart is caught by manual review, not a tool
gate. Established and first applied in
`tasks/done/story-code-entropy-reduction.md`.

- **What counts as entropy:** two independent implementations of the same
  contract or invariant (a validation rule, a load-once/cache-error
  pattern) with no single source of truth enforcing them, or sibling
  classes/functions solving the same problem with diverging rigor. Risk is
  proportional to how likely the contract is to change without both sides
  being touched together.
- **What does not:** incidental structural similarity with no shared
  invariant behind it. Per this repo's core engineering principles, do not
  force an abstraction over three similar-looking but independently-varying
  lines.
- **How to look for it:** after closing a quality-tooling or architecture
  initiative, read sibling implementations side by side - parallel
  adapter/engine classes, parallel construction sites for the same data
  across layers, and functions Ruff's complexity check flags (not for the
  number, but because a nontrivial function is exactly where a second,
  independently-written copy is expensive to keep in sync). Prefer this
  over waiting for a bug report: divergence found by reading code is cheap
  to fix immediately; divergence discovered because a fix landed in only
  one sibling is a live bug.
- **First instances found and fixed:** `SileroEngine`/`PiperEngine`
  (`src/jarvis/audio/tts_silero.py`, `tts_piper.py`) independently
  reimplemented the same double-checked-locking lazy-load-and-cache-error
  pattern - extracted into `LazyAsyncLoad` in `src/jarvis/audio/tts.py`.
  `core/config.py`'s and `ui/transport.py`'s independent TTS field-type
  validation predicates were consolidated into
  `core/config.py`'s `tts_field_matches_spec()`.
- When extracting a shared implementation, preserve every call site's
  existing behavior and error messages exactly - this is refactoring, not
  a design change. A prior pass on this exact story initially changed
  `ConfigError` wording during consolidation without a test catching it;
  the fix added `tests/test_config.py::test_tts_route_type_mismatch_reports_python_type_name`,
  which locks the wording and was confirmed to fail if the bug is
  reintroduced.

## Agent/dev graph index

- Graphify is a development aid, not a Jarvis runtime dependency.
- The project graph is built exclusively through deterministic structural
  extractors. The code-only Graphify path also parses supported documentation
  formats such as Markdown when a structural extractor exists.
- Semantic LLM extraction and LLM community labeling are not part of the
  project graph pipeline. Graph construction must not contact Ollama or
  another model. Parsed documentation nodes do not replace project documents
  as sources of truth.
- `tools/graphify.ps1 update` is the normal source-change path.
  `tools/graphify.ps1 refresh` deletes generated graph output and performs a
  fresh deterministic rebuild. Source and structurally parsed documentation
  changes use the same code-only update path.
- Graph queries support source structure and code relationships only. Product
  and architectural requirements remain authoritative in project documents
  and must be read directly.

## Working agreements (for the agent)

- Hardware-dependent tests (microphone, speakers, hotkeys, VRAM) are run by
  the human. The agent writes them, hands over exact commands, and waits for
  output. Automated tests cover pure logic: bus, sentence buffering, payload
  construction, VAD chunking on prerecorded wavs.
- Git: commit before any destructive or wide-ranging change. Never delete or
  rewrite files outside the task scope without explicit confirmation.
- Follow CLAUDE.md in this repo for communication protocol and stop
  conditions.

## v1.8.0 hybrid retrieval design spike (task 8 decision, 2026-08-01)

Settled decision (owner-ratified; do not re-litigate without new evidence).
Russian history retrieval is a three-tier problem, measured against a fixed
benchmark in `tests/retrieval_benchmark/` with the backend supplied as an
injected function. Scope of what the benchmark exercises: B0 runs the shipped
corpus/read/search path (`HistoryCorpusRepository`); B1 and B2 validate the
backend-neutral candidate logic and, human-run, real model quality over an
in-memory index of the benchmark documents. The production semantic-projection
path is validated in tasks 10 and 11, not here.

Tiers: lexical (surface/prefix), morphology (inflected word forms and names),
semantic (paraphrase, synonym). Measured recall@k on the benchmark:

- B0, shipped exact/prefix FTS: lexical 1.00, morphology 0.125, semantic 0.00.
  Confirms the settled fact that FTS5 unicode61 has no Russian stemming; it is
  the lexical fallback and provenance aid, not the memory engine.
- B1, morphology baseline: lexical 1.00, morphology 1.00 (pymorphy3) / 0.75
  (Snowball), semantic 0.00. A local lemmatizer closes the word-form and
  inflected-name gap cheaply, with no model, VRAM, or per-turn inference.
  pymorphy2 is rejected: its `inspect.getargspec` use is incompatible with
  Python 3.11. Snowball is rejected: it over-stems names (андрей/андреем do not
  unify), reaching only 0.5 name recall.
- B2, hybrid (pymorphy3 + local embedding, relative gate, at distractor
  false-positive rate 0): e5-large-instruct semantic 0.562, embeddinggemma
  0.500, bge-m3 0.312.

Selected backend: pymorphy3 morphology + `multilingual-e5-large-instruct`
(Ollama, configured by its installed tag `blaifa/multilingual-e5-large-instruct:latest`
so `/api/embeddings` resolves it) primary semantic + `embeddinggemma:300m`
config-swappable latency
fallback. e5 wins semantic recall and rejects the distractor at the gentlest
gate (relative `separation` 0.05 vs 0.2 for bge/gemma), with the lightest VRAM
(335 MB). Rejected: bge-m3 (weakest semantic), Snowball, pymorphy2, and a fixed
absolute cosine threshold.

Why embeddinggemma is kept despite not clearing the primary bar. A fallback
must exist for the cases the primary cannot serve: cold start, per-turn budget
exceeded, or e5 unavailable. embeddinggemma is chosen for that role because it
is the fastest warm embedder (~85-95 ms vs e5's ~120-140 ms), and latency is
exactly what the fallback path exists to buy. Its semantic recall (0.500) is
below the ratified primary bar (0.55) by design and is deliberately not gated:
on the fallback path we trade semantic recall for latency. The fallback is
still held to the safety invariants - it must preserve lexical and morphology
recall and keep the distractor false-positive rate at 0.0. bge-m3 is not kept
as fallback because it is both slower than embeddinggemma and weaker on
semantics, so it wins on no axis.

Relative gate, not absolute threshold. An absolute cosine threshold does not
transfer across models (e5 compresses scores into a narrow high band; a fixed
0.5 returned the distractor for every query and collapsed precision to 0.33).
The fusion uses a per-query relative gate: reject a query whose top score does
not exceed the median by `separation`, keep candidates within `top_ratio` of
the top. This restores precision (e5 lexical precision 0.905 vs 0.810 under an
absolute threshold), stays silent on queries the lexical side already answers,
and needs one intuitive per-backend knob instead of a fragile shared threshold.

Backend swappability. The retrieval code is embedding-model agnostic. All
per-backend parameters live in a `[history.semantic]` config block: Ollama
model id, query/passage prefixes (e5 `query:`/`passage:`; embeddinggemma
`task: search result | query:` / `title: none | text:`), the provisional
hot-path semantic query deadline `timeout_seconds = 1.0`, relative-gate
`separation` and `top_ratio`, and expected dimension. The query timeout is
distinct from `config.backend.read_timeout_seconds`, which still applies to
the slower rebuild/index path. The hot path and rebuild path also split the
HTTP connect budget: query embedding uses the 1 s semantic timeout for all
four phases, while rebuild keeps the normal 10 s connect budget and only
extends read/write/pool to the slower backend timeout. Switching to the
fallback is a config change plus a semantic-projection rebuild, never a code
change. The semantic projection stamps its backend identity (model,
dimension, prompt config); a mismatch against the configured backend forces a
rebuild so vectors from two models are never mixed. Live hot-swap and dual
simultaneous indexes are rejected as wasteful.

Ratified thresholds: `RATIFIED_THRESHOLDS` in
`tests/retrieval_benchmark/corpus.py`. The semantic bar is 0.55, set to the
measured reality of small local embedders on hard Russian paraphrase/synonym,
not the earlier aspirational 0.80. Morphology 0.90, lexical 1.00, overall
recall 0.80, overall precision 0.85, distractor false-positive rate 0.0.

Per-turn cost budget (feeds the automatic-retrieval hot-path policy). Warm
query-embedding latency: e5 ~120-140 ms, embeddinggemma ~85-95 ms, bge-m3
~115-135 ms; resident VRAM e5 335 MB, bge-m3 664 MB, embeddinggemma 681 MB. The
first query after model load is a cold-start outlier (~235 ms observed);
automatic retrieval degrades to lexical-only on cold start and when the per-turn
budget is exceeded. Selector note: `minimum_relevance` is a mixed threshold;
semantic candidates compare directly on cosine score, while lexical-only
candidates compare on reciprocal lexical rank, so the same numeric value
admits both interpretations. Real embedding-model quality and host-resource figures are
human-run via `tests/retrieval_benchmark/measure_semantic.py`; the pure suite
uses a deterministic concept fixture.

## v1.8.0 hybrid retrieval domain API (task 11 decision, 2026-08-01)

The production-shaped domain surface is `HistoryRetrievalService`. It combines
morphology-expanded FTS lexical candidates from `HistoryCorpusRepository` with
semantic candidates from `SemanticPassageIndex`, applies the same per-query
relative semantic gate selected in task 8, deduplicates by `JournalEventRef`,
and hydrates every returned item through typed corpus reads before exposing
text. Semantic candidates are never authoritative on their own; the source event
remains the model-facing text source.

Candidate contract: every result exposes `source_mode` (`lexical`, `semantic`,
or `both`), `combined_rank`, optional `semantic_score`, optional
`lexical_score`, optional `lexical_rank`, provenance reference, timestamp,
role, source, hydrated text, and truncation metadata. A missing semantic score
is the normal lexical-only fallback state. The retrieval service does not
truncate hydrated source text because it has no prompt-budget policy; all
task-11 candidates therefore report `truncated=False`. Actual text budgeting
and truncation belong to the later selector/context-assembler layers.

Pure quality gate: `tests/test_history_retrieval.py` runs the fixed benchmark
corpus version `2026-08-01.1` through the domain service using the deterministic
concept fixture for embeddings and pymorphy3 morphology expansion for FTS. The
fixture result meets `RATIFIED_THRESHOLDS`:

- lexical-strength recall@k 1.000 (threshold 1.00);
- morphology recall@k 1.000 (threshold 0.90);
- semantic recall@k 1.000 (threshold 0.55);
- overall recall@k 1.000 (threshold 0.80);
- overall precision@k 0.921 (threshold 0.85);
- distractor false-positive rate 0.000 (threshold 0.0).

Human-run real-model quality remains the task 8 measurement record for the same
ratified corpus and thresholds: e5-large-instruct is the primary backend and
clears the semantic bar at 0.562; embeddinggemma is the config-swappable latency
fallback, preserves lexical/morphology safety, keeps distractor false positives
at 0.0, and records lower semantic recall (0.500) as the deliberate
latency-for-quality trade.

## Architecture (task-ui-ux-3: TTS speech-enabled toggle, 2026-08-10)

- `TtsMuteState` (`src/jarvis/audio/tts_mute.py`) is the single runtime owner
  of whether Jarvis speaks at all, mirroring `VisibilityModeState`/
  `ReasoningLevelState`: it holds `enabled: bool` and publishes
  `TtsSpeechEnabledChanged` on a real change only. Seeded at `build_app()`
  time from `settings.tts.enabled`; `StatusConsoleApi` falls back to
  constructing its own default-enabled instance when none is injected
  (test-fixture convenience, matching `VisibilityModeState`'s own pattern).
- Mute silences speech only. `TtsOutput.on_token`/`on_response_complete`
  read the injected `mute_state` and schedule no synthesis while disabled;
  `SoundCuePlayer` is untouched. `TtsOutput` itself does not react to the
  mute transition - `app.py`'s `wire()` subscribes `TtsSpeechEnabledChanged`
  and calls the existing `tts_output.cancel()` on mute, the same call used
  for barge-in interrupt (task-v1.7.0-2), so in-flight speech stops the
  instant the user mutes.
- `set_tts_enabled` is a plain control command (`transport.py`
  `_dispatch_control`, `ControlApi.set_tts_enabled`,
  `StatusConsoleApi.set_tts_enabled`), validated exactly like
  `set_mcp_enabled` - a non-boolean payload raises `ProtocolError`.
- The runtime mute is **not** self-persisting - unlike the live MCP toggle
  (`update_ui_config_mcp_enabled`, which does self-persist), a
  `set_tts_enabled` call never touches config. `[tts].enabled` (default
  `true`) is a separate, ordinary `UiConfigSelection`/`write_ui_config`
  field, restart-to-apply, saved only from the Settings form's explicit
  Apply action alongside `tts_routes`/`vad`/`ui_language`. `write_ui_config`
  writes an explicit `[tts]` header (with `enabled`) before any
  `[tts.languages.*]` section when both are given, since TOML forbids
  reopening a table that was only ever implicitly created by a child
  table header.
- `UiStateStore` projects a `tts: {enabled}` snapshot/delta key (own
  top-level key, like `visibility`/`thinking`, not folded into `modules`)
  so the Settings/Status toggle controls have a value independent of the
  module-health chip. `config_values_payload()`'s `tts` section also grew
  an `enabled` field for the Settings form's own current-value read.
- The TTS module-health chip (`ModuleId.TTS`, already existing since
  v1.2.15) grew a third distinguishable state via the existing three-value
  vocabulary, no new `HealthStatus`: `UNAVAILABLE`/`tts_detail_muted` on
  mute, mirroring `CameraStateChanged`'s own on/off handling in
  `module_health.py` (`_on_camera_state_changed`/
  `_publish_camera_reachability`) rather than mic-sleep's pattern. On
  unmute, the tracker re-derives `OK`/`tts_detail_ready` ("speaking") or
  `ERROR`/`tts_detail_load_failed` from the existing `_failed_tts_routes`
  latch - re-enabling never claims a still-broken route is ready, the same
  honesty rule already used for camera reachability and mic capture
  failure. Since `TtsOutput` schedules no synthesis while muted, no
  `TtsSynthesisResult`/`TtsEngineLoadFailed` can race the mute transition.
  `wire_status_console()` seeds this chip's initial state from
  `TtsMuteState.enabled` at startup (`_seed_tts_module_health`), the same
  pattern as the microphone/camera chips' own initial seed.
- Front-end (`status_console_ui/`): the Settings "Speech synthesis (TTS)"
  section gained a master "Speak responses" checkbox above the existing
  per-language block, gating (disabling, not clearing) `ttsCustomRoutes`
  and its route fields while off; the underlying route values are still
  collected and saved regardless of the master switch's state. The Status
  view's TTS chip gained a `Mute`/`Unmute` button (`chip-toggle`, alongside
  the existing per-chip reset button), driven the same way as every other
  control here - `set_tts_enabled` is sent, and the button only actually
  flips once the real `tts` state delta comes back over the socket, never
  optimistically. `demo.html`'s module chips are static markup predating
  `index.html`'s `#modulesPanel` refactor, so the module-health side of
  this (and the pre-existing "backend health" demo buttons) cannot be
  exercised there; see `tasks/bug_reports/2026-08-10-demo-html-static-
  module-chips.md`. Verified directly against `index.html` instead.

## Architecture (configurable audio attachment clip cap, 2026-08-10)

- `[attachments].max_audio_clips` (`AttachmentSettings`, default 3) is the
  one configurable knob for uploaded-audio attachments (Journal input
  dock). `MAX_CLIP_SECONDS` (30 s) stays fixed and is not configurable -
  it is the verified Ollama per-clip ceiling recorded in this file's
  Verified facts, not a policy choice. Parsed via the generic
  `_build_plain_section` path plus one extra check (`ConfigError` if not
  a positive integer); no upper bound is enforced in code - the danger of
  a high value is a `config.example.toml` comment only (raising it
  multiplies per-turn base64 payload size and model latency, unverified
  past the default), per explicit owner instruction: it is a warning, not
  a rejection.
- `attachments.py`'s `plan_attachments()` and `attachment_audio.py`'s
  `normalize_audio_attachment()` both keep their pre-existing "no
  config/bus import" purity: each gained one caller-overridable keyword
  parameter (`max_audio_seconds` / `max_clips` respectively) defaulting
  to the existing module constant, so every untouched caller/test is
  unaffected. The composition root (`app.py`'s `build_app()` and
  `run_with_status_console()`) is what reads `settings.attachments.
  max_audio_clips` and threads it into both `Orchestrator` (as
  `max_audio_attachment_clips`, mirroring the existing `text_input_max_
  chars` pattern) and `UiTransportServer` (which converts clips to
  seconds itself via `max_audio_attachment_clips * MAX_CLIP_SECONDS`
  before calling `plan_attachments()`, since that pure module's check is
  duration-based, not clip-count-based).
- Not plumbed through `UiConfigSelection`/`write_ui_config`/the Settings
  form - this is a `config.toml`-only value (no live dashboard control
  requested), unlike `[tts].enabled`.

## Architecture (short microphone-audio padding, 2026-09-04)

- Production microphone utterances detected by `VadChunker` are padded before
  WAV encoding when the speech segment is shorter than
  `[vad].min_chunk_seconds` (default 3.0). This affects only the submitted WAV
  duration; `UtteranceChunk.start_seconds` and `end_seconds` continue to report
  the VAD speech boundaries.
- Padding is symmetric and deterministic. `[vad].padding_noise_rms` (default
  0.002) sets the RMS of white noise added only in the padding before and after
  the speech. `0.0` means digital silence. Speech samples are not peak, RMS, or
  LUFS normalized and no AGC, DC-offset removal, or filtering is applied.
- Rationale: the closed 2026-09-04 level/padding study found short-fixture
  usability improved from 6/36 raw to 34/36 with 3.0 s deterministic
  white-noise padding at RMS 0.002, while peak normalization did not justify a
  production change. RMS 0.003 tied RMS 0.002 at 3.0 s in that matrix, so the
  lower-noise default was selected.
- Owner end-to-end validation on 2026-09-04 found `min_chunk_seconds = 3.0`
  with `padding_noise_rms = 0.001` to be a practically ideal local tuning for
  short voice messages. Treat 0.001 as the first useful manual adjustment if
  the default 0.002 noise floor is more than the current microphone/model setup
  needs.

## Architecture (Solo session mode, 2026-08-10)

- `SoloSessionState` (`src/jarvis/core/solo_session.py`) is the single
  runtime owner of whether the current session is restricted from
  reading any *other* session's data, mirroring `TtsMuteState`/
  `VisibilityModeState`: holds `enabled: bool`, publishes
  `SoloSessionChanged` on a real change only, starts OFF, no config
  default, never persisted, freely toggleable at any time.
- **Read-side only by explicit owner decision (2026-08-10).** Turns
  recorded while solo is on are journaled normally and remain findable
  by later non-solo sessions once solo is turned off - there is no
  write-side/permanent isolation and no JournalStore/corpus schema
  change. A future task could add that; this one deliberately does not.
- Three independent read channels are gated, each at its own natural
  enforcement point:
  1. **Automatic retrieval** (`Orchestrator._resolve_automatic_
     retrieval`): while solo, `session_ids` is forced to
     `(current_session_id,)`; if no session has started yet
     (`journal_recorder` is `None` or has no `session_id`), retrieval is
     skipped outright (`(), None`) rather than falling through to an
     unrestricted query.
  2. **`search_history`** (`tools/history.py`'s `HistoryToolProvider`):
     while solo, `session_ids` is force-narrowed to the current session
     regardless of what was requested (the model is never trusted to
     self-limit), and the response carries `"solo_restricted": true` so
     the model can honestly explain a narrower-than-usual result.
  3. **`read_history`/`read_history_ranges`**: while solo, any requested
     reference/anchor/range outside the current session is rejected with
     an explicit error - deliberately not folded into the existing
     `missing_references` signal, since "forbidden" and "absent" are
     different facts. `HistoryToolProvider` gained `solo_session_state`
     and a `current_session_id` callable (mirrors `journal_active_
     session_id`'s existing callable-injection pattern in transport.py).
- **Memory files** (`self.md`/`memory.md`): `MemoryFileLoader.
  compose_system_prompt` gained `include_memory: bool = True`; solo
  passes `False`. `Orchestrator.system_prompt_provider` changed shape
  from `Callable[[], str]` to `Callable[[bool], str]` (the bool is "solo
  active right now"), read at `__init__` and every `clear()` call - the
  three existing session-start moments (`start_new_context`,
  `fork_from_journal_session`, `reset_context`, all funnel through
  `clear()`). **Boundary inherited from an existing invariant, not new**:
  per this file's v1.5.3 note, system prompt composition is sampled at
  session start only - toggling solo mid-conversation does not
  retroactively strip memory text already baked into the running system
  prompt, it takes effect from the next session-start moment, exactly
  like every other prompt-composition-time setting already behaves.
- `set_solo_session_enabled` is a plain control command
  (`transport.py` `_dispatch_control`, `ControlApi.
  set_solo_session_enabled`, `StatusConsoleApi.
  set_solo_session_enabled`), validated exactly like `set_tts_enabled`.
  `UiStateStore` projects a `solo_session: {enabled}` snapshot/delta key
  (own top-level key, like `tts`), driven by `SoloSessionChanged`.
- Front-end: a "Solo" checkbox in the Journal sessions sidebar, next to
  "+ New context" (the sessions UI the owner asked for), non-optimistic
  like every other control here - a click reverts the native checkbox to
  its last-known state immediately and only actually flips once the real
  `solo_session` state delta comes back over the socket.
- `build_app()` constructs one `SoloSessionState` early and threads the
  same instance into both `Orchestrator` and `HistoryToolProvider` (the
  latter's `current_session_id` callable closes over `journal_recorder`,
  a local assigned later in the same function - safe, since the closure
  is only ever invoked long after `build_app()` returns, mirroring the
  `journal_active_session_id` lambda pattern already used in
  `run_with_status_console()`).

## Architecture: Memory chip health (2026-11-27)

Owner decisions, task `tasks/done/task-memory-chip-health.md`.

- The Memory chip (`ModuleId.MEMORY`) reports whether the long-term memory
  tools are ready: history search (`search_history`) and `remember`. It no
  longer means "conversation history/context". Before this change nothing
  published a signal for it, so it was always grey.
- Statuses: `ok` (`memory_detail_ready`); `degraded` when a memory file
  refused a write for size (`memory_detail_file_full`) or semantic search
  failed at runtime (`memory_detail_semantic_down`); `error` when a memory
  file raised `OSError` (`memory_detail_files_unreadable`); grey until the
  first signal. Precedence: unreadable, then full, then semantic down.
- Semantic search disabled in config is the user's choice and reports `ok`
  (`SemanticProjectionState.disabled`). Solo session mode restricts reads to
  the current session and does not gate `remember`; it does not change the
  status.
- Same rule as the other chips: the tracker only consumes bus events, no
  polling or probes. Sources: `SemanticSearchHealthObserved(available)`
  (`journal/health.py`, published by `HistoryProjectionLifecycle` after each
  projected journal event and once from `run()` after the status console is
  wired, because the lifecycle starts before the tracker subscribes) and
  `MemoryFileOutcomeObserved(file_id, outcome)` (`memory/health.py`,
  published by the `remember` tool and the memory panel endpoints).
  `READ_OK` clears "unreadable" only; `WRITE_OK` clears "unreadable" and
  "full" for that file. Full and unreadable are tracked per file.
- Not covered, on purpose: a journal that cannot be read at startup stops
  the application before the chip exists, so it has no chip state. A
  semantic failure is noticed at the next journaled event, not at the query
  that failed. The semantic index does not retry after a runtime failure
  until the next rebuild (restart), so the chip stays `degraded` until then;
  that is the index's behavior, not the chip's.

## v1.9.2 closed as unrealistic (2026-09-12) - do not re-litigate

An independent second local pass over a finished draft ("Rethink") was measured
and refuted the same day it was authorized. Closure record and numbers:
`tasks/done/story-v1.9.2-local-generation-critique-integration.md`; raw study in
`docs/experiments/v1.9.2-rethink-probe/`.

Verified facts from that study, with the production `[backend]` options (now
`[generation]`) and the
production-composed system prompt on `gemma4:12b-it-q8_0`:

- Reasoning level 2 already performs the second look. `.jarvis/prompts/think-level-2.md`
  specifies orthogonal self-verification and an anti-sycophancy gate, so an
  external pass with the same weights over the same evidence adds nothing:
  10 of 10 answers unchanged, and it missed the one defect present.
- A single level-2 pass answered 9.5 of 10 trap-bearing analytical prompts
  correctly, including exact KV-cache arithmetic, three simultaneous output
  constraints, refusal to fabricate an unknowable value, and detection of
  mutually exclusive requirements. At reasoning OFF all of those break.
- A level-2 critic over reasoning-OFF drafts repaired 3 of 6 defects exactly,
  but every repaired defect was one a single level-2 pass never made, and two
  cases came out worse. The repair pipeline costs about twice a single level-2
  pass for the same ceiling.
- Zero damage in 42 critique calls: the mechanism is safe, just bounded by the
  same model at the same level.
- Diagnosis and repair are separate abilities: a critic can state a defect in
  its verdict and return an answer that still contains it.

No runtime cloud capability was added and no cloud adapter was introduced. The
GLM-as-rubric-checker permission lapses with the story.

## Architecture: generation profiles (2026-09-26)

Every key that shapes one model request is grouped by request kind
(`tasks/done/task-config-generation-profiles.md`). Before this, prompts, reasoning
levels, and sampling lived wherever the feature that introduced them put them,
and sampling was global to every request.

- `[backend]` holds connection and model-load settings only: `model`,
  `endpoint`, `num_ctx`, `flash_attention`, `kv_cache_type`,
  `read_timeout_seconds`. The three load keys are sent with every request but
  never vary per request: Ollama reloads the model when a request carries a
  different value (`BACKEND_LOAD_OPTION_FIELDS` in config.py).
- `[generation]` holds per-request option defaults (`GenerationOptions`):
  `temperature`, `top_p`, `top_k`, `min_p`, `repeat_penalty`, `repeat_last_n`,
  `seed`, `num_predict`, `stop`, `draft_num_predict`, each omitted from the
  request when unset. `num_predict` is the exception: it has a code default
  (see the length-cap bullet below).
- One `[generation.<profile>]` table per request kind, from a fixed set:
  `dialog.off`, `dialog.low`, `dialog.medium`, `dialog.high` (the dialog turn
  and its tool loop, selected by the live reasoning level), `spoken_derivative`
  (mode-3 pass 2), `voice_intent`, `warmup`, `annotation`, `transcription`. A
  profile may set any `[generation]` key, `prompt` (inline text or an `@file`
  reference under `./.jarvis/`, same grammar as v1.7.3), and, for non-dialog
  profiles only, `reasoning` (off/low/medium/high, default off). A dialog
  profile's level is its name. Where `prompt` goes is defined by the consumer
  and did not change: dialog profiles append it to the system prompt,
  `spoken_derivative` sends it as the system message, `voice_intent` is the
  probe directive (absent = feature off), `annotation`/`transcription` use it
  as the service instruction (absent = service default), `warmup` is the user
  message.
- Resolution is one level and identical for every profile: profile key, else
  `[generation]` key, else omitted. Profiles never reference each other.
  Unknown profile names, unknown keys, empty prompts, and load keys inside a
  profile are `ConfigError`s.
- Every model call chooses its profile at the call site and passes the
  resolved `GenerationOptions` to `OllamaBackend.build_payload/iter_chat/chat`,
  where `options` is a required keyword argument, so no request can be sent
  without a profile.
- Service policy stays with the service: `[history.annotation]` and
  `[history.transcription]` keep `enabled`, concurrency, and source/output
  bounds; only how the model is called moved.
- `[prompts]` keeps the dialog text shared by all dialog profiles (`system`,
  `voice_turn_instruction`). `[response]` keeps `mode` and gains
  `voice_contract`, the mode-2 contract, because it modifies a dialog turn at
  any reasoning level rather than being a request kind of its own.
- Hard migration: every moved key raises a `ConfigError` naming its new
  location (`MOVED_CONFIG_KEYS` in config.py): `[backend]` sampling keys ->
  `[generation]`; `[prompts].reasoning_low|medium|high` ->
  `[generation.dialog.<level>].prompt`; `[prompts].response_text_voice` ->
  `[generation.spoken_derivative].prompt`; `[prompts].voice_intent_directive`
  -> `[generation.voice_intent].prompt`; `[prompts].warmup` ->
  `[generation.warmup].prompt`; `[prompts].response_voice` ->
  `[response].voice_contract`; `[history.annotation].reasoning|instruction`
  and `[history.transcription].instruction` -> their profiles.
- Behavior-preserving: for the owner's config at the time, the payload of every
  request kind before and after the move was compared and is identical
  (`tests/test_generation_payloads.py` pins it).
- Length cap (2026-09-26, `tasks/done/task-generation-num-predict-cap.md`):
  every request carries `num_predict`. `[generation].num_predict` defaults to
  16384 (`DEFAULT_NUM_PREDICT` in config.py), the only option with a non-unset
  code default: an unbounded request is what it prevents, and TOML cannot
  write "unset". 16384 is the former history generation reserve, more than
  2x the longest legitimate answer on record (7025 tokens, reasoning medium),
  and at ~87 tok/s caps a runaway turn at about 3 min instead of about
  22 min. Profiles override it through the same one-level rule. Tighter
  per-level caps are owner tuning in `config.toml`, not code defaults.
- The largest `num_predict` across the four dialog profiles is the history
  budget's generation reserve (`GenerationSettings.dialog_generation_reserve()`
  feeds `ContextBudgetLimits.reasoning_generation_reserve_tokens`, whose name
  and `prompt_budget` key stay as they were). It is constant across turns
  because `prompt_capacity_tokens` does not vary with the reasoning level.
  Startup validation: `[history].prompt_capacity_tokens` + max dialog
  `num_predict` <= `[backend].num_ctx`, else a `ConfigError` naming the table
  where that maximum is written (`[generation.dialog.<level>]`, or
  `[generation]` when the profile inherits it). Non-dialog profiles are not
  part of the dialog history budget and are not checked against it.
  `num_predict <= 0` in any table is a `ConfigError` (Ollama reads -1 as
  unlimited).
- `[history].reasoning_generation_reserve_tokens` is a moved key
  (`MOVED_CONFIG_KEYS`), pointing to `[generation].num_predict` or a dialog
  profile's `num_predict`.

## Architecture: generation length cap and truncated turns (2026-09-26)

A generation cut at `num_predict` must not read as a finished one, to the user
or to the model (`tasks/done/task-generation-num-predict-cap.md`).

- `ResponseComplete.done_reason` (required field, `str | None`) carries
  Ollama's value from the `done: true` chunk as sent, `None` when the stream
  ended without one. It is not part of `LatencyMetrics`, which is timing
  only. `ResponseComplete.hit_length_cap` is `done_reason == "length"`, the
  only value with a meaning here. The tool loop publishes the final request's
  `done_reason`.
- `OllamaBackend.iter_chat` logs one warning ("Ollama request stopped at the
  length cap (num_predict=N)") for every request that ends with `"length"`,
  whatever its kind. For annotation, transcription, voice intent, and
  warm-up this warning is the only surfacing: their outputs on record are a
  few hundred tokens, so hitting the cap there is itself a runaway, and they
  keep their existing outcomes.
- A dialog turn whose final response hit the cap is `TurnOutcome.TRUNCATED`
  (`outcome: truncated` in the assistant journal record). `text` holds
  everything the model produced, possibly empty when reasoning consumed the
  whole cap. History gets the assistant text (even when empty) and then the
  system note `Предыдущий ответ обрезан: достигнут лимит длины генерации.`
  (`_TRUNCATED_HISTORY_NOTE` in app.py), the same additive shape as
  interrupted and failed turns, except that the assistant entry is added even
  when empty, as for any completed turn.
- Mode 3: a truncated first pass carries its outcome into the deferred
  journal write, and pass 2 still runs over the partial canvas. When the
  truncated canvas is empty, pass 2 is skipped and the turn is recorded like
  a single-pass one; a non-truncated empty canvas still runs pass 2, as
  before. A pass 2 cut at its own cap sets
  `metadata.spoken_derivative_truncated = true` and no outcome, for the same
  reason `spoken_derivative_interrupted` exists: the outcome describes
  `text`, which is complete.
- Pass 2 learns its own `done_reason` from the return path, not the bus:
  `OllamaBackend.chat()` and `ToolAwareDialog.chat()` return the
  `ResponseComplete` they publish, and `_dispatch_backend_request()` returns
  it, or `None` when the request was interrupted, cancelled, or failed.
  `ResponseComplete` carries no request identity, so reading it off the bus
  could attribute another request's event to pass 2; pass 2's own bus event
  stays a no-op reentrant call that loses `claim_turn_end()`.
- Journal UI: `journal_outcome_truncated` renders through the existing
  `_journalOutcomeDetail`, one label with or without partial text;
  `journal_spoken_derivative_truncated` renders inside the collapsed spoken
  block. Both in EN and RU.
- No audible notice on truncation (owner decision, 2026-09-26): a partial
  spoken answer ends mid-thought anyway, and the empty case is the runaway,
  now bounded to about 3 min and labelled in the Journal.

## Architecture: TTS language mode (2026-09-28)

`[tts].language_mode` chooses how speech picks its language in response modes
`voice` and `text_voice`. Card: `tasks/done/task-tts-language-mode.md`.

- `dynamic` (default) is the v1.2.8 behavior: each Cyrillic/Latin run is its
  own unit, voiced by its own language route. Response mode `text` always
  uses it, whatever the setting (owner decision): its answer is written for
  the screen, not for one voice.
- `request` and `ru`/`en` voice a whole answer in one language: TTS never
  splits a sentence at a language switch (`SingleLanguageUnitBuffer`).
- The per-pass directive is `ModelRequestStarted.speech_language`
  (`CharsetSpeechRouting` | `SingleLanguageSpeech(language)`), latched by
  `TtsOutput` exactly like `speak_streaming`. `TtsOutput` also starts a
  fresh unit buffer on every `ModelRequestStarted`, in every mode. That is
  the one change to `dynamic`: a partial sentence left unflushed by a pass
  that never reached `ResponseComplete` (a mid-stream backend failure) is
  now dropped instead of being prepended to the next turn's first unit.
- The model is told the language only where its text is written for speech:
  mode 2's turn (after `voice_contract`) and mode 3's spoken-derivative pass
  (after the `spoken_derivative` prompt), using
  `[response].speech_language_ru|en|request`. Mode 3's first pass gets no
  directive; the canvas stays untouched.
- The directive is a default, weaker than an explicit user request ("answer
  in English"); the built-in texts say so (owner decision). TTS therefore
  voices an answer in the language of its first sentence with letters; the
  requested language only voices sentences before that.
- Language of a text: `language_segments.text_language()` - Russian if any
  Cyrillic letter appears outside code spans, else English if any Latin
  letter does (owner decision). Cyrillic-first because Russian prose
  routinely carries long English terms (`Что такое WebSocket?`), while
  English prose rarely carries Cyrillic; counting letters or words sent such
  Russian requests to English.
- `request` is hybrid (owner decision). A typed request (text input,
  clipboard, or an attachment's typed text - never the attached file's
  content) gets `text_language()` of that text, told to the model
  explicitly. A voice request has no transcript before dispatch: the model
  gets `speech_language_request` ("answer in the question's language").
  Mode 3's second pass gets `text_language()` of the canvas.
  `resolve_speech_language()` takes an already detected language, so another
  source (the owner's candidate: the language of the previous answer, i.e.
  the dialog language) only has to supply a different value.
- Fixed `ru`/`en` means the spoken text is written in that language unless
  the user explicitly asks otherwise; foreign terms go into that language's
  script. Known gap: mode 3's second pass sees only the canvas, not the
  user's request, so it cannot notice such an explicit request.
- Restart-to-apply from the Settings tab (`write_ui_config`
  `tts_language_mode`). The orchestrator stores the mode from its
  constructor and reads it per turn; a live toggle replaces that value with
  a runtime state owner, the way `ResponseModeState` is injected.
- Journal reply replay applies the current mode, read from the same owner
  (`Orchestrator.tts_language_mode`), not a per-turn record (owner decision,
  2026-09-29, consistent with replay's "current settings, not a snapshot"
  rule). Expected language: `text_language()` of the canonical reply text, as
  in mode 3's second pass. Accepted consequences: the journal does not record
  the response mode, so with a non-`dynamic` setting a mode-1 reply is
  replayed in one language although it was charset-routed live; and a
  setting change also changes how older replies sound.
- The system log's model-request line names the language asked of the
  model: `speech=ru|en|from-answer` (absent for charset routing).

## Mode 3b (single pass with a trailing `<tts>` block) closed (2026-09-27) - do not re-litigate

A single generation that writes the canvas first and then one trailing
`<tts>...</tts>` block was measured as a candidate additional mode "3b" beside
two-pass mode 3. It was closed by the decision rule frozen before the run
("speed: the median gain is below 1.0 s at both levels"). Mode 3 stays as it
is. Card: `tasks/done/spike-single-pass-tts-block.md`; raw study:
`docs/experiments/single-pass-tts-block-spike/`.

Setup: `gemma4:12b`, `kv_cache_type` q8_0, `num_ctx` 65536, production
`[generation]` sampling, 16 frozen Russian prompts x 2 seeds x reasoning
off/medium. The pass-1 turn was composed the production way with a frozen
time context, no history, no retrieval and no tools. Each arm started from a
cold prompt-prefix cache after an unrecorded GPU warm-up.

Verified facts:

- Time to first spoken sentence is not the gain the mechanism suggests.
  - At reasoning off, the median gain of the single pass over two passes is
    0.61 s. B was faster in 21 of 32 pairs. This is only what B saves: pass
    2's prefill of the canvas and the start of a second request.
  - At reasoning medium, B is 9.0 s slower in the median and faster in only 6
    of 32 pairs.
- The trailing-block contract inflates reasoning. At medium, B's thinking
  phase is about 1.8x that of a plain pass 1: median 10 990 vs 6 204 thinking
  characters, 3 202 vs 1 832 generated tokens. Across both arms the extra
  planning costs more than the whole pass 2 it replaces, which at production
  settings runs with reasoning off (median 3.0 s).
- Tag compliance itself is not the problem. The block was well-formed in 63
  of 64 generations. The one failure was a medium-level run that hit the
  8192-token cap inside the canvas (`calc_kv_cache`): B had 1 runaway against
  0 for two passes.
- The single-pass voice is worse even at identical parameters. At reasoning
  off, where pass 2 already shares pass 1's sampling and reasoning, the blind
  reviewer judged B's voice worse in 10 of 16 pairs (7 of 16 at medium). This
  shows that a dedicated pass over a finished canvas renders better speech,
  not that pass 2's parameters differ. Neither arm had a voice flagged for
  invented claims.
- Canvas damage from the voice instruction was moderate: B lost 3 of 16
  canvas pairs at off and 6 of 16 at medium. This was below the Close
  threshold of 7, but above Go's 4 at medium.
- The review was not guessable: the reviewer abstained on most pairs and
  never reached the 13-of-16 bias flag.

Consequence for v2.1 ("canvas-guided voice"): any single-generation variant
that asks a reasoning model to plan speech alongside the answer must assume
that the planning is paid inside the thinking phase. The latency case for
interleaved blocks therefore needs its own measurement at the reasoning
levels actually used. It cannot be inferred from the token count of the voice
text.

## v2.1.0 speech recognition and confidence spikes (2026-10-19)

Records of the spikes behind `tasks/story-v2.1.0-personal-proxy.md`: cards
`tasks/done/spike-v2.1.0-1-*` to `tasks/done/spike-v2.1.0-11-text-sanitize.md`.

Owner decisions:

- The first step of the personal-proxy pipeline is a dedicated speech-to-text
  engine, not a Gemma pass: Whisper large-v3-turbo (faster-whisper,
  `language="ru"`, GPU), then a local Gemma check of the transcript against the
  recording, then a text-only sanitize pass, then the outbound gate. The bare
  Gemma transcription (22 failures of 88) and its rewordings did not meet the
  frozen rule in spikes 1-4.
- The chat records what the engine heard, whole, and what went out as a
  separate block; a confirmation exchange (Text+Voice) is asked for only when
  there is a reason to doubt, about 1 request in 4 at most for sensitive and
  complex requests; no clear "yes" sends nothing. The chat journal holds the
  heard text whole; the logs hold only what goes out, with placeholders.

Verified facts (one speaker, one room, a corpus of invented identities):

- Whisper: 4 failures of 88, span fidelity 0.854, 0.25 s per recording on the
  GPU. GigaAM v3: 8 failures, fidelity 0.708, 0.06 s; rejected on fidelity.
  Whisper on the CPU is accurate but 3.7 to 5.1 s per recording.
- Next to `gemma4:12b-it-q8_0` at `num_ctx` 65536 the GPU is nearly full and
  each switch between the engine and Gemma costs about one second. Next to
  `gemma4:12b` (INT4, 7.6 GB) at `num_ctx` 8192 both engines fit (about 12.7 GB
  used of 16.3 GB) with no swap cost: Gemma 0.12 s, Whisper 0.20 s.
- Gemma with the recording and the Whisper transcript repairs spoken e-mail
  addresses and some digits (fidelity 0.854 -> 0.896; 0.944 -> 0.986 on the
  second corpus) but also rewrites: it invented a second address and translated a
  Russian request into English. The temperature from 0 to 1 does not change this.
  Without the recording Gemma changes nothing.
- No confidence signal separates silence and noise from speech: Whisper's
  `no_speech_prob` is 0 on every recording with the language forced, the judge
  reports full confidence on the silence control, and Whisper invents text on
  silence (the Russian phrase for "to be continued"). A guard before the engine is needed.
- Doubt trigger candidate: the judge's list of doubtful fragments for one sample
  asked on 22% of the sensitive recordings, covered 7 of 7 real errors and named
  the wrong fragment in 5 of 7. The evidence is thin (7 errors, three of them
  one phrase in three voices) and the labels were revised after the data was
  seen.
- Text-only sanitize pass on `gemma4:12b` INT4 at `num_ctx` 8192 over Whisper
  text, optionally checked (spike v2.1.0-11, 296 generations): validity 1.000,
  leak 0.052, mapping error 0.037, preservation 0.865; false refusals 23.5%
  (limit 15%), accepted by the owner. The pass refuses direct identifiers
  (passport, SMS code, password) instead of replacing them, and sometimes gives
  an unrelated reason. The Gemma check adds little for this pass (arm W leak
  0.050).
- Speech-to-text stage (story v2.1.0 task 3, `src/jarvis/personal_proxy/`): Whisper
  large-v3-turbo through faster-whisper behind a `SpeechEngine` protocol, loaded
  from local files only (the runtime never downloads weights; `setup_stt_model.py`
  does, once). It lives in the optional `requirements-stt.txt`; imports are lazy,
  so the main requirements and CI are unchanged. A speech-presence guard (the
  project's Silero VAD, `[vad].threshold`, at least
  `[personal_proxy].stt_min_speech_seconds` = 0.3 of speech) keeps silence and
  noise from the engine; on the spike controls it finds 0.00 s and on the 44
  utterances at least 1.54 s. The guard does not reject music or other
  speech-like noise. Run on the GPU: 0.23-1.43 s per recording.
- Transcript check stage (story v2.1.0 task 4, `src/jarvis/personal_proxy/`): a
  Gemma `gemma4:12b` sample (the recording in the `images` field, the Whisper text
  with `[?]` after words under p 0.5) and a judge (temperature 0, seed 1,
  constrained JSON; its confidence number is parsed but not used) give a checked
  transcript and a typed doubt list; `would_ask` follows
  `[personal_proxy].doubt_min_listed`. Sampling comes only from explicit
  `[personal_proxy].check_*` settings (num_ctx 8192, temperature 0.618, top_p 0.9,
  top_k 50, min_p 0.05, repeat_penalty 1.025). Two deterministic rewrite-guard rules
  (an invented `@`, a Cyrillic share drop below half) fall back to the Whisper text.
  Any failure falls back to the Whisper text plus a doubt, with no retry. The
  adapter reuses the existing Ollama backend. Exception to "nothing from the
  transcript is logged": the opt-in debug transcript would record these prompts.
- Sanitize pass (story v2.1.0 task 5, `src/jarvis/personal_proxy/`): the spike 11
  prompt and schema, text only, over the checked transcript, through the same
  backend seam and the same `check_*` settings (a test keeps the production text
  equal to the spike's). The reply is parsed strictly (no salvage); any malformed
  reply, empty text, bad placeholder key, or backend error is a typed fail-closed
  failure; a `refuse` drops the text and mapping. With an empty topics list the system
  prompt has no topics rule and no "Sensitive topics:" section (rule 7, no speech, becomes
  rule 6); with topics it is unchanged byte for byte. The stage retries the same local
  request once (`SANITIZE_RETRIES`, a constant, not a setting; story task 10e) after a
  malformed answer (`empty`, `bad_placeholder`, `empty_sanitized_text`, `empty_mapping_value`,
  `no_json`, `extra_prose`, `missing_field`, `wrong_type`, `bad_verdict`) or a refusal
  with an empty topics list whose reason is not "no speech"; never after `backend_failed`,
  a refusal while topics exist, "no speech", or a valid send. The second outcome is final,
  and a second topic-less refusal is the failure class `unexpected_refusal`. The retry goes
  to the local Ollama only, so nothing leaves the machine. The sanitize-failed and refused
  notices of a typed request carry a fixed `/force` hint (shown only, never spoken). The
  topics file is local-only,
  capped at 8000 characters, and goes only into the system prompt (the opt-in debug
  transcript would record it too). The stage does not check that a `send` replaced
  anything: the outbound gate's mapping check does.
  Public names (task 12a): `[personal_proxy].public_names_file` (default
  `personal_proxy_public_names.txt` next to `Jarvis.cmd`, gitignored, local-only) lists names
  the owner allows to go out as said, one per line, UTF-8; blank lines and lines starting
  with `#` are ignored; the limit is 8000 characters, the same as the topics file, and the
  file is read by the same reader. With at least one name the sanitize system prompt gets
  one more numbered rule, placed before the no-speech rule, and a "Public names" section
  that lists them: do not replace these names, keep them as said, in any case form. With no
  names the prompt is byte-identical to the one without this feature, so every earlier
  measurement stays valid for the default. Names go only into the sanitize system prompt:
  the outbound gate, the restoration and the check pass do not see the file (the check
  pass runs before sanitize and judges only whether the transcript matches the audio;
  giving it the list would invalidate its measurements). A kept name has no placeholder and
  no mapping entry. Limit of the rule: it is a request to the model, not a deterministic
  guarantee; a model may still replace an allowed name, which is no worse than before; a
  deterministic substitution after the model is out of scope (the base form in the mapping
  does not give the surface form used in the request).
- External client (story v2.1.0 task 6, `src/jarvis/personal_proxy/external_*.py`): the
  only code that talks to the provider. It sends one `OutboundPayload` (exact type) as
  `{model, messages, stream}` to `[personal_proxy].endpoint` with a Bearer key read from
  the named environment variable per call, and streams the SSE answer as text deltas.
  The key and text go only over https or loopback http; redirects, environment
  proxies and netrc are not used; the whole call has an overall deadline; the line and
  answer sizes are capped; there is no retry. Every failure is a typed error with no
  content, and any error means the text already yielded is incomplete. The client logs
  nothing (a filter silences httpx's own URL line during its call).
- Restoration pass (story v2.1.0 task 7, `src/jarvis/personal_proxy/restoration*.py`): the
  external answer is cut into sentences; a sentence without a known placeholder passes
  unchanged with no model call. A sentence with one goes to the local model, which
  restores the original values in the right Russian case; a deterministic check
  (template alignment: the text outside the values must equal the sentence exactly, each
  slot must be a form of its original) accepts the result or the plain substitution of
  the base-form originals is used. Block R on the production configuration (INT4,
  `num_ctx` 8192): validation 0.933, alteration 0.000, case benefit 17 of 18 (owner's
  three-level blind review), so the model branch is kept. The stage reads the external
  stream independently of restoration, has a 15 s limit per model call (a timeout falls
  back to substitution), and never proofreads sentences without placeholders. Known:
  Latin names, reshaped digits and first-letter-changing declensions fall back to
  substitution.
- Confirmation exchange (story v2.1.0 task 8, `src/jarvis/personal_proxy/confirmation_*.py`,
  `proxy_inbox.py`): a state machine behind ports (chat sink, speaker, microphone gate,
  answer transcriber), with no `Orchestrator`, microphone-loop or Journal dependency. When
  the transcript check listed a doubt it posts the heard block, pauses the microphone,
  speaks what to check, resumes, and waits `confirmation_timeout_seconds` for a typed or
  spoken answer. Only a clear YES (the whole answer must be a phrase of a closed Russian or
  English vocabulary; any `?`, extra word or broken word is unclear) leads to a send; NO,
  unclear, timeout, cancel (the `interrupt` hotkey) and any failure send nothing. Every wait
  is bounded; the microphone is resumed in every path. `ProxyInbox` only enqueues, so the
  event bus never waits on the work. Measured on the real speech path: 0 false yes in 50
  non-yes takes; the Russian-forced Whisper does not hear the English `no`, and some
  short answers are lost to the speech guard, always as unclear. The doubt trigger
  (`doubt_min_listed` = 1) asks on 13 of 60 labeled recordings and covers 7 of 8 real
  errors on the production check; it names the wrong fragment on 3 of 8 (the e-mail cases
  carry no fragment). The adapters and the chat blocks' real display are tasks 9 and 10.
- Package layout of `src/jarvis/personal_proxy/` (story v2.1.0 task 11a): the root holds only
  `__init__.py`; modules live in `common/` (payload, findings, locality, text helpers),
  `gate/` (the deterministic gate and `detectors/`), `stt/`, `check/` (transcript check),
  `sanitize/`, `restoration/`, `confirmation/`, `external/` (the external client),
  `request/` (intake, pipeline, stage binding, the inbox), `answer/` (presenting and
  speaking the answer), `reporting/` (blocks, sinks, the Journal writer), `service/`
  (the service, runtime, submissions) and `startup/` (assembly, launch, startup checks).
  Imports use the full path (`jarvis.personal_proxy.<package>.<module>`), packages do not
  re-export, and the package graph has no cycle: `common`, `stt`, `external`, `gate` are
  leaves; `check` -> `stt`; `confirmation`, `sanitize` -> `check`; `restoration` ->
  `sanitize`, `external`; `reporting` -> `check`, `confirmation`, `restoration`,
  `sanitize`; `answer` -> `reporting` and the stage packages; `request` -> `answer`, `reporting` and
  the stage packages; `service` -> `request`, `answer`, `reporting`; `startup` -> all. A new module goes into the package of its stage; a new
  import must not add an edge against these arrows.
- Personal proxy service (story v2.1.0 task 9a, `src/jarvis/personal_proxy/service/proxy_service.py`
  and `request/request_pipeline.py`): composes the stages over injected callables and ports, with no
  `app.py`, `Orchestrator` or Journal dependency. A router sends every item either to the
  pending confirmation exchange or to a bounded FIFO; one worker runs one request at a time,
  so the locality seam (EXTERNAL only around the external stream) is never overlapped. The
  payload holds only the fixed system prompt (in Voice mode the default prompt plus the fixed
  voice paragraph, story v2.1.1) and the sanitized text (the one exception is
  a forced request, task 10d: the verbatim typed text with an empty mapping), and the
  stream gets the exact object the gate allowed. Every failure posts a content-free notice and sends
  nothing; dry run skips the question, posts the full state and stops. The restored answer
  is shown and spoken sentence by sentence verbatim, with speech control tags stripped (Voice
  mode cleans the spoken text first, story v2.1.1 task 4). The
  application wiring is task 9b.
- Application wiring (story v2.1.0 task 9b, `RunMode.PERSONAL_PROXY`, `src/jarvis/app.py`,
  `personal_proxy/startup/proxy_assembly.py`, `service/proxy_runtime.py`, `startup/launch.py`): with
  `--personal-proxy` the only consumer of utterances is the proxy (the `Orchestrator`
  turn path, the clipboard and screenshot inputs and the debug utterance recorder are not
  subscribed; `McpHost` is never enabled) and dock text is rerouted into it as typed text.
  The controls of the main model (thinking, MCP, solo session, tools,
  context reset, fork, transcript, annotation and consolidation generation,
  replay) are refused, with a visible warning in the events panel; the speech switch,
  dock text and the response mode stay (story v2.1.1 task 3: the response mode was
  refused here before). Hotkeys bound: shutdown, interrupt (a pending question means "no",
  otherwise the request is cancelled), microphone sleep and the response-mode toggle
  (`[hotkeys].response_mode_toggle`). The proxy follows the live response mode: `ProxyHost`
  carries a plain getter (the string value of `app.response_mode`, so the proxy imports
  no application module), the request pipeline reads it once at the start of each request
  and latches it for that request (a change during a request affects only the next one),
  and the latched mode is stored in the `response_mode` metadata of the request's
  `proxy_answer` Journal event. Mode behavior (story v2.1.1): Text sends `DEFAULT_SYSTEM_PROMPT`
  and speaks every sentence as received (byte-identical to v2.1.0). Voice (task 4) sends
  `VOICE_SYSTEM_PROMPT` (the default prompt plus one fixed paragraph of Jarvis's own, on the same
  paragraph, no user data, no digit runs or address words; the gate passes it) and speaks each
  sentence after `strip_speech_control_tags` and `clean_for_speech` (`answer/speech_preparation.py`),
  while the chat shows the sentence as received. `clean_for_speech` removes Markdown and converts
  Roman numerals in unambiguous contexts ("XX век"), and expands abbreviations: `тыс.`/`млн`/`млрд`/
  `трлн` and `°C` after a number (count form by the number), `г.`/`гг.` after a year ("2002 года",
  "1941-1945 годов": the case is not inferred, and digits are still read by the Silero adapter
  as cardinals, so "2002-го" is not produced), and `т.е.`/`т.д.`/`т.п.`; other abbreviations are
  left alone. Text+Voice (task 5) sends the default prompt and shows
  the sentences as they arrive, but speaks nothing until the whole answer is restored: the
  microphone is paused, and the answer (sentences joined by a space) goes to the local check
  backend (`answer/spoken_derivative.py`, the `[generation.spoken_derivative].prompt` contract as
  the system message, the answer as the user message, that profile's options, the
  `[personal_proxy].spoken_pass_timeout_seconds` timeout, default 30). The reply is cleaned like
  Voice and spoken sentence by sentence. A failed, timed-out, length-cut or empty pass (or no
  render stage) speaks the cleaned canvas sentences instead; a failed stream skips the pass; an
  interrupt speaks nothing. The answer is closed (journaled) after the pass: the `proxy_answer`
  text stays the canvas and the spoken version is `metadata["spoken_derivative"]` (written only
  when the pass produced one; it also feeds the derivative locator index and replay, as for
  the main Jarvis). The pass runs in the check model's context (`check_num_ctx`), so a very
  long answer can exceed it and fall back. Measured (owner's live run, 2026-10-27, one typed
  request in Text+Voice, the external model a local Ollama stand-in, times from the service log
  and checked by hand): sanitize about 1.1 s, external answer about 40.8 s, local spoken pass
  about 11.1 s (limit 30 s, no fallback), 53.2 s from Send to the answer written to the Journal;
  the pause between the last shown sentence and the start of speech is the pass plus the first
  sentence's synthesis (the start of speech is not in the log). One run, one answer length. The voice contract and the cleanup are a
  request to a model and a best-effort guarantee, not a full one. Start order: checks (topics
  file, public names file (an explicit file that is missing or unusable stops the start with
  the failure kind `public_names_file`; a missing default file is an empty list), key variable, endpoint rule, Ollama and the check model, Whisper dependencies and
  weights, Silero), warm-up of the check model at its own context, then the service and the
  bus subscription; a failed check keeps the window open with a reason that names only the
  kind of failure, and starts nothing. Stop order: unsubscribe, interrupt and close the
  service (the microphone is given back, the speaker stopped), close the second HTTP client
  (read timeout at least 120 s) used for the local check and restoration calls. Blocks reach
  the window as transient `proxy_block` state deltas, dropped while Hidden; the window itself holds them
  only transiently (the Journal copy is task 10, below). Review round 1: `--personal-proxy` with `--debug` is refused in
  `parse_args` and in `run()` (debug would record the transcript, mapping and answer through
  the check model's exchange). The main model is not warmed in this mode, so `WarmupCompleted`
  is not published; the proxy reports itself ready with its own event, the orb state and a
  backend chip "check model ready", the top bar names `[personal_proxy].model`, and a failed
  start plays no "listening" cue. Dock text before or after a failed start is refused as
  `unavailable` with the failure reason (not "busy"); the dock was disabled in this mode in task 9b (task 10 made it
  usable once the session exists, see below), and an attachment upload is refused with
  `attachments_unavailable`. Hiding the window declines a pending question (the exchange ends
  as CANCELLED; `PersonalProxyService.cancel_pending_question`). A failing proxy stop is
  logged by error type only and does not skip the rest of the shutdown. Consolidation execution
  is only refused in this mode; it reaches no model. Not in this task: the launcher offering the mode, orb states
  for a request in progress.
- **Journal and Status Console surfaces (task v2.1.0-10, 2026-10-22).** The exchange is
  persisted by a tee over the chat sink (`personal_proxy/reporting/journal_writer.py`; the service
  stays journal-free). Four Journal sources (`journal/proxy_exchange.py`): `proxy_heard`
  (user, the heard text whole, the recording and `raw_transcript` in the same event),
  `proxy_sent` (system, the sanitized request that went out), `proxy_answer` (assistant,
  one event per answer, the restored text as shown, written when the last sentence has
  arrived and not when its speech ends, `incomplete` when the answer was cut short) and `proxy_notice` (system, content-free). Sibling provenance kinds
  `PROXY_REQUEST` (heard, sent), `PROXY_ANSWER` and `PROXY_NOTICE`: MODEL_SEARCH and
  JOURNAL_UI only, never AUTO_RETRIEVAL, and all four sources are excluded from fork
  seeds (counted). `_ExternalSessionProbe` treats a session with a proxy event as external,
  so its annotations are `EXTERNAL_ANNOTATION`. A dry run writes nothing, and the mapping
  and the raw (placeholder) external answer are never written anywhere. Notices store the
  kind and enum, int or finding positions only; a refusal is stored as its kind (the
  model's reason is free text and is dropped). The heard text is stored whole, also for a
  request the user declined or that timed out, because the user's own words are theirs to
  keep. The writer persists while the window is Hidden (only the transient display is
  dropped). A persistence failure never changes the request and logs the exception type
  only. Two persistence-only blocks (`RequestSourceBlock`, `AnswerCompleteBlock`) carry the
  recording and the end of an answer to the writer; the chat sink does not draw them.
  The answer is read by its own task (`answer/answer_presenter.py`): each sentence is shown
  as it arrives and queued for speech, so showing and the Journal write never wait for the
  voice; an interruption cuts the speech, not the text already shown.
  `[personal_proxy].dry_run` defaults to true, so by default the Journal stays empty. The
  Status Console state key `proxy_status` holds the dry-run indicator and the last block
  reason (kind and positions, never a value). Placeholder session title: "Personal proxy
  session <start time>".
  Proxy session UX (story v2.1.0 task 10b): proxy sessions and the four proxy message kinds
  carry one marker, an outline icon (arrow out of a box, `proxy_out` in `app.js`) plus an
  amber left edge (amber = data goes out); the two signals are independent. "New context" is
  allowed in `PERSONAL_PROXY` and starts a new proxy session, never a new context of the
  main model: `App` wires it (`_new_context_handler_for`) to
  `PersonalProxyRuntime.start_new_session()`, which is refused (HTTP 409 `busy`) unless the
  service is idle (no request in flight, no question pending), and otherwise runs the
  writer's `start_new_session()`: a held answer is closed as incomplete in the old session,
  the held request source is dropped, and `JournalRecorder.end_session()` makes the next
  event open a new session lazily (no empty session, no provenance event). The Status
  Console has one dark theme only.
  Request input (story v2.1.0 task 10c): the Journal dock is the only place to type a
  request in `PERSONAL_PROXY`; the Status "Personal proxy" panel is a read-only ribbon of
  blocks. The dock is active when the selected session is the live one (the server's
  `active_session_id`) or when no live session exists (start, dry run, after "New context"),
  and inactive with a note when an older session is selected while a live one exists; a
  typed request goes through the same `/api/journal/input` route to the proxy, never to
  the main model, and attachments stay refused. After an accepted "New context" the feed
  shows an empty "new session" state with nothing selected until the first request
  (voice or typed) creates and selects the session. The "sent" block (Status ribbon, and the
  Journal feed for `proxy_sent` records) folds a system prompt equal to
  `DEFAULT_SYSTEM_PROMPT` or `VOICE_SYSTEM_PROMPT` behind an expandable label; the server decides
  (`system_is_default` in the block payload, `proxy_sent` view in the feed payload, both
  from `personal_proxy/reporting/sent_view.py`) so the page keeps no copy of the prompt; a different
  prompt is shown in full; the stored record is unchanged.
  The `/force` command (story v2.1.0 task 10d, `personal_proxy/request/request_commands.py`,
  `verbatim_result.py`): a typed request whose first token is `/force` or `/f` (lowercase,
  ends at whitespace) is sent once, as typed, without the local model stages: no
  transcript check, no sanitize pass (so no topics refusal and no false refusal by the
  model), no confirmation question. The payload is `build_outbound_payload(
  DEFAULT_SYSTEM_PROMPT, text)` with an empty mapping, and the deterministic gate runs as
  for any request (`GateContext` with the topics text); a block posts the usual
  content-free notice, and dry run still stops before the send. Privacy trade-off, the
  owner's explicit decision (2026-10-24): the gate still finds structured identifiers, but
  the model that finds names and other personal text is skipped, so such text in a forced
  request goes out. The command is parsed in `RequestIntake` for typed items only: a
  spoken request is never forced, a typed answer to a pending question is an answer (the
  router takes it before the pipeline), and the command does not switch any mode, so the
  next request is normal. A token that is a slash and letters but not a known command
  (`/forse`, `/FORCE`, `/help`) posts the fixed notice `unknown_command`, and `/force` with
  no text posts `empty_command`; neither sends nor persists anything but the notice. Any
  other leading slash (a path, a lone slash) is an ordinary request. The command table
  (`COMMAND_TABLE`, name -> `Command`) is where a further command is added. Visibility:
  `SentBlock.forced` and `DryRunBlock.forced` (block payload key `forced`), the stored
  `proxy_sent` record gets `metadata.forced = true` (the key is absent otherwise), and the
  Status ribbon and the Journal feed show "FORCED: sent without the local checks"; the heard
  record is stored as for any typed request. The Journal's provenance and exclusions are
  unchanged. The dock shows a help line in the proxy mode. The forced text appears only in
  the chat and the Journal, never in logs, exceptions or `repr`.

  Session metadata and rename (story v2.1.0 task 10f, `journal/session_metadata.py`,
  `JournalStore.rename_session`, `PUT /api/journal/sessions/{id}/title`). A session
  directory may hold `session.json` next to `events.jsonl`: a UTF-8 JSON object
  `{"version": 1, "title": "..."}`. It is the place for user-owned facts about a session
  (the owner expects a project id, paths and URLs later). Extension rule: a new fact is a
  new optional key; a reader ignores a key it does not know and a rewrite keeps every
  unknown key and the stored `version` (so a newer file is never downgraded); a missing
  file, a missing key, malformed JSON or an invalid stored value mean "no such metadata"
  and never raise. The event log is never touched by a rename (a test compares its
  bytes). Writes go to `session.json.tmp` and `os.replace`, under one lock shared with
  session delete and with metadata reads (on Windows a reader blocks `os.replace`), a replace
  blocked by an outside reader is retried a few times, and an `OSError` that remains is HTTP 503
  `rename_failed`, and only for a session that has events (an unknown id is `not_found`
  and creates nothing). Deleting a session removes its directory, and so the file;
  fork, consolidation and the search projections neither read nor copy it. Title rules,
  enforced on the server (`normalize_session_title`): text only, trimmed, at most 80
  characters (counted after trimming), no control characters (Unicode category Cc) and no
  U+2028/U+2029, no lone surrogates (Cs), and at least one visible character (a title of only
  invisible format characters such as U+200B is `title_invalid`; a ZWJ inside an emoji
  sequence is fine); a blank title resets (the key is dropped). Saving a title equal to the
  stored one, or resetting a session that has no title, writes nothing. A non-UTF-8 request
  body is 400. A longer or invalid title is
  refused, not cut: HTTP 400 `{"status": "rejected", "reason": "title_too_long" |
  "title_invalid"}`; `not_found` is 404 and an unavailable Journal is 503
  `journal_unavailable`. The route is the control action `journal_rename_session`
  (allowed in every run mode), refused as `hidden` while Hidden, and any session can be
  renamed including the live one; the client disables the entry while Hidden
  (`_isHiddenActive()`; no run mode refuses it, so the refused-action marking does not apply)
  and shows a hidden-specific message on `hidden`. The user title wins everywhere: the sessions payload
  carries `title` = the user title and `has_user_title: true`, `title_kind` stays the
  automatic kind (so the proxy marker stays), and the page shows a user title verbatim; the editor opens empty for a session without
  a user title and shows the automatic name only as a one-line placeholder; an
  empty title restores the automatic one. The Journal search matches event text only, as
  before (a title is not searched); search results show the session's current title. The
  title is user text kept local: it is never read into the main model's context, never in
  a proxy record or request, and no log line carries it. Manual check:
  `manual/session-rename-handoff.md`.

Honest limits: the corpora are 44 and 30 recordings of invented identities,
one speaker and two Silero voices; thresholds were taken from the first corpus.

## Architecture v2.1.0 (personal proxy)

The settled design of `--personal-proxy` (story v2.1.0, tasks 1-12). The detailed records
of each stage (measurements, review rounds, owner decisions) are the bullets of "v2.1.0
speech recognition and confidence spikes" above; this section is the map.

**What it is.** A run mode (`RunMode.PERSONAL_PROXY`, flag `--personal-proxy`, requires
`--status-console`, excludes `--mcp-mode` and `--debug`) in which a spoken or typed request
is cleaned locally and only the cleaned text goes to one external OpenAI-compatible model;
the answer comes back with the removed details restored locally and is shown and spoken in
Text+Voice. Audio, images, history, memory, tools and Jarvis's own dialog never leave. Off by
default and not persistent; with the flag absent the runtime is byte-identical to v2.0.

**Pipeline, in order** (one request at a time, every failure sends nothing):

1. Speech-to-text: Whisper large-v3-turbo (optional `requirements-stt.txt`, weights fetched
   once by `setup_stt_model.py`), behind a speech-presence guard.
2. Transcript check: a local Gemma sample and judge against the recording give a checked
   transcript and a doubt list.
3. Confirmation exchange, only with a doubt: the whole heard text is shown, the doubts are
   spoken, and only a clear "yes" (spoken or typed) continues.
4. Sanitize pass: the local model replaces identifying details with placeholders, or refuses
   (a topics-file match, or a direct identifier); a malformed reply is a failure, retried
   once locally.
5. Outbound gate: deterministic detectors, the placeholder mapping check and the topics
   check on the exact payload; the payload is built in one place and holds only the fixed
   system prompt and the sanitized text.
6. External client: the only code that talks to the provider; the key is read from the named
   environment variable per call, https or loopback only, no redirect, no retry, no logging.
7. Restoration: sentences with placeholders go through the local model and a template
   check, with plain substitution as the fallback; the result is presented sentence by
   sentence.

Dry run (`[personal_proxy].dry_run`, default true) runs everything up to the gate, shows the
state and sends nothing. `/force` (typed only) sends one message without the local model
stages; the gate still runs. The package layout is described above (task 11a).

**Journal.** The exchange is persisted with its own provenance (`PROXY_REQUEST`,
`PROXY_ANSWER`, `PROXY_NOTICE`): searchable and shown, never automatic retrieval, never a
fork seed; the mapping and the raw external answer are never written. A session carries an
optional user title in `session.json` (task 10f).

**Honest limits** (the measured numbers are in the spike records above):

- The corpora are 44 and 30 recordings of invented identities, one speaker and two Silero
  voices; thresholds came from the first corpus. The sanitize pass leaked 5.2% of the
  recognisable labeled spans in spike 11; the outbound gate catches structured identifiers
  (cards, IBANs, e-mails, keys) but not names or addresses in free text.
- The doubt trigger asked on 13 of 60 labeled recordings and covered 7 of 8 real errors,
  naming the wrong fragment on 3 of 8.
- The false-refusal rate of the sanitize model was 23.5% in spike 11; task 10e added one
  local retry and a `/force` hint. The live rate after 10e is measured by the release handoff
  (`manual/personal-proxy-release-handoff.md`) and is not recorded here until the owner
  reports it.
- The sanitize prompt was extended on 2026-10-25 by a numbering rule and one worked example
  (`EXAMPLE_REPLY` in `sanitize/sanitize_prompts.py`), because the live model answered a
  lone person with `<PERSON>` and the strict parser rejected it twice. Both rates above were
  measured on the earlier text. On the new text the owner measured the false refusals on
  2026-10-25, without a topics file: 80 of 80 trials sent in both arms (retry on and off),
  the retry never fired, and 5 of 5 replies to the request that had failed were accepted.
  Not measured on the new text: the false refusals with a topics file, and the leak rate
  (handoff part 9.1 only re-scores the recorded output of the earlier text). Also not
  measured: the false refusals and the kept-name rate with a non-empty public names file
  (task 12a); that measurement is pending the human run of handoff parts 10 and 9.3.
- A forced request skips the model that finds names and personal text; that is the owner's
  explicit trade-off (2026-10-24).
- The external provider sees the cleaned text; Jarvis cannot make the cleaned text anonymous
  when the context itself identifies the user.
- Hardware-dependent behavior (microphone, speakers, GPU, the live provider) is verified only
  by the human-run handoffs, never by CI.

## Planning decision: external consultation export (2026-11-16)

The owner placed further personal-proxy development on hold, including the
public-names extension (task v2.1.0-12a). Delivered v2.1.0/v2.1.1 behavior remains
available; no runtime architecture or measured fact is reversed by this hold.

The next exploration is a local context-menu action on a message/question or a
whole dialog: prepare text for external consultation without shortening it,
retain the derivative in the same local conversation context, let the user
review and transfer it manually to a model of their choice, and optionally
bring its answer back into that conversation. The human decides when external
help is needed; Jarvis does not detect uncertainty or send the export itself.
Applying the returned answer to private original context is a hypothesis to
measure, not an established model capability. Summarization is deferred.

Planning lives in `story-external-consultation-export.md` and
`spike-external-consultation-export.md`. Persistence of local correspondences,
provenance, revision links, and context-budget behavior remain design questions;
the planning decision does not silently change the proxy's no-persisted-mapping
contract. Privacy reduction is not an anonymity guarantee.

The owner explicitly authorized agent-run scripts, including live local-model
calls, for this feature's PoC on 2026-11-16. The exception is scoped to that
spike, using synthetic fixtures and the existing local endpoint. It does not
authorize external-provider calls or change the hardware/CI verification policy
for other work. This planning change runs no experiments.

## Experiment: consultation-export preparation (2026-11-17)

Consultation-export PoC preparation result, 2026-11-17:
`consultation-export-v1-results.md` records 27 local calls on configured
`gemma4:12b-it-q8_0` / Ollama 0.40.16. Selected turns and required propositions
were preserved in nine synthetic scenarios; median request time was 5.99 s.
The frozen preparation gate failed: two unflagged identifying-description
residuals and three private-namesake disclosures. A generated mapping could
claim replacements absent from the export. Financial/date review policy remains
unresolved. No application-of-returned-answer calls ran, so the functionality
gain and benefit of local correspondence remain unmeasured. This is a measured
candidate result, not an anonymity guarantee or a runtime architecture change.
The spike awaits owner review; personal-proxy development remains on hold.

## Current roadmap

The active roadmap is `tasks/roadmap-v1.9-v2.0.md`. It supersedes the old
post-v1.0 list and the completed v1.5.1-through-v1.8.0 planning arc as the
place for forward planning.

Current direction:

1. v1.9.0 response modes: Text-only, Voice-only, and Text + voice.
2. v1.9.1 provenance-aware indexing/search: derived text surfaces must say
   what they are and what they are based on; spoken derivatives may become
   locator-only search material without becoming model memory.
3. v1.9.x prompt experiments for the Text + voice first-pass canvas contract.
4. v2.0 MCP voice guide - delivered (story-v2.0, tasks v2.0-1 through
   v2.0-8, 2026-10-03): `--mcp-mode` serves a localhost-only,
   token-authenticated streamable-HTTP MCP server; an external client passes
   a long answer as the canvas and Jarvis speaks a derivative over it. No
   user input into the model in this mode; never concurrent with a normal
   instance; journal search, memory, and annotations preserved. Runtime
   locality unchanged.
5. v2.1.1 proxy speech modes - delivered (story-v2.1.1, tasks 1-6, 2026-10-27): the proxy follows
   the response mode (Text, Voice, Text+voice); see the proxy notes of "Architecture" above.
   v2.1.0 personal proxy - delivered (story-v2.1.0, tasks 1-12, 2026-10-25):
   `--personal-proxy` cleans a spoken or typed request locally and sends only the
   cleaned text to one external model (see "Architecture v2.1.0"). Off by default;
   the runtime without the flag is unchanged.
   Further personal-proxy development is on hold (owner, 2026-11-16), including
   task 12a. The active, unversioned exploration is external consultation export
   in the same local dialog, with manual transfer and optional answer return;
   see the planning decision above. Spike first, no production work yet.
6. v2.2 "canvas-guided voice" (renumbered from v2.1): explore interleaved visible
   canvas plus spoken guide protocols, if a spike proves tag stability, latency
   benefit, factual preservation, and recovery behavior.
7. v3.0 functional self-model (idle-time reflection), deferred from v2.0.

Parked, unversioned: file operations (edit, delete to the Recycle Bin) and
execution tools - too dangerous for the concept in their current form; they
need a safety-model rethink before any version (roadmap, "Parked").

Floating candidates from the old list remain possible future work, but are no
longer the active roadmap spine: emotion2vec+ prosody, backend/prefix-cache
latency research, region-highlighted capture, real echo cancellation, and model
retuning research.

## Day-0 artifacts

- `manual/day0_checks.py` — verification script (fidelity / intonation / ocr / vram),
  keep in repo; rerun after any backend, model, or driver change.
