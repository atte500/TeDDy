# Bug: Waiting Indicator Label, Interrupt Teardown, and Log Pollution
- **Status:** Resolved
- **Milestone:** [04-tui-ux-enhancements](../milestones/04-tui-ux-enhancements.md)
- **Vertical Slice:** [04-02-waiting-feedback](../slices/04-02-waiting-feedback.md)
- **Specs:** [interactive-session-workflow](../specs/interactive-session-workflow.md)

## Symptoms

Three distinct symptoms surround the transient waiting indicator drawn while a plan is generated.

**1. The same label is printed twice.** During a model call the terminal shows
`⠼ Waiting for Pathfinder to respond...` on the transient line, and the identical wording is printed by the
waiting banner one line above it, so the persona is named twice within three lines while the second copy
repaints ten times a second. Reported expectation: a neutral label such as `⠼ Awaiting response...`, and
possibly richer per-attempt status plus an elapsed-time counter. Resolved direction, recorded under Solution:
the banner states the turn and the session only, and the transient line keeps the persona with an
parenthesised elapsed prefix such as `(1m30s)`. Every mode already states the persona once at startup (`Agent: <persona>`), so no
surface repeats it and no mode loses it.

**2. The transient line survives an interrupt.** Pressing `q` (or Ctrl+C) during a model call prints
`⠼ Waiting for Pathfinder to respond...Interrupted by user (q). To continue the session, use teddy resume.`
— the notice is appended to the spinner line instead of starting on a clean line. Reported expectation: the
transient line is erased before the interrupt notice is printed, exactly as on a completed call.

**3. Spinner frames are written into `history.log`.** The session audit log contains the redraw byte stream
of the live region, which is meant to be terminal-only presentation.

**Minimal reproduction**

1. Run `teddy start` in a terminal with a configured model and a workspace where plan generation takes
   longer than the interrupt latency.
2. Observe symptom 1 on the transient line during `[01] … | Waiting for <Agent> to respond...`.
3. Press `q` while the spinner is animating and observe symptom 2 in the printed notice.
4. Inspect `.teddy/sessions/<session>/history.log` and observe symptom 3.

## Context & Scope

### Regressing Delta

The feature arrived with slice [04-02-waiting-feedback](../slices/04-02-waiting-feedback.md), and three
separate decisions inside it regressed here — none of them a typo:

- `core/services/planning_service.py`: one `waiting_label(agent_name)` renders both the durable banner
  (line 62) and the transient line (line 229), so the persona is named twice within three lines.
- `adapters/outbound/console_waiting_indicator.py`: the region is built on the interactor's console exactly
  as injected, and that console resolves `sys.stderr` at write time, which `Tee` has already wrapped.
- `core/services/planning_service.py` with `core/utils/interruptible_call.py`: the erase was placed in the
  worker-side `finally` while the interrupt is delivered to the main thread.

### Environmental Triggers

Symptoms 1–3 all require an attached terminal: both `begin` and `end` return immediately when the injected
`console.is_terminal` is falsy. Symptom 2 expressly requires a human interrupt (`q` via the quit-key listener,
or SIGINT) during a live region.

Measured: with no terminal attached, rich's `Live` renders (six renders in a 0.5 s draw) but writes **zero
bytes** to the stream and to the log, so a piped run emits no frames even when the gate is bypassed.

### Ruled Out

- `console_waiting_indicator.py` as the source of the wording: the line is rendered as
  `f"{glyph} {message}"` from the caller-supplied label, so the module supplies no vocabulary of its own.
- `Live`'s redirection flags as the cause of the log pollution: both are `False`, so rich never swaps the
  process streams; the frames travel through the `Console`'s late-resolved file instead.
- `Console` theme fidelity as a constraint on the drawing surface: rich exposes no public theme accessor
  (`public theme property: False`), and `inline_code_theme()` overrides only `markdown.code`, so the
  transient line's named `cyan` style is unaffected by which console draws it.
- The worker-side `finally` as an unreliable erase: it does run and does erase on every completion, retry,
  and completion error. It is unreachable only from a quit.
- The terminal gate as what keeps CI transcripts clean: rich already suppresses a region without a terminal
  (`render_calls=6`, `redirected_lines=0`, `log_lines=0`). The gate is defensive — it stops the indicator from
  attempting an animation nothing can erase — rather than the guard protecting the log.
