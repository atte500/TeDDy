from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from teddy_executor.core.domain.models import ProjectContext
from teddy_executor.core.domain.models.exceptions import (
    EmptyModelResponseError,
    ImageRejectionCandidateError,
)
from teddy_executor.core.domain.models.project_context import ImageAttachment
from teddy_executor.core.ports.outbound.llm_client import LlmApiError, MessageContent
from teddy_executor.core.utils.image_tokens import correct_image_token_total
from teddy_executor.core.utils.images import (
    image_reference_line,
    image_request_label,
    image_unsupported_line,
    to_data_url,
)
from teddy_executor.core.domain.models.config_schema import (
    resolve_agent_llm_overrides,
    resolve_effective_model,
)
from teddy_executor.core.ports.inbound.planning_use_case import IPlanningUseCase
from teddy_executor.core.utils.action_modes import (
    allowed_actions_for,
    resolve_action_mode,
)
from teddy_executor.core.utils.interruptible_call import run_interruptible
from teddy_executor.core.utils.money import (
    format_cached_share,
    format_cost_usd,
    resolve_session_cost,
)
from teddy_executor.core.utils.paths import session_root_from_turn_dir


def waiting_label(agent_name: str) -> str:
    """Return the single user-facing wording for a wait.

    The transient indicator is the only surface that renders it: the persona is
    named once per run at startup, so the turn banner no longer repeats it.

    Args:
        agent_name: The persona that is answering.

    Returns:
        The label naming the responding persona.
    """
    return f"Waiting for {agent_name} to respond..."


