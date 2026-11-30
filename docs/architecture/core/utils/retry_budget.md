# Component Design: RetryBudget
- **Status:** Implemented
- **Classification:** Core Utility
- **Source:** [`src/teddy_executor/core/utils/retry_budget.py`](/src/teddy_executor/core/utils/retry_budget.py)

## Purpose
Bounds one completion retry loop by a window of elapsed monotonic time rather than by an attempt count, and owns the generic HTTP status vocabulary a provider failure is classified against. It decides only when another attempt may start and how long to sleep before it, so it reads and derives no completion parameter and can never alter what reaches a provider.

## Consumers
- [`LiteLLMAdapter`](../../adapters/outbound/litellm_adapter.md): Wires this budget into its completion retry loop, replacing private delay arithmetic, so a run that wakes from an idle suspend keeps a whole recovery budget instead of burning an attempt ceiling while the interface reassociates.
- [`test_retry_budget.py`](/tests/suites/unit/core/utils/test_retry_budget.py): Drives every branch through the shared scripted clock, so the window, the backoff, and the grace retry are observed without any test sleeping.

## Dependencies
- **`monotonic`** (`Callable[[], float]`): Injected through the constructor and read for the window's start and every elapsed measurement. `time.monotonic` is the production value at the composition root; the shared `FakeClock` is the test value. A raw callable rather than an outbound port, matching the `InterruptGuard` precedent for a clock a component measures itself against.

## Class Invariants
- `monotonic_window`: The budget measures elapsed readings of the injected clock, never a count of attempts, because the damage after a suspend is measured in time until the network returns.
- `suspend_resistant`: The clock is monotonic specifically because it does not advance while the machine suspends, so a run that wakes from sleep keeps its whole budget instead of spending it asleep. A wall-clock deadline would be consumed by the sleep itself.
- `attempt_ordinal_is_one_based`: `begin_attempt()` returns 1 for the first attempt, because the exponential backoff is `MINIMUM_USEFUL_DELAY_SECONDS * 2 ** (ordinal - 1)`.
- `scheduling_requires_a_begun_attempt`: `delay_before_retry()` fails a native assertion when no attempt has begun, because the grace retry is owed to a failure that actually ran.
- `no_completion_parameter`: The budget reads and derives no completion parameter, so the pass-through of every `llm:` key to the provider is unconditional.
- `provider_agnostic`: Only generic HTTP status codes are classified here. A provider library's exception names and its authentication detection belong to its adapter, so core imports no adapter library.

## Inbound Ports
None — a core utility consumed directly by an adapter.

## Outbound Ports
- **`Callable[[], float]`**: The injected monotonic clock, read on construction and on each elapsed measurement.

## Data Contracts
- **`RETRY_WINDOW_SECONDS`** (`float`, `30.0`): The recovery budget in monotonic seconds. A module code constant per the documented product decision that a retry window is calendar arithmetic rather than a tunable setting.
- **`BACKOFF_CAP_SECONDS`** (`float`, `5.0`): The ceiling on the exponential backoff, so a late retry cannot idle for an unbounded delay.
- **`MINIMUM_USEFUL_DELAY_SECONDS`** (`float`, `0.5`): The floor on any retry delay and the length of the grace retry. A zero-length retry fires a request that cannot observe the network returning, and each one is a potential double bill.
- **`TRANSIENT_STATUS_CODES`** (`frozenset[int]`, `{408, 409, 429}`): The non-5xx statuses that name an outage or a throttle rather than a verdict.
- **`SERVER_ERROR_MIN_STATUS_CODE`** (`int`, `500`): The lower bound of the 5xx family, named so the comparison states which family it bounds instead of carrying a bare literal.
- **`Optional[float]`** (return of `delay_before_retry`): A `float` is the delay before the next attempt; `None` means the budget is exhausted and the caller must stop.

## Operations

### `RetryBudget.__init__(monotonic) -> None`
- **Preconditions:** `monotonic` reads seconds as a float and never decreases.
- **Postconditions:** Records the window's start from the injected clock and starts with zero attempts.
- **Exceptions:** None.

### `attempts -> int`
- **Postconditions:** Returns how many attempts the loop has begun.
- **Exceptions:** None.

### `begin_attempt() -> int`
- **Postconditions:** Increments the attempt count and returns its 1-based ordinal, which drives the exponential backoff.
- **Exceptions:** None.

### `elapsed() -> float`
- **Postconditions:** Returns the seconds of monotonic time spent inside the window so far.
- **Exceptions:** None.

### `delay_before_retry() -> Optional[float]`
- **Preconditions:** At least one attempt has begun.
- **Postconditions:** Returns the sleep to take before the next attempt. The delay doubles per attempt, capped at `BACKOFF_CAP_SECONDS` and truncated to the remaining window, and floored at `MINIMUM_USEFUL_DELAY_SECONDS`. When the remaining window is already zero or negative, the first failed attempt still receives one grace retry of the minimum useful delay, because a platform whose monotonic clock advances during suspend can spend the whole window asleep and a fresh connection is the whole point of the change. Every later failure on a spent window returns `None`.
- **Exceptions:**
  - `AssertionError`: No attempt has begun, so no retry can be scheduled. A native assertion, so the check is optimizable under `python -O` like every other contract check.

### `is_transient_status_code(status_code) -> bool`
- **Preconditions:** `status_code` is an HTTP status the provider reported.
- **Postconditions:** Returns `True` for `408`, `409`, `429`, and any code at or above `SERVER_ERROR_MIN_STATUS_CODE`, because those can succeed on another attempt; returns `False` for every other code, including `301`, `400`, `401`, `403`, `404` and `422`, because retrying a verdict repeats a request that cannot work and pays for it again.
- **Exceptions:** None.
