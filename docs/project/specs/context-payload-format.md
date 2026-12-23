# Spec: Context Payload Format

## Overview

This document specifies the format for the `input.md` file, which serves as the complete context payload provided to an AI agent at the beginning of a planning phase. The `teddy context` command is responsible for generating this file.

The core principle is the **separation of concerns**:
-   **`report.md`** is a factual, historical log of *what happened* in the previous turn.
-   **`input.md`** is the complete, forward-looking worldview for the AI, detailing *the current state of the world* for the upcoming turn.

## Guiding Principles

-   **Markdown-First:** The payload is a valid Markdown document, ensuring it is both human-readable and easily parsable by an LLM.
-   **Structured & Scannable:** The payload uses clear Markdown headings to delineate sections, allowing an AI to easily locate specific pieces of information.
-   **Explicit Sourcing:** The origin of every resource in the context is explicitly stated to avoid ambiguity.
-   **Single Source of Truth:** This payload represents the complete "worldview" for the AI for a given turn.
-   **Byte-Stable Prefix:** The sections are ordered so the session's stable documents and its accumulated history sit ahead of everything that changes between turns. Two consecutive payloads then share a byte-identical prefix, which a provider serves from its prompt cache instead of reprocessing.

## Technical Specifications

The payload is a single Markdown document with the following top-level sections, in this order.

```markdown
# Project Context

## System Information
...

## Session Resources (Session Mode only)
...

## Session History (Session Mode only)
...

## Git Status
...

## Project Structure
...

## Resource Contents
...

## Runtime
...
```

The order is load-bearing. A provider's prefix cache serves only the leading bytes that match an earlier request, so the first difference between two consecutive payloads decides how much of the payload is free. The session's own documents come first, then its history, which grows by appending; the sections that change every turn follow, and `## Runtime` closes the document because it holds the values that always change.

Session-mode sections (`## Session Resources` and `## Session History`) render only when a session root is in scope. A session-agnostic `teddy context` export carries neither and keeps a single `## Resource Contents` section for every resource, the shape the CHOP workflow expects: a `.teddy/sessions/` path supplied to an export is a resource there, never history.

### Measured Basis for the Order

The order above was measured rather than assumed, over consecutive `input.md` pairs of real sessions. Only payloads carrying this layout count: an older payload keeps the per-turn clock rows in its header, which caps every order at the same ~96-byte prefix and makes the comparison meaningless.