class PlanningService(IPlanningUseCase):
    """
    Orchestrates context gathering and LLM interaction to generate plans.
    """

    from teddy_executor.core.domain.models.planning_ports import PlanningPorts

    def __init__(self, ports: PlanningPorts):
        self._context_service = ports.context
        self._llm_client = ports.llm
        self._file_system_manager = ports.fs
        self._config_service = ports.config
        self._prompt_manager = ports.prompts
        self._user_interactor = ports.ui
        self._session_manager = ports.session_manager

    def _fetch_system_prompt(self, agent_name: str, turn_path: Path, meta: dict) -> str:
        """Fetches the system prompt with the allow-list of the turn's mode."""
        stored_mode = meta.get("mode") if isinstance(meta, dict) else None
        mode = resolve_action_mode(self._config_service, stored_mode=stored_mode)
        allowed_actions = allowed_actions_for(mode)
        if allowed_actions is None:
            return self._prompt_manager.fetch_system_prompt(agent_name, turn_path)
        return self._prompt_manager.fetch_system_prompt(
            agent_name, turn_path, allowed_actions=allowed_actions
        )

    def generate_plan(
        self,
        user_message: Optional[str],
        turn_dir: str,
        context_files: Optional[Dict[str, Sequence[str]]] = None,
        *,
        hold_wait: bool = False,
    ) -> tuple[str, float, ProjectContext]:
        """Generates a new plan.md file.

        ``hold_wait`` keeps the transient wait region open when generation
        succeeds, so the caller erases it once the plan is visible; a raised
        failure or interrupt still erases it here. The default erases exactly
        once at completion.
        """
        import re

        turn_path = Path(turn_dir)
        agent_name, meta, meta_file_path = self._prompt_manager.resolve_agent_metadata(
            turn_path
        )

        if self._user_interactor:
            session_folder = turn_path.parent.name
            natural_name = re.sub(r"^\d{8}_\d{6}-", "", session_folder)
            msg = f"\n[cyan][{turn_path.name}] {natural_name}[/cyan]"
            self._user_interactor.display_message(msg)

        self._run_preflight_check()

        # Defensive resolution of context manifests from turn_dir
        resolved_context_files = context_files
        if resolved_context_files is None and self._session_manager:
            plan_path = (turn_path / "plan.md").as_posix()
            # Mypy: dict is invariant, so dict[str, list] != dict[str, Sequence]
            resolved_context_files = self._session_manager.resolve_context_paths(  # type: ignore[assignment]
                plan_path
            )
        # Resolve message to capture user intent in meta.yaml
        resolved_message = self._prompt_manager.resolve_message(user_message, turn_path)

        if resolved_message is not None:
            if not meta.get("is_replan"):
                meta["user_request"] = resolved_message

        system_prompt = self._fetch_system_prompt(agent_name, turn_path, meta)

        # One resolution feeds both the effective model and the completion
        # overlay, so the two can never disagree. An absent persona block yields
        # an empty overlay, leaving the global ``llm`` path unchanged.
        llm_overrides = resolve_agent_llm_overrides(
            self._config_service.get_setting("agents", {}), agent_name
        )

        # The explicit ``--model`` flag (carried as ``model_override``) wins,
        # then the persona entry, then the global default. The carried ``model``
        # key is display data only and never a resolution input, so a persona
        # switched on resume re-resolves every turn.
        model = resolve_effective_model(
            meta.get("model_override"),
            llm_overrides.get("model"),
            self._config_service.get_setting("llm.model"),
        )
        try:
            system_token_count = self._llm_client.get_text_token_count(
                system_prompt, model=model
            )
        except Exception:
            system_token_count = 0

        session_root = session_root_from_turn_dir(turn_dir)
        # The reviewer renders the window from this DTO, so the producer supplies
        # it. The lookup runs on the interruptible worker because an unregistered
        # id triggers a catalog fetch that would otherwise block this thread
        # before the waiting indicator exists.
        total_window = int(
            self._safe_float(
                run_interruptible(
                    lambda: self._llm_client.get_context_window(model=model)
                )
            )
        )
        context = self._context_service.get_context(
            context_files=resolved_context_files,
            agent_name=agent_name,
            current_turn=Path(turn_dir).name,
            system_prompt_tokens=system_token_count,
            session_root=session_root,
            model=model,
            total_window=total_window,
            session_cost=resolve_session_cost(
                meta, self._llm_client.supports_pricing(model=model)
            ),
        )

        # Context is purely project state (including initial_request.md via session.context).
        response, token_count, plan_content, turn_cost, context = (
            self._run_generation_with_image_fallback(
                turn_path,
                system_prompt,
                context,
                model,
                meta,
                llm_overrides,
                agent_name=agent_name,
                hold_wait=hold_wait,
            )
        )

        # Persist the explicit recorded-cost signal (Option B): a real price was
        # used for this turn whenever the adapter marked the response, so a
        # later turn can show the accumulated figure even for an unpriced model.
        # The `is True` guard keeps an auto-specced Mock response from counting.
        if getattr(response, "_teddy_cost_recorded", False) is True:
            meta["cost_recorded"] = True

        cost_val = self._prompt_manager.log_telemetry(token_count, turn_cost)
        plan_path = (turn_path / "plan.md").as_posix()
        self._file_system_manager.write_file(plan_path, plan_content)
        # Pre-populate meta["model"] before update_meta to ensure the user-configured
        # model (with routing prefix like openrouter/) is preserved.
        # This prevents the bug where meta["model"] was missing on first turn (no --model flag)
        # and update_meta overwrote it with the bare actual model.
        meta.setdefault("model", model)
        # Provider cache accounting is read from the response the cost lookup
        # already inspected; an uninstrumented client reports zeros.
        token_usage = self._llm_client.get_token_usage(response)
        self._prompt_manager.update_meta(
            meta,
            response,
            token_count,
            turn_cost,
            meta_file_path,
            token_usage=token_usage,
        )

        # An empty completion is a validation failure, not a transport error:
        # the attempt's cost and empty plan are persisted before the raise so
        # the lifecycle seam records the turn and replans from the hint.
        if not (plan_content and plan_content.strip()):
            raise EmptyModelResponseError()

        return plan_path, cost_val, context

    def _run_planning_phase(  # noqa: PLR0913  # hold_wait threads the wait seam
        self,
        messages: list[Dict[str, Any]],
        model: str,
        meta: Dict[str, Any],
        llm_overrides: Optional[Dict[str, Any]] = None,
        *,
        agent_name: str,
        hold_wait: bool = False,
        attachments: Sequence[ImageAttachment] = (),
        display_telemetry: bool = True,
    ) -> tuple[Any, int, str, float]:
        """Perform every blocking planning call on the interruptible worker.

        Hydration, the token count, telemetry, the budget check, and the
        completion all touch the network. The main thread waits on this worker's
        future, so a quit interrupts the wait instead of the raw socket read.
        """
        # Pre-emptive Hydration: Trigger hydration via get_context_window BEFORE counting tokens.
        # This ensures the model is known to the registry so token counting and telemetry work.
        if self._user_interactor:
            # We call this for the side-effect of triggering hydration in Turn 1
            self._llm_client.get_context_window(model=model)

        token_count = int(
            self._safe_float(
                self._llm_client.get_token_count(messages=messages, model=model)
            )
        )
        token_count = correct_image_token_total(token_count, model, attachments)

        if self._user_interactor and display_telemetry:
            self._display_telemetry(meta, token_count, model)

        self._check_context_budget(token_count, model)

        response, plan_content, turn_cost = self._perform_generation_with_retry(
            messages,
            model=model,
            llm_overrides=llm_overrides,
            agent_name=agent_name,
            hold_wait=hold_wait,
        )
        return response, token_count, plan_content, turn_cost

    def _run_interruptible_generation(  # noqa: PLR0913  # forwards hold_wait
        self,
        messages: list[Dict[str, Any]],
        model: str,
        meta: Dict[str, Any],
        llm_overrides: Optional[Dict[str, Any]],
        *,
        agent_name: str,
        hold_wait: bool = False,
        attachments: Sequence[ImageAttachment] = (),
        display_telemetry: bool = True,
    ) -> tuple[Any, int, str, float]:
        """Run the planning phase on the worker, erasing the wait on a quit.

        The wait lives on the worker, so a quit unwinds this thread while the
        worker stays blocked: without this erase the transient line survives and
        the boundary notice prints on top of it. When the worker's own late
        erase does run it has already landed, so this is a no-op rather than a
        second stop.
        """
        try:
            return run_interruptible(
                lambda: self._run_planning_phase(
                    messages,
                    model,
                    meta,
                    llm_overrides,
                    agent_name=agent_name,
                    hold_wait=hold_wait,
                    attachments=attachments,
                    display_telemetry=display_telemetry,
                )
            )
        except KeyboardInterrupt:
            if self._user_interactor:
                self._user_interactor.end_waiting()
            raise

    def _perform_generation_with_retry(
        self,
        messages: list[Dict[str, Any]],
        model: str,
        llm_overrides: Optional[Dict[str, Any]] = None,
        *,
        agent_name: str,
        hold_wait: bool = False,
    ) -> tuple[Any, str, float]:
        """Perform the single completion attempt for a turn.

        The wait region brackets the one provider call and is erased in a
        ``finally`` unless a held successful generation leaves it open for the
        caller. Image-rejection candidates keep the region open because the
        fallback retries immediately, relabelling the open region instead of
        erasing and redrawing the spinner.
        """
        response = None
        plan_content = ""
        turn_cost = 0.0
        completed = False
        keep_region_for_retry = False
        interactor = self._user_interactor

        if interactor:
            interactor.begin_waiting(waiting_label(agent_name))
        try:
            # The overlay key is added only when the persona configures one, so a
            # project without an ``agents`` block issues the same call shape as
            # before this feature existed.
            completion_kwargs: Dict[str, Any] = {
                "messages": messages,
                "model": model,
            }
            if llm_overrides:
                completion_kwargs["llm_overrides"] = llm_overrides
            response = self._llm_client.get_completion(**completion_kwargs)
            plan_content = self._extract_plan_content(response)
            turn_cost = self._llm_client.get_completion_cost(
                response, model_override=model
            )
            completed = bool(plan_content and plan_content.strip())
        except ImageRejectionCandidateError:
            keep_region_for_retry = True
            raise
        finally:
            self._close_wait(
                interactor,
                hold_wait=hold_wait,
                completed=completed,
                keep_region=keep_region_for_retry,
            )

        return response, plan_content, turn_cost

    @staticmethod
    def _close_wait(
        interactor: Any,
        *,
        hold_wait: bool,
        completed: bool,
        keep_region: bool = False,
    ) -> None:
        """Erase the wait region unless a hold or an image retry owns it.

        A held generation that succeeds leaves the region open for the caller to
        erase once the plan is visible, and a candidate image rejection leaves it
        open because the fallback retries immediately — so the retry's
        ``begin_waiting`` only relabels the open region rather than erasing and
        redrawing the spinner. A raised failure or interrupt leaves ``completed``
        false, so the region is erased here before the error propagates.
        """
        if interactor is None or keep_region or (hold_wait and completed):
            return
        interactor.end_waiting()

    def _run_preflight_check(self) -> None:
        """Ensures system is configured before attempting generation.

        Validation runs on every turn, so a persona switched mid-session is
        always checked against the active configuration. There is deliberately
        no process-wide preflight cache: a cache keyed on nothing would only
        suppress re-validating a different persona, and the local check is cheap.
        """
        from teddy_executor.core.domain.models.exceptions import ConfigurationError

        # Perform local validation only. Remote connectivity is checked lazily
        # by the LLM client during actual generation. This ensures fast CLI startup
        # and eliminates redundant remote lag for sessions.
        errors = self._llm_client.validate_config(include_remote=False)

        if errors:
            error_msg = f"Configuration Error: {', '.join(errors)}"
            raise ConfigurationError(error_msg)

    def _extract_plan_content(self, response: Any) -> str:
        """Robustly extracts content from the LLM response object."""
        if hasattr(response, "choices") and len(response.choices) > 0:
            return getattr(response.choices[0].message, "content", "") or ""
        return ""

    def _build_user_content(
        self, full_context: str, context: ProjectContext
    ) -> MessageContent:
        """Return the user content: a plain string, or a labelled content list.

        A text-only turn keeps the plain string so every existing caller and
        assertion is untouched. An image-bearing turn returns an ordered list —
        the text prefix, then per attachment a label naming the file followed by
        its bytes — so the model sees each image directly after the label that
        ties it to the file it came from.
        """
        if not context.attachments:
            return full_context

        # ``detail`` is an image-request field, not a completion-level parameter,
        # so the knob is read only on an image-bearing turn and placed inside the
        # ``image_url`` object. An unset knob omits the key, keeping the request
        # shape every existing caller already sends.
        detail = self._config_service.get_setting("read.image_detail", "")
        content: List[Dict[str, Any]] = [{"type": "text", "text": full_context}]
        for attachment in context.attachments:
            # A URL image's bytes were fetched during assembly and ride on the
            # context, so only a local image is read back from disk.
            data = context.attachment_data.get(attachment.path)
            if data is None:
                data = self._file_system_manager.read_file_bytes(attachment.path)
            content.append({"type": "text", "text": image_request_label(attachment)})
            image_url: Dict[str, Any] = {
                "url": to_data_url(attachment.media_type, data)
            }
            if detail:
                image_url["detail"] = detail
            content.append({"type": "image_url", "image_url": image_url})
        return content

    def _build_messages(
        self, system_prompt: str, full_context: str, context: ProjectContext
    ) -> list[Dict[str, Any]]:
        """Assemble the request messages from the system prompt and user content."""
        return [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": self._build_user_content(full_context, context),
            },
        ]

    def _prepare_generation_request(
        self,
        turn_path: Path,
        system_prompt: str,
        full_context: str,
        context: ProjectContext,
    ) -> list[Dict[str, Any]]:
        """Record the payload as this turn's ``input.md`` and build the messages.

        Writing the file before the call keeps the exact payload the request
        carried even when generation fails, and building the messages from the
        same ``full_context`` keeps the recorded file and the sent request
        identical by construction — so the up-front-degraded path and the
        catch-and-retry path cannot drift apart.
        """
        self._file_system_manager.write_file(
            (turn_path / "input.md").as_posix(), full_context
        )
        return self._build_messages(system_prompt, full_context, context)

    def _run_generation_with_image_fallback(  # noqa: PLR0913 - the call inputs are already resolved in generate_plan; a parameter object would only relocate the same fields
        self,
        turn_path: Path,
        system_prompt: str,
        context: ProjectContext,
        model: str,
        meta: Dict[str, Any],
        llm_overrides: Optional[Dict[str, Any]],
        *,
        agent_name: str,
        hold_wait: bool = False,
    ) -> tuple[Any, int, str, float, ProjectContext]:
        """Generate the turn, degrading image input instead of ending the session.

        Images this model already refused are degraded before the request is
        built, so a later turn neither re-sends nor re-bills them while a
        different image is still sent. When the provider signals a rejection
        candidate — the request carried an image and failed permanently for a
        reason that is not authentication — the named digests are stripped and
        the request retried once. Only a passing confirmation records the image
        as refused, because the retry clearing the failure proves the image was
        the cause; a still-failing retry surfaces its own failure instead of the
        original cause, so an unrelated fault is reported as itself, and a second
        rejection is translated from its own provider cause. The first attempt
        leaves the wait region open across the retry, so the spinner is relabelled
        instead of erased and redrawn. Only the first attempt announces the turn,
        so a degraded retry never re-renders the telemetry block. The returned
        context is the one actually sent.
        """
        full_context = f"{context.header}\n{context.content}"

        recorded = self._recorded_rejected_digests(meta, model, context.attachments)
        if recorded and context.attachments:
            full_context, context = self._degrade_image_context(
                full_context, context, model, recorded
            )

        messages = self._prepare_generation_request(
            turn_path, system_prompt, full_context, context
        )

        try:
            response, token_count, plan_content, turn_cost = (
                self._run_interruptible_generation(
                    messages,
                    model,
                    meta,
                    llm_overrides,
                    agent_name=agent_name,
                    hold_wait=hold_wait,
                    attachments=context.attachments,
                )
            )
        except ImageRejectionCandidateError as candidate:
            try:
                full_context, context = self._degrade_image_context(
                    full_context, context, model, candidate.digests
                )
                messages = self._prepare_generation_request(
                    turn_path, system_prompt, full_context, context
                )
                try:
                    response, token_count, plan_content, turn_cost = (
                        self._run_interruptible_generation(
                            messages,
                            model,
                            meta,
                            llm_overrides,
                            agent_name=agent_name,
                            hold_wait=hold_wait,
                            attachments=context.attachments,
                            display_telemetry=False,
                        )
                    )
                except ImageRejectionCandidateError as second_candidate:
                    # The retry still sent an image the model refused, so that
                    # rejection's provider cause is the real failure; translate it
                    # to a domain error rather than letting a raw library type
                    # escape.
                    raise LlmApiError(
                        f"LLM Completion failed: {second_candidate.cause}"
                    ) from second_candidate.cause
            except BaseException:
                # The first attempt left the wait region open for this retry, so
                # any failure here must erase it before the error propagates; an
                # already-closed region makes this a no-op.
                if self._user_interactor:
                    self._user_interactor.end_waiting()
                raise
            self._record_rejected_digests(meta, model, candidate.digests)

        return response, token_count, plan_content, turn_cost, context

    def _recorded_rejected_digests(
        self,
        meta: Dict[str, Any],
        model: str,
        attachments: Sequence[ImageAttachment],
    ) -> List[str]:
        """Return the digests ``model`` already refused, so only they are skipped.

        The record maps a model to the digests it refused, so a different image
        in the same turn is still sent and inspected. A legacy record that stored
        a bare list of model strings means that model refused every image it was
        sent, so every current attachment counts as recorded.
        """
        record = meta.get("images_unsupported")
        if isinstance(record, dict):
            return list(record.get(model, []))
        if isinstance(record, list) and model in record:
            return [attachment.digest for attachment in attachments]
        return []

    def _record_rejected_digests(
        self, meta: Dict[str, Any], model: str, digests: Sequence[str]
    ) -> None:
        """Record each ``digest`` as refused by ``model``, deduplicated."""
        record = meta.get("images_unsupported")
        if not isinstance(record, dict):
            record = {}
            meta["images_unsupported"] = record
        recorded = record.setdefault(model, [])
        for digest in digests:
            if digest not in recorded:
                recorded.append(digest)

    def _degrade_image_context(
        self,
        full_context: str,
        context: ProjectContext,
        model: str,
        digests: Sequence[str],
    ) -> tuple[str, ProjectContext]:
        """Rewrite the named image references and drop only those bytes.

        Each listed digest has its reference line replaced with the statement
        naming the refusing model, and only those attachments are removed, so an
        unrecorded image carried in the same turn is still inspected.
        """
        targets = set(digests)
        degraded = full_context
        remaining: List[ImageAttachment] = []
        for attachment in context.attachments:
            if attachment.digest in targets:
                degraded = degraded.replace(
                    image_reference_line(attachment), image_unsupported_line(model)
                )
            else:
                remaining.append(attachment)
        return degraded, replace(context, attachments=remaining)

    def _display_telemetry(
        self,
        meta: Dict[str, Any],
        token_count: int,
        effective_model: Optional[str] = None,
    ) -> None:
        """Displays real-time telemetry about the upcoming LLM call.

        The served ``actual_model`` wins for an already-answered turn, then the
        freshly resolved effective model, then the carried ``model`` (display
        data) as a fallback when nothing resolves, then ``llm.model``.
        """
        model = str(
            meta.get("actual_model")
            or effective_model
            or meta.get("model")
            or self._config_service.get_setting("llm.model")
            or "unknown"
        )
        context_window = self._safe_float(
            self._llm_client.get_context_window(model=model)
        )

        self._user_interactor.display_message(
            f"[blue]• Model:[/blue] [magenta]{model}[/magenta]"
        )

        window_str = f"{context_window / 1000:.1f}k" if context_window > 0 else "???"
        self._user_interactor.display_message(
            f"[blue]• Context:[/blue] [magenta]{token_count / 1000:.1f}k / {window_str} tokens[/magenta]"
        )

        session_cost = resolve_session_cost(
            meta, self._llm_client.supports_pricing(model=model)
        )

        cumulative_prompt = int(self._safe_float(meta.get("cumulative_prompt_tokens")))
        cumulative_cached = int(self._safe_float(meta.get("cumulative_cached_tokens")))
        cached_suffix = format_cached_share(
            session_cost, cumulative_prompt, cumulative_cached
        )

        self._user_interactor.display_message(
            f"[blue]• Session Cost:[/blue]"
            f" [magenta]{format_cost_usd(session_cost)}{cached_suffix}"
            "[/magenta]\n"
        )

    def _check_context_budget(self, token_count: int, model: str) -> None:
        """Raise a user-visible error when the request exceeds the model window.

        Case file 07 Measure 2 (Jidoka): the request token count and the model
        context window were computed only for display. This turns an oversized
        request into a loud failure instead of a silent stall inside the LLM
        call. A non-positive window means the window is unknown, so no error is
        raised and only a strict excess is over budget.
        """
        from teddy_executor.core.domain.models.exceptions import ConfigurationError

        context_window = int(
            self._safe_float(self._llm_client.get_context_window(model=model))
        )
        if context_window > 0 and token_count > context_window:
            raise ConfigurationError(
                f"Context Window Exceeded: the request is {token_count} tokens, "
                f"which exceeds the {context_window}-token context window of "
                f"model '{model}'."
            )

    def _safe_float(self, v: Any, default: float = 0.0) -> float:
        """Robust conversion to float, handling mocks and strings."""
        try:
            if hasattr(v, "__float__"):
                return float(v)
            return float(str(v))
        except (TypeError, ValueError):
            return default
