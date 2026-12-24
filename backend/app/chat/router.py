import asyncio
import logging
from datetime import datetime

from typing import Optional
from uuid import UUID

import httpx
from fastapi import (
    APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, WebSocket, WebSocketDisconnect,
)
from pydantic import BaseModel, Field
from sqlalchemy import select, desc, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.utils import utcnow
from app.database.session import get_db, AsyncSessionLocal
from app.database.models import (
    Conversation, Message, Contact, User,
    ConversationStatus, MessageDirection, MessageStatus, WhatsAppAccount,
)
from app.auth.dependencies import require_any_agent
from app.auth.service import decode_token
from app.chat.ws import manager
from app.core.storage import get_object
from app.whatsapp.client import download_media, message_id, send_whatsapp_message, upload_media

router = APIRouter(prefix="/chat", tags=["chat"])
logger = logging.getLogger(__name__)


# ─── WebSocket endpoint ──────────────────────────────────────────────────────

async def set_online(user_id: str, online: bool):
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(User).where(User.id == user_id).values(is_online=online, last_seen_at=utcnow())
        )
        await db.commit()


@router.websocket("/ws/{tenant_id}")
async def websocket_inbox(websocket: WebSocket, tenant_id: str, token: str = Query(...)):
    """Real-time inbox updates for agents."""
    try:
        payload = decode_token(token)
        if payload.get("type") != "access" or payload.get("tenant_id") != tenant_id:
            raise ValueError("Wrong token")
        user_id = payload["sub"]
        async with AsyncSessionLocal() as db:
            user = await db.get(User, UUID(user_id))
        if not user or not user.is_active:
            raise ValueError("Inactive user")
    except Exception:
        await websocket.close(code=4001)
        return

    await manager.connect(websocket, tenant_id, user_id)
    try:
        await set_online(user_id, True)
        while True:
            # The client pings every 25s; browsers slow that to once a minute in background tabs.
            data = await asyncio.wait_for(websocket.receive_text(), timeout=90)
            if data == "ping":
                await websocket.send_text("pong")
    except (WebSocketDisconnect, asyncio.TimeoutError, RuntimeError):
        pass
    finally:
        manager.disconnect(websocket, tenant_id)
        if not manager.is_connected(tenant_id, user_id):
            await set_online(user_id, False)


# ─── Schemas ─────────────────────────────────────────────────────────────────

class SendMessagePayload(BaseModel):
    content: str = Field(min_length=1, max_length=4096)
    is_internal_note: bool = False


class AssignPayload(BaseModel):
    agent_id: Optional[UUID] = None


class ConversationStatusUpdate(BaseModel):
    status: ConversationStatus


# ─── Conversation listing ────────────────────────────────────────────────────