- `Plan.is_terminal` and `SessionOrchestrator`'s use of `is_terminal` as related signals: they describe a
  session in a terminal state, never an attached TTY, so the discriminator this fix adds must be named for the
  wait.
- A neutral transient label as the delivered direction: it was my proposal and it was rejected in favour of
  removing the banner's copy, so the transient line keeps the persona.
- A `draws_waiting_indicator()` predicate on the interactor port as necessary: it existed for exactly one cell —
  a non-terminal, non-pipeline run that would keep the banner's wording while other modes dropped it — and that
  cell dissolves once the wording goes away everywhere, because the startup identity block names the persona in
  every mode.

## Diagnostic Analysis

### Causal Model

`WaitingIndicator` owns one rich `Live` region built with `transient=True`, `redirect_stdout=False`, and
`redirect_stderr=False`. `begin(message)` stores the label, builds the region via the injected factory,
registers an `atexit` teardown, and starts it; `_render` advances a frame counter and returns
`Text(f"{glyph} {message}")`. Erasure is reachable through two paths only: `end()` — called from a `finally`
around the planning retry loop — and the registered `atexit` hook, both funnelling into `_teardown`, which
unregisters the hook and calls `live.stop()`.

Because the label arrives as an opaque string, its wording is decided entirely by the caller, and the two
`redirect_*` flags mean every byte the region emits goes to the `Console`'s own file — the same file that
decides `is_terminal`.

That file resolves late. `ConsoleInteractorAdapter` builds `Console(theme=..., stderr=True)` without an
explicit `file`, so rich's `Console.file` reads `sys.stderr` at write time, and `Tee.__enter__` has replaced
`sys.stderr` with a `_TeeWriter` for the whole turn. Every refresh therefore reaches `history.log` with its
ANSI stripped and its frames intact, independently of the region's own redirection flags.

Two threads own the open region and only one of them can be interrupted. `run_interruptible` runs the
generation body on the `interruptible-call` daemon worker while the main thread polls the future in 50 ms
slices, so `begin_waiting` and `end_waiting` execute on the worker. `raise_interrupt` delivers SIGINT to the
**main** thread (pthread on POSIX, CRT raise on Windows), where the guard's WAITING branch turns it into a
`KeyboardInterrupt` that unwinds the polling loop. The worker's `finally` — the only erase path reachable
inside the wait — therefore never runs: the region stays live, the cursor stays parked on the spinner line,
and the boundary's `format_interrupt_notice` write lands on top of it. The erase belongs to the thread that
receives the interrupt, immediately around `run_interruptible`.

The drawing surface closes the third symptom. Rich resolves `Console.file` at write time, so a console built
before the tee still writes through it; building the region on the terminal *behind* the mirror keeps the
animation terminal-only, while the banner, the telemetry, and the retry notices keep reaching the log because
they draw on the injected console unchanged.

That surface is also the only place a human sees the wait live, which is why the wording belongs on it. `Live`
writes nothing at all without a terminal, so the transient line can only ever carry the wording for a reader who
is watching. Every other mode reads `Agent: <persona>` and `Model: <model>` instead, printed once at startup by
`_echo_config_success` on both entry points, with no gate of its own and no reference to `pipeline`. The persona
is therefore stated once per run, on whichever surface that run can actually display, and the per-turn banner
has nothing left to restate.

### Discrepancies

- [x] The transient line repeats the banner's wording (Resolved: the indicator carries no vocabulary of its
  own; both surfaces render the same `waiting_label(agent_name)`, so the persona is painted twice within three
  lines. The duplication is removed at its source: the banner states only the turn and session, and the
  transient line carries the persona behind a parenthesised elapsed prefix such as `(1m30s)`. The persona is stated once per run by the
  startup identity block, which every mode prints. Richer per-attempt status stays deferred, because a
  non-streaming completion reports no progress events.)
- [x] An interrupt leaves the transient line on screen, so the interrupt notice is appended to it (Resolved:
  the wait is bracketed inside the function that runs on the `interruptible-call` daemon worker, while
  `raise_interrupt` delivers SIGINT to the polling main thread, so the worker's `finally` never runs.)
- [x] The live region's redraw byte stream reaches `history.log` (Resolved: the console the region draws on
  resolves `sys.stderr` at write time, and `Tee` replaced it with a mirroring writer for the whole turn.)

