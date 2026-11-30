# Bug: Agent Identity Resolved From Model-Authored Plan Metadata
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
During a healthy session, a warning appears in the terminal right after the planning telemetry block:

```text
PromptManager: Failed to resolve system prompt for agent 'General Assistant' (searched None)
```

The turn itself completes normally, so the line reads as a spurious diagnostic rather than a failure.

Minimal reproduction: run any session turn whose plan file declares a title-shaped `- **Agent:**` header (for example `General Assistant`) and whose execution enters `SessionOrchestrator.execute` without a `project_context`. The fallback context path then resolves the agent prompt with that model-authored string and logs the warning.

Measured outcome: running that path twice with only the plan header varying — `Assistant` versus `General Assistant` — produced exactly one WARNING carrying the literal line above, a 0-character system prompt, a persona overlay falling back to the global model, and `General Assistant` leaking into `ProjectContext.agent_name`; the control case stayed clean. The line is therefore not a spurious diagnostic: the lookup miss is real and degrades the turn. What was wrong is the input the miss was computed from.

## Context & Scope
### Regressing Delta
- Commit `2b45601b5` ("refactor(windows-startup-latency): make context re-gather fallback-only") introduced `SessionOrchestrator._gather_fallback_context` including the identity read at `src/teddy_executor/core/services/session_orchestrator.py:454-461`:
  `plan.metadata.get("Agent") or plan.metadata.get("agent") or (get_agent_name(...) if hasattr(...) else "Unknown")`.
- The emitting diagnostic lives at `src/teddy_executor/core/services/prompt_manager.py:130-136`.
- The misleading source string lives at `src/teddy_executor/resources/config/prompts/assistant.md:5` (`Role: General Assistant.`), two lines below the correct `Agent Name: Assistant` on line 4.

### Environmental Triggers
- Session mode only (`_is_session_mode(plan_path)` requires a `plan_path` beside a `meta.yaml`).
- Session execution reached with `project_context is None` (the guard at `session_orchestrator.py:293` is `is_session and plan_path and project_context is None`).
- A plan whose `Agent` metadata is not a `.teddy/prompts/` stem, which in practice means a model that copied the persona's `Role:` line instead of its `Agent Name:` line.
- Reproduced without a real provider: only the file system and prompt manager participate in the failing lookup.

### Ruled Out
- `canonical_agent_name` and the `meta.yaml` writers (`SessionService._initialize_meta_data`, `set_session_agent`): it is `agent.capitalize()`, so it can only produce `Assistant`, never `General Assistant`.
- `PlanningService.generate_plan` (`planning_service.py:82`): its `agent_name` comes from `meta["agent_name"]`, i.e. the canonical persisted value.
- `SessionService.create_session` (`session_service.py:89`) and `set_session_agent` (`session_service.py:678`): both call `_resolve_agent_prompt` first, which raises `ValueError` on an unknown name instead of warning.
- The three remaining `fetch_system_prompt` call sites cannot emit this warning; only the fallback path can.
- A promptless turn: the system prompt is built during planning from `meta.yaml`, so the request itself is unaffected.
- The user's session (`try-interact-mcp-https-www-modulos-ai`, turn 40) lives in another workspace and is not inspectable here; the workspace measurement found zero local plans with a title-shaped header, so the defect is rare but the code path is unconditional once reached.

## Diagnostic Analysis
### Causal Model
1. Session execution enters `SessionOrchestrator.execute` with `project_context is None` (the PENDING_PLAN resume / replan funnel documented on `_gather_fallback_context`).
2. `_gather_fallback_context` derives the agent identity from `plan.metadata["Agent"]`, i.e. from model-authored plan text, instead of the turn's `meta.yaml`.
3. `assistant.md` gives the model two names (`Agent Name: Assistant`, `Role: General Assistant.`); the MRP's `- **Agent:** {Agent Name}` slot is filled with the role line.
4. `fetch_system_prompt("General Assistant", turn_dir)` searches the session root and `.teddy/prompts/` by casefolded stem, matches nothing, logs the warning with `teddy_prompt_path` — `None` by construction on that branch — and returns `""`.
5. `""` then reaches `get_text_token_count` (system prompt tokens recorded as 0, understating the context budget the reviewer displays) and `resolve_agent_llm_overrides`, which cannot match `agents.assistant`, so a persona-level `model` / `api_base` / `extra_headers` silently drops to the global `llm` block.
6. The same bogus identity is also written into `ProjectContext.agent_name`, so the reviewer panel states the wrong persona.

