# Component Design: WaitingIndicator
- **Status:** Implemented
- **Classification:** Outbound Adapter
- **Source:** [`src/teddy_executor/adapters/outbound/console_waiting_indicator.py`](/src/teddy_executor/adapters/outbound/console_waiting_indicator.py)

## Purpose
Owns the single transient stderr line drawn while a model generates a plan. It opens a rich live region, renders one spinner frame per refresh, erases the region on completion, and brackets a durable write with an erase-then-redraw so a message never lands in the region's row. A slow generation looks alive while the settled output stays byte-identical.

## Consumers
- [`ConsoleInteractorAdapter`](./console_interactor.md): Forwards `begin_waiting`, `end_waiting`, and the `display_message` bracket to it, so the waiting surface has one implementation. The composition root registers `IWaitingIndicator` as the process-global singleton and injects it into each transient interactor, so the wait the planner opens and the erase the session funnel performs reach the same region even when the adapters are distinct instances.

## Dependencies
- **`rich.console.Console`**: The injected console whose `is_terminal` gates every render.
- **`rich.live.Live`** (bound by `create_indicator`): The transient region hosting the animation.
- **`atexit`** (adapted by `AtexitExitHooks`, bound by `create_indicator`): The exit-hook registry that erases a region abandoned by a killed daemon worker. It is reached through an adapter because `atexit.register` returns the callable it receives and accepts forwarded arguments, so the module is not structurally assignable to `IExitHooks`.
- **`presentation_stream`** (``Tee``, imported): Unwraps a `Tee`-mirrored stream to the terminal behind it, so the transient line draws on the terminal while the durable banner, telemetry, and retry notices keep reaching `history.log`.
- **`time.monotonic`** (bound by `create_indicator`): The elapsed clock, injected as `Callable[[], float]` so a test drives the field deterministically instead of waiting on wall time.

## Class Invariants
- `terminal_gate`: The gate reads the injected console's `is_terminal`, so without an attached terminal no region is ever created, because `Live.stop()` renders and a stray line would corrupt redirected logs and CI transcripts.
- `presentation_surface`: The region is built on `presentation_console(self._console)`, the console over the terminal behind a `Tee` mirror, so its animation frames never reach `history.log`. An unmirrored console is passed through unchanged, so a run without a `Tee` stays byte-identical.
- `single_region`: At most one region is open; `begin` while a region is open replaces the label without stacking a second region.
- `never_raise`: Every operation reports a rendering failure through `logger.warning` and returns, because the wait is a display detail: `begin_waiting` runs outside the planning `try`, `end_waiting` runs inside a `finally`, and `suspend` runs on the durable-write path.
- `hook_per_wait`: The exit hook is registered when a region opens and removed before it stops, whether the stop comes from `end`, from `suspend`, or from the exit hook itself, so an abandoned region still restores the cursor and a repeated `end` stays silent.
- `write_bracket`: `suspend` claims and stops the open region and releases its hook, and `resume` redraws it from the stored label and the untouched anchor, so one wait spans a durable write. Both are no-ops with no open region, so a message written outside a wait stays byte-identical.
- `suspended_end`: `begin` and `end` both clear the suspended flag — `begin` so a new wait supersedes an interrupted one, and `end` so a wait closed while suspended leaves nothing for a later `resume` to reopen.
- `own_line_only`: The region redraws nothing but its own transient line, so the waiting banner, the telemetry block, and the plan summary are never rewritten.
- `frame_counter`: Successive refreshes advance an internal frame counter for the glyph alone, so the animation is deterministic in tests; only the elapsed field reads the injected clock.
- `elapsed_field`: The anchor is set once, on the open path beside the frame reset, so the nested `begin` a retry makes replaces the label without restarting the elapsed count. The field floors to whole seconds and renders every unit from the highest nonzero, so it grows at each boundary instead of narrowing mid-wait.
- `teardown_claim`: Teardown is reachable from the worker's `finally` and from the thread that receives a quit, so `_claim_live` transfers ownership inside one per-instance lock and returns `None` when nothing is open. The lock is released before `stop`, because a worker frozen inside a terminal write while holding it would hang the exit hook at shutdown.

## Inbound Ports
None — this is an outbound (driven) adapter.

## Outbound Ports
- **`IWaitingIndicator`**: The waiting surface implemented by this adapter and consumed by `ConsoleInteractorAdapter`.
- **`ILiveRegion`**: The narrow slice of a rich `Live` region the indicator drives (`start` / `stop`).
- **`IExitHooks`**: The exit-hook registry shape (`register` / `unregister`). `AtexitExitHooks` adapts the `atexit` module to it; the module itself is not structurally assignable, because its `register` returns the callable and accepts forwarded arguments.

