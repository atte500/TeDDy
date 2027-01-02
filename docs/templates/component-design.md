<!--
Destination: docs/architecture/{boundary}/{layer}/{component-name}.md
Scope: Create only for Ports (`core/ports/inbound`, `core/ports/outbound`), Core Services (`core/services`), and Adapters (`adapters/inbound`, `adapters/outbound`). Do not create for domain DTOs/value objects/exceptions (`core/domain`), stateless utilities (`core/utils`), or Test Harness modules (`tests/harness`).
-->

# Component Design: {{Component Name}}
- **Status:** [Planned | Implemented | Refactoring]
- **Classification:** [Core Inbound Port | Core Outbound Port | Core Service | Inbound Adapter | Outbound Adapter]
- **Source:** [`src/path/to/file.ext`](/src/path/to/file.ext)

## Purpose
1-2 sentences summarizing the core responsibility, strategic intent, and boundary role of this component, avoiding leaky implementation details.

## Consumers
Upstream callers, controllers, or services that depend on or invoke this component:
- [`CallerComponent`](./path/to/caller.md): Invokes this component to execute [workflow/operation].

## Dependencies
Specify every dependency as a constructor-injected outbound Port or composition-root dependency so tests can substitute in-memory fakes and drive every branch without global patching:
- [`DependencyComponent`](./path/to/dependency.md): Injected via constructor to fulfill [outbound operation].

## Class Invariants
Conditions that must hold true throughout the component lifecycle. If stateless, state: `None — stateless component.`
- `invariant_statement`: description of condition.

## Inbound Ports
Use-case interfaces or API signatures this component exposes to consumers:
- **`PortName`**: Signature and operations provided.

## Outbound Ports
Dependency contracts this component requires injected:
- **`PortName`**: Signature and operations consumed.

## Data Contracts
Specify boundary contracts in full: data transfer objects (fields, types, constraints) and custom domain or boundary exceptions (inheriting from the project root base exception rather than bare `Exception` or generic built-in types). Model closed discrete states, mutually exclusive flags, and fixed domain taxonomies as typed enumerations, unions, or value objects on the contract fields and signatures themselves rather than boolean flags or raw primitives. Keep open or extensible data-driven identifiers, such as content IDs, hook names, or tokens, as validated strings, and avoid positional integer enums across persistence or wire boundaries where reordering silently corrupts data:
- **`DtoOrPayloadName`**: Structure, fields, types, and constraints.
- **`DomainErrorName`**: Specific error type, payload attributes, and base class hierarchy (inheriting from the project root base exception).

## Operations
Public method specifications. Avoid pseudocode; specify signatures, preconditions, postconditions, and error modes:

### `method_name(args) -> ReturnType`
- **Preconditions:** What must hold before calling (validated via guard clauses or runtime assertions).
- **Postconditions:** What is guaranteed upon successful return.
- **Exceptions:**
  - `DomainErrorName`: Trigger condition for domain-specific failure.
  - `TranslatedErrorName`: Downstream dependency failure mapped to an internal exception to prevent leaky abstractions.