@router.get("/conversations")
async def list_conversations(
    status: Optional[ConversationStatus] = None,
    assigned_to_me: bool = False,
    unread_only: bool = False,
    search: Optional[str] = None,
    skip: int = 0,
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_agent),
):
    query = (
        select(Conversation)
        .where(Conversation.tenant_id == current_user.tenant_id)
        .options(
            selectinload(Conversation.contact),
            selectinload(Conversation.assigned_agent),
        )
        .order_by(Conversation.last_message_at.desc().nulls_last())
    )
    if status:
        query = query.where(Conversation.status == status)
    if assigned_to_me:
        query = query.where(Conversation.assigned_agent_id == current_user.id)
    if unread_only:
        query = query.where(Conversation.unread_count > 0)
    if search:
        query = query.join(Contact).where(
            Contact.name.ilike(f"%{search}%") | Contact.phone.ilike(f"%{search}%")
        )

    result = await db.execute(query.offset(skip).limit(limit))
    conversations = result.scalars().all()

    return [
        {
            "id": str(c.id),
            "status": c.status,
            "bot_active": c.bot_active,
            "unread_count": c.unread_count,
            "last_message_at": c.last_message_at.isoformat() if c.last_message_at else None,
            "last_message_preview": c.last_message_preview,
            "contact": {
                "id": str(c.contact.id),
                "name": c.contact.name,
                "phone": c.contact.phone,
                "email": c.contact.email,
                "tags": c.contact.tags,
            },
            "assigned_agent": {
                "id": str(c.assigned_agent.id),
                "name": c.assigned_agent.name,
            } if c.assigned_agent else None,
        }
        for c in conversations
    ]


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_agent),
):
    result = await db.execute(
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.tenant_id == current_user.tenant_id)
        .options(
            selectinload(Conversation.contact),
            selectinload(Conversation.assigned_agent),
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    # Mark as read
    conv.unread_count = 0
    await db.commit()

    return {
        "id": str(conv.id),
        "status": conv.status,
        "bot_active": conv.bot_active,
        "unread_count": 0,
        "last_message_at": conv.last_message_at.isoformat() if conv.last_message_at else None,
        "contact": {
            "id": str(conv.contact.id),
            "name": conv.contact.name,
            "phone": conv.contact.phone,
            "email": conv.contact.email,
            "city": conv.contact.city,
            "tags": conv.contact.tags,
            "source": conv.contact.source,
            "created_at": conv.contact.created_at.isoformat(),
        },
        "assigned_agent": {
            "id": str(conv.assigned_agent.id),
            "name": conv.assigned_agent.name,
        } if conv.assigned_agent else None,
    }


# ─── Messages ─────────────────────────────────────────────────────────────────

@router.get("/conversations/{conversation_id}/messages")
async def get_messages(
    conversation_id: UUID,
    before: Optional[datetime] = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_agent),
):
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == current_user.tenant_id,
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    query = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(desc(Message.created_at))
        .limit(limit)
    )
    if before:
        query = query.where(Message.created_at < before)

    result = await db.execute(query)
    messages = list(reversed(result.scalars().all()))

    return [
        {
            "id": str(m.id),
            "direction": m.direction,
            "message_type": m.message_type,
            "content": m.content,
            "has_media": bool((m.extra_data or {}).get("media_id")),
            "mime_type": (m.extra_data or {}).get("mime_type"),
            "filename": (m.extra_data or {}).get("filename"),
            "error": (m.extra_data or {}).get("error"),
            "status": m.status,
            "is_internal_note": m.is_internal_note,
            "sent_by_agent_id": str(m.sent_by_agent_id) if m.sent_by_agent_id else None,
            "created_at": m.created_at.isoformat(),
        }
        for m in messages
    ]


@router.post("/conversations/{conversation_id}/messages", status_code=201)
async def send_message(
    conversation_id: UUID,
    payload: SendMessagePayload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_agent),
):
    result = await db.execute(
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.tenant_id == current_user.tenant_id)
        .options(selectinload(Conversation.contact))
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    async def deliver(account: WhatsAppAccount) -> dict:
        return await send_whatsapp_message(
            account.phone_number_id, account.access_token, conv.contact.phone, "text", payload.content
        )

    message = Message(
        conversation_id=conversation_id,
        tenant_id=current_user.tenant_id,
        direction=MessageDirection.OUTBOUND,
        message_type="text",
        content=payload.content,
        is_internal_note=payload.is_internal_note,
        sent_by_agent_id=current_user.id,
        status=MessageStatus.SENT,
        extra_data={},
    )
    return await store_and_send(db, conv, message, None if payload.is_internal_note else deliver)