### Discrepancies
- [x] A warning is emitted during a function that does not affect the outgoing request at all (the prompt is only token-counted here), which is why the line looks spurious to the user. (Resolved: the miss is real — a 0-token budget contribution and a silently dropped persona overlay — but it was computed from the wrong input. With identity taken from `meta.yaml` the lookup succeeds and no line is emitted; the request path itself was never affected, which is why the turn always completed.)
- [x] The diagnostic renders `(searched None)` because the only argument is the path that was *not* found, so the field can never be informative. (Resolved as a diagnosis: `teddy_prompt_path` is provably `None` on that branch. HANDOFF — `prompt_manager.py` must name the directories actually searched; demoting the level would hide a genuine degradation, so the content is what changes.)
- [x] `hasattr(self._lifecycle_manager, "get_agent_name")` guards a method that exists nowhere in the repository, so the documented identity fallback is dead code. (Resolved: removed with the fix, a simplification rather than a behaviour change.)
- [x] Model-authored plan metadata is treated as authoritative identity, contradicting the turn's own canonical `meta.yaml` record. (Resolved: identity now comes from `turn_meta["agent_name"]`, and the `plan` parameter was removed so re-deriving it from plan text is a compile-time break. Verified against `src/` and against the preserved replica.)
- [x] The persona prompt supplies two different names, so the model can legitimately echo the wrong one. (Resolved as the ingress: it explains how `General Assistant` reached the plan header. HANDOFF — `assistant.md` must offer a single identity.)
- [x] Consequence of the empty prompt: persona-scoped LLM overrides are lost silently and the system-token count reads 0 instead of the real value. (Resolved: with the canonical identity both are correct — a 20,481-character prompt and `persona/cheap-model` in both measured cases.)

### Investigation History
1. Located the emitting site (`prompt_manager.py:132`) via `git grep` on the message text; observed the `%s` argument is `teddy_prompt_path`, which is provably `None` on that branch, concluding the diagnostic field is dead by construction.
2. Enumerated every `fetch_system_prompt` caller (`git grep`); found four, of which two persist via `SessionService` behind `_resolve_agent_prompt` validation, one reads `meta["agent_name"]`, and one reads plan metadata.
3. Read `canonical_agent_name` in `core/utils/string.py`; observed it is `agent.capitalize()`, which ruled out every persistence path as the source of the literal `General Assistant`.
4. Grepped the literal across `src`, `tests`, and `docs`; observed the only occurrence is `assistant.md:5` (`Role: General Assistant.`) beside the correct `Agent Name: Assistant`, concluding the prompt itself seeds the wrong name.
5. Inspected local session artifacts; confirmed the reported session is not in this workspace, so reproduction must come from code rather than from the transcript.
6. `git blame` on `session_orchestrator.py:444-470`; observed the identity read was introduced by `2b45601b5`, giving the case its regressing delta.
7. Grepped for `def get_agent_name`; observed no definition anywhere, confirming the `hasattr` guard is dead code.
8. Measured 1,317 local plans by `- **Agent:**` header; observed only Developer/Pathfinder/Debugger/Architect/Prototyper, confirming title-shaped identities are rare and never persisted locally.
9. Built `spikes/debug/agent-identity-from-plan-metadata/01-agent-identity-leak-mre.py` against the real fallback path (fake file system and session service, real `PromptManager`); observed the control case clean (0 warnings, 20,481-char prompt, `persona/cheap-model`, `Assistant`) and the bug case emitting the user's line verbatim with a 0-char prompt, `global/default-model` and the leaked identity, proving the plan header alone is causally sufficient.
10. Copied `session_orchestrator.py` into `replica_session_orchestrator.py`, replaced only the identity read with `str(turn_meta.get("agent_name") or "Unknown")`, and re-ran both cases; observed convergence on the 20,481-char prompt, `persona/cheap-model` and `Assistant`, proving the canonical `meta.yaml` record is the correct source without touching `src/`.
11. Confirmed `SessionService.load_turn_meta` delegates to the injected repository and returns a mapping, so `turn_meta.get("agent_name") or "Unknown"` is total rather than a guess.
12. Audited the blast radius: `_gather_fallback_context` had one production call site (`session_orchestrator.py:293`) and three test references, and used its `plan` parameter nowhere after the identity read; a real session `meta.yaml` does carry `agent_name`; ruff selects no `ARG` rules, so the parameter removal is a regression-prevention decision rather than a lint fix.
13. Classified every other reader of `plan.metadata["Agent"]`: `ExecutionOrchestrator._dispatch_single_action` passes it as a label into `review_action` / `confirm_and_dispatch`, and `textual_plan_reviewer_logic` renders it in the reviewer panel. Both are display-only, so the fallback path was the sole load-bearing consumer.
14. Applied the fix to `src/`: identity from `turn_meta`, dead `get_agent_name` branch and the unused `plan` parameter removed, single call site updated; updated the three existing fallback tests to state the canonical identity and added two contract tests (canonical source; absent identity degrades to `Unknown`); observed `5 passed`.
15. Realigned the preserved MRE and replica with the landed signature; observed `FIX VERIFIED (production)` and `FIX VERIFIED (replica)` — both plan headers converging on the 20,481-char prompt, `persona/cheap-model` and `Assistant`. Ran the full suite; observed `2916 passed, 5 skipped`, so the fix qualifies for direct resolution and is green.

