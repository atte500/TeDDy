# Bug: A RESEARCH Block Swallows the Next Action
- **Status:** Unresolved
- **Milestone:** None (ad-hoc)
- **Vertical Slice:** [image-inspection](../slices/adhoc/image-inspection.md)
- **Specs:** [Plan Format](../specs/plan-format.md), [Plan Validation](../specs/plan-format-validation.md)

## Symptoms
A plan declaring `CREATE`, then `RESEARCH` with three query code blocks, then `EXECUTE` is expected to parse into three actions: the `RESEARCH` carrying exactly its three queries and the `EXECUTE` running its command.

Observed, from the plan embedded at the end of this section: the same bytes parse into two actions — `CREATE` and `RESEARCH` — and the `RESEARCH` carries eleven queries. Its own three queries are followed by the literal `### `EXECUTE`` heading, that action's four metadata lines, a four-tilde fence line, the command body, a second four-tilde fence line, and a trailing `</details>`. The `EXECUTE` never runs, and the turn's Execution Report presents the result as an ordinary eleven-query research action that never mentions a missing action.

Minimal reproduction:
1. Take the stored plan embedded at the end of this section.
2. Parse it with `MarkdownPlanParser().parse(text)`.
3. Observe `[action.type for action in plan.actions] == ['CREATE', 'RESEARCH']` and eleven entries under the research action's `queries` parameter.

Minimal delta, proven by removal: deleting the single line 245 — a lone three-backtick line sitting between the third query's closing fence on line 244 and the `### `EXECUTE`` heading on line 247 — restores `['CREATE', 'RESEARCH', 'EXECUTE']` with three queries. No other line needs to change.

**Exact triggering plan** — `.teddy/sessions/20261209_102131-image-inspection-prototype/04/plan.md`, turn 04 of session `image-inspection-prototype`:

Source bytes: `sha256:fd4d9c58f11af48f524a5fe01abcd9397b6f47eb7478591805723991572162e9`, 254 lines.

~~~~~
# Designing Empirical Probes for Image Transport and WebP Acceptance
- **Agent:** Prototyper
- **Plan Type:** Discovery
- **Status:** ON-TRACK 🟢

## Rationale
~~~~
### Summary
The reconnaissance confirms the harness shape I need: `FakeLlmClient.completion_calls` already records the entire `messages` list verbatim (`completion_calls.append({"messages": messages, ...})`), and `ReportParser` is a first-class observer that parses rendered reports, not requests. So a harness-side assertion on interleaved content parts is already possible via `FakeLlmClient` alone — but the question remains whether it reads *readably*, i.e. whether an agent inspecting `completion_calls[0]["messages"]` can state "text, then label, then image" without decoding base64. I can resolve this by building a probe that exercises `FakeLlmClient` end-to-end with a constructed PNG.

