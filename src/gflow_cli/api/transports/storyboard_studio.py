"""Flow's own Storyboard Studio: the in-project agent chat, driven from its composer.

The studio is a chat panel on ``/project/<id>``, not a page of its own. This module
loads the project, opens the panel when Flow restored it closed, reads its session,
types one message into the composer and waits for the agent's reply to settle.

Measured on flow.google.com (2026-12-11, ``scripts/recon_storyboard4.py``): the reply
renders inside ``flow-agent-panel`` as ``.agent-row`` rows, one
``flow-a2ui-message-renderer`` per agent message, with the thinking chip as a sibling
and NOT inside the renderer. The composer and its submit live outside the panel
component. The submit slot becomes ``flow-stop-icon-button`` while the agent works.

Credit-free by construction: this module sends chat text and reads replies. What the
agent does with that text is Flow's own behaviour; a plan-only message generates
nothing, and an image the agent draws uses the daily image quota, never credits.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import structlog
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from gflow_cli.api.storyboard import StoryboardReply
from gflow_cli.api.transports import migrated_composer
from gflow_cli.api.transports._common import raise_if_known_landing, safe_page_url
from gflow_cli.api.transports._mc_common import AGENT_PANEL, AGENT_PANEL_OPEN
from gflow_cli.api.transports._mc_page_guards import insert_prompt_text
from gflow_cli.errors import TransportTimeoutError, UiSelectorDriftError

if TYPE_CHECKING:
    from playwright.async_api import Locator, Page

log = structlog.get_logger(__name__)

#: The chat panel's component (both measured builds share the tag).
PANEL = AGENT_PANEL
#: The composer's host component; it is a sibling of the panel, not inside it.
COMPOSER_BOX = "flow-creative-agent-prompt-box"
#: The chat composer (ProseMirror) inside that host.
EDITOR = f"{COMPOSER_BOX} div[role=textbox].ProseMirror"
#: The send control. The 2026-11+-build tag and the older icon-button component.
SUBMIT = (
    f"{COMPOSER_BOX} button[type=submit].generate-icon-button, "
    f"{COMPOSER_BOX} flow-generate-icon-button button"
)
#: What Flow swaps the send slot to while a turn is running.
IN_FLIGHT = "flow-stop-icon-button"
#: The open control of a closed panel: the 2026-11-20 build's ligature button, plus
#: the ``open-conversation-button`` class the 2026-12-11 recon measured.
PANEL_OPEN = f"{AGENT_PANEL_OPEN}, button.open-conversation-button"
#: The session's title in the panel header.
SESSION_TITLE = f"{PANEL} h2.header-title"
#: One agent message's rendered content; the thinking chip is a sibling, so it is
#: excluded by construction.
AGENT_REPLY = f"{PANEL} .agent-row flow-a2ui-message-renderer"

NAV_TIMEOUT_MS = 45_000
PANEL_OPEN_S = 15.0
#: The restored session is still mounting on load; this bounds the quiet-before-send read.
SETTLE_S = 10.0
POLL_S = 1.0
STABLE_POLLS = 2
_AT = "storyboard studio"


async def run(
    page: Page,
    project_id: str,
    *,
    message: str | None = None,
    wait_seconds: float = 120.0,
) -> StoryboardReply:
    """Load the project's Storyboard Studio, then read it or send *message* to it."""
    target = migrated_composer.MIGRATED_PROJECT_URL.format(project_id=project_id)
    await _load(page, target)
    return await _interact(page, message=message, wait_seconds=wait_seconds)


