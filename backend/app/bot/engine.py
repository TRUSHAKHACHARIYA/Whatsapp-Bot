"""
Bot engine: rule-based menus, FAQ matching, info capture and in-chat forms.

`run_step` decides what the bot does with one message and touches nothing
outside its arguments (it only reads FAQs and forms). `process_message` carries
the decision out. The flow builder's test panel uses `run_step` too, so a test
behaves exactly like the live bot.

Bot state lives in Conversation.extra_data:
    current_node_id   menu / collect_info / form the customer is on
    form              {"index": int, "answers": {field_id: value}}
"""
import logging
from dataclasses import dataclass, field

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.utils import utcnow
from app.database.models import (
    BotFlow, Contact, Conversation, ConversationStatus, FAQ, Form, FormField, FormFieldType,
    Lead, LeadStage, Message, MessageDirection, MessageStatus, WhatsAppAccount,
)
from app.forms.service import record_response, validate_answer
from app.whatsapp.client import message_id, send_whatsapp_message

logger = logging.getLogger(__name__)

GREETINGS = {"hi", "hello", "hii", "hey", "start", "menu"}
SKIP_WORDS = {"skip", "-"}
MAX_LIST_ROWS = 10  # Meta's limit for an interactive list
DEFAULT_FALLBACK = (
    "Sorry, I didn't quite understand that. 🤔\n\n"
    "Reply *menu* to see all options or type your question."
)
DEFAULT_CONFIRMATION = (
    "Thanks! We've received your details and will get back to you shortly. "
    "Reply *menu* for other options."
)


@dataclass
class Reply:
    text: str
    menu: dict | None = None  # set when this should go out as buttons or a list


@dataclass
class Step:
    matched: str
    replies: list[Reply] = field(default_factory=list)
    state: dict = field(default_factory=dict)
    handoff: bool = False
    faq_id: object = None
    lead_note: str | None = None
    completed_form: Form | None = None
    form_answers: dict | None = None


# ─── Deciding ─────────────────────────────────────────────────────────────────

async def run_step(
    db: AsyncSession,
    tenant_id,
    nodes: list,
    text: str,
    state: dict,
    contact_phone: str | None = None,
    reply_id: str | None = None,
) -> Step:
    raw = text.strip()
    lowered = raw.lower()
    current = find_node_by_id(nodes, state.get("current_node_id"))

    # 1. A greeting always goes back to the start.
    if lowered in GREETINGS and nodes:
        return welcome_step(nodes)

    # 2. A tapped option says exactly which menu and choice it belongs to.
    tapped = resolve_tap(nodes, reply_id)
    if tapped:
        return await enter_node(db, tenant_id, tapped, nodes, state, contact_phone)

    # 3. We asked a question, so this is the answer. FAQs must not hijack it.
    if current and current.get("type") == "collect_info":
        return Step(
            matched="collect_info",
            replies=[Reply(node_data(current).get("confirmation") or DEFAULT_CONFIRMATION)],
            lead_note=raw,
        )
    if current and current.get("type") == "form":
        step = await form_step(db, tenant_id, current, state, raw, contact_phone)
        if step:
            return step

    # 4. A menu choice typed as a number or as its label.
    if current and current.get("type") == "menu":
        option = match_option(current, lowered)
        target = find_node_by_id(nodes, option.get("target_node_id")) if option else None
        if target:
            return await enter_node(db, tenant_id, target, nodes, state, contact_phone)

    # 5. FAQs work in any state, and even without an active flow.
    faq = await match_faq(lowered, tenant_id, db)
    if faq:
        return Step(matched="faq", replies=[Reply(faq.answer)], state=state, faq_id=faq.id)

    # 6. First contact.
    if not current and nodes and not state.get("welcomed"):
        return welcome_step(nodes)

    fallback = find_node_by_type(nodes, "fallback")
    return Step(
        matched="fallback",
        replies=[Reply((fallback and node_data(fallback).get("text")) or DEFAULT_FALLBACK)],
        state=state,
    )


