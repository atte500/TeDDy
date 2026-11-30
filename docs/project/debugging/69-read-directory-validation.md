# Bug: A READ Action Targeting a Directory Passes Pre-Flight Validation
- **Status:** Resolved
- **Milestone:** N/A
- **Vertical Slice:** N/A
- **Specs:** None

## Symptoms
Expected: a plan step `### READ:` whose resource is an existing directory is rejected during pre-flight plan validation, before any action runs, by a message naming the path and stating that a directory holds no file content to embed.

Actual: validation reports no errors, the plan is approved, and the failure surfaces only during execution as a double-wrapped adapter message:

```
- **Status:** FAILURE
- **Details:** `Failed to read file at spikes/debug/litellm-call-count-leak: Failed to read raw file at spikes/debug/litellm-call-count-leak: [Errno 21] Is a directory: /Users/raphaelatteritano/dev/TeDDy5/spikes/debug/litellm-call-count-leak`
```

Minimal reproduction (no session, no parser, no network): `uv run python spikes/debug/read-directory-validation/01-read-directory-validation-mre.py` builds a temporary directory, a real `LocalFileSystemAdapter` rooted there, and a real `ReadActionValidator`, then validates a READ on that directory and reads it. Observed: `validation errors: 0`, then `execution outcome: Failed to read raw file at spike-directory: [Errno 21] Is a directory: <abs path>`, exit code 1.

## Context & Scope
### Regressing Delta
`ReadActionValidator` was introduced by `d59a46e6` (`feat(arch): unify guardrails and enforce strict test quality standards`), the only commit `git log -S "File to read does not exist"` reports for `src/teddy_executor/core/services/validation_rules/filesystem.py`. The class arrived with a single existence guard and no notion of path type:

```python
if not self._file_system_manager.path_exists(src_resource):
    return [
        ValidationError(
            message=f"File to read does not exist: {src_resource}",
            file_path=src_resource,
            offending_node=action.node,
        )
    ]
return read_errors
```

No later commit altered that guard; the file's subsequent history (`f9159152`, `bc9af557`, `fa398e79`, `606c1e07`) moved PRUNE out and registered MOVE/DELETE around it. The defect is therefore an omission in the rule as authored rather than a narrowed regression, and it is bounded to one file: the sibling `DeleteActionValidator` already distinguishes a directory with `is_dir`, so the capability existed all along and only the READ rule never used it.

### Environmental Triggers
Any existing directory named as a READ `resource` on a local path. Nothing else is required — no configuration, OS, or runtime condition beyond "the path exists and is a directory". It is easy to trigger by accident: any plan that reads a spike folder, a package directory, or a session directory instead of a file inside it.

### Ruled Out
- **Port capability gap:** ruled out. `IFileSystemManager.is_dir` is declared in `core/ports/outbound/file_system_manager.py` and implemented by `LocalFileSystemAdapter.is_dir` (`self._resolve_path(path).is_dir()`), and `DeleteActionValidator` in the same module already consumes it.
- **URL handling:** ruled out. `ReadActionValidator` skips the filesystem branch for `http://` and `https://` resources, so a directory guard placed after the existence guard cannot affect a remote READ.
- **Adapter defect:** ruled out. `LocalFileSystemAdapter.read_raw_file` refusing a directory is correct behaviour; wrapping the `IsADirectoryError` into `IOError("Failed to read raw file at {path}: {e}")` is the port's documented raise surface, and `read_file` layers its own `Failed to read file at {path}: {e}` prefix on top, which reproduces the reported message byte-for-byte.
- **Parsing:** not implicated. The reported plan reached execution with the resolved path intact, so the resource parsed correctly; the MRE reproduces the same end state from a hand-built `ActionData` without involving the parser.

## Diagnostic Analysis
### Causal Model
1. `PlanValidator.validate` iterates the plan's actions and dispatches each `action.type.lower()` to the first injected validator whose `can_validate` accepts it (`registries/validators.py` registers `ReadActionValidator` for `read`, and no other validator claims that type).
2. `ReadActionValidator.validate` extracts the resource through `BaseActionValidator._get_validated_path`, which checks path safety only — absolute paths and `..` traversal — and never the path's type.
3. The URL guard lets a local path through, then the rule asks one question: `self._file_system_manager.path_exists(src_resource)`. The port documents that predicate as "Checks if a path (file or directory) exists" and the adapter implements it as `self._resolve_path(path).exists()`, which is `True` for a directory.
4. Because the path exists, no `ValidationError` is produced and `validate` returns the (empty) `read_errors`, so `PlanValidator` reports the plan as valid and it is approved.
5. At execution the READ reaches `LocalFileSystemAdapter.read_raw_file`, whose `read_text` raises `IsADirectoryError`; the adapter re-raises it as `IOError("Failed to read raw file at {path}: {e}")`, and `read_file` wraps that into `IOError("Failed to read file at {path}: {e}")` — the reported message.
6. The rule therefore has one gate where it needs two: existence is proven, type is assumed.