## Data Contracts
- **`LiveFactory`**: `Callable[[Console, Callable[[], Text]], ILiveRegion]` — builds the region for one wait.
- **`SPINNER_FRAMES`**: The braille glyphs advanced one per refresh.
- **`SPINNER_REFRESH_PER_SECOND`**: The region's refresh rate.
- **`SECONDS_PER_MINUTE` / `SECONDS_PER_HOUR`**: The unit boundaries `format_elapsed` divides by.
- **`Monotonic`**: `Callable[[], float]` — the injected clock the elapsed field reads.
- **Transient line**: `{glyph} ({elapsed}) {message}` styled cyan, returned by the callable the region re-invokes. `elapsed` reads `45s`, `1m0s`, or `1h3m29s`.

## Operations

### `begin(message) -> None`
- **Preconditions:** `message` is a short presentation hint; a region may already be open.
- **Postconditions:** On a terminal console, clears any suspended flag, then opens a transient region beneath the telemetry on the console derived by `presentation_console`, or replaces the label of the open one. The elapsed anchor is set here and only here, so the nested call a retry makes leaves the count running. A rendering failure is logged and leaves neither a region nor an exit hook behind.
- **Exceptions:** None — a display failure never propagates into the turn.

### `suspend() -> None`
- **Preconditions:** None; calling it with no open region is a silent no-op.
- **Postconditions:** Releases the open region through `_release`, then records the wait as suspended so `resume` redraws it. The elapsed anchor is untouched, because one wait spans the write. A no-region call leaves the suspended flag unset, so a later `resume` cannot open a region that never existed.
- **Exceptions:** None — it runs on the durable-write path, so a broken terminal is logged and never aborts the message.

### `resume() -> None`
- **Preconditions:** None; a call after `end` or `begin` has cleared the flag and does nothing.
- **Postconditions:** When a `suspend` is outstanding, clears the flag and redraws the region through `_open_region`, from the stored label and the original anchor, so the elapsed field keeps growing across the write.
- **Exceptions:** None — a display failure is logged and leaves neither a region nor an exit hook behind.

### `end() -> None`
- **Preconditions:** None; calling it with no open region is a silent no-op.
- **Postconditions:** Clears the suspended flag, then releases the open region through `_teardown` → `_release` (claim, unregister the exit hook, stop). A failing stop strands nothing, and a second call finds the claim empty and does nothing.
- **Exceptions:** None — teardown runs inside a `finally` and must not corrupt the error that ended the wait.

### `create_live(console, get_renderable, live_class) -> LiveRegionT`
- **Preconditions:** `live_class` is a region class supplied by the caller — rich's `Live` in production, a recording double in tests.
- **Postconditions:** Returns an instance of exactly the class it was handed, so a caller that passes a concrete class keeps that type and can observe the region's own lifecycle. The region is transient with `redirect_stdout=False` and `redirect_stderr=False`, because rich enables redirection unconditionally in `start()` and a worker thread would otherwise swap the process-global streams.

### `create_indicator(console) -> WaitingIndicator`
- **Preconditions:** `console` is the stderr console the adapter renders through.
- **Postconditions:** Returns the production indicator, binding `_production_live_factory` (rich's `Live`), `AtexitExitHooks` (`atexit`), and `time.monotonic`, so no concrete default enters the indicator's constructor.

### `presentation_console(console) -> Console`
- **Preconditions:** `console` is any rich console.
- **Postconditions:** Returns the console the transient line draws on. When `console.file` is a `Tee` mirror, the helper unwraps it through `presentation_stream` and returns a new unsized `Console` over that terminal whose width and height follow the live terminal on every refresh; otherwise it returns `console` itself, so the unmirrored path stays the very object the interactor owns.
- **Exceptions:** None.

### `format_elapsed(seconds) -> str`
- **Preconditions:** `seconds` is a non-negative duration, normally the difference between the injected clock and the anchor.
- **Postconditions:** Returns `Ns` below a minute, `NmNs` below an hour, and `NhNmNs` above it, flooring to whole seconds, padding nothing, and rendering every unit from the highest nonzero, so the field never narrows as the wait grows.
- **Exceptions:** None.

### `_claim_live() -> ILiveRegion | None`
- **Preconditions:** None.
- **Postconditions:** Returns the open region exactly once across threads, and `None` thereafter. The lock covers the read-and-clear only, so a `stop` that blocks cannot hold it.
- **Exceptions:** None.

### `_release() -> ILiveRegion | None`
- **Preconditions:** None.
- **Postconditions:** Claims the open region through `_claim_live`, unregisters its exit hook, and stops it, returning the released region so a caller can tell an erase from a no-op. `_teardown` (the exit hook) and `suspend` both delegate here, so the release order has one implementation.
- **Exceptions:** None — a failing stop is logged and the released region is still returned.

### `_open_region() -> None`
- **Preconditions:** The terminal gate passed, and `begin` or `resume` has already set the label and the anchor.
- **Postconditions:** Builds one region through the injected factory on `presentation_console`, registers the exit hook, and starts it. A failure rolls the region and the hook back and logs the error.
- **Exceptions:** None.