def welcome_step(nodes: list) -> Step:
    step = Step(matched="welcome", state={"welcomed": True})
    welcome = find_node_by_type(nodes, "welcome")
    menu = find_node_by_type(nodes, "menu")
    if welcome:
        step.replies.append(Reply(node_data(welcome).get("text") or "Welcome!"))
    if menu:
        step.replies.append(Reply(format_menu_text(menu), menu=menu))
        step.state["current_node_id"] = menu["id"]
    if not step.replies:
        step.replies.append(Reply("Welcome! How can we help you?"))
    return step


async def enter_node(
    db: AsyncSession, tenant_id, node: dict, nodes: list, state: dict, contact_phone: str | None
) -> Step:
    data = node_data(node)
    kind = node.get("type")
    here = {"welcomed": True, "current_node_id": node["id"]}

    if kind == "menu":
        return Step(matched="menu", replies=[Reply(format_menu_text(node), menu=node)], state=here)
    if kind == "collect_info":
        return Step(
            matched="collect_info",
            replies=[Reply(data.get("prompt") or "Please provide your details:")],
            state=here,
        )
    if kind == "form":
        return await start_form(db, tenant_id, node, state, contact_phone)
    if kind == "agent_handoff":
        return Step(
            matched="agent_handoff",
            replies=[Reply(data.get("message") or "Connecting you with our team. Please wait a moment...")],
            state={"welcomed": True},
            handoff=True,
        )
    if kind == "faq":
        return Step(
            matched="faq_prompt",
            replies=[Reply(data.get("text") or "Sure, what would you like to know?")],
            state={**state, "welcomed": True},
        )
    if kind == "welcome":
        return welcome_step(nodes)
    # text / fallback: stay on the menu so another option can be picked right away
    return Step(
        matched="text", replies=[Reply(data.get("text") or "…")], state={**state, "welcomed": True}
    )


# ─── Forms ────────────────────────────────────────────────────────────────────

async def load_form(db: AsyncSession, tenant_id, node: dict) -> Form | None:
    from uuid import UUID

    try:
        form_id = UUID(str(node_data(node).get("form_id")))
    except ValueError:
        return None
    form = await db.scalar(
        select(Form)
        .where(Form.id == form_id, Form.tenant_id == tenant_id, Form.is_active == True)
        .options(selectinload(Form.fields))
    )
    return form if form and form.fields else None


def ask_field(form_field: FormField) -> str:
    lines = [form_field.label]
    if form_field.options:
        lines += [f"{i}. {option}" for i, option in enumerate(form_field.options, 1)]
        if form_field.field_type == FormFieldType.CHECKBOX:
            lines.append("(Choose one or more, separated by commas)")
    elif form_field.placeholder:
        lines.append(f"e.g. {form_field.placeholder}")
    if not form_field.is_required:
        lines.append("(Optional: reply *skip* to leave blank)")
    return "\n".join(lines)


def next_field(form: Form, index: int, answers: dict, contact_phone: str | None) -> int:
    """Move past fields we can already answer: on WhatsApp the phone number is known."""
    while index < len(form.fields) and form.fields[index].maps_to == "phone" and contact_phone:
        answers[str(form.fields[index].id)] = contact_phone
        index += 1
    return index


async def start_form(db, tenant_id, node: dict, state: dict, contact_phone: str | None) -> Step:
    form = await load_form(db, tenant_id, node)
    if not form:
        logger.warning("Flow node %s points to a missing, inactive or empty form.", node.get("id"))
        return Step(
            matched="form_unavailable",
            replies=[Reply("Sorry, this form isn't available right now. Reply *menu* for other options.")],
            state=state,
        )
    answers: dict = {}
    index = next_field(form, 0, answers, contact_phone)
    replies = [Reply(node_data(node)["intro"])] if node_data(node).get("intro") else []
    return advance_form(form, node, index, answers, replies)


def advance_form(form: Form, node: dict, index: int, answers: dict, replies: list[Reply]) -> Step:
    if index >= len(form.fields):
        replies.append(Reply(node_data(node).get("confirmation") or DEFAULT_CONFIRMATION))
        return Step(
            matched="form_complete", replies=replies,
            completed_form=form, form_answers=answers,
        )
    replies.append(Reply(ask_field(form.fields[index])))
    return Step(
        matched="form",
        replies=replies,
        state={
            "welcomed": True,
            "current_node_id": node["id"],
            "form": {"index": index, "answers": answers},
        },
    )


