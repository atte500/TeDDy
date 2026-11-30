"""Shared session-termination and interrupt notice strings.

Single source for the resume hint and the interrupt-notice composition so the
session-loop boundary (interrupt notices) and the session orchestrator
(termination notices) render the same actionable next step.

The interrupt notice names the key the user actually pressed: the shared
guard's ``source`` marker (set by the bare-``q`` listener callback) when
present, and the ``Ctrl+C`` default otherwise.
"""

from typing import Optional

from teddy_executor.core.utils.interrupt_guard import INTERRUPT_REASON

# The single resume hint shared by every termination and interrupt notice.
RESUME_HINT = "To continue the session, use `teddy resume`."

# Key label used when no interrupt source was recorded (a genuine Ctrl+C).
DEFAULT_INTERRUPT_KEY = "Ctrl+C"


def _resolve_interrupt_key(source: Optional[str]) -> str:
    """Return the label of the key that interrupted.

    An unrecorded source means a genuine Ctrl+C, so both composers name the
    same key for the same press.
    """
    return source or DEFAULT_INTERRUPT_KEY


def format_interrupt_notice(source: Optional[str] = None) -> str:
    """Compose the one-line interrupt notice naming the pressed key.

    The prefix is derived from ``INTERRUPT_REASON`` (sans its trailing period)
    so the boundary notice and the audit-trail reason stay in lockstep; the key
    label defaults to ``Ctrl+C`` when no source was recorded.
    """
    key = _resolve_interrupt_key(source)
    return f"{INTERRUPT_REASON.removesuffix('.')} ({key}). {RESUME_HINT}"


def format_interrupt_prompt(source: Optional[str] = None) -> str:
    """Compose the body asking how to proceed after an interrupt.

    A question, not a notice: it carries no resume hint, because a non-empty
    reply continues the session rather than ending it. The caller renders it
    through the interactor, which owns the message framing.
    """
    key = _resolve_interrupt_key(source)
    return f"Plan interrupted (pressed `{key}`). How do you want to proceed?"


def format_termination_notice(reason: str) -> str:
    """Compose a one-line termination notice ending with the shared resume hint.

    ``reason`` is the situation-specific lead-in (e.g. ``"Session terminated."``
    or ``"Session terminated (empty message)."``); the shared ``RESUME_HINT``
    is appended so every termination notice ends with the same actionable next
    step on a single line.
    """
    return f"{reason} {RESUME_HINT}"
