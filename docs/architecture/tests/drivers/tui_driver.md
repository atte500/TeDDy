# Component Design: TuiDriver
- **Status:** Implemented
- **Classification:** Test Driver
- **Source:** [`tests/harness/drivers/tui_driver.py`](/tests/harness/drivers/tui_driver.py)

## Purpose
Mounts the real `ReviewerApp` for a test and hands back the two things a reviewer scenario needs: an observation surface over the action tree, and a pilot whose tree holds focus. It exists because `run_test()` closes the app before returning, so no test could read the cursor, focus, or scroll offset while the app was alive.

## Consumers
- `tests/suites/unit/test_tui_driver.py`: Pins the driver's own contract — that each canonical panel shape reaches the mounted tree, and that `interaction()` yields a focused tree.
- `tests/suites/unit/adapters/inbound/test_section_navigation.py`: Walks the tree and resolves section membership over the canonical panel shapes.
- `tests/suites/acceptance/test_tui_section_boundaries.py`: Presses the jump keys to prove the subsection walk and the no-wrap boundary scrolls.
- `tests/suites/acceptance/test_tui_rationale_scrolling.py`: Steps through the tree to prove the right pane swaps to the rationale view.
- `tests/suites/unit/adapters/inbound/test_reviewer_row_width.py`: States the terminal explicitly, so the row budget is asserted at the 120, 80, and 60 columns the pane was measured at instead of at whatever width the mount defaulted to.

## Dependencies
- [`TextualPlanReviewer`](../../adapters/inbound/textual_plan_reviewer.md): The reviewer boundary this driver mounts; its `ReviewerApp` is the widget under test, never a replacement for it.
- [`ActionTree`](../../adapters/inbound/textual_plan_reviewer.md): Queried by the observers and the widget every key press lands on.
- **`spec_mock`** (`tests.harness.setup.mocking`): Builds the spec-bound defaults for `ConsoleToolingHelper` and `ActionDispatcher`, so an omitted seam cannot answer an attribute it does not declare.
- [`ReviewerContextScenarios`](../setup/reviewer_context_scenarios.md): Supplies the `ProjectContext` shape a scenario injects and the plan it drives.

## Class Invariants
- `spec_bound_defaults`: An omitted `console_tooling` or `action_dispatcher` arrives as a `spec_mock` over the real seam type, never as a bare dynamic mock, so signature drift fails loudly instead of returning a silent child mock.
- `one_mount_path`: `run_interaction` delegates to `interaction()`, so key-driven scenarios and observation-driven scenarios share a single way of mounting the app.
- `observation_stays_inside`: The app is unmounted when `interaction()` exits, so every cursor, focus, or scroll assertion runs inside that block.
- `positional_compatibility`: `project_context`, `action_dispatcher`, and the doubled ports were added as keyword-only parameters while `console_tooling` kept its fourth positional slot, so every pre-existing construction site compiles unchanged.
- `one_tree_lookup`: A scenario locates a node through `find_node`, so no test re-implements the preorder walk and a render-order correction lands in one place.
- `stated_terminal_size`: `interaction(size=...)` forwards the tuple to `run_test` only when a scenario states one, because `run_test`'s own default is the tuple `(80, 24)` rather than `None`, so forwarding `None` would be a different request than omitting the keyword. An omitted size therefore mounts byte-for-byte what every pre-existing caller mounted, and a width-dependent scenario states the terminal it drives instead of inheriting whatever Textual defaults to. Both branches are pinned in `tests/suites/unit/test_tui_driver.py`: the default one asserts the mounted `80 × 24`, so a future change to that default fails there rather than inside a pane-width scenario, and the stated one drives width and height distinctly so a swapped forward fails instead of passing on a coincidence.

## Inbound Ports
- **`interaction(size=None)`**: An async context manager yielding a `Pilot` whose `ActionTree` holds focus, mounted on the terminal the scenario states or on Textual's default when it states none.
- **`tree(pilot)`**: Returns the mounted `ActionTree`.
- **`cursor_data(pilot)`**: Returns the payload of the node the cursor sits on, or `None` when no node is under it.
- **`find_node(pilot, matches)`**: Returns the first node in render order whose payload satisfies the predicate.
- **`run_interaction(keys)`**: Mounts the app, presses each key, and returns the app's resulting plan.
- **`set_input(pilot, selector, value)`**: Fills an `Input` on the active screen and submits it.
- **`get_active_view_id(pilot)`**: Returns the `ContentSwitcher`'s current view id.
- **`get_markdown_content(pilot)`**: Returns the mounted `Markdown` widget's text.

## Outbound Ports
None — the driver forwards the ports it is handed (`system_env`, `file_system`, `console_tooling`, `action_dispatcher`) into the app rather than consuming them itself.

## Data Contracts
- **`Plan`** and **`ProjectContext`**: Forwarded to the app under test. Passing `project_context=None` is how a scenario reaches the context-less panel shape.
- **`Pilot`** (`textual.pilot`): The handle every observer and key press takes.

## Operations

### `interaction(size: tuple[int, int] | None = None) -> AsyncIterator[Pilot]`
- **Preconditions:** `size`, when stated, is the `(width, height)` terminal a width-dependent scenario drives, such as `(120, 40)` for the row-budget cases. Omitted, the mount uses `run_test`'s own default terminal.
- **Postconditions:** Yields a pilot for a mounted app whose tree holds focus, and unmounts the app when the block exits. The `size` keyword reaches `run_test` only when supplied, because its default is the tuple `(80, 24)` rather than `None`, so an omitted size is omitted rather than forwarded as a value.

### `run_interaction(keys) -> Optional[Plan]`
- **Preconditions:** `keys` names key combinations the app binds.
- **Postconditions:** Returns the app's plan after every key ran. Navigational keys skip the worker wait; other keys wait for pending workers while the main screen is active, because a modal blocks on its own dismissal.

### `tree(pilot) -> ActionTree` and `cursor_data(pilot) -> Any`
- **Preconditions:** `pilot` came from `interaction()`.
- **Postconditions:** Return the mounted tree and the cursor's payload respectively; `cursor_data` returns `None` when no node sits under the cursor.

### `find_node(pilot, matches) -> Any`
- **Preconditions:** `pilot` came from `interaction()`; `matches` accepts any node payload, including the unhashable `ContextItem` carried by a file row.
- **Postconditions:** Returns the first node in render order whose payload satisfies `matches`, so a caller observes the tree's own traversal order rather than an assumed one.
- **Exceptions:**
  - `AssertionError`: No node in the tree satisfied the predicate; the message names the failed search so a missing row is never mistaken for a `None` payload.

### `set_input(pilot, selector, value) -> None`
- **Preconditions:** The active screen carries an `Input` matching `selector`.
- **Postconditions:** The input holds `value` and its submit ran.