### Investigation History

1. Read `adapters/outbound/console_waiting_indicator.py` to locate the wording, teardown, and stream sinks;
   observed that the module renders `{glyph} {message}`, that erasure is only reachable through `end()` or the
   `atexit` hook, and that the region is created with both redirections disabled. Conclusion: the wording
   defect has its single source in the caller, the interrupt defect lies on the teardown path rather than in
   the rendering, and the log-pollution defect depends on which stream the `Console` resolves to.
2. Cross-checked the delivered slice record to confirm the caller's label; observed that a module-level
   `waiting_label(agent_name)` returns `Waiting for {agent} to respond...` and is rendered by both the waiting
   banner and the transient line. Conclusion: wording is single-sourced, so symptom 1 is one edit at that
   helper — but it also changes the banner's bytes, which acceptance tests pin.
3. Traced the log-pollution path through `console_interactor.py` and `core/utils/io.py`; observed that the
   interactor builds `Console(theme=..., stderr=True)` with no explicit `file`, that rich therefore resolves
   `Console.file` to `sys.stderr` at write time, and that `session_lifecycle_manager.py:694` (with
   `session_orchestrator.py:276` as the second, guarded install site) wraps both process streams in `_Tee`
   for the turn. Conclusion: symptom 3 is explained as a composition of a late-resolved stream and a
   turn-wide tee, not as a defect in the indicator's rendering.
4. Inspected the planning bracket and the interrupt path; observed that `_perform_generation_with_retry` is
   reached through a lambda passed to `run_interruptible`, that the quit key invokes `raise_interrupt`, and
   that `raise_interrupt` pthread-kills the **main** thread so the guard's WAITING branch raises
   `KeyboardInterrupt` there. Conclusion: whether an interrupt can reach the `finally` that calls
   `end_waiting` depends entirely on which thread executes the generation body, so that must be verified
   before the cause of symptom 2 is asserted.
5. Probed the thread split with `01-interrupt-teardown-mre.py`, wiring the real guard, the real
   `run_interruptible`, and the real indicator over a recording region; observed the control row erasing
   (`stop_calls=1`) while the interrupted row reported `stop_calls=0`, `region=live`, and a still-running
   `interruptible-call` worker. Conclusion: symptom 2 is thread ownership, and the erase must move to the
   thread that receives the interrupt.
6. Probed the log sink with `02-tee-sink-mre.py` over a real `Tee` and rich's real `Live`. The first run
   failed on the probe's own stream lifetime (`Tee.__exit__` closes the log file) and was repaired to
   snapshot inside the mirror; it then observed `terminal_frames=True log_frames=True` for the production
   console and `terminal_frames=True log_frames=False` for a console built on the terminal behind the
   mirror. Conclusion: symptom 3 is a late-resolved stream meeting a turn-wide tee, not the region's
   rendering.
7. Built `replica_console_waiting_indicator.py` and `replica_planning_generation_seam.py` and proved both
   fixes without touching `src/`; `03-presentation-console-fix-mre.py` reproduced and proved the drawing
   surface with the durable telemetry line still captured, and `04-interrupt-erase-fix-mre.py` reproduced
   and proved the erase with `stop_calls=1`, `region=erased`, and a control row still erasing exactly once.
   Conclusion: both fixes are empirically verified, including the idempotence of the worker's late `finally`.
8. Inspected rich's `Console` surface and `inline_code_theme()`; observed no public theme accessor, no
   `cyan` override, and that the transient line renders a `Text` with the named `cyan` style. Conclusion:
   the derived console is style-equivalent, so dropping the theme is harmless rather than a compromise.
9. Read `planning_service.py` in full; observed that `agent_name` reaches `_perform_generation_with_retry`
   only through `waiting_label` and that `_run_planning_phase` merely forwards it, and that `generate_plan`
   holds the single `run_interruptible(...)` call the erase must wrap. Conclusion: the label split orphans
   the parameter in both helpers and the interrupt fix has exactly one mounting point.