Steps 1-3 and 5 are verified from source; step 4 and the resulting failure are verified live by the MRE (`validation errors: 0` followed by the `[Errno 21]` adapter message).

### Discrepancies
- [x] A READ whose resource is an existing directory passes pre-flight validation and fails only at execution, so the operator learns about the mistake after the plan was approved instead of before it ran (Resolved: `ReadActionValidator` proved existence but never path type while `read_raw_file` reads files only. The rule now rejects a directory after the existence guard, and `test_read_action_validator_rejects_a_directory` pins it).
- [x] `EditActionValidator.validate` calls `self._file_system_manager.read_raw_file(path_str)` at `validation_rules/edit.py:79`, outside the `try` block that converts `PlanValidationError`/`FileNotFoundError` into `ValidationError` (Resolved as a separate, still-open defect: `spikes/debug/read-directory-validation/02-edit-directory-validation-probe.py` printed `escaped validate(): OSError: Failed to read raw file at spike-directory: [Errno 21] Is a directory` and exited 1, proving an EDIT on a directory crashes the validation pass. Out of scope for this fix because it needs a second production file, and handed off under Affected Components).
- [x] Whether the READ guard was narrowed by a later change (Resolved: no. `git log -S "File to read does not exist"` reports exactly one commit, `d59a46e6`, which created the rule existence-only).
- [x] Whether the fix requires a new port capability (Resolved: it does not; `is_dir` exists and is already used by `DeleteActionValidator`).
- [x] Whether an existing test pins directory-READ as accepted behaviour (Resolved: none. `test_validator_read.py:23` and `test_plan_validator_integration.py:113` pin only the missing-file message, so the fix adds a branch instead of rewriting a contract).

### Investigation History
1. Investigated where a READ resource's existence is decided by reading `plan_validator.py` and `registries/validators.py`; observed `PlanValidator.validate` dispatching each action to the injected `ReadActionValidator` and a fallback action-type list that never reaches a generic filesystem check, which proves the READ rule is the sole pre-flight gate for a local READ path.
2. Investigated what that rule actually checks by reading `validation_rules/filesystem.py`; observed a URL guard plus one `path_exists` predicate and that `read_errors` is returned unchanged on success, which means an existing directory passes with zero errors.
3. Investigated the predicate's semantics by reading the outbound port and the adapter; observed `path_exists` documented as "Checks if a path (file or directory) exists" and implemented as `Path.exists()`, which refutes any reading of the guard as file-specific.
4. Investigated whether the fix needs a new port capability by grepping `is_dir(` across `src/`; observed twelve uses including `DeleteActionValidator` in the same module (`filesystem.py:202`), which proves the capability is established and the fix is rule-level.
5. Investigated the execution-side failure by reading `local_file_system_adapter.py`; observed `read_raw_file` re-raising every non-`FileNotFoundError` `IOError` as `IOError("Failed to read raw file at {path}: {e}")` and `read_file` wrapping its own call, which reproduces the reported double prefix verbatim.
6. Built and ran `spikes/debug/read-directory-validation/01-read-directory-validation-mre.py` against `src/`; observed `validation errors: 0` plus `execution outcome: Failed to read raw file at spike-directory: [Errno 21] Is a directory: /tmp/.../spike-directory` and exit 1, which reproduces the report deterministically with no session, parser, or network.
7. Investigated the regressing delta by running `git log -S "File to read does not exist"` and `git show d59a46e6`; observed exactly one commit, whose diff adds `ReadActionValidator` with the existence-only guard, which pins the omission to the rule as authored.
8. Investigated existing contracts by grepping `File to read does not exist`, `is a directory`, and `IsADirectory` across `tests/` and `src/`; observed two tests pinning only the missing-file message and no test or source line treating directory-READ as acceptable, which fixes the fix's shape as an added branch.
9. Investigated the proposed guard in isolation by creating `spikes/debug/read-directory-validation/replica_filesystem.py` — the production module with only the `is_dir` rejection added — and driving the same MRE against both modules through `TEDDY_MRE_REPLICA`; observed production reporting `validation errors: 0` with exit 1 while the replica reported `validation errors: 1` with `Path to read is a directory, not a file: spike-directory` and exit 0, which proves the delta with `src/` untouched.
10. Investigated whether the new port call would break existing doubles by reading `tests/harness/setup/mocks.py` and grepping `path_exists.return_value = True`; observed the shared `mock_fs` fixture already pins `is_dir.return_value = False` for every consumer, so the blast radius was closed before the change and the extra stub briefly added to the context test was redundant and removed.
11. Applied the proven delta to `src/teddy_executor/core/services/validation_rules/filesystem.py` and added `test_read_action_validator_rejects_a_directory` to `tests/suites/unit/core/services/test_validator_read.py`; observed `6 passed` across the two validator suites and the production MRE flipping to `FIXED` with exit 0, which confirms the fix on both surfaces.
12. Investigated the sibling EDIT rule by running `spikes/debug/read-directory-validation/02-edit-directory-validation-probe.py` against a real adapter over a real directory; observed `escaped validate(): OSError: Failed to read raw file at spike-directory: [Errno 21] Is a directory` and exit 1, which confirms the second defect and scopes it out of this change.
13. Verified the delivered fix against the whole suite via the bound `make test` command; observed `3019 passed, 5 skipped`, which satisfies the qualification for a direct resolution: one production file plus its matching test file, with no unrelated test failing.
14. Audited the fix's blast radius by grepping `ReadActionValidator`, `is_dir`, and strict call assertions across `src/` and `tests/`; observed that the rule has exactly two production consumers — its registration and its slot in the `IPlanValidator` list inside `registries/validators.py` — that `mock_fs` (`tests/harness/setup/mocks.py`) and `test_context_pdf_embedding.py` both set `is_dir`, and that no test asserts a call sequence over `IFileSystemManager` for the READ rule, which proves no upstream caller needed migration and the added port call cannot break a double. Milestone 07 (Runtime Reliability) carries no requirement covering the sibling EDIT defect, and this fix added no new structural check, so the handoff stays documented under Affected Components instead of being scheduled as follow-up work.

