"""Storyboard Studio MCP surface: Flow's own agent chat, driven in the project page."""

from __future__ import annotations

from typing import Any

import structlog

from gflow_cli.api._flow_storyboard import (  # pyright: ignore[reportPrivateUsage]
    DEFAULT_STORYBOARD_WAIT_S,
)
from gflow_cli.api.client import FlowApiClient
from gflow_cli.config import get_settings
from gflow_cli.mcp import tools as common
from gflow_cli.mcp.server import server

log = structlog.get_logger(__name__)

#: Beyond this a sent turn is not a chat answer; the caller should read it later instead.
_MAX_WAIT_S = 600.0


@server.tool(
    name="gflow_storyboard_studio",
    description=(
        "Read, or send one message to, a project's Storyboard Studio — Flow's own in-project "
        "agent chat on flow.google.com. With no `message` it is a read: the session's title, "
        "the number of agent messages and the last agent reply. With `message` it types that "
        "text into the chat composer, sends it, and waits up to `wait_seconds` for the reply "
        "to settle; `complete` is false when the wait ran out, and `reply` is then partial "
        "(the agent may still be working — call again without `message` to read it). "
        "FREE for chat text: this call generates nothing itself. What the agent does next is "
        "Flow's behaviour — a plan-only message (e.g. 'write the storyboard, generate no "
        "images yet') generates no media; images the agent draws use Flow's daily image "
        "quota, never credits; videos spend credits. Drives the panel in a browser and may "
        "click its open control when Flow restored the project with the panel closed."
    ),
)
@common._guarded  # pyright: ignore[reportPrivateUsage]
async def gflow_storyboard_studio(
    project: str,
    message: str | None = None,
    wait_seconds: float = DEFAULT_STORYBOARD_WAIT_S,
    profile: str = common._DEFAULT_PROFILE,  # pyright: ignore[reportPrivateUsage]
) -> dict[str, Any]:
    """Read or advance the project's Storyboard Studio session."""
    if not project.strip():
        return common._bad_param(  # pyright: ignore[reportPrivateUsage]
            "Invalid project", "project must not be empty or blank."
        )
    if (bad := common._validate_project(project)) is not None:  # pyright: ignore[reportPrivateUsage]
        return bad
    if project != project.strip():
        return common._bad_param(  # pyright: ignore[reportPrivateUsage]
            "Invalid Project Id", "project must not have surrounding whitespace."
        )
    if message is not None and not message.strip():
        return common._bad_param(  # pyright: ignore[reportPrivateUsage]
            "Invalid Message", "message must not be empty or blank; omit it to read."
        )
    if not 0 < wait_seconds <= _MAX_WAIT_S:
        return common._bad_param(  # pyright: ignore[reportPrivateUsage]
            "Invalid Wait",
            f"wait_seconds must be greater than 0 and at most {_MAX_WAIT_S:g}.",
        )
    resolved = common._resolve_and_validate_profile(profile)  # pyright: ignore[reportPrivateUsage]
    if isinstance(resolved, dict):
        return resolved
    log.info(
        "mcp.tool.storyboard_studio",
        project=project,
        sent=message is not None,
        wait_seconds=wait_seconds,
    )
    settings = get_settings()
    async with (
        common._profile_lock(resolved),  # pyright: ignore[reportPrivateUsage]
        FlowApiClient(profile_dir=settings.profile_subdir(resolved)) as client,
    ):
        result = await client.storyboard_studio(project, message=message, wait_seconds=wait_seconds)
    return {
        "status": "ok",
        "project": project,
        "sent": result.sent,
        "complete": result.complete,
        "session_title": result.session_title,
        "agent_messages": result.agent_messages,
        "reply": result.reply,
    }