-   **Population:** the order comparisons come from the pre-change layout: 40 consecutive pairs across 3 sessions, 11.6 MB of payload, mean payload 289 KB, split as a 39-pair order run and a 40-pair attribution run, one turn of drift because a new turn entered the corpus between runs. The break attribution was re-measured on the shipped layout over 5 sessions of 2026-11-25, 71 pairs, payloads between 60 KB and 110 KB, and every bullet below that names a break mechanism comes from that corpus. The metric counts bytes while providers cache in token blocks, and it tracks the provider's own accounting rather than standing in for it: 65.5% byte share against 61.2% reported cache hits over 30 turns, 75.3% against 76.7% over 9.
-   **Where the prefix ends on the pre-change layout:** in 29 pairs the shared prefix ran to the end of `## Session History`, in 10 it died inside that section because retention front-truncated it, in 1 inside `## Session Resources` because a listed document was edited, and never later. The cached set is therefore exactly `## Session Resources` plus `## Session History` — 60.4% of a mean payload by weight, 67.2% at the median, 27.6% at the tenth percentile.
-   **Where it ends on the shipped layout:** `## Session Resources` breaks the prefix far more often than the pre-change corpus suggested, in 12 of 71 pairs against 1 of 40. The cause is a mutable working document admitted to the session manifest, not an incidental edit: one 30-pair session lost 11 pairs to a slice document and a config-schema document being edited while they were being worked on, and that session would have scored 83.6% instead of 65.5% had those documents stayed byte-identical. The counterfactual assumes zero edits, so it is an upper bound and never a forecast.
-   **History breaks have three kinds:** retention front truncation advances the oldest retained turn, so everything from that header onward is forfeited; mid-section removal deselects a turn from the middle of the section, so only the turns ahead of it stay cached; and the first pair of every session breaks benignly, simply because the session's first turn appears. Retention is the only kind the retention settings control.
-   **Mid-section removal is the most common break, and two mechanisms now cause it:** across 89 assemblies carrying the shipped layout, 14 payload pairs lost a turn from the middle, against 12 pairs whose `## Session Resources` changed and 2 that truncated the front. Counting turns rather than pairs, those removals total 31: 12 came from a report that says `Validation Failed`, 10 from the token budget, 7 from a non-green plan, and 2 from retention. The plan-status share is historical: that heuristic dropped a turn whose status line was not `ON-TRACK 🟢`, and `OFF-TRACK 🟡` means the turn missed its expectation while gathering usable insight, so it deleted productive reasoning. Removing it converts those 7 holes into retained turns while leaving the other 24 untouched, which is why only validation and budget removal remain live. Validation pruning drops a turn whose plan the parser rejected, so it carries no executed work. The budget drops selected `resources.context` entries until their total fits `auto_pruning.resources_context_threshold`; turn records live in `history.context` and are bounded only by `auto_pruning.max_history_retention`, so how much history survives never depends on how large a file a turn happened to read.
-   **A deeper retained history is not a caching win:** grading `max_history_retention` against `retention_batch` on the 30-pair session scores the measured 10/5 at 64.2% against 65.5% measured, a per-turn cadence at the same ceiling at 49.4%, and every higher-scoring cell retains strictly less history, either by pruning down to a single turn when the batch equals the ceiling or by never firing the prune inside the sampled window. Batching is worth roughly 15 percentage points against per-turn pruning; depth beyond that trades context for cache rather than gaining either.
-   **Shrinking a volatile section inflates this figure without caching anything:** the share is a ratio against total payload size, so trimming `## Resource Contents`, the project tree, or the runtime tail raises the percentage while leaving every cached byte where it was. Such a reduction is a context-cost decision, never a cache improvement.
-   **Post-history order is cosmetic:** permuting `## Git Status`, `## Project Structure`, and `## Resource Contents` in any way yields byte-identical served shares, because all three sit behind the point where the prefix has already ended. Their order is a readability decision, not a caching one.
-   **History must precede the volatile sections:** moving `## Session History` behind them scores 46.9% against 60.8% and loses on 25 of 39 pairs. Hoisting a section that changes between turns ahead of an append-only one can only tie (the section matched, so the prefix reached history anyway) or lose (it changed, so everything behind it is forfeited). It wins only on the turns where retention truncated the history, which is the minority case behind the 27.6% floor.
-   **History is the more cacheable growing section:** its own shared prefix averages 84 KB against 41 KB for `## Resource Contents`, and is larger in 25 of 33 comparable pairs.
-   **Ordering never changes what is pruned:** `_apply_global_budget` ranks only `Resources`-scope candidates by token count, and retention counts distinct turn ids in `History` scope, so a resource's rendered position inside a section has no bearing on whether it survives.
-   **No ordering remedy for the largest section:** `## Resource Contents` contributes no cached bytes, but its size follows from the turn-scoped working set and the `read.max_lines` / `plan.max_lines` caps. Only giving the agent less content reduces it, which is a quality tradeoff rather than a format change.

---

### System Information

A simple key-value list of the environment details that stay constant for the whole session, giving the AI awareness of its operating environment without disturbing the byte-stable prefix.

-   **Rows, in order:** `CWD`, `OS`, `Shell`.
-   **Example:**
    ```markdown
    ## System Information
    - **CWD:** /Users/developer/projects/TeDDy
    - **OS:** Darwin 25.2.0
    - **Shell:** /bin/zsh
    ```

### Session Resources

In session mode, the files the session holds across turns render here, directly behind the header. These are the payload's most rewarding cacheable bytes: they usually change little between turns, so a provider serves them from cache instead of reprocessing them.

A file qualifies when it is listed in a scope other than `Resources` and is not part of this session's own history.