## Solution
### Root Cause
Verified: `ReadActionValidator` proved a READ resource exists but never proved it is not a directory, while its only downstream consumer (`read_raw_file`) can read files only. `path_exists` is documented as "Checks if a path (file or directory) exists", so the rule answered the existence question and left the type question unasked — the operator learned about the mistake only after the plan was approved and the action ran.

The fix was proven in the sandbox replica first and then applied directly to production code: `ReadActionValidator` now rejects a directory after the existence guard, reusing the `is_dir` capability `DeleteActionValidator` already consumes in the same module. Every verdict below is reproducible from this repository:

| Surface | Command | Verdict |
| --- | --- | --- |
| Production rule, before the fix | `uv run python spikes/debug/read-directory-validation/01-read-directory-validation-mre.py` | `validation errors: 0`, `[Errno 21] Is a directory`, exit 1 |
| Sandbox replica, guard applied | `TEDDY_MRE_REPLICA=1 uv run python spikes/debug/read-directory-validation/01-read-directory-validation-mre.py` | `validation errors: 1`, `Path to read is a directory, not a file`, exit 0 |
| Production rule, after the fix | `uv run python spikes/debug/read-directory-validation/01-read-directory-validation-mre.py` | `FIXED`, exit 0 |
| Full suite | `make test` | `3019 passed, 5 skipped` |

The regression test is the deterministic gate for this rule, and no repository-wide structural check was added: the defect is a single-rule omission that no syntax-level lint can recognise, and the sibling EDIT defect is the point at which a shared check would start to pay for itself.

### Affected Components
- `ReadActionValidator` (`src/teddy_executor/core/services/validation_rules/filesystem.py`): gained the directory rejection after the existence guard. No port, signature, or data contract changed, so no upstream caller needed migration — `PlanValidator` and `registries/validators.py` consume the rule unchanged, and every other rule in the module is byte-identical.
- `tests/suites/unit/core/services/test_validator_read.py`: gained `test_read_action_validator_rejects_a_directory`, pinning both the directory message and the reported `file_path`.
- `EditActionValidator` (`src/teddy_executor/core/services/validation_rules/edit.py`): hands off a separate confirmed defect — `validate()` calls `read_raw_file` outside the `try` that converts `PlanValidationError`/`FileNotFoundError` into `ValidationError`, so an EDIT on a directory raises `OSError` out of the validation pass instead of returning a structured error. Fixing it needs a second production file plus its matching test file, which exceeds a direct resolution; the probe `spikes/debug/read-directory-validation/02-edit-directory-validation-probe.py` reproduces it on demand.
