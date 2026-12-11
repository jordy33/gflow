"""The result of one Storyboard Studio exchange on flow.google.com.

Storyboard Studio is Flow's own in-project agent chat. gflow drives it to plan,
revise and read a storyboard; the agent's text turns spend no credits, and only
media it generates draws on Flow's own quotas.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StoryboardReply:
    """One read or one sent turn of the project's Storyboard Studio session.

    ``reply`` is the last agent message's rendered text (``None`` when the session
    holds no reply yet, and ``None`` for a sent turn that showed nothing new before
    its wait ran out). ``complete`` is False when a sent turn had not settled
    within its wait — the reply is then partial and the agent may still be working.
    """

    session_title: str | None
    reply: str | None
    agent_messages: int
    sent: bool
    complete: bool