def describe_send_error(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        try:
            error = exc.response.json().get("error", {})
        except ValueError:
            error = {}
        if error.get("code") == 131047:
            return "More than 24 hours since the customer's last message. Send a template instead."
        return error.get("message") or f"WhatsApp rejected the message ({exc.response.status_code})."
    return "Could not reach WhatsApp. Please try again."


async def store_and_send(db: AsyncSession, conv: Conversation, message: Message, deliver) -> dict:
    """
    Save an agent's message, sending it first unless `deliver` is None (a note).
    A failed send is stored as failed and reported, so it never looks delivered.
    """
    if deliver:
        account = await db.scalar(
            select(WhatsAppAccount)
            .where(
                WhatsAppAccount.tenant_id == conv.tenant_id,
                WhatsAppAccount.is_active == True,
            )
            # the conversation's own number first, else any connected one
            .order_by((WhatsAppAccount.id == conv.whatsapp_account_id).desc())
            .limit(1)
        )
        error = None if account else "No WhatsApp number is connected."
        if account:
            try:
                message.wa_message_id = message_id(await deliver(account))
            except httpx.HTTPError as exc:
                logger.warning("WhatsApp send failed: %s", exc)
                error = describe_send_error(exc)
        if error:
            message.status = MessageStatus.FAILED
            message.extra_data = {**(message.extra_data or {}), "error": error}

        conv.last_message_at = utcnow()
        conv.last_message_preview = (message.content or f"[{message.message_type}]")[:100]

    db.add(message)
    await db.commit()

    await manager.broadcast_to_tenant(
        str(conv.tenant_id), {"event": "new_message", "conversation_id": str(conv.id)}
    )
    return {
        "id": str(message.id),
        "status": message.status,
        "error": (message.extra_data or {}).get("error"),
    }


# ─── Media ────────────────────────────────────────────────────────────────────

# Types WhatsApp accepts, and the kind of message each is sent as
SENDABLE_MEDIA = {
    "image/jpeg": "image",
    "image/png": "image",
    "video/mp4": "video",
    "audio/mpeg": "audio",
    "audio/ogg": "audio",
    "application/pdf": "document",
    "text/plain": "document",
    "application/msword": "document",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "document",
    "application/vnd.ms-excel": "document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "document",
}
MAX_MEDIA_BYTES = {"image": 5 * 2**20, "video": 16 * 2**20, "audio": 16 * 2**20, "document": 16 * 2**20}


@router.post("/conversations/{conversation_id}/media", status_code=201)
async def send_media(
    conversation_id: UUID,
    file: UploadFile = File(...),
    caption: str = Form(default="", max_length=1024),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_agent),
):
    conv = await db.scalar(
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.tenant_id == current_user.tenant_id)
        .options(selectinload(Conversation.contact))
    )
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    mime_type = (file.content_type or "").split(";")[0]
    kind = SENDABLE_MEDIA.get(mime_type)
    if not kind:
        raise HTTPException(status_code=400, detail="WhatsApp does not accept this file type.")
    data = await file.read(MAX_MEDIA_BYTES[kind] + 1)
    if len(data) > MAX_MEDIA_BYTES[kind]:
        limit = MAX_MEDIA_BYTES[kind] // 2**20
        raise HTTPException(status_code=413, detail=f"File is too large (limit {limit} MB).")
    filename = file.filename or "file"

    message = Message(
        conversation_id=conv.id,
        tenant_id=current_user.tenant_id,
        direction=MessageDirection.OUTBOUND,
        message_type=kind,
        content=caption,
        sent_by_agent_id=current_user.id,
        status=MessageStatus.SENT,
        extra_data={"mime_type": mime_type, "filename": filename},
    )

    async def deliver(account: WhatsAppAccount) -> dict:
        media_id = await upload_media(
            account.phone_number_id, account.access_token, data, filename, mime_type
        )
        message.extra_data = {**message.extra_data, "media_id": media_id}
        content = {"id": media_id}
        if caption and kind != "audio":
            content["caption"] = caption
        if kind == "document":
            content["filename"] = filename
        return await send_whatsapp_message(
            account.phone_number_id, account.access_token, conv.contact.phone, kind, content
        )

    return await store_and_send(db, conv, message, deliver)