## Solution
### Root Cause
`SessionOrchestrator._gather_fallback_context` resolved the agent identity from model-authored plan metadata (`plan.metadata["Agent"]`) instead of the turn's canonical `meta.yaml`. A persona prompt that names itself twice (`assistant.md` states `Agent Name: Assistant` and `Role: General Assistant.`) lets the model echo the role line into the plan's `- **Agent:**` header, so the fallback lookup searched `.teddy/prompts/` for the stem `general assistant`, matched nothing, logged `(searched None)`, produced an empty system prompt (a 0-token budget contribution) and left `agents.assistant` unmatched, silently dropping the persona-level model to the global default.

Verified by observation rather than code reading alone: the MRE reproduced the exact line together with the empty prompt, the global model and the leaked identity; the sandbox replica proved the canonical record repairs both inputs without touching `src/`; and after the landed fix the MRE run against `src/` and against the preserved replica both report `FIX VERIFIED`.

The fix was DIRECTLY RESOLVED in production code: identity now comes from `turn_meta.get("agent_name") or "Unknown"`, the dead `get_agent_name` branch is gone, and the `plan` parameter was removed from `_gather_fallback_context` so a future edit cannot re-derive identity from model-authored text without reintroducing the parameter. That signature plus two contract tests (`test_fallback_context_identity_comes_from_the_turn_meta`, `test_fallback_context_reports_an_absent_identity_as_unknown`) is the deterministic guard. No repository-wide hook was added deliberately: the two remaining `plan.metadata["Agent"]` readers are display labels where model-authored text is the intended value, so a repo-wide ban would forbid correct code, while a resolution-sink-only dataflow hook would duplicate what the contract tests already fail on.

Preserved proof: `spikes/debug/agent-identity-from-plan-metadata/01-agent-identity-leak-mre.py` (reproducer, now asserting the repaired behaviour, selectable via `ORCHESTRATOR=production|replica`) and `spikes/debug/agent-identity-from-plan-metadata/replica_session_orchestrator.py` (the sandbox replica carrying the proven fix).

### Affected Components
- `SessionOrchestrator` (`core/services/session_orchestrator.py`): RESOLVED — identity read from `turn_meta`, dead `get_agent_name` branch removed, `plan` parameter dropped, single call site updated.
- Fallback tests (`tests/suites/unit/core/services/test_session_orchestrator_fallback_model.py`): RESOLVED — three tests now state the canonical identity, two contract tests added, five pass and the full suite stays at `2916 passed, 5 skipped`.
- `PromptManager` (`core/services/prompt_manager.py`): HANDOFF — the `(searched %s)` argument is `teddy_prompt_path`, always `None` on that branch; it must name the directories actually searched while keeping the WARNING severity.
- `assistant.md` persona prompt (`src/teddy_executor/resources/config/prompts/assistant.md`): HANDOFF — `Agent Name: Assistant` beside `Role: General Assistant.` keeps offering the model two identities in every initialized workspace.
- `ExecutionOrchestrator._dispatch_single_action` (`core/services/execution_orchestrator.py`) and `textual_plan_reviewer_logic` (`adapters/inbound/`): DISPLAY-ONLY, unchanged. Open question: the reviewer's `Agent` row still prefers the plan header, so it can now disagree with the canonical persona.
