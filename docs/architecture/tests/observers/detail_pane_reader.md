# Component Design: DetailPaneReader
- **Status:** Implemented
- **Classification:** Test Observer
- **Source:** [`tests/harness/observers/detail_pane_reader.py`](/tests/harness/observers/detail_pane_reader.py)

## Purpose
An "Inverse Adapter" observer that reads a populated parameter pane back into a keyed map, so a reviewer test asserts one named row instead of re-deriving the pane traversal in every module.

## Consumers
- [`test_textual_plan_reviewer_helpers.py`](/tests/suites/unit/adapters/inbound/test_textual_plan_reviewer_helpers.py): Reads the rows `populate_context_detail` appends to a plain list pane.
- [`test_reviewer_app_agent_switch.py`](/tests/suites/unit/adapters/inbound/test_reviewer_app_agent_switch.py): Reads a mounted app's pane to assert the panel after a persona switch.
- [`test_reviewer_app_context_previews.py`](/tests/suites/unit/adapters/inbound/test_reviewer_app_context_previews.py): Reads the rendered pane both as a map and as an ordered key list.

## Dependencies
- **`DetailItem`** (`teddy_executor.adapters.inbound.textual_plan_reviewer_widgets`): The production row widget the reader recognises by type. The reader duck-types it rather than importing a harness twin, so a renamed payload key surfaces as a failing assertion instead of an opaque miss.

## Class Invariants
`None — stateless component.`

## Inbound Ports
None — the observer is called as a plain function.

## Outbound Ports
None — the observer declares no injected dependencies.

## Data Contracts
- **Row map**: `dict[str, Any]` keyed by each row's `key` payload and valued by its `val` payload, in render order.

## Operations

### `read_detail_rows(items) -> dict[str, Any]`
- **Preconditions:** `items` is an iterable of pane children — either a plain list a formatter appended to, or an `app.query(DetailItem)` result, so one signature serves both shapes.
- **Postconditions:** Returns one `{key: val}` entry per `DetailItem` in `items`, preserving render order so `list(...)` states the pane's rows as rendered. An entry that is not a `DetailItem` is skipped, and a later row repeating an earlier key keeps the later value, so a pane holding a placeholder row reads as the keys it actually states.
- **Exceptions:** None.
