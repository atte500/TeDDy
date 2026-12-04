<!--
Destination: docs/project/milestones/MM-{milestone-slug}.md
Naming: MM = Sequential Milestone Number (e.g. 01, 02).
-->

# Milestone: {{Milestone Title}}
- **Status:** [Planned | In Progress | Completed]
- **Depends On:** [None | links]
- **Specs:** [links]
- **Prototype:** [None | link]

## Motivation
The Why: Problem definition, customer motivation, and measurable value delivered by this milestone.

## Requirements
The What: Functional and technical capabilities required to deliver the motivation.
1. **Requirement 1:** Description of capability or outcome.
2. **Requirement 2:** Description of capability or outcome.

## Constraints
Technical limitations, architectural boundaries, cross-slice dependencies, or explicit non-goals.
- **Constraint 1:** Description of boundary or exclusion.

## Key Unknowns

**Format:**
- [ ] [Tag] Title: Description of the unknown. Design Sensitivity.

**Taxonomy:**
- `[Domain]` = Ambiguities in business rules, policy decisions, domain definitions, or scope boundaries. Resolve by asking the user directly.
- `[Technical]` = External dependencies, third-party libraries, APIs, internal state machines, complex algorithms, concurrency, performance, or data storage. Resolve via works-like prototypes.
- `[Functional]` = User-facing ergonomics, CLI flags, terminal rendering, interactive flows, or layout aesthetics. Resolve via looks-like prototypes.
- `[Harness]` = Uncertainties about how the automated test suite can deterministically trigger, isolate, and observe planned behaviors or ambient environmental/boundary gates without global patching. Resolve via test-runner probes.

**Mandatory De-risking Triggers (must include, but are not limited to):**
1. Log any new or modified integration with an external system, library, API, or storage layer as `[Technical]`.
2. Log any new or modified user interaction, CLI flags, terminal formatting, or interactive UX flow as `[Functional]`.
3. Log any ambiguity in a new or modified business rule, policy, or scope boundary not already settled in specs or user alignment as `[Domain]`.
4. Log any planned behavior or boundary gated on ambient runtime/environment state as `[Harness]`, proving how the test suite will deterministically drive and observe every branch.

**Exclusion:** Do not log unknowns that can be verified by reading existing code, library docs, or the existing Test Harness; record settled facts under `Constraints` instead.

**Design Sensitivity:** For every unknown, record a one-line Design Sensitivity stating how the design or requirements react to each resolution (e.g., "if this resolves as X → approach holds; if Y → constraint/spec changes").

## Slices
Split broad requirements across all layers into small, orthogonal vertical slices, each delivering independently verifiable, composable, and extensible functionality. List one unbolded checkbox per slice, and check a box `[x]` only once the slice document records `Status: Completed`; the milestone is complete when every box is checked.
- [ ] [MM-01-slice-slug](../slices/MM-01-slice-slug.md): Minimal standalone end-to-end path.
- [ ] [MM-02-slice-slug](../slices/MM-02-slice-slug.md): Independent capability.
- [ ] [MM-03-slice-slug](../slices/MM-03-slice-slug.md): Extension building on MM-01.
