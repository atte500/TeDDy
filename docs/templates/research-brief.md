<!--
Destination: spikes/research/{topic-slug}.md (or docs/project/research/{topic-slug}.md when persisted)
-->

# Research: {{Topic Title}}
- **Status:** [Planned | In Progress | Completed]
- **Confidence:** [Low | Moderate | High]
<!--
Compute Confidence strictly from observable brief state, never intuition:
- High: All core claims in Answer rest on [A1] or [B1], or at least two independent [A-C]/[1-2] sources in Evidence, AND at least one disconfirming check ran (shown by a [Disconfirm] entry in Dead Ends or a [Falsified]/[Weakened] entry in Hypotheses backed by Evidence), AND zero [Blocked] items affect Answer, AND zero [A-C]/[1-3] findings contradict Answer.
- Moderate: Answer rests on [A-C]/[1-3] or corroborated [D1] evidence and a disconfirming check ran, but lacks independent 1 corroboration, relies on a biased D source, or has minor non-core conflicts open.
- Low: Any core claim in Answer rests on [4-6] or [E-F], OR a [Blocked] entry in Dead Ends prevented verifying a core claim, OR credible [A-C]/[1-3] findings conflict on Answer, OR no disconfirming check ran.
-->
- **Target File:** [None | path/to/file.ext]

## Question
Exact question under investigation and the decision it informs.

## Answer
Bottom-line answer written in plain top-down prose using Minto Pyramid structure: lead with the main verdict, followed by logically grouped supporting reasons and the evidence backing each group. Update it in place as evidence evolves.

## Scope
Boundaries, fixed framing premises, and explicit exclusions for this investigation.

## Hypotheses
Competing answers tracked from evaluation through verification or falsification:
- `[Supported | Active | Weakened | Falsified]` — Statement of hypothesis and the observable condition that would falsify it.

## Leads
Prioritized investigation queue using one tag per entry, removed as moved to `Evidence` or `Dead Ends`:
- [ ] `[Critical]` **[Source Title or Search Query](url-if-known):** Load-bearing check required to verify or falsify an active hypothesis.
- [ ] `[Disconfirm]` **[Source Title or Search Query](url-if-known):** Adversarial search trying to break the working answer.
- [ ] `[Background]` **[Source Title or Search Query](url-if-known):** Optional context or secondary corroboration.

## Evidence
<!-- Preserve ratings legend in final document -->
> **Ratings:** Each evidence tag pairs a source reliability letter from `A` to `F` with a claim credibility digit from `1` to `6`, such as `[A1]`.
> - **Reliability:** `A` Primary · `B` Independent · `C` Reputable · `D` Biased · `E` Unreliable · `F` Unknown
> - **Credibility:** `1` Confirmed · `2` Probably · `3` Possibly · `4` Doubtful · `5` Improbable · `6` Uncorroborated

- `[A1]` **[Source Title](exact-url-or-repo-path):** Verbatim fact, quote, or measurement verified directly from the full source.

## Dead Ends
Ruled-out queries, unreadable blockers, and empty disconfirming searches using one tag per entry:
- `[Excluded]` **[Source Title or Search Query](url-if-applicable):** Checked and discarded because it is stale, circular, SEO spam, or refuted by stronger evidence.
- `[Blocked]` **[Source Title or Search Query](url-if-applicable):** Unreadable or exhausted primary data leaving a gap in `Answer`.
- `[Disconfirm]` **Query "exact search query":** Adversarial search executed against the leading answer that returned zero credible counter-evidence.