The litellm probe returned a contradictory result worth investigating: `token_counter` accepts WebP data URLs (returns 93 tokens like PNG), proving litellm does not inspect media type. Meanwhile `supports_vision("gemini/gemini-1.5-pro") == False` while Gemini 1.5 Pro *does* accept images — confirming the slice's premise that `supports_vision` is unreliable. This does not directly answer "which providers accept WebP in practice", which is a *provider API* question, not a litellm question. To answer it empirically I must either (a) hit each provider's API (requires keys I don't have) or (b) resolve against each provider's published format spec at the transport layer. The slice already states the declared set is the "union of OpenAI, Google, and Anthropic documentation" — so the accurate empirical method is to READ those specs, verify them, and record. That is what the next turn does.

Next turn therefore: (1) build a probe under `spikes/prototypes/image-inspection/` that constructs a PNG in code, feeds it through `FakeLlmClient`, and demonstrates both the single-helper assertion shape and whether an observer is needed; (2) RESEARCH + READ each provider's official supported-image-format spec.

### Expectation
The probe will show either that one helper (`assert_content_parts(messages, expected=["text","label","image_url"])`) suffices, or that the raw recorded list is unreadable enough to need a first-class observer sibling to `ReportParser`. Provider spec reads will yield explicit supported-format lists (OpenAI docs list png/jpeg/webp/gif; Google's list png/jpeg/webp/heic/heif; Anthropic's list png/jpeg/gif/webp). If any in-scope provider excludes WebP, the declared set narrows to PNG+JPEG per the slice's design sensitivity. If all three include it, the set stands at three formats plus single-frame GIF. Either outcome resolves the [Technical] unknown.

### Progress
Goal: Resolve the two Key Unknowns in `image-inspection` empirically and update the slice to Planned.

Reference Files:
- `docs/project/slices/adhoc/image-inspection.md`
- `tests/harness/setup/fake_llm_client.py`
- `tests/harness/setup/pdf_fixture.py`
- `tests/harness/observers/report_parser.py`
- `tests/harness/setup/litellm_doubles.py`
- `tests/harness/drivers/plan_builder.py`

Workflow:
- [✓] Triage
- [▶] Prototyping
- [ ] Documentation
- [ ] Alignment
- [ ] Conclusion

### Notes
- [TODO] Resolve [Technical] WebP provider acceptance.
- [TODO] Resolve [Harness] interleaved content-part assertion shape.
- [TODO] Build a deterministic PNG fixture in code (PDF fixtures are built, so match that pattern).
- [TODO] Update slice to Planned with as-tested findings and link prototype.
- [TODO] Hand off to Developer with the target artifact and prototype directory.
- [!] Must not modify `src/` or `tests/` — probes go in `spikes/prototypes/{scope-slug}/`.
- [!] Slice scope slug is `image-inspection`, so prototypes belong in `spikes/prototypes/image-inspection/`.
- [!] `FakeLlmClient.completion_calls` records `messages` verbatim, so interleaving is observable without any new harness infrastructure.
- [!] `ReportParser` parses rendered reports, not requests — it is not the right sibling for request-shape assertions.
- [!] PDF fixtures are built in code (`build_minimal_pdf`), so a PNG fixture should be constructed rather than committed.
- [!] READ embeds file content only; harness directories must be listed with an EXECUTE `ls`, never READ.
- [!] `token_counter` accepts WebP (93 tokens) and PNG (93 tokens) identically, confirming litellm does not inspect media type — acceptance is provider-side.
- [!] `litellm.supports_vision` returns False for `gemini/gemini-1.5-pro` and `ollama/llava` despite both accepting images — confirming the slice's premise that this function is unreliable as a gate.
~~~~

## Action Plan

### `CREATE`
- **File Path:** `spikes/prototypes/image-inspection/probe_image_transport.py`
- **Description:** A self-contained probe that constructs a valid PNG in code (mirroring `pdf_fixture.py`'s builder pattern), feeds it through the `FakeLlmClient` message list, and demonstrates both the raw inspection and a candidate single-helper assertion shape for interleaved content parts.
~~~~
"""Empirical probe for the [Harness] Key Unknown in image-inspection.

Question: can interleaved content parts be asserted through one harness
helper, or does the slice need a first-class observer beside ReportParser?

Method: construct a deterministic PNG in code (mirroring pdf_fixture.py),
shape the messages litellm would receive (text prefix, label part, image
part), hand them to FakeLlmClient, then measure how readable the recorded
list is against two candidate assertion shapes.

Run: uv run python spikes/prototypes/image-inspection/probe_image_transport.py
"""

from __future__ import annotations

import base64
import hashlib
import struct
import zlib
from typing import Any, Dict, List

# --- Deterministic PNG builder (mirrors pdf_fixture.py's approach) -------


def build_minimal_png(width: int = 2, height: int = 2) -> bytes:
    """Return a valid RGB PNG of ``width`` x ``height`` px of solid red.

    Builds signature + IHDR + IDAT + IEND with hand-computed CRCs, so no
    binary fixture is committed and the bytes are accepted by any PNG
    validator (Pillow, browser, vision API).
    """

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8-bit RGB
    # Each scanline: filter byte (0) + width * 3 RGB bytes.
    raw = b"".join(
        b"\x00" + b"\xff\x00\x00" * width for _ in range(height)
    )
    idat = zlib.compress(raw, level=9)
    return signature + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def assert_png(bytes_: bytes) -> bool:
    """Minimal structural validation: signature, IHDR, IEND present."""
    return (
        bytes_.startswith(b"\x89PNG\r\n\x1a\n")
        and b"IHDR" in bytes_[:33]
        and bytes_.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")
    )


# --- Candidate assertion shapes ------------------------------------------


def assert_content_parts(
    messages: List[Dict[str, Any]],
    expected_types: List[str],
) -> None:
    """Candidate single-helper assertion: compare the sequence of part types.

    Walks the last user message's content list, extracts each part's ``type``
    in order, and compares to ``expected_types``. Reports base64 dims only
    (the payload digest) so failures stay readable.
    """
    assert messages, "expected at least one message"
    user = next((m for m in reversed(messages) if m["role"] == "user"), None)
    assert user is not None, "expected a user message"

    content = user["content"]
    assert isinstance(content, list), (
        f"expected content list, got {type(content).__name__}"
    )

    observed = [part.get("type", "?") for part in content]
    assert observed == expected_types, (
        f"content part order mismatch: expected {expected_types}, got {observed}"
    )


def describe_parts(messages: List[Dict[str, Any]]) -> List[str]:
    """Renders each part as a one-line human-readable descriptor."""
    user = next((m for m in reversed(messages) if m["role"] == "user"), None)
    if not user or not isinstance(user["content"], list):
        return ["<no user content list>"]
    out: List[str] = []
    for part in user["content"]:
        kind = part.get("type", "?")
        if kind == "text":
            out.append(f"text: {part['text'][:60]!r}")
        elif kind == "image_url":
            url = part["image_url"]["url"]
            if url.startswith("data:"):
                b64 = url.split(",", 1)[1]
                digest = hashlib.sha256(base64.b64decode(b64)).hexdigest()[:16]
                out.append(f"image_url: data URL, sha256:{digest}…")
            else:
                out.append(f"image_url: {url[:60]}")
        else:
            out.append(f"{kind}: {part}")
    return out


# --- FakeLlmClient (copied shape, no tests/ modification) ----------------


class ProbeFakeLlm:
    """Minimal stand-in recording ``messages`` verbatim, like FakeLlmClient."""

    def __init__(self) -> None:
        self.completion_calls: List[Dict[str, Any]] = []

    def get_completion(self, messages, **kwargs):
        self.completion_calls.append({"messages": messages, "kwargs": kwargs})
        return None


# --- Main demonstration -------------------------------------------------


def main() -> None:
    png = build_minimal_png(width=4, height=3)
    assert assert_png(png), "constructed PNG failed structural validation"
    print(f"[ok] built PNG: {len(png)} bytes, sha256:{hashlib.sha256(png).hexdigest()[:16]}…")

    b64 = base64.b64encode(png).decode("ascii")
    data_url = f"data:image/png;base64,{b64}"

    messages = [
        {"role": "system", "content": "You are a helpful agent."},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Turn context follows."},
                {"type": "text", "text": "[artifacts/shop.png]"},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        },
    ]

    fake = ProbeFakeLlm()
    fake.get_completion(messages)

    recorded = fake.completion_calls[0]["messages"]

    print("\n--- Raw inspection (what a test sees without a helper) ---")
    for i, part in enumerate(recorded[1]["content"]):
        snippet = str(part)[:80]
        print(f"  [{i}] {type(part).__name__}: {snippet}…")

    print("\n--- describe_parts helper output ---")
    for line in describe_parts(recorded):
        print(f"  {line}")

    print("\n--- assert_content_parts single-helper assertion ---")
    assert_content_parts(recorded, expected_types=["text", "text", "image_url"])
    print("  [ok] asserted: text → label → image_url")

    print(
        "\n[conclusion] Raw list is readable only per-part dicts; "
        "the describe_parts + assert_content_parts pair operates directly on "
        "the already-recorded FakeLlmClient.completion_calls value with no "
        "new observer class. But the label (a plain text part) and the "
        "prefix (another text part) are indistinguishable without reading "
        "the dict; an observer that folds parts into typed descriptors "
        "improves readability materially."
    )


if __name__ == "__main__":
    main()
~~~~

### `RESEARCH`
- **Description:** Locate the official supported-image-format specs for OpenAI, Google Gemini, and Anthropic Claude — the three providers the slice explicitly names in scope — so WebP acceptance can be resolved from each provider's published documentation.
~~~~
OpenAI vision API supported image formats png jpeg webp gif documentation
~~~~
~~~~
Google Gemini API supported image formats png jpeg webp heic documentation
~~~~
~~~~
Anthropic Claude vision API supported image formats png jpeg gif webp documentation
~~~~
```

### `EXECUTE`
- **Description:** Run the transport probe to empirically confirm the PNG builder works and the candidate assertion shape is viable.
- **Expected Outcome:** The probe prints a valid PNG digest, the raw part inspection, the `describe_parts` output, and the passing `assert_content_parts` call, proving the harness helper shape works against `FakeLlmClient.completion_calls` without new infrastructure.
- **Allow Failure:** false
~~~~
uv run python spikes/prototypes/image-inspection/probe_image_transport.py
~~~~
</details>
~~~~~


## Context & Scope

### Regressing Delta
No code change regressed this behaviour; the delta is in the plan artifact the parser consumed. Two lines in `04/plan.md` have no counterpart in a well-formed action plan:

- Line 245: a lone opening backtick fence, between the third query's closing four-tilde fence (line 244) and the `### `EXECUTE`` heading (line 247).
- Line 254: a trailing `</details>` with no opening tag.

No emitter in `src/` produces a details tag at all (`git grep` over `src/` returns nothing), so the stored bytes were not produced by any in-repo writer. The plan's own structure before line 245 is intact: `### `CREATE`` on line 54, the create body closed on line 232, `### `RESEARCH`` on line 234, three query fences on 236–244.

Relevant code, read and unmodified by this investigation:

- `parse_research_action` in `src/teddy_executor/core/services/action_parser_complex.py` — collects every `CodeFence` node the stream yields and appends each non-empty line of it as a query.
- `consume_content_until_next_action` in `src/teddy_executor/core/services/parser_infrastructure.py` — stops the stream only on a `Heading` node that is level ≤ 2 or a recognised level-3 action heading.

### Environmental Triggers
- Markdown block parsing by `mistletoe`: a fence is closed only by a fence of the same character at least as long, so four tildes cannot close a backtick fence.
- Requires a malformed action body: at least one unterminated fence whose character differs from the surrounding fences.
- Reproduces from stored bytes with no model call, so it is independent of provider, model, operating system, and network.

### Ruled Out
- **The trailing details tag**: removing line 254 alone leaves `['CREATE', 'RESEARCH']` with ten queries; it is not causal.
- **The three-query research shape**: with line 245 removed, the same repeated-fence shape parses to `['CREATE', 'RESEARCH', 'EXECUTE']` with three queries; the block layout is not causal.
- **The rationale-fence guards**: `_raise_if_rationale_fence_is_unclosed` and `_raise_if_rationale_fence_ended_early` inspect only the `## Rationale` block, whose fence closed correctly, so neither guard had anything to reject.
- **Model or transport behaviour**: no completion was issued to reproduce the loss.
- **`PlanValidator`**: an eleven-query `RESEARCH` is structurally valid, so no validation rule can detect that an action disappeared.

## Diagnostic Analysis

### Causal Model
1. `MarkdownPlanParser` tokenises the plan with `mistletoe`.
2. The lone backtick fence on line 245 opens a backtick code block. The only later fence lines are four-tilde fences on 251 and 253, which cannot close it, so `mistletoe` wraps lines 245 through 254 in a single code-fence node.
3. The `### `EXECUTE`` heading on line 247 is therefore inline text inside that node rather than a heading block, so `get_action_heading` never sees it.
4. `consume_content_until_next_action` finds no remaining stop condition and drains the stream into the `RESEARCH` body.
5. `parse_research_action` splits every code-fence node's text into lines and appends each non-empty line as a query, producing eleven entries and raising nothing.
6. The plan reduces to `['CREATE', 'RESEARCH']`. The `EXECUTE` leaves no trace in the plan the orchestrator executes, and the report describes the enlarged research action as a normal outcome.

Both halves of the parser fail open. `parse_research_action` raises `InvalidPlanError` only when it finds zero queries, never when the body contains heading-shaped or metadata-shaped lines, so malformed input becomes plausible-looking data. `consume_content_until_next_action` derives "next action" solely from heading nodes, so a heading swallowed by an unterminated fence is invisible to it.

### Discrepancies
- [x] An action present in the plan text is absent from the parsed plan (Resolved: the unterminated backtick fence on line 245 swallows the following heading into the research body).
- [x] A research body acquires ten extra queries (Resolved: `parse_research_action` treats every non-empty line of every code-fence node as a query, so the swallowed heading, its metadata lines, the command, and the trailing tag all became queries).
- [ ] The stored plan differs from the plan the agent emitted, carrying an unexplained backtick fence line and a details tag that no in-repo writer produces; the origin of that mutation is unidentified.

### Investigation History
1. Ran a plan declaring `CREATE`, `RESEARCH` with three query fences, and `EXECUTE`; the Execution Report listed the research action with eleven queries and showed no execution step, which established that the action was lost rather than failed.
2. Searched the session directory and located the artifact at `.teddy/sessions/20261209_102131-image-inspection-prototype/04/plan.md` (254 lines), whose action headings sit at lines 54, 234, and 247 with a trailing details tag on 254.
3. Parsed the stored bytes through the real `MarkdownPlanParser`; observed `['CREATE', 'RESEARCH']` with eleven queries including the literal heading and metadata lines, which proved the loss reproduces from stored bytes alone, with no model in the loop.
4. Removed one variable at a time: minus the details tag gave `['CREATE', 'RESEARCH']` with ten queries; minus line 245 gave `['CREATE', 'RESEARCH', 'EXECUTE']` with three queries; minus both matched minus 245 alone. This isolated the lone backtick fence as the trigger and the trailing tag as incidental.
5. Read `parse_research_action` and `consume_content_until_next_action`; observed line-per-query extraction with no structural guard and a stop condition keyed only on heading nodes, which accounts for step 3 mechanically.
6. Searched `src/` for a details-tag producer; observed none, which established that the mutation originates outside the repository rather than from a writer defect inside it.

## Solution

### Root Cause
An unterminated backtick fence inside an action plan swallows the following action heading into the preceding research body, and the research parser converts the swallowed lines into queries instead of rejecting them. Consequently the plan loses an action while remaining structurally valid, so validation passes and the report describes a normal run.

Not fixed here, and no sandbox replica was built: the Prototyper is barred from modifying `src/`, and the defect lies outside the `image-inspection` slice. A fix needs both halves — a structural guard that rejects a heading appearing inside a code fence, as a sibling to the existing rationale-fence guards in `MarkdownPlanParser`, and a research-body rule that rejects heading-shaped or metadata-shaped lines instead of accepting them as queries. The artifact mutation that introduced the stray fence is a separate question: until its origin is identified, a plan written into `.teddy/sessions/` must be treated as untrusted input.

### Affected Components
- `MarkdownPlanParser` (`src/teddy_executor/core/services/markdown_plan_parser.py`): already hosts targeted fence guards, and is where a fence-swallowed-heading guard belongs.
- `parse_research_action` (`src/teddy_executor/core/services/action_parser_complex.py`): accepts any non-empty line as a query.
- `consume_content_until_next_action` (`src/teddy_executor/core/services/parser_infrastructure.py`): recognises the next action only through heading nodes.
- `ExecutionOrchestrator` and the report formatter: report the truncated plan as a normal run, so the loss is silent.
- `plan-format.md` and `plan-format-validation.md`: state the action-body contract, but nothing treats a heading inside a fence as invalid.