async def form_step(
    db, tenant_id, node: dict, state: dict, raw: str, contact_phone: str | None
) -> Step | None:
    form = await load_form(db, tenant_id, node)
    progress = state.get("form") or {}
    index = progress.get("index", 0)
    # The form may have been edited or switched off half-way through.
    if not form or index >= len(form.fields):
        return None

    current = form.fields[index]
    value = None if raw.lower() in SKIP_WORDS and not current.is_required else raw
    clean, error = validate_answer(current, value)
    if error:
        return Step(matched="form", replies=[Reply(f"{error}\n\n{ask_field(current)}")], state=state)

    answers = dict(progress.get("answers") or {})
    if clean is not None:
        answers[str(current.id)] = clean
    index = next_field(form, index + 1, answers, contact_phone)
    return advance_form(form, node, index, answers, [])


# ─── FAQ matching ─────────────────────────────────────────────────────────────

async def match_faq(text: str, tenant_id, db: AsyncSession) -> FAQ | None:
    """The active FAQ with the most keyword hits in the message."""
    result = await db.execute(
        select(FAQ).where(FAQ.tenant_id == tenant_id, FAQ.is_active == True).order_by(FAQ.created_at)
    )
    best, best_hits = None, 0
    for faq in result.scalars():
        hits = sum(1 for kw in (faq.keywords or []) if kw.strip() and kw.strip().lower() in text)
        if hits > best_hits:
            best, best_hits = faq, hits
    return best


# ─── Acting ───────────────────────────────────────────────────────────────────

async def process_message(
    content: str,
    conversation: Conversation,
    contact: Contact,
    wa_account: WhatsAppAccount,
    db: AsyncSession,
    reply_id: str | None = None,
):
    """Answer one customer message."""
    if not content:
        return

    flow = await db.scalar(
        select(BotFlow)
        .where(BotFlow.tenant_id == wa_account.tenant_id, BotFlow.is_active == True)
        .limit(1)
    )
    nodes = (flow.flow_data or {}).get("nodes", []) if flow else []
    state = conversation.extra_data or {}

    step = await run_step(
        db, wa_account.tenant_id, nodes, content, state,
        contact_phone=contact.phone, reply_id=reply_id,
    )

    if step.matched == "fallback" and not flow:
        # No flow is live: greet once, then leave the conversation to the team.
        conversation.status = ConversationStatus.OPEN
        if state.get("welcomed"):
            return
        greeting = f"👋 Hello{' ' + contact.name if contact.name else ''}! Thanks for your message."
        step = Step(
            matched="welcome",
            replies=[Reply(f"{greeting} Our team will get back to you soon.")],
            state={"welcomed": True},
        )

    # Assign a new dict: changes inside a JSON value are not tracked.
    conversation.extra_data = step.state

    if step.faq_id:
        await db.execute(
            update(FAQ)
            .where(FAQ.id == step.faq_id)
            .values(hit_count=func.coalesce(FAQ.hit_count, 0) + 1)
            .execution_options(synchronize_session=False)
        )
    if step.lead_note:
        db.add(Lead(
            tenant_id=wa_account.tenant_id,
            contact_id=contact.id,
            stage=LeadStage.NEW,
            source="whatsapp_bot",
            notes=step.lead_note,
        ))
    if step.completed_form:
        await record_response(db, step.completed_form, step.form_answers or {}, contact)
    if step.handoff:
        conversation.bot_active = False
        conversation.status = ConversationStatus.OPEN

    for reply in step.replies:
        await reply_text(conversation, contact, wa_account, db, reply.text, menu=reply.menu)


async def reply_text(
    conversation: Conversation,
    contact: Contact,
    wa_account: WhatsAppAccount,
    db: AsyncSession,
    text: str,
    menu: dict | None = None,
) -> Message:
    """Send a bot message and record it. A failed send is recorded as failed, never raised."""
    message = Message(
        conversation_id=conversation.id,
        tenant_id=wa_account.tenant_id,
        direction=MessageDirection.OUTBOUND,
        message_type="interactive" if menu else "text",
        content=text,
        status=MessageStatus.SENT,
        created_at=utcnow(),
    )
    interactive = build_interactive(menu) if menu else None
    try:
        response = await send_whatsapp_message(
            wa_account.phone_number_id,
            wa_account.access_token,
            contact.phone,
            "interactive" if interactive else "text",
            interactive or text,
        )
        message.wa_message_id = message_id(response)
    except httpx.HTTPError as exc:
        logger.warning("Bot reply could not be sent: %s", exc)
        message.status = MessageStatus.FAILED

    db.add(message)
    conversation.last_message_at = message.created_at
    conversation.last_message_preview = text[:100]
    return message