-   **Ordering:** Files render in the order the manifest reader returns them, which is alphabetical: both manifest write sites and the session repository collapse every path set with `sorted()`, so the roster is a sorted list rather than a chosen one. Declaration order in `.teddy/init.context` therefore never reaches the payload, and the manifest's order is not a knob today.
-   **Preserved turns stay in the history sequence:** a turn that answers with a `## Message`, or whose report carries `## User Request`, has its `plan.md` and `report.md` admitted to `session.context` instead of `history.context`. It still renders under `## Session History` at its chronological slot, never here, because a session's own history always renders there. What preservation buys is immunity from every turn-scoped heuristic, so each admitted pair anchors its position for the rest of the session: the earliest turns keep rendering at the head of the sequence, out of reach of retention front truncation, while the unpreserved turns around them fall away.
-   **Stability-ranked order loses:** ranking documents by how often they changed and rendering the most stable first scores 57.3% against 65.5% on a 30-pair session, and volatile-first ties at 65.1%, because a rank recomputed per payload flips the order between turns and a flip forfeits the prefix it was meant to protect. A fixed alphabetical order beats every forward-looking ranking measured so far.
-   **Precedence:** A path listed in more than one scope renders once, under its winning scope (`Session` over `History`, either over `Resources`), so the payload never carries the same content twice.
-   **Own history stays out:** A session-scoped path that is this session's own history renders under `## Session History` instead, because that section pins chronological order and its `### Initial Request` / `### Turn N` headers.
-   **Omission:** The section is omitted entirely when no file qualifies, when the session context holds only history, or when no session root is in scope. An empty heading is indistinguishable from an omitted one, so it is never rendered.
-   **Format:** Each file is preceded by a horizontal rule and a header line, and its content is enclosed in a dynamic fence, exactly as in `## Resource Contents`.
-   **Example:**
    `````markdown
    ## Session Resources

    ---
    ### [docs/project/PROJECT.md](/docs/project/PROJECT.md)
    ````markdown
    # Project Dashboard: TeDDy
    ... (full file content) ...
    ````
    `````

### Session History

In Stateful (Interactive) Session Mode, the stateful conversation history files (e.g. `initial_request.md`, turn plans, and execution reports under `.teddy/sessions/`) are completely isolated and filtered out of standard `## Resource Contents`.

Instead, they are appended in chronological order under a dedicated `## Session History` section using clean, human-readable turn headers (e.g. `### Initial Request`, `### Turn 1: Plan`, `### Turn 1: Report`) with all raw directory paths stripped out to keep the prompt concise and structured.

The section follows `## Session Resources`, so both stable parts of the session sit directly behind the header and form one growing cached prefix. Only the session's own root belongs here: a file read from another session is a resource, not our history.

-   **Communicating turns:** a turn that answered with a `## Message` instead of an action plan writes the same `plan.md` and `report.md`, so its content renders here as `### Turn N: Plan` / `### Turn N: Report`, never under `## Session Resources`.

-   **Example:**
    `````markdown
    ## Session History

    ### Initial Request
    ````markdown
    Implement user login module.
    ````

    ### Turn 1: Plan
    ````markdown
    We will create the login route in `src/auth.py`.
    ````

    ### Turn 1: Report
    ````markdown
    Successfully created auth module and passed unit tests.
    ````
    `````

### Git Status

A concise, deterministic view of the working tree (`git status --porcelain -b`). The first line carries the branch name, its upstream, and ahead/behind counts. Each following line uses the two-column porcelain format, where the first column reports the index state and the second column reports the worktree state.

The body sits inside a fenced block. The porcelain header starts with `##`, so without the fence it would render as a sibling heading to the Git Status section. The fence also preserves the significant leading column of worktree-only changes.

The porcelain form ignores user color and prefix configuration, so the payload stays stable across developer environments. A clean repository yields only the branch header. When the directory is not a Git repository, the section stays empty.

-   **Example:**
    ````markdown
    ## Git Status
    ```
    ## feature/auth...origin/feature/auth [ahead 1]
    M  docs/project/PROJECT.md
     M src/teddy_executor/core/services/context_service.py
    ?? tests/test_new_feature.py
    ```
    ````

-   **Clean example:**
    ````markdown
    ## Git Status
    ```
    ## main...origin/main
    ```
    ````

### Project Structure

A textual representation of the repository's file tree, using simple indentation. This gives the AI a high-level map of the project. The tree generation respects two files:
-   `.gitignore`: The standard git ignore file.
-   `.teddyignore`: A TeDDy-specific file that takes priority and can be used to include files that are excluded in `.gitignore`.

The tree honors two limits. `context.max_depth` bounds nesting, and `context.max_children` bounds visible entries per subdirectory. A directory at or beyond the depth limit, or holding more visible entries than the `max_children` cap, renders one notice `[X folders, Y files]` instead of its children. Its descendant sections are omitted, because names without their parent folder cannot be mapped. The counts cover visible immediate children only, after ignore rules. A depth of zero collapses the section to one notice for the project root and lists no child entry.