async def _load(page: Page, target: str) -> None:
    """Navigate to the project and wait for the composer (the panel's host component)."""
    try:
        if migrated_composer.is_at(getattr(page, "url", ""), target):
            await page.reload(wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
        else:
            await page.goto(target, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
        await page.locator(COMPOSER_BOX).first.wait_for(state="attached", timeout=NAV_TIMEOUT_MS)
    except PlaywrightTimeoutError as exc:
        await raise_if_known_landing(page, requested=target, at=_AT)
        raise TransportTimeoutError(
            detail=(
                f"flow.google.com navigation to {safe_page_url(target)} timed out before "
                f"the Storyboard Studio composer ({COMPOSER_BOX}) appeared (host=migrated)"
            ),
        ) from exc


async def _interact(page: Page, *, message: str | None, wait_seconds: float) -> StoryboardReply:
    """Read the session, or send *message* and wait for its reply to settle."""
    await _ensure_panel(page)
    replies = page.locator(AGENT_REPLY)
    await _settle(replies)
    before = await replies.count()
    sent = False
    complete = True
    if message is not None:
        await _send(page, message)
        sent = True
        complete = await _await_reply(page, replies, before, wait_seconds)
    total = await replies.count()
    # A sent turn that showed nothing new before its deadline has no reply to report;
    # the previous turn's answer is not this turn's.
    reply = None if sent and total == before else await _last_reply(replies)
    return StoryboardReply(
        session_title=await _session_title(page),
        reply=reply,
        agent_messages=total,
        sent=sent,
        complete=complete,
    )


async def _ensure_panel(page: Page) -> None:
    """Open the agent panel when Flow restored the project with it closed."""
    panel = page.locator(PANEL).first
    if await panel.count() and await panel.is_visible():
        return
    opener = page.locator(PANEL_OPEN)
    if not await opener.count():
        raise UiSelectorDriftError(
            detail=(
                "flow.google.com Storyboard Studio: the agent panel is closed and its "
                f"open control ({PANEL_OPEN}) is missing"
            ),
            remediation_hint="Open the project's storyboard agent panel in a browser, then re-run.",
        )
    await opener.first.click(timeout=5_000)
    try:
        await panel.wait_for(state="visible", timeout=PANEL_OPEN_S * 1000)
    except PlaywrightTimeoutError as exc:
        raise UiSelectorDriftError(
            detail="flow.google.com Storyboard Studio: the agent panel did not open"
        ) from exc


async def _settle(replies: Locator) -> None:
    """Wait until the restored conversation stops growing, so the baseline is real."""
    deadline = time.monotonic() + SETTLE_S
    seen: tuple[int, str] | None = None
    stable = 0
    while time.monotonic() < deadline:
        state = (await replies.count(), await _last_reply(replies) or "")
        if state == seen:
            stable += 1
            if stable >= STABLE_POLLS:
                return
        else:
            stable = 0
        seen = state
        await replies.page.wait_for_timeout(POLL_S * 1000)


async def _send(page: Page, message: str) -> None:
    """Type *message* into the composer and click send once it is enabled."""
    editor = page.locator(EDITOR)
    if not await editor.count():
        raise UiSelectorDriftError(
            detail=f"flow.google.com Storyboard Studio: the chat composer ({EDITOR}) is missing"
        )
    last = editor.last
    await last.click(timeout=5_000)
    # The box may hold a restored draft; the sent message must be this one alone.
    await page.keyboard.press("ControlOrMeta+a")
    await page.keyboard.press("Backspace")
    await insert_prompt_text(page, message, selector=EDITOR)

    submit = page.locator(SUBMIT).last
    if not await submit.count():
        raise UiSelectorDriftError(
            detail=f"flow.google.com Storyboard Studio: the send control ({SUBMIT}) is missing"
        )
    for _ in range(50):
        if await submit.is_enabled():
            break
        await page.wait_for_timeout(100)
    if not await submit.is_enabled():
        raise UiSelectorDriftError(
            detail=(
                "flow.google.com Storyboard Studio: the send control stayed disabled "
                "after the message was typed"
            )
        )
    await submit.click(timeout=5_000)
    log.info("storyboard.turn_sent", chars=len(message))


async def _await_reply(page: Page, replies: Locator, before: int, wait_seconds: float) -> bool:
    """Wait for a new agent message, then for its text to stop changing.

    Returns False when the wait ran out: the reply is partial and the agent may still
    be working, which the caller reports rather than raises.
    """
    deadline = time.monotonic() + wait_seconds
    seen: str | None = None
    stable = 0
    while time.monotonic() < deadline:
        await page.wait_for_timeout(POLL_S * 1000)
        text = await _last_reply(replies)
        busy = await page.locator(IN_FLIGHT).count() > 0
        grew = await replies.count() > before
        if grew and text and text == seen and not busy:
            stable += 1
            if stable >= STABLE_POLLS:
                return True
        else:
            stable = 0
        seen = text
    return False


async def _last_reply(replies: Locator) -> str | None:
    """The last agent message's text, or ``None`` when the session holds none."""
    if not await replies.count():
        return None
    text = (await replies.last.inner_text()).strip()
    return text or None


async def _session_title(page: Page) -> str | None:
    """The session's title as Flow renamed it, or ``None`` before one exists."""
    title = page.locator(SESSION_TITLE)
    if not await title.count():
        return None
    text = (await title.first.inner_text()).strip()
    return text or None
