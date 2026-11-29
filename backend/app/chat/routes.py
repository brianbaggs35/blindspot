"""The chat route: one question in, the answer streamed back."""

from dataclasses import dataclass
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.ai.adapters.factory import new_http_client
from app.ai.engine import build_model
from app.ai.netguard import Resolver
from app.ai.routes import get_resolver
from app.auth.deps import SignedIn
from app.chat import retrieval, service
from app.chat.schemas import ChatIn
from app.db.session import Database, SessionDep
from app.pentests.service import find

router = APIRouter(prefix="/api", tags=["chat"])


@dataclass(frozen=True)
class ChatTools:
    """What the chat reaches outside for. Tests replace it."""

    models: service.ModelFactory = build_model
    http: service.HttpClientMaker = new_http_client


def get_chat_tools() -> ChatTools:
    return ChatTools()


@router.post("/chat")
async def ask(  # the request, the person, and what the answer needs
    body: ChatIn,
    *,
    request: Request,
    who: SignedIn,
    session: SessionDep,
    resolver: Annotated[Resolver, Depends(get_resolver)],
    tools: Annotated[ChatTools, Depends(get_chat_tools)],
) -> StreamingResponse:
    """Answer a question about the open pentest (or, with none open, about the pentests there are),
    as server-sent events: `delta` with new text, then `done` with the checked answer and the one
    action on offer, or `error`. Anyone signed in can ask; only an administrator is offered
    actions, and none runs until the person confirms it."""
    pentest = await find(session, body.pentest_id) if body.pentest_id else None
    sources = await retrieval.gather(session, pentest, body.messages[-1].content)
    prepared = await service.prepare(session, body, sources, role=who.user.role, resolver=resolver)
    database = cast("Database", request.app.state.database)
    return StreamingResponse(
        service.stream(prepared, database.sessions, tools.http, tools.models),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