An unreadable directory renders `[unreadable]`, because a failed scan must not present a count. A directory with no visible child renders no section, because an empty directory is not an omission. The project root listing is exempt from the `max_children` cap, because it is the only place where a top-level file is named. The depth limit still applies first, so a depth of zero withholds the root.

The notices carry no explanation, so the section states both limits once in an italic subtitle placed between the heading and the fence.

-   **Example:**
    `````markdown
    ## Project Structure
    *Tree capped at depth 3 and 20 entries per subdirectory: truncated directories show entry counts only.*
    ```
    README.md
    docs
    prompts
    pyproject.toml
    src

    ./docs:
    specs

    ./docs/specs:
    context-payload-format.md
    core-philosophy.md

    ./prompts:
    architect.md

    ./src:
    teddy_executor

    ./src/teddy_executor:
    main.py

    ./src/teddy_executor/core:
    [2 folders, 0 files]

    ./tests/suites/acceptance:
    [0 folders, 82 files]
    ```
    `````

### Resource Contents

The content of every resource (file or URL) that is neither hoisted into `## Session Resources` nor part of `## Session History`. A text resource renders verbatim; a PDF resource renders as its extracted text layer; an image resource renders as its one-line reference.

In session mode this is the `resources.context` working set: the files the current turn pulled in. A session-agnostic `teddy context` export has no session sections, so every resource renders here.

-   **Format:** Each resource's content is preceded by a horizontal rule and a header line identifying it.
-   **PDF Resources:** A local path ending in `.pdf`, matched case-insensitively with any query string or fragment ignored, is read as bytes and embedded as the text layer extracted through `IPdfExtractor`, capped by `read.max_lines`. A missing file renders the same `--- FILE NOT FOUND ---` marker as a text resource; an extraction failure fails the assembly with a `PdfExtractionError` naming the path.
-   **Image Resources:** A local path ending in `.png`, `.jpg`, `.jpeg`, `.webp`, or a single-frame `.gif`, matched case-insensitively with any query string or fragment ignored, is embedded as a one-line reference naming its media type, dimensions, byte size, and digest, and its bytes travel as an attachment in the same per-resource pass, so payload order and attachment order cannot disagree. A missing file renders an `--- IMAGE NOT FOUND ---` marker shaped like the text-resource marker. The token guard charges a family-aware estimate keyed on the image's pixel dimensions and the effective model — OpenAI tiles at 85 plus 170 per 512px tile after clamping the short side to 768 and the long side to 2000, Anthropic one token per 28×28 patch after its aspect-preserving resize, DeepSeek area-linear over a 544²-to-1300² clamp, Gemini 258 flat up to 384² and 768px tiles beyond, and the most expensive known family for a model string matching none — and that estimate is a pre-flight guard, not the bill; the provider decides whether the image is accepted, and the recorded cost comes from its own usage report. Where the configured model rejects images, the entry renders an `--- IMAGE NOT SHOWN: model '<model>' cannot inspect images ---` line instead and the turn continues without the bytes.
-   **Remote Image Resources:** A URL whose fetched bytes match a supported image signature is embedded as the same one-line reference naming its sniffed media type, dimensions, byte size, and digest, labeled by the URL, and its bytes travel as an attachment in the same per-resource pass. The format is decided by the bytes rather than the URL, because a remote image's path may hide its extension. The token guard charges it the same family-aware estimate a local image uses, and the provider decides acceptance exactly as for a local image. Because the fetched bytes are cached, a retained URL renders its image on every later turn without a refetch.
-   **Safety:** Resource contents are enclosed in dynamic code fences (e.g., ```` or ````) that are at least one backtick longer than any existing fence within the content to prevent formatting collisions.
-   **Omission:** The section is omitted when no resource remains for it.
-   **Example:**
    `````markdown
    ## Resource Contents

    ---
    ### [docs/project/specs/core-philosophy.md](/docs/project/specs/core-philosophy.md)
    ````markdown
    # TeDDy CLI: A File-Based Front-End for Agentic Coding
    ... (full file content) ...
    ````
    `````

### Runtime

The payload's final section. It holds exactly the three key-value rows that change on every turn: `Current Date`, `Current Time`, and `Current Turn`.

Keeping them here holds per-turn values out of the byte-stable prefix, and the header above carries only the constant environment facts. The section renders in every mode, including a session-agnostic `teddy context` export, because those values exist regardless of session scope.