10. Grepped tests and docs for the pinned wording; observed `EXPECTED_LABEL` derived from it in the waiting
    suite, the acceptance telemetry test pinning the durable banner, the two casing tests mentioning it only
    in docstrings, and no match anywhere under `docs/architecture`, `docs/project/specs`, or
    `docs/project/milestones`. Conclusion: the migration list is three test files plus four documentation
    pages, and no specification state needs revising.
11. Grepped every terminal-state signal and read the interactor port; observed that `IUserInteractor` exposes
    no terminal predicate, that `ISystemEnvironment.isatty()` reports stdin (so a stdin-TTY run with a
    redirected stderr would drop the banner's wording while nothing animates), and that
    `ConsoleInteractorAdapter.display_message` already branches on `self._console.is_terminal`. Conclusion: the
    banner/transient discriminator must be an additive display-only predicate on the interactor port,
    defaulting to "draws nothing" so every existing double and every piped run keeps today's banner.
12. Probed what a piped run receives if the gate were removed, with `05-nonterminal-live-output.py`. The first
    two runs exited 0 having done nothing — the module defined `main()` without an `if __name__ == "__main__"`
    guard, so the earlier hypothesis that the report had been swallowed by the swapped streams was wrong and is
    retracted. The repaired run observed `console.is_terminal=False`, `render_calls=6`, `redirected_lines=0`,
    `log_lines=0`, and `carriage_return_in_log=False`. Conclusion: rich suppresses a live region without a
    terminal, so the gate is defensive rather than corrective, and the banner is the only surface a piped run
    can read.
13. Read `planning_service.py` again to place the flipped split; observed that the banner is composed and
    emitted inside `generate_plan` with `agent_name` in scope, and that `begin_waiting` is one line inside
    `_perform_generation_with_retry`. Conclusion: the flip costs one conditional inside the existing banner
    f-string and keeps `waiting_label`, `agent_name`, and `EXPECTED_LABEL` alive — which supersedes entry 9's
    orphaning conclusion — while the interrupt fix keeps its single mounting point.
14. Traced `pipeline` and `require_approval` from the CLI into the services; observed that `pipeline` reaches
    only the execution path (`run_plan_use_case`, `execution_orchestrator`, `action_executor`) and that neither
    caller of `generate_plan` (`SessionPlanner`, `SessionReplanner`) receives it. Conclusion: any rule that
    treats `-p` differently from a piped non-pipeline run cannot live inside the planning layer without an
    inbound-port change.
15. Read the startup identity block; observed `_echo_config_success` composing `Agent: <persona>` and
    `Model: <model>` with no gate of its own, called unconditionally from `start` (line 842) and from `resume`
    through `_sync_and_display_session_meta` (line 1500). Conclusion: no pipeline-or-terminal condition
    surrounds the echo, so the persona is named in every mode, `-p` included.
16. Read the startup-banner suite and the resume path; observed that `_echo_config_success` appends `Agent:`
    only under `if agent:`, that resume passes `agent or meta.get("agent_name")`, and that `session_service`
    writes `agent_name` at session creation and carries it into every later turn's meta with a `"pf"` fallback.
    Conclusion: a real `teddy resume` always resolves a persona, closing the resume half of the premise.
17. Measured the blast radius of the banner wording; observed one assertion
    (`test_ai_telemetry.py:217`), one comment (`e.g. [01] ... | Waiting for ...`) beside an assertion that
    checks only `"[01]"`, and every other occurrence pinning the transient label. Conclusion: dropping the
    banner's copy costs one test edit, and no test asserts the suffix bytes.
18. Reconsidered the discriminator against those facts; observed that the `draws_waiting_indicator()` predicate
    served exactly one cell — a non-terminal non-pipeline run — and that the cell exists only if some mode keeps
    the suffix. Conclusion: with the wording removed everywhere, the predicate, its adapter override, and any
    `pipeline` threading all become unnecessary, collapsing the change to one banner term plus the two
    replica-proven behavioural fixes.

19. Settled the elapsed field with the user instead of inferring it; observed that the requested form
    (`⠇ (3s) Waiting for Pathfinder to respond...`, scaling to `1m30s` and `1h3m29s`) prescribes no padding
    and every unit rendered. Conclusion: the field is a display-only helper inside the indicator, so the core
    keeps passing the bare `waiting_label(agent_name)` and `EXPECTED_LABEL` does not move, and the no-padding
    rule is what keeps the field from narrowing as time passes.

## Solution

### Root Cause

Three independent causes, each verified by probe or by reading; none of them is a typo.

**The same label is rendered twice.** `waiting_label(agent_name)` returns
`Waiting for {agent} to respond...` from one source, and both the turn banner (line 62) and the transient line
(line 229) render it, so the persona is painted twice within three lines and the second copy repaints ten
times a second. The indicator invents no vocabulary of its own. The fix removes the duplication at its source
instead of paraphrasing it: the banner states the turn and the session only, and the transient line — the one
surface a human watches live — keeps the persona behind a parenthesised elapsed prefix such as `(3s)`. Nothing is lost by dropping
the banner's copy, because `_echo_config_success` prints `Agent: <persona>` and `Model: <model>` once at
startup in every mode: it carries no gate of its own, both entry points call it unconditionally, and `pipeline`
never reaches the planning layer at all. The persona is therefore stated exactly once per run, on whichever
surface that run can actually display.

**The interrupt is delivered to a different thread than the one holding the wait.** `begin_waiting` and
`end_waiting` bracket the retry loop inside `_perform_generation_with_retry`, which `run_interruptible`
executes on the `interruptible-call` daemon worker. `raise_interrupt` delivers SIGINT to the main thread, so
`KeyboardInterrupt` unwinds the polling loop and never reaches the worker's `finally`. The region stays live
and the boundary notice prints onto the spinner line.

**The turn-wide tee captures a stream the console resolves late.** The interactor's
`Console(theme=..., stderr=True)` declares no explicit `file`, so rich reads `sys.stderr` at write time and
`Tee.__enter__` has already replaced it with a mirroring `_TeeWriter`. Every refresh reaches `history.log`
with ANSI stripped and frames intact.
**Fix state: delivered by slice [`00-57`](../slices/adhoc/waiting-indicator-teardown.md), which landed
the two behavioural fixes, the banner contraction, and the elapsed field in `src/`.**
The drawing-surface fix was verified in
[`replica_console_waiting_indicator.py`](../../../spikes/debug/waiting-indicator/replica_console_waiting_indicator.py)
and the interrupt fix in
[`replica_planning_generation_seam.py`](../../../spikes/debug/waiting-indicator/replica_planning_generation_seam.py),
driven by
[`03-presentation-console-fix-mre.py`](../../../spikes/debug/waiting-indicator/03-presentation-console-fix-mre.py)
and [`04-interrupt-erase-fix-mre.py`](../../../spikes/debug/waiting-indicator/04-interrupt-erase-fix-mre.py),
with the original symptoms pinned by
[`01-interrupt-teardown-mre.py`](../../../spikes/debug/waiting-indicator/01-interrupt-teardown-mre.py) and
[`02-tee-sink-mre.py`](../../../spikes/debug/waiting-indicator/02-tee-sink-mre.py), and the non-terminal
measurement taken by
[`05-nonterminal-live-output.py`](../../../spikes/debug/waiting-indicator/05-nonterminal-live-output.py).

The banner edit and the elapsed suffix are display-only and are specified rather than replicated: the banner
edit is one term removed from an existing f-string, the suffix is one injected clock plus a formatted suffix,
and both are pinned by the suites named below. The whole change touches three production modules plus their
tests, which exceeds the one-production-file-and-its-test bound for direct resolution, so implementation
went to the Developer.

### Affected Components

**Production**

- `core/utils/io.py`: add `presentation_stream(stream)` beside `Tee` — the terminal behind a `_TeeWriter`, and
  the stream itself otherwise — so no caller imports the private `_TeeWriter`. Unit cases: a mirrored stream
  unwraps, a plain stream passes through.
- `adapters/outbound/console_waiting_indicator.py`: four changes. Derive the drawing console in `begin()` from
  `presentation_stream(self._console.file)`, returning the injected console untouched when nothing mirrors it,
  so every existing case and the unmirrored path stay byte-identical; the terminal gate keeps reading the
  injected console. Take the elapsed clock as a fourth constructor dependency (the
  `InterruptGuard(monotonic=...)` shape), anchored at `begin()` and never reset by a retry. Render the elapsed
  field as a parenthesised prefix ahead of the label — `⠼ (3s) Waiting for Pathfinder to respond...` — through
  one pure helper: floor to whole seconds, then `Ns` below a minute, `NmNs` below an hour, and `NhNmNs` above
  it, with no space, no zero-padding, every unit from the highest nonzero rendered, no day unit, and `(0s)`
  from the first frame. Those choices keep the field from narrowing as time passes (`59s` to `1m0s` grows one
  character, `59m59s` to `1h0m0s` holds width), so the label never jumps left mid-wait. Guard the
  check-then-clear of `_live` with one lock, so `end()` on the interrupting thread cannot race the worker's
  late `finally` into a double stop.
- `core/services/planning_service.py`: two edits. The banner drops `| {waiting_label(agent_name)}`
  unconditionally, leaving `[02] hows`, because every mode already states the persona once at startup. And
  `end_waiting()` moves onto the thread that catches `KeyboardInterrupt` around the single `run_interruptible`
  call in `generate_plan`, re-raising unchanged. `waiting_label`, `agent_name`,
  `_perform_generation_with_retry`, and `_run_planning_phase` are untouched, so `EXPECTED_LABEL` and the
  parameter both stay alive.
- `core/ports/outbound/user_interactor.py`: **unchanged.** The `draws_waiting_indicator()` predicate was
  designed for the case where a non-terminal non-pipeline run kept the banner's wording while other modes
  dropped it; with the wording removed everywhere that case does not exist, so no port operation, no adapter
  override, and no composition-root wiring are needed. `adapters/outbound/console_interactor.py` is unchanged
  for the same reason.

**Tests**

- `tests/suites/unit/core/services/test_planning_service_waiting.py`: `EXPECTED_LABEL` and the two existing
  cases stay as they are. Add the two interrupt cases (an interrupt erases exactly once and re-raises; a
  completed wait still erases once) and one banner case asserting the turn header carries no waiting label.
- `tests/suites/unit/adapters/outbound/test_console_waiting_indicator.py`: a mirrored stream yields a drawing
  console over the terminal behind the mirror while an unmirrored console is returned unchanged. The elapsed
  field is driven by an injected clock, with four format cases (sub-minute `45 -> (45s)`, exact minute
  `60 -> (1m0s)`, exact hour `3600 -> (1h0m0s)`, mixed `3809 -> (1h3m29s)`) plus one case proving the field
  opens at `(0s)`.
- `tests/suites/integration/adapters/outbound/test_console_waiting_indicator_live.py`: expectations stand,
  since its console has no mirror; one real-`Tee` case asserting the log holds no frames is worth adding.
- `tests/suites/acceptance/test_ai_telemetry.py:217` re-points from the removed banner wording to the startup
  identity line, which is what a non-TTY run states about the persona now. It is the only assertion of that
  wording in the suite.
- `tests/suites/unit/core/ports/outbound/test_user_interactor_contract.py` does not move: no new operation.

**Documentation**

- `adapters/outbound/console_waiting_indicator.md`: the derived drawing surface, the elapsed clock, the
  teardown lock, and the invariant that the transient line is the one surface bypassing the mirror.
- `core/utils/io.md`: the unwrap.
- `core/services/planning_service.md`: the banner contraction and the interrupt-thread erase.
- `docs/architecture/ARCHITECTURE.md`: the Waiting Indicator entry and the elapsed-clock constant under the
  existing presentation-frames exception to Centralized Configuration.
- Slice `04-02` is a delivered record and stays untouched; this file records the deliberate divergence from its
  single-sourced-label invariant.

**Recorded risks**

- The teardown race: `_teardown` clears `_live` before `stop()`, so one stop is the expected outcome, but the
  check-then-clear is not atomic across threads once `end()` can also run on the interrupting thread.
- No mode loses the statement about who is answering: every entry point prints `Agent: <persona>` once at
  startup, and only an animated terminal additionally shows it live. A piped run's transcript therefore states
  the persona at startup and not per turn — which also leaves a terminal run's `history.log` with the turn
  header, the telemetry, and the retry notices but no waiting line, because the transient line bypasses the
  mirror.
- Deferred, outside this fix: richer per-attempt provider status. LiteLLM's non-streaming completion exposes
  no progress events, and switching to streaming would reshape the recorded-cost and token-telemetry path this
  service already depends on.
