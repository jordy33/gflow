"""E2E for Storyboard Studio, the in-project agent chat (``gflow_storyboard_studio``).

Binds ``tests/features/storyboard_studio_e2e.feature``; its ``@e2e`` tags become pytest
markers, see ``docs/E2E_TESTING.md`` § BDD-bound e2e.

**Why a real browser.** The driver's job is deciding *which* DOM node is an agent reply:
``flow-chat-bubble`` also carries the "Show thinking" chip, and the composer is a sibling
of the panel, not inside it. A fake locator cannot show either mistake; a real page built
from the DOM measured on flow.google.com (2026-12-11) can.

**Cost: zero.** No Google, no profile, no credits.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from playwright.async_api import async_playwright
from pytest_bdd import given, parsers, scenarios, then, when

from gflow_cli.api.storyboard import StoryboardReply
from gflow_cli.api.transports import storyboard_studio

scenarios("../features/storyboard_studio_e2e.feature")

#: The reply the mock agent streams, in chunks separated by pauses, under a stop button.
CHUNKS = ["Shot 1: playa al amanecer. ", "Shot 2: coro."]
REPLY = "".join(CHUNKS)


def _html(seeded: str, *, answers: bool) -> str:
    """The panel and composer in the measured shape; the agent answers when *answers*."""
    script = """
      const editor = document.querySelector('flow-creative-agent-prompt-box div.ProseMirror');
      const submit = document.querySelector('flow-creative-agent-prompt-box button[type=submit]');
      const list = document.querySelector('flow-agent-panel .messages-list');
      const refresh = () => { submit.disabled = editor.textContent.trim() === ''; };
      editor.addEventListener('input', refresh);
      new MutationObserver(refresh).observe(editor, {childList: true, characterData: true,
                                                    subtree: true});
      refresh();
      function row(cls) { const d = document.createElement('div'); d.className = cls; return d; }
      submit.addEventListener('click', () => {
        const user = row('message-row user-row');
        user.textContent = editor.textContent;
        list.appendChild(user);
        editor.textContent = '';
        refresh();
        if (!__ANSWERS__) return;
        const stop = document.createElement('flow-stop-icon-button');
        document.body.appendChild(stop);
        const bubble = document.createElement('flow-chat-bubble');
        const inner = document.createElement('div');
        inner.className = 'agent-bubble';
        const chip = document.createElement('flow-agent-event-chip');
        chip.textContent = 'Show thinking';
        const renderer = document.createElement('flow-a2ui-message-renderer');
        inner.appendChild(chip);
        inner.appendChild(renderer);
        bubble.appendChild(inner);
        const agent = row('agent-row message-row');
        agent.appendChild(bubble);
        list.appendChild(agent);
        const chunks = __CHUNKS__;
        let at = 0;
        const step = () => {
          if (at < chunks.length) { renderer.textContent += chunks[at++]; setTimeout(step, 400); }
          else { stop.remove(); }
        };
        setTimeout(step, 300);
      });
    """
    script = script.replace("__ANSWERS__", json.dumps(answers))
    script = script.replace("__CHUNKS__", json.dumps(CHUNKS))
    return f"""<!doctype html><html><body>
      <flow-agent-panel>
        <h2 class="header-title">Storyboard</h2>
        <div class="messages-list">
          <div class="agent-row message-row"><flow-chat-bubble><div class="agent-bubble">
            <flow-a2ui-message-renderer>{seeded}</flow-a2ui-message-renderer>
          </div></flow-chat-bubble></div>
        </div>
      </flow-agent-panel>
      <flow-creative-agent-prompt-box>
        <div role="textbox" class="ProseMirror" contenteditable="true"></div>
        <button type="submit" class="generate-icon-button" disabled>
          <mat-icon>arrow_upward</mat-icon></button>
      </flow-creative-agent-prompt-box>
      <script>{script}</script></body></html>"""


async def _drive(world: dict[str, Any]) -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.set_content(world["html"])
            try:
                world["result"] = await storyboard_studio._interact(  # noqa: SLF001
                    page,
                    message=world.get("message"),
                    wait_seconds=world.get("wait", 15.0),
                )
                world["error"] = None
            except BaseException as exc:  # noqa: BLE001 - the failure IS the assertion
                world["error"] = exc
        finally:
            await browser.close()


@pytest.fixture
def world() -> dict[str, Any]:
    return {}


@given(
    parsers.parse('a Storyboard Studio whose session holds one reply "{seeded}"'),
)
def _studio(world: dict[str, Any], seeded: str) -> None:
    world["seeded"] = seeded
    world["answers"] = True


@given("the agent will not answer")
def _silent(world: dict[str, Any]) -> None:
    world["answers"] = False


def _result(world: dict[str, Any]) -> StoryboardReply:
    assert world["error"] is None, f"driving the studio raised {world['error']!r}"
    result = world["result"]
    assert isinstance(result, StoryboardReply), result
    return result


@when(parsers.parse('the driver sends "{message}" and waits {seconds:d} seconds'))
def _send(world: dict[str, Any], message: str, seconds: int) -> None:
    world["html"] = _html(world["seeded"], answers=world["answers"])
    world["message"] = message
    world["wait"] = float(seconds)
    asyncio.run(_drive(world))


@when("the driver reads the session")
def _read(world: dict[str, Any]) -> None:
    world["html"] = _html(world["seeded"], answers=world["answers"])
    asyncio.run(_drive(world))


@then(parsers.parse('the turn was sent, complete, and the reply is "{reply}"'))
def _sent_complete(world: dict[str, Any], reply: str) -> None:
    result = _result(world)
    assert result.sent and result.complete, result
    assert result.reply == reply, result.reply
    assert result.agent_messages == 2, result.agent_messages
    assert result.session_title == "Storyboard", result.session_title


@then(parsers.parse('the turn was not sent and the reply is "{reply}"'))
def _not_sent(world: dict[str, Any], reply: str) -> None:
    result = _result(world)
    assert not result.sent and result.complete, result
    assert result.reply == reply, result.reply
    assert result.agent_messages == 1, result.agent_messages


@then("the turn was sent and incomplete, and no reply came back")
def _unanswered(world: dict[str, Any]) -> None:
    result = _result(world)
    assert result.sent and not result.complete, result
    assert result.reply is None, result.reply
    assert result.agent_messages == 1, result.agent_messages