-   **Rows, in order:** `Current Date`, `Current Time`, `Current Turn`.
-   **Example:**
    ```markdown
    ## Runtime
    - **Current Date:** 2026-03-26
    - **Current Time:** 16:50:00
    - **Current Turn:** 02
    ```

### Context Manifest Entries

A context manifest — `.teddy/init.context`, a session's `session.context`, and a turn's `history.context` and `resources.context` — is a newline-delimited set of entries. An entry names a resource, and one reserved leading character turns it into a subtraction instead.

-   **Entry shapes:** A local file entry names exactly that path. A directory entry expands into every file beneath it that the ignore rules admit. A `.context` entry expands into the entries that file holds, recursively. A URL entry is itself, and is never probed on disk.
-   **Exclusion:** An entry whose first character is `!` excludes the path that follows it. `!` is the only reserved leading character, so a real path beginning with `!` cannot be written as a positive entry — the same limitation `.teddyignore` already carries.
-   **Subtraction is expansion-based, never a string prefix:** `!docs/a.md` subtracts one file, `!docs` subtracts every file that directory contributes, and `!docs/nested.context` subtracts that manifest's whole contribution. `!docs` therefore never touches `docs-archive/x`, because a directory entry is itself an expansion and one rule covers a file, a directory, and a manifest alike.
-   **One set expression, evaluated in one pass:** the roster is the union of every positive expansion with the excluded expansions removed once. Entry order therefore carries no meaning, a duplicated entry collapses to one, and an exclusion subtracts identically whether it sits before or after the entry it contradicts. An exclusion always wins over a positive entry naming the same path, because only position could distinguish the two and position means nothing across the three scopes that merge into one roster.
-   **Re-inclusion is deleting the exclusion:** appending a positive entry beside an exclusion would need position to decide the outcome. The cost of that rule is one-directional and stated rather than implied: a directory minus one file is written as `docs/` beside `!docs/a.md` and works, while an excluded directory with one file put back cannot be written as `!docs` beside `docs/a.md`, because that positive entry would be inert; it is written as one exclusion per excluded sibling instead.
-   **A manifest is a bundle of entries, not a scope:** an exclusion written inside a nested `.context` subtracts from the whole roster, because the nested file contributes its entries rather than opening a scope of its own.
-   **Comparison happens after normalization:** a Windows-form entry excludes the same file as its POSIX form, and an exclusion naming a path that no longer exists is inert and left in place rather than guessed at. A URL expands to itself, so an exclusion naming one subtracts exactly that URL.

#### Writing a Deselection Back

Deselecting a file in the reviewer is a coverage decision rather than a text edit: the context panel lists the resolved roster, so a file it shows may be named by no entry at all. Exactly three cases exist, and they answer both precedence questions.

-   **Covered but never named:** the covering entry is left byte-identical and one exclusion entry is added, so the entry keeps its meaning and files added beneath it later keep appearing.
-   **Named and nothing else covers it:** the explicit entry is dropped and no exclusion is written, because an exclusion nothing needs is noise and a manifest must not keep an entry stating the opposite of the decision. A directory covering that path added later therefore correctly brings the file back, since the manifest records what was decided and not what might be decided later.
-   **Named and also covered:** the explicit entry is dropped and one exclusion entry is added in the same write, because dropping only the entry would let the covering entry resurrect the file.

An explicit entry is therefore always removed before an exclusion is ever added, and an exclusion is added if and only if a surviving entry would otherwise re-include the path. Coverage is measured over positive entries only, so an existing exclusion is never read as a coverage source and an exclusion the pruner did not decide is written back byte-identical.

-   **No compression:** a directory exclusion is a standing entry that also keeps files added later out, so deselecting every file under `docs/` writes one exclusion per file and leaves the directory entry live. The reviewer emits only per-file exclusions; `!docs` and `!docs/nested.context` are hand-written capabilities of the format.
-   **Write-back shape:** the roster is sorted and de-duplicated, so a rewritten manifest keeps one entry per line with positive entries sorted among themselves and exclusion entries sorted among themselves, placed after every positive entry.
-   **Nested manifests are never rewritten:** a decision about a path a nested `.context` contributed is recorded in the outer manifest, because the nested file can be a tracked artifact the user owns and rewriting it would falsify it.
-   **Idempotence:** applying the same deselection twice leaves the manifest unchanged, because the first application already expressed the decision.