# ─── Menus ────────────────────────────────────────────────────────────────────

def menu_options(menu_node: dict) -> list[dict]:
    return [o for o in node_data(menu_node).get("options") or [] if o.get("label")]


def build_interactive(menu_node: dict) -> dict | None:
    """Buttons for up to three options, a list for up to ten, else None (send as text)."""
    data = node_data(menu_node)
    options = menu_options(menu_node)
    if not options or len(options) > MAX_LIST_ROWS:
        return None

    header, body = data.get("header"), data.get("body")
    interactive: dict = {"body": {"text": body or header or "How can I help you?"}}
    if header and body:
        interactive["header"] = {"type": "text", "text": header[:60]}

    def tap_id(i: int) -> str:
        return f"{menu_node['id']}:{i}"

    if len(options) <= 3:
        interactive["type"] = "button"
        interactive["action"] = {"buttons": [
            {"type": "reply", "reply": {"id": tap_id(i), "title": o["label"][:20]}}
            for i, o in enumerate(options)
        ]}
    else:
        rows = []
        for i, o in enumerate(options):
            row = {"id": tap_id(i), "title": o["label"][:24]}
            if len(o["label"]) > 24:
                row["description"] = o["label"][:72]
            rows.append(row)
        interactive["type"] = "list"
        interactive["action"] = {"button": "View Options", "sections": [{"title": "Menu", "rows": rows}]}
    return interactive


def resolve_tap(nodes: list, reply_id: str | None) -> dict | None:
    if not reply_id or ":" not in reply_id:
        return None
    node_id, _, index = reply_id.rpartition(":")
    menu = find_node_by_id(nodes, node_id)
    if not menu or not index.isdigit():
        return None
    options = menu_options(menu)
    if int(index) >= len(options):
        return None
    return find_node_by_id(nodes, options[int(index)].get("target_node_id"))


def match_option(menu_node: dict, text: str) -> dict | None:
    for i, option in enumerate(menu_options(menu_node), 1):
        label = option["label"].lower()
        # Tapping a button on an old client may send only the shortened title.
        if text in {str(i), label, label[:20], label[:24]}:
            return option
    return None


def format_menu_text(menu_node: dict) -> str:
    data = node_data(menu_node)
    intro = [t for t in (data.get("header"), data.get("body")) if t] or ["How can I help you?"]
    options = [f"{i}. {o['label']}" for i, o in enumerate(menu_options(menu_node), 1)]
    return "\n".join([*intro, "", *options])


# ─── Nodes ────────────────────────────────────────────────────────────────────

def node_data(node: dict) -> dict:
    return node.get("data") or {}


def find_node_by_type(nodes: list, node_type: str) -> dict | None:
    return next((n for n in nodes if n.get("type") == node_type), None)


def find_node_by_id(nodes: list, node_id: str | None) -> dict | None:
    return next((n for n in nodes if node_id and n.get("id") == node_id), None)


def flow_problems(nodes: list) -> list[str]:
    """Reasons a flow would leave customers stuck. Checked before it goes live."""
    if not nodes:
        return ["Cannot activate an empty flow."]
    problems = []
    if not find_node_by_type(nodes, "welcome") and not find_node_by_type(nodes, "menu"):
        problems.append("Add a welcome message or a menu, so the bot has somewhere to start.")
    for node in nodes:
        if node.get("type") == "menu":
            options = menu_options(node)
            if not options:
                problems.append("A menu has no options.")
            for option in options:
                if not find_node_by_id(nodes, option.get("target_node_id")):
                    problems.append(f'Menu option "{option["label"]}" does not lead anywhere.')
        elif node.get("type") == "form" and not node_data(node).get("form_id"):
            problems.append("A form step has no form selected.")
    return problems