@router.get("/messages/{message_id}/media")
async def get_media(
    message_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_agent),
):
    """Serve an attachment, from our own storage when archived there, else from Meta."""
    message = await db.get(Message, message_id)
    if not message or message.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Message not found.")
    extra = message.extra_data or {}
    if not extra.get("media_id"):
        raise HTTPException(status_code=404, detail="This message has no attachment.")

    try:
        if extra.get("storage_key"):
            data = await get_object(extra["storage_key"])
            mime_type = extra.get("mime_type") or "application/octet-stream"
        else:
            token = await db.scalar(
                select(WhatsAppAccount.access_token)
                .join(Conversation, Conversation.whatsapp_account_id == WhatsAppAccount.id)
                .where(Conversation.id == message.conversation_id)
            )
            data, mime_type = await download_media(extra["media_id"], token or "")
    except Exception:
        logger.exception("Could not load media for message %s", message_id)
        raise HTTPException(status_code=502, detail="The attachment is no longer available.")

    # The type comes from the sender, so never let a browser treat it as a page.
    return Response(
        content=data,
        media_type=mime_type,
        headers={
            "Content-Disposition": "attachment",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.get("/agents")
async def list_agents(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_agent),
):
    """Teammates a conversation or lead can be assigned to."""
    result = await db.execute(
        select(User)
        .where(User.tenant_id == current_user.tenant_id, User.is_active == True)
        .order_by(User.name)
    )
    return [
        {"id": str(u.id), "name": u.name, "role": u.role, "is_online": u.is_online}
        for u in result.scalars()
    ]


# ─── Agent actions ────────────────────────────────────────────────────────────

@router.post("/conversations/{conversation_id}/takeover")
async def agent_takeover(
    conversation_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_agent),
):
    """Agent takes over from bot."""
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == current_user.tenant_id,
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    conv.bot_active = False
    conv.status = ConversationStatus.ASSIGNED
    conv.assigned_agent_id = current_user.id
    await db.commit()

    await manager.broadcast_to_tenant(
        str(current_user.tenant_id),
        {
            "event": "agent_takeover",
            "conversation_id": str(conversation_id),
            "agent": {"id": str(current_user.id), "name": current_user.name},
        },
    )
    return {"message": "Bot paused. Conversation assigned to you.", "bot_active": False}


@router.post("/conversations/{conversation_id}/handback")
async def handback_to_bot(
    conversation_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_agent),
):
    """Return conversation to bot."""
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == current_user.tenant_id,
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    conv.bot_active = True
    conv.status = ConversationStatus.BOT
    conv.assigned_agent_id = None
    conv.extra_data = {}  # start from the welcome message, not a half-finished question
    await db.commit()
    await manager.broadcast_to_tenant(
        str(current_user.tenant_id),
        {"event": "conversation_updated", "conversation_id": str(conversation_id)},
    )
    return {"message": "Conversation returned to bot.", "bot_active": True}


@router.patch("/conversations/{conversation_id}/assign")
async def assign_conversation(
    conversation_id: UUID,
    payload: AssignPayload,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_agent),
):
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == current_user.tenant_id,
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")

    if payload.agent_id:
        # Verify agent belongs to tenant
        agent = await db.get(User, payload.agent_id)
        if not agent or agent.tenant_id != current_user.tenant_id or not agent.is_active:
            raise HTTPException(status_code=404, detail="Agent not found.")
        conv.assigned_agent_id = payload.agent_id
        conv.status = ConversationStatus.ASSIGNED
        conv.bot_active = False
    else:
        conv.assigned_agent_id = None
        conv.status = ConversationStatus.OPEN

    await db.commit()

    await manager.broadcast_to_tenant(
        str(current_user.tenant_id),
        {
            "event": "conversation_assigned",
            "conversation_id": str(conversation_id),
            "agent_id": str(payload.agent_id) if payload.agent_id else None,
        },
    )
    return {"conversation_id": str(conversation_id), "assigned_agent_id": str(payload.agent_id) if payload.agent_id else None}


@router.patch("/conversations/{conversation_id}/status")
async def update_conversation_status(
    conversation_id: UUID,
    payload: ConversationStatusUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_any_agent),
):
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.tenant_id == current_user.tenant_id,
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    conv.status = payload.status
    # Keep the bot switch in step: only a "bot" conversation is answered by the bot.
    conv.bot_active = payload.status == ConversationStatus.BOT
    await db.commit()
    await manager.broadcast_to_tenant(
        str(current_user.tenant_id),
        {"event": "conversation_updated", "conversation_id": str(conversation_id)},
    )
    return {"status": conv.status}
