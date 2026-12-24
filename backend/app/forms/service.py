"""Form answers: validation, and the Form -> Contact -> Lead pipeline."""
import re

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Contact, Form, FormField, FormFieldType, FormResponse, Lead, LeadStage,
)

EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
CONTACT_FIELDS = {"name": 255, "email": 255, "city": 100}  # maps_to -> column length


def _pick(options: list[str], raw: str) -> str | None:
    """Match an option by its number or its text."""
    raw = raw.strip()
    if raw.isdigit() and 1 <= int(raw) <= len(options):
        return options[int(raw) - 1]
    return next((o for o in options if o.lower() == raw.lower()), None)


def validate_answer(field: FormField, raw) -> tuple[object, str | None]:
    """Return (clean value, None) or (None, message explaining what is wrong)."""
    if raw is None or raw == "" or raw == []:
        return None, (f"{field.label} is required." if field.is_required else None)

    options = field.options or []
    text = str(raw).strip()

    if field.field_type == FormFieldType.EMAIL:
        if not EMAIL_RE.fullmatch(text):
            return None, "Please enter a valid email address."
    elif field.field_type == FormFieldType.NUMBER:
        # Phone numbers are number fields too, so allow the usual punctuation.
        if not re.fullmatch(r"[+₹$]?[\d\s,.()-]*\d[\d\s,.()-]*", text):
            return None, "Please enter a number."
    elif field.field_type in (FormFieldType.DROPDOWN, FormFieldType.RADIO) and options:
        choice = _pick(options, text)
        if choice is None:
            return None, "Please choose one of the options."
        return choice, None
    elif field.field_type == FormFieldType.CHECKBOX and options:
        whole = _pick(options, text) if isinstance(raw, str) else None
        parts = [whole] if whole else (raw if isinstance(raw, list) else text.split(","))
        chosen = [_pick(options, str(p)) for p in parts]
        if None in chosen:
            return None, "Please choose from the options, separated by commas."
        return chosen, None
    return text, None


async def record_response(
    db: AsyncSession, form: Form, answers: dict, contact: Contact | None
) -> FormResponse:
    """
    Save a completed form. When the contact is known, fill in their blank
    details from the mapped fields and open a lead (or add to the open one).
    """
    response = FormResponse(
        form_id=form.id,
        tenant_id=form.tenant_id,
        contact_id=contact.id if contact else None,
        answers=answers,
    )
    db.add(response)
    await db.execute(
        update(Form)
        .where(Form.id == form.id)
        .values(response_count=func.coalesce(Form.response_count, 0) + 1)
        .execution_options(synchronize_session=False)
    )

    if contact:
        lines = [f"Form: {form.name}"]
        for field in form.fields:
            value = answers.get(str(field.id))
            if value in (None, "", []):
                continue
            shown = ", ".join(value) if isinstance(value, list) else str(value)
            lines.append(f"{field.label}: {shown}")
            limit = CONTACT_FIELDS.get(field.maps_to)
            if limit and not getattr(contact, field.maps_to):
                setattr(contact, field.maps_to, shown[:limit])
        summary = "\n".join(lines)

        lead = await db.scalar(
            select(Lead)
            .where(
                Lead.contact_id == contact.id,
                Lead.stage.notin_([LeadStage.WON, LeadStage.LOST]),
            )
            .order_by(Lead.created_at.desc())
            .limit(1)
        )
        if lead:
            lead.notes = f"{lead.notes}\n\n{summary}" if lead.notes else summary
        else:
            db.add(Lead(
                tenant_id=form.tenant_id,
                contact_id=contact.id,
                stage=LeadStage.NEW,
                source="whatsapp_form",
                notes=summary,
            ))

    await db.flush()
    return response
