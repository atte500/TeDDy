# Component Design: Fake Clock
- **Status:** Implemented
- **Classification:** Test Setup
- **Source:** [`tests/harness/setup/fake_clock.py`](/tests/harness/setup/fake_clock.py)

## Purpose
Provides the one scripted monotonic clock the suite advances by hand, so a component that measures a time window can be driven through every branch without sleeping and without depending on wall-clock time. It is the shared double behind the injected `Callable[[], float]` seam that time-windowed components accept instead of importing a clock.

## Consumers
- [`test_interrupt_guard.py`](/tests/suites/unit/core/utils/test_interrupt_guard.py): Advances the clock across the grace window so escalation and window-restart branches are drivable while the guard stays in its EXECUTING phase.
- [`test_fake_clock_harness.py`](/tests/suites/unit/test_fake_clock_harness.py): Pins the double's own reading, scripting surface, injection shape, and backwards-step contract.
- **The completion retry budget's suite**: Advances the same clock across the retry window, so the budget is observed without a real sleep.

## Dependencies
None — a pure in-memory double with no injected collaborators.

## Class Invariants
- `monotonic_reading`: The reading never decreases, so an elapsed-time computation taken from it can never invert.
- `zero_argument_injection`: The instance is passed bare wherever the component declares `Callable[[], float]`, never wrapped in a lambda.

## Inbound Ports
None — a harness helper consumed directly by tests.

## Outbound Ports
None declared.

## Data Contracts
- **`start`** (`float`, default `0.0`): The reading the clock begins at, so a test may begin mid-window instead of always at the origin.
- **`AssertionError`**: Raised by `advance` on a negative step, naming the contract that a monotonic reading never moves backwards.

## Operations

### `__call__() -> float`
- **Postconditions:** Returns the current scripted reading.
- **Exceptions:** None.

### `advance(seconds: float) -> None`
- **Preconditions:** `seconds` is non-negative.
- **Postconditions:** The reading increases by `seconds`, leaving every interval already observed by the consumer valid.
- **Exceptions:**
  - `AssertionError`: `seconds` is negative; the message states that the clock never moves backwards. A native assertion, so the check is optimizable under `python -O` like every other contract check.
