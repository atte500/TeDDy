<div align="center">

<p align="center">
  <img src="https://raw.githubusercontent.com/atte500/teddy/main/assets/banner.png" alt="TeDDy: The SWE Harness - Because coding != software engineering" width="100%"/>
</p>

<p align="center">
  <a href="https://pypi.org/project/teddy-cli/"><img src="https://img.shields.io/pypi/v/teddy-cli?color=blue&style=flat-square" alt="PyPI version" /></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.11+-blue.svg?style=flat-square" alt="Python 3.11+" /></a>
  <a href="https://github.com/atte500/teddy/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-purple.svg?style=flat-square" alt="License: AGPL-3.0" /></a>
</p>

```bash
uv tool install teddy-cli
```

<p align="center">
  <img src="https://raw.githubusercontent.com/atte500/teddy/main/assets/demo.gif" alt="TeDDy TUI Demo" width="100%" style="max-width: 100%; height: auto;" />
</p>

[Motivation](#motivation) &bull; [Core Principles](#core-principles) &bull; [Video Walkthrough](#video-walkthrough) &bull; [Getting Started](#getting-started) &bull; [Usage](#usage) &bull; [Advanced Usage](#advanced-usage) &bull; [FAQ](#frequently-asked-questions) &bull; [Support](#support)

</div>

## Motivation

AI made writing code almost free. So why does building (good) software with agents feel **more** exhausting?

At first, it feels like magic. You vaguely describe a feature, let the agent run, and minutes later it just works! Tests pass, and the output looks solid. Then you look closer. It broke something apparently unrelated, ignored an architectural pattern you had established, or botched a requirement you forgot to spell out. You re-prompt to patch that issue, and the patch breaks something else. Switch to a second agent and it loses the context and corrections from the first. Soon you are stuck in whack-a-mole, passing context and corrections between agents instead of focusing on solving the real problems and getting better at your craft.

To keep things from breaking, teams are leaning harder on review. That shows up in [Bain's 2026 Technology Report](https://www.bain.com/insights/the-missing-architecture-for-agentic-software-development-technology-report-2026/) (a survey of 293 senior tech leaders): developers complete roughly a fifth more tasks (21%), while review time nearly doubles (91%). Using AI to review AI can catch some issues autonomously, but with diminishing returns while pulling you even further out of the loop. As Bain puts it, *"the limiting factor has shifted from the model to the connective architecture around it,"* and companies that speed up coding without fundamentally rethinking the surrounding process *"don't compound their gains; they redistribute their pain."*

### Why `coding != software engineering`

In 1986, Fred Brooks wrote [*No Silver Bullet*](https://www.cs.unc.edu/techreports/86-020.pdf), splitting software work into two parts:

- **Essential complexity:** working out what the software should actually do (problem finding, specification, design, and experimentation).
- **Accidental complexity:** the friction of expressing those decisions in code and managing the surrounding infrastructure and delivery plumbing (like CI/CD, builds, and tooling).

Brooks argued that work on accidental complexity is no longer most of the effort, so even shrinking it to zero won't deliver an order-of-magnitude leap on its own. He was skeptical of 1980s AI and clearly underestimated how capable modern LLMs would become. Yet his analysis still holds.

Because LLMs are trained on well-defined tasks with clear objectives and verifiable outcomes, they become the proverbial hammer which sees every problem as a nail. As [fast.ai's essay on problem finding](https://www.fast.ai/posts/2026-12-09-problem-finding/) notes, current AI workflows risk *"optimizing confidently in a subspace that does not contain what we most need to find, while filtering out exploratory work from which unexpected solutions have historically emerged."*

In software engineering, finding the right problem to solve matters far more than solving it optimally. Real engineering happens in a fuzzy space where your understanding of the problem and the design of the solution **co-evolve** as you iteratively build, experiment, and learn. In this process, LLMs are ill-suited to replace software engineers in making those judgment calls.

### Humans at the Center, Extended by AI

> *"Why not take advantage of what humans are good at and what computers are good at, as opposed to trying to automate humans away?"*
>
> Rachel Thomas, ICML 2019 AutoML Workshop keynote (quoted in [fast.ai](https://www.fast.ai/posts/2026-12-09-problem-finding/))

Most agent setups put AI at the center and force humans to bend backwards to accommodate it and fill in its gaps. TeDDy flips that. It builds an ergonomic, human-centered software delivery lifecycle around you, where the role of AI is to facilitate the discovery process and assist in the implementation once requirements are defined well enough.

This mirrors Brooks' most forward-looking idea in [*No Silver Bullet*](https://www.cs.unc.edu/techreports/86-020.pdf): **expert systems**, programs combining a general inference engine (like today's LLMs) with a structured knowledge base of domain specialists' rules for that engine to draw on. Citing Edward Feigenbaum, Brooks wrote that *"the power of such systems does not come from ever-fancier inference mechanisms, but rather from ever-richer knowledge bases that reflect the real world more accurately."* Put simply, better models alone won't fix a bad process. Brooks added that such a system's greatest contribution is *"to put at the service of the inexperienced programmer the experience and accumulated wisdom of the best programmers."*

TeDDy is designed to work as that kind of expert system. It ships with opinionated defaults distilled from established software engineering practices, and it is built so you can fold your own domain expertise into your repo's rules, prompts, templates, and checks, strengthening the system around your agents alongside you. That treats the software development life cycle as a continuously improved product (another core takeaway from [Bain's report](https://www.bain.com/insights/the-missing-architecture-for-agentic-software-development-technology-report-2026/)). TeDDy is built as a community project: any improvements shared back upstream make the defaults better for everyone else too. As Brooks put it in *No Silver Bullet* (echoing Euclid): *"There is no royal road, but there is a road."*

> [!NOTE]
> **TeDDy is built with TeDDy.** Browse the codebase itself to see how a project built this way is structured, starting with [`docs/architecture/ARCHITECTURE.md`](https://github.com/atte500/teddy/blob/main/docs/architecture/ARCHITECTURE.md) (and [`docs/project/PROJECT.md`](https://github.com/atte500/teddy/blob/main/docs/project/PROJECT.md) for what is still planned).

---

## Core Principles

1. **Markdown as the interface.** Inspired by [Obsidian](https://obsidian.md/), plain Markdown documents mediate the entire workflow, from short-lived turn-by-turn responses and tool calls to long-lived specs, architecture contracts, and milestones. You read, edit, and diff them in your own editor instead of trapping decisions inside an ephemeral chat.
2. **Local-first ownership.** Inspired by the [UNIX philosophy](https://en.wikipedia.org/wiki/Unix_philosophy) of small, sharp tools, TeDDy runs inside your existing repository with no cloud dependencies, proprietary databases, or telemetry. Instead of reinventing the wheel or pulling you into an isolated environment designed for vendor lock-in, it works alongside the tools you already use, like your terminal, editor, and Git.
3. **Simple interface, deep control.** Inspired by [Git](https://git-scm.com/)'s split between high-level commands and low-level building blocks, TeDDy lets you drive your workflow at the level of abstraction you need: simple defaults to get started quickly, with deep customization down to individual prompts, templates, and plain-text turn records when you want it.

### The Software Delivery Lifecycle

At the heart of TeDDy is iterative, incremental software engineering applied to the two kinds of problems software development can face: technical defects and misalignment issues. Each part is designed to help prevent them before they happen altogether, or at least catch them early when they do to limit the damage.

- **Technical defects** happen when code matches your intent, yet breaks on edge cases or introduces bugs. To prevent them, TeDDy uses **Design by Contract**, defining explicit preconditions, postconditions, and assertions so invalid states fail loudly at the boundary instead of spreading silently. Alongside it, **Hexagonal Architecture** isolates core business logic behind ports and adapters, keeping framework, CLI, and I/O changes from leaking into and corrupting the core. When bugs still slip through, **TDD** mitigates them: writing a failing test before touching code forces each behavior to be verified as you go, and builds a layered suite of fast tests that catch regressions whenever a later change breaks an existing assumption.

- **Misalignment issues** happen when code works (tests pass, no crashes), yet doesn't match what you actually needed, including when it's solving the wrong problem in the first place. To prevent them, TeDDy uses throwaway [**spikes**](https://en.wikipedia.org/wiki/Spike_(software_development)) (an Extreme Programming practice) and prototypes to turn uncertain technical assumptions and user flows into quick experiments before committing to requirements. When misalignment still surfaces during delivery, **vertical slices** mitigate it: instead of building one layer at a time (and discovering a mismatch only once everything is wired together at the end), each slice delivers one small feature end to end so real feedback lands early and shapes what comes next.

<p align="center">
  <img src="https://raw.githubusercontent.com/atte500/teddy/main/assets/matrix.png" alt="Workflow Matrix" width="100%" />
</p>

### Agents & Templates

Rather than forcing a rigid linear pipeline, TeDDy's SDLC is composed of two kinds of modular building blocks: **templates** (analogous to data structures holding state and decisions) and **agents** (each with a designated workflow, analogous to algorithms operating on those data structures):

| Agent                                                                                                                  | Relevant Templates                                                                                                                                                                                                                                           | What it does                                                                                                                                  |
| :--------------------------------------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------- |
| [**Pathfinder**](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/config/prompts/pathfinder.md) | [`milestone.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/milestone.md), [`specification-document.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/specification-document.md) | Aligns incoming requests with product goals, drafts milestones (capturing Key Unknowns), and records permanent system invariants in specs.    |
| [**Prototyper**](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/config/prompts/prototyper.md) | [`milestone.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/milestone.md)                                                                                                                                             | Resolves Key Unknowns in a milestone through throwaway spikes before design decisions are locked in.                                          |
| [**Architect**](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/config/prompts/architect.md)   | [`component-design.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/component-design.md), [`vertical-slice.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/vertical-slice.md)   | Defines Ports & Adapters contracts and splits a milestone into small, end-to-end vertical slices.                                             |
| [**Developer**](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/config/prompts/developer.md)   | [`vertical-slice.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/vertical-slice.md)                                                                                                                                   | Works through each vertical slice one deliverable at a time using TDD (red-green-refactor), keeping every commit green.                       |
| [**Debugger**](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/config/prompts/debugger.md)     | [`case-file.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/case-file.md)                                                                                                                                             | Reproduces bugs with minimal scripts, documents its hypothesis-driven investigation, and proves fixes on isolated replicas before committing. |

Beyond agents and templates, TeDDy ships with plain-text defaults for your repository that you can customize without touching application code:

- **Governance Rules ([`PROJECT.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/PROJECT.md) & [`ARCHITECTURE.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/ARCHITECTURE.md)):** Roadmaps, principles, system invariants, and component boundaries read on every turn.
- **Tooling ([`tooling.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/tooling.md)):** Standard commands (test, commit, push, CI watch, logs) routed through your repo's task runner (e.g., `justfile`), documented in `PROJECT.md` so that agents can run them without hardcoding tool commands inside prompts.
- **Automated Checks ([Git hooks](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/pre-commit.md) & [CI](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/ci.md)):** Pre-commit auto-fixers, the post-commit test gate, and platform CI checks live separately from prompts so mechanical rules stay enforced consistently.

### Why Not Just Use...

<details>
<summary><strong>...Spec-driven development?</strong></summary>

<br />

The idea behind spec-driven development is to reduce misalignment by defining everything upfront before writing code. In practice, that tends to recreate the [waterfall model](https://en.wikipedia.org/wiki/Waterfall_model), producing rigid designs that leave little room to explore or adapt when constraints surface during implementation.

TeDDy still uses specs, but only for permanent system rules (formats, protocols, and boundaries) once the problem and solution spaces are explored and requirements are well understood. Feature work isn't locked in upfront; it is delivered iteratively and incrementally so the design can adapt and grow organically.

</details>

<details>
<summary><strong>...Skill.md files?</strong></summary>

<br />

Skill files work best as reusable instructions for recurring tasks. Using them to coordinate every micro and macro step of an entire software delivery lifecycle quickly becomes unmanageable. Even more cohesive skill packs (like the community-authored [andrej-karpathy-skills](https://github.com/multica-ai/andrej-karpathy-skills), Matt Pocock's [skills](https://github.com/mattpocock/skills), or the [BMad Method](https://github.com/bmad-code-org/BMAD-METHOD)) run into a second constraint: their instructions sit on top of the host tool's base prompt, where they can conflict with your own rules and change behavior unexpectedly under upstream updates.

TeDDy separates process from state instead of burying both in ad-hoc instructions. Its agents embed coherent, interacting workflows directly at the system prompt level, while shared templates act as persistent Markdown data structures holding plans, contracts, and working state across turns. For recurring tasks outside the main SDLC, we recommend using skill files alongside TeDDy by passing them as context with `-c`. You can also [use TeDDy's prompts and templates inside other coding harnesses](#alternative-workflows), keeping those inconsistencies and trade-offs in mind.

</details>

<details>
<summary><strong>...more automation, tests, or AI code reviews?</strong></summary>

<br />

Automated tests and checks are engineering best practice, and AI code reviews can help further (though with diminishing returns). Still, even when code passes every check, they cannot tell you whether you solved the right problem or chose the right trade-off.

TeDDy runs automated pre-commit hooks, local test suites, and CI/CD pipelines directly inside an iterative, incremental workflow built to prevent and mitigate both technical defects and misalignment by design, rather than bolting checks on as an add-on.

</details>

---

## Video Walkthrough

<p align="center">
  <a href="https://www.youtube.com/watch?v=2j2fvRBGtag">
    <img src="https://images.weserv.nl/?url=https://img.youtube.com/vi/2j2fvRBGtag/maxresdefault.jpg&w=720&h=405&fit=cover" alt="Video Walkthrough" width="650" />
    <br>
    <img src="https://img.shields.io/badge/YouTube-Watch%20Here-red?style=for-the-badge&logo=youtube" alt="Watch on YouTube" /><br/><br/>
  </a>
</p>

---

## Getting Started

### Prerequisites

- Python 3.11 or later
- `uv` (recommended) or `pip` (included with Python)

### Install TeDDy

```bash
uv tool install teddy-cli
```

### Try It Out

The simplest way to try TeDDy right away is with the Debugger agent:

```bash
teddy start -a debugger -y -m "Investigate why <symptom> happens"
```

Here is what the agent is designed to do:

1. **It reproduces the failure first** with a minimal script that reliably triggers the bug.
2. **It follows the scientific method,** iterating on hypotheses and documenting the discovery process as it goes.
3. **It proves the fix,** then presents the root cause and waits for your approval before committing.

---

## Usage

### Starting and Resuming Sessions

```bash
# Start a session (opens the plan reviewer before executing)
teddy start

# Skip the plan review and run every action (yolo run)
teddy start -y

# Start with a specific agent and prompt
teddy start -a architect -m "Plan the auth module"

# Resume the most recent session
teddy resume

# Resume a specific session by slug or path
teddy resume my-feature-branch
teddy resume .teddy/sessions/20260825_151900-my-feature-branch

# Resume an ongoing session with a different agent persona
teddy resume -a developer
```

Interrupt a running session with `q` or `Ctrl+C` at any time. The action currently in flight stops immediately, remaining actions are skipped, and the report is written to preserve the audit trail.

Resume with additional instructions:

```bash
teddy resume -m "your next instruction"
```

Pass an empty message to be prompted instead, so you can write a multi-line instruction in your editor (press `e` at the prompt):

```bash
teddy resume -m ""
```

### Optional Flags

| Parameters                 | Short | Description                                                                                                                                 |
| :------------------------- | :---: | :------------------------------------------------------------------------------------------------------------------------------------------ |
| `--message`                | `-m`  | Initial instruction to pass directly to the agent.                                                                                          |
| `--agent`                  | `-a`  | Select agent persona. Default: `pathfinder` (`assistant` in pipeline mode).                                                                 |
| `--context`                | `-c`  | Supply additional context files or directories. Repeatable (`-c "a.py" -c "b.md"`).                                                         |
| `--pipeline`               | `-p`  | Pipeline mode. Skips the plan review, requires `-m`, exits immediately after the first message turn, and defaults to the `assistant` agent. |
| `--yolo`                   | `-y`  | Skip the plan review and execute all actions. To make this the default, set `yolo_default: true` in `.teddy/config.yaml`.                   |
| `--no-yolo`                | `-n`  | Review the plan in the TUI before executing (default).                                                                                      |
| <nobr>`--max-turns`</nobr> |       | Maximum turns for a yolo run. Overrides `guardrails.max_turns` in `.teddy/config.yaml`.                                                     |
| <nobr>`--max-cost`</nobr>  |       | Maximum session cost in dollars for a yolo run. Overrides `guardrails.max_session_cost` in `.teddy/config.yaml`.                            |
| `--model`                  |       | Override the configured model for this session; the override persists across resumes.                                                       |

### Command Reference

| Subcommand   | Description                                                                                                                              |
| :----------- | :--------------------------------------------------------------------------------------------------------------------------------------- |
| `init`       | Initialize workspace with defaults. Pass `prompts`, `config`, or `templates` to overwrite specific assets.                               |
| `start`      | Start an agent session.                                                                                                                  |
| `resume`     | Resume an existing session.                                                                                                              |
| `update`     | Check for updates and display upgrade instructions.                                                                                      |
| `execute`    | Execute a Markdown plan (reads from clipboard if no path is provided).                                                                   |
| `context`    | Export context payload (system info, git status, file tree, `init.context`). Add ad-hoc files with `-c` and skip defaults with `--only`. |
| `get-prompt` | Output the composed system prompt (agent instructions plus the shared response protocol).                                                |

> [!NOTE]
> By default, `execute` and `context` copy output to the clipboard. Use `--no-copy` to bypass.

### Alternative Workflows

<details>
<summary><strong>Using TeDDy's Prompts & Templates in Other Harnesses</strong></summary>

<br />

TeDDy's engineering methodology is portable. If your team uses Claude Code, Cursor, Windsurf, or Aider, you can reuse the prompts and templates there (keeping in mind potential conflicts with the host tool's hidden base prompt):

1. **System Instructions:** Copy your desired agent workflow prompt from `.teddy/prompts/` (e.g., `developer.md` or `architect.md`) into your tool's custom instruction file (such as `CLAUDE.md` or `.cursorrules`).
2. **Artifact Standards:** Keep `docs/templates/` and `docs/project/` in your repository so agents read the templates for specs, roadmaps, and vertical slices.
3. **Execution Tooling:** Standardize commands through a task runner (`justfile`, `Makefile`, etc.) documented in `docs/project/PROJECT.md`.

</details>

<details>
<summary><strong>Chat-Oriented Workflow (CHOP)</strong></summary>

<br />

You do not need API keys or per-token billing to use TeDDy. If you already have an active subscription (ChatGPT, Claude, Gemini, etc.), you can also use TeDDy to practice **[Chat-Oriented Programming (CHOP)](https://arxiv.org/html/2510.10819v1#S2.2)** from your web browser.

TeDDy packages your workspace context into a single clipboard payload, and the agent prompts instruct the model to automatically format its response as an executable, self-contained Markdown plan.

1. **Set the system instructions:** Copy your chosen agent persona's prompt with `teddy get-prompt <agent_name>` and paste it into your web interface's system prompt or custom instructions field.
2. **Bundle project context:** Export your workspace context to the clipboard with `teddy context`. This bundles system information, current git status, project structure, the full verbatim contents of all files listed in `.teddy/init.context`, and the runtime section into a single Markdown payload.
3. **Prompt the AI:** Paste the context payload into the chat alongside your task request. Guided by the system instructions, the model will automatically structure its response as an executable Markdown plan.
4. **Apply changes:** Copy the full Markdown plan to your clipboard and run `teddy execute` to validate, review diffs, and apply approved changes automatically, or copy and run individual snippets manually as you would in standard CHOP.
5. **Report back:** When `teddy execute` finishes, it automatically copies a concise execution report back to your clipboard to paste into the chat.

</details>

<details>
<summary><strong>Exporting Context (<code>teddy context</code>)</strong></summary>

<br />

`teddy context` bundles system information, git status, project structure, file contents, and the runtime section into a single Markdown payload. It copies the payload to the clipboard unless you pass `--no-copy`.

Pass `-c/--context` to add ad-hoc values for a single run. The flag is repeatable. Explicit values extend the default set from `.teddy/init.context` rather than replacing it.

```bash
# Add two files beside the default init.context entries
teddy context -c "README.md" -c "src/app.py"

# Export only the chosen files and skip the default set
teddy context --only -c "README.md"

# Export the payload without any file contents
teddy context --only
```

A `-c` value resolves by kind. A directory expands recursively. A URL is fetched instead of resolved on disk. A file named `<name>.context` is treated as a manifest: the command reads one path per line, skips blank lines and `#` comments, and expands each entry. Any other file is embedded verbatim.

```bash
teddy context -c "review.context"
```

`--only` skips the default set and the session scopes. With no `-c` value the explicit set is empty, so the payload carries system information, git status, project structure, and the runtime section but no `Resource Contents` section.

</details>

---

## Advanced Usage

### Utility Agents

Beyond the core software delivery lifecycle agents, TeDDy ships three standalone personas invoked with `-a <name>` for tactical work, communication, and research:

| Agent                                                                                                                    | Relevant Templates                                                                                                                 | What it does                                                                                                                                            |
| :----------------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------ |
| [**Assistant**](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/config/prompts/assistant.md)       | None                                                                                                                               | Executes tactical chores, one-off scripts, document updates, and simple file edits via a fast iterative loop. Default agent in `--pipeline` mode.       |
| [**Communicator**](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/config/prompts/communicator.md) | [`communication-brief.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/communication-brief.md) | Shapes raw ideas into clear, action-driving messages by researching the audience, drafting iteratively from the opening lead, and pruning clutter.        |
| [**Researcher**](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/config/prompts/researcher.md)     | [`research-brief.md`](https://github.com/atte500/teddy/blob/main/src/teddy_executor/resources/templates/research-brief.md)           | Produces evidence-graded answers by verifying primary sources, testing competing hypotheses, hunting for disconfirming evidence, and tracking dead ends. |

### Workspace Layout

On first run, TeDDy creates a `.teddy/` directory (ignored by Git by default) in your project root holding your configuration (`config.yaml`), agent prompts (`.teddy/prompts/`), and session history. To reset any of those files to their bundled defaults, use the `teddy init` subcommands (`teddy init prompts`, `teddy init config`, or `teddy init templates`; bare `teddy init` will not overwrite existing files). See [Command Reference](#command-reference).

Each session lives in `.teddy/sessions/<session-name>/`, with numbered turn directories storing `input.md`, `plan.md`, and `report.md` so every turn remains inspectable in plain text. When composing a system prompt from `.teddy/prompts/`, TeDDy appends its shared response protocol automatically (saving the composed prompt inside the session folder); a custom prompt containing `<response_format>` opts out of that shared protocol.

### Configuration (`.teddy/config.yaml`)

The first execution of `teddy start` runs an interactive setup to configure your API key and preferred editor. For deeper customization, edit `.teddy/config.yaml`. All `llm.*` settings pass directly through to [LiteLLM](https://docs.litellm.ai/docs/completion/input), allowing you to route to cloud providers or local endpoints (Ollama, llama.cpp, or any OpenAI-compatible server via `api_base`). The config file also lets you adjust your external editor, command execution timeouts, diff similarity thresholds, and automated context pruning budgets.

To route one agent persona to its own model while `llm.*` stays the shared default, add an `agents` block. The effective model resolves from the `--model` flag first, then `agents.<persona>.model`, then `llm.model`, and every key the persona omits still falls back to the global `llm` block. `--model` replaces only the `model` key, so a persona-level `api_key` or `api_base` still applies. The merge is one level deep: a mapping-valued key such as `extra_headers` replaces the global value wholesale rather than merging key by key. An empty or whitespace-only persona model falls back to `llm.model`, and persona names match case-insensitively.

```yaml
llm:
  model: "openai/gpt-4o"
  timeout: 300
agents:
  architect:
    model: "anthropic/claude-sonnet-4-5"
```

The API-key setup prompt reads only the global `llm.api_key`, so a persona-level `api_key` does not suppress it: when `llm.api_key` is empty the prompt still fires, and validation then reports against the merged key.

### Environment Variables

TeDDy checks the following process environment variables at startup and during a session.

| Variable                 | Purpose                                                                                                                                                     |
| :----------------------- | :---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `TEDDY_LLM_API_KEY`      | The LLM API key. The bundled `config.yaml` default references it as `llm.api_key: "${TEDDY_LLM_API_KEY}"`. A shell value wins over the `.teddy/.env` value. |
| `EDITOR`                 | Fallback editor command when `editor` is unset in `.teddy/config.yaml`.                                                                                     |
| `TEDDY_DIFF_TOOL`        | Overrides the auto-detected diff viewer.                                                                                                                    |
| `TEDDY_MAX_TURNS`        | Overrides the maximum number of turns for a yolo run.                                                                                                       |
| `TEDDY_MAX_SESSION_COST` | Overrides the maximum session cost in dollars for a yolo run.                                                                                               |

TeDDy also interpolates any `${VAR}` or `${VAR:-default}` token in `.teddy/config.yaml` against `.teddy/.env` layered under the process environment, so you can reference your own secrets from config values.

### Using TeDDy in CI

TeDDy is safe to run in non-interactive environments. When stdin is not a terminal, TeDDy skips the API-key and editor setup prompts automatically, so no command blocks waiting for input.

To run TeDDy in a pipeline, set `TEDDY_LLM_API_KEY` in the environment and pass `--pipeline` (`-p`), which skips the plan review, requires `-m`, exits after the first message turn, and defaults to the `assistant` agent.

```bash
TEDDY_LLM_API_KEY="$OPENROUTER_API_KEY" teddy start --pipeline -m "do the thing"
```

### Installing Experimental Versions

To install the latest development pre-release directly from PyPI:

```bash
uv tool install teddy-cli --prerelease allow
```

To move an existing install onto the latest pre-release:

```bash
uv tool upgrade teddy-cli --prerelease allow
```

`uv tool upgrade` re-resolves the requirement recorded in the tool receipt, so an install from a fork or a private index keeps its source, whereas a forced reinstall resets it to the default index. When the upgrade applies a new version, uv records `prerelease = "allow"` in the receipt, so later bare `uv tool upgrade teddy-cli` runs keep following pre-releases.

> [!WARNING]
> Experimental versions are published as PEP 440 dev pre-releases on PyPI and may include breaking changes or unstable features. To move back to the stable channel, run `uv tool upgrade teddy-cli --prerelease disallow`.

### Installing From a Fork or Private Index

TeDDy can run from a fork or a private package index, and the update check can follow the same source. Because the version check reads the installed `teddy-cli` distribution metadata, every install shape must keep the distribution name `teddy-cli` (a git install, a local wheel, and a private index all do).

Install from a git URL:

```bash
uv tool install git+https://github.com/<you>/teddy
```

Install from a private index:

```bash
uv tool install teddy-cli --default-index https://packages.example.com/simple
```

Then point the update check at your own source by setting `update.index_url` in `.teddy/config.yaml`.

The source only needs to be PyPI-JSON-shaped. A static `version.json` served from your fork's repository works too, as long as it carries `{"info": {"version": "x.y.z"}}`.

---

## Frequently Asked Questions

<details>
<summary><strong>Can I use TeDDy on an existing (brownfield) codebase?</strong></summary>

<br />

Yes. No rewrite, migration, or folder restructuring is required. TeDDy creates a `.teddy/` directory in your project root for prompts, configuration, and local session logs (ignored by Git by default). When agents write plans, bug case files, or throwaway experiments, they also use `docs/project/` and `spikes/`.

You don't need to adopt the full workflow on day one. A low-risk place to start on a brownfield repo is [trying the Debugger to investigate and fix a bug](#try-it-out).

</details>

<details>
<summary><strong>Does TeDDy collect telemetry or phone home?</strong></summary>

<br />

No. TeDDy collects zero telemetry, zero analytics, and runs no background tracking. All requests go directly to whichever LLM provider or local endpoint you configure in your local config file.

By default, OpenRouter requests include attribution headers (`HTTP-Referer` and `X-OpenRouter-Title`) to credit usage to TeDDy on OpenRouter rankings. Set `llm.extra_headers: null` in `.teddy/config.yaml` to opt out. Other providers ignore these headers.

</details>

<details>
<summary><strong>Which models and providers are supported?</strong></summary>

<br />

TeDDy uses [LiteLLM](https://docs.litellm.ai/) under the hood. You can route to any provider supported by LiteLLM, including OpenRouter, Anthropic, OpenAI, and Google Gemini. For local models, it supports Ollama, vLLM, LM Studio, llama.cpp, and any OpenAI-compatible endpoint.

</details>

<details>
<summary><strong>Does TeDDy support MCP (Model Context Protocol)?</strong></summary>

<br />

Not as a built-in client, however agents can execute plain shell commands, so anything with a CLI is callable directly and an MCP server is already reachable as a subprocess speaking JSON-RPC over stdio. Tooling runs through your repository's task runner (`justfile`, `Makefile`, etc.), whose commands and usage are documented in `PROJECT.md`, so an agent finds and calls whatever is exposed there without any system prompt changes.

Since its [2026-07-28 revision](https://modelcontextprotocol.io/specification/2026-07-28), the protocol is stateless by design, meaning there is no handshake to complete and no session to keep alive: every request is self-contained, carrying its own protocol version and capabilities.

</details>

<details>
<summary><strong>How do teams collaborate with TeDDy?</strong></summary>

<br />

All strategic artifacts created by agents (roadmaps in `docs/project/`, component designs, and vertical slices) are saved directly in your repository's `docs/` directory and committed to Git like regular code. The internal `.teddy/` directory is ignored by default, keeping private session logs and environment credentials local to each developer.

In a team, assign one independent **Milestone** per developer (with no unmet dependencies or overlapping boundaries) and merge completed **Slices** back to `main` continuously so branches stay short-lived. Within a milestone, a developer can run multiple agents in parallel worktrees on independent slices whose prerequisites are done. Because planning is iterative, newly discovered requirements or details can be added to an active milestone as slices are verified.

</details>

<details>
<summary><strong>Are there hidden fees? How is TeDDy licensed and monetized?</strong></summary>

<br />

There are no subscriptions, hidden fees, or token markups. You bring your own API keys or local models and pay providers directly at standard rates with zero middleman.

TeDDy is completely free software under the AGPL-3.0 license. As a copyleft license, if you modify and distribute TeDDy itself, your changes must also be open-sourced under the AGPL. However, using TeDDy as a development harness to write your own software does not affect your codebase; you fully own all code generated by the agents under whatever license you choose.

The tool itself is not monetized. If your team needs custom agent architectures, workflow design, or dedicated onboarding support, professional consulting is available at [raphael@atteritano.ch](mailto:raphael@atteritano.ch).

</details>

---

## Support

<div align="center">

If you find TeDDy useful, consider giving it a star!

<p align="center">
  <a href="https://github.com/atte500/teddy"><img src="https://img.shields.io/github/stars/atte500/teddy?style=flat-square&logo=github&label=Star%20TeDDy" alt="GitHub stars" /></a>
  <a href="https://www.youtube.com/@xCogito-tv"><img src="https://img.shields.io/badge/YouTube-@xCogito--tv-red?style=flat-square&logo=youtube" alt="YouTube" /></a>
  <a href="mailto:raphael@atteritano.ch"><img src="https://img.shields.io/badge/Email-raphael%40atteritano.ch-blue?style=flat-square&logo=gmail" alt="Email" /></a>
</p>

</div>
