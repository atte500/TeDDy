# Component Design: SessionNotices
- **Status:** Implemented
- **Classification:** Core Utility
- **Source:** [`src/teddy_executor/core/utils/session_notices.py`](/src/teddy_executor/core/utils/session_notices.py)

## Purpose
Single-sources the copy every session ending shares: the resume hint, the interrupt notice, the interrupt prompt, and the termination notice. The session loop, the session boundary, and the CLI interrupt flow all compose their sentences here, so one vocabulary and one actionable next step reach every surface.

## Consumers
- `handle_interrupt` (`adapters/inbound/cli_helpers.py`): Renders `format_interrupt_notice` where no human can be asked, `format_interrupt_prompt` where one can, and `format_termination_notice` on an empty reply.
- [`SessionOrchestrator`](../services/session_orchestrator.md): Asks `format_interrupt_prompt` for a reviewer quit, naming the key recorded on `report.metadata["interrupt_source"]`, and prints `format_termination_notice` when the interrupt ends the session.

## Dependencies
- `INTERRUPT_REASON` (`core/utils/interrupt_guard.py`): The single drain reason. The interrupt notice derives its prefix from it, so the console sentence and the `ActionLog` reason cannot disagree.

## Class Invariants
None — stateless module of pure functions.

## Inbound Ports
None — module-level functions, not a port.

## Outbound Ports
None — no injected collaborators.

## Data Contracts
- **`RESUME_HINT`** (str constant): The one resume hint, `To continue the session, use \`teddy resume\`.`, appended by every termination notice and by the one-line interrupt notice.
- **`DEFAULT_INTERRUPT_KEY`** (str constant): `Ctrl+C`, the label used when no press was recorded, since an unrecorded source is a genuine Ctrl+C.

## Operations

### `format_interrupt_notice(source=None) -> str`
- **Preconditions:** `source` is the recorded key label, or `None` for a genuine Ctrl+C.
- **Postconditions:** Returns the one-line notice `<reason> (<key>). <RESUME_HINT>`, with the reason derived from `INTERRUPT_REASON` minus its trailing period. Used only where no human can answer, so an unattended run never blocks on a prompt.

### `format_interrupt_prompt(source=None) -> str`
- **Preconditions:** As above.
- **Postconditions:** Returns `Plan interrupted (pressed \`<key>\`). How do you want to proceed?`. A question rather than a notice: it carries no resume hint, because a non-empty reply continues the session. The caller renders it through the interactor, which owns the `--- MESSAGE from <name> ---` framing.

### `format_termination_notice(reason) -> str`
- **Preconditions:** `reason` is the situation-specific lead-in, such as `Session terminated.`
- **Postconditions:** Returns `<reason> <RESUME_HINT>` as one line, so every termination ends with the same actionable next step.
