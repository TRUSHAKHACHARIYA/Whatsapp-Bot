"""Who a campaign goes to, and what each recipient's message says."""
from sqlalchemy import select

from app.database.models import Contact, Lead, LeadStage


def audience_query(tenant_id, audience_filter: dict | None):
    """
    Contacts a campaign reaches. Opted-out contacts are never included.
    `tags`: must have all of them. `lead_stages`: has a lead in any of them.
    """
    audience_filter = audience_filter or {}
    query = select(Contact).where(Contact.tenant_id == tenant_id, Contact.opted_out.isnot(True))
    tags = audience_filter.get("tags") or []
    if tags:
        query = query.where(Contact.tags.contains(tags))
    stages = audience_filter.get("lead_stages") or []
    if stages:
        query = query.where(
            Contact.id.in_(
                select(Lead.contact_id).where(
                    Lead.tenant_id == tenant_id, Lead.stage.in_([LeadStage(s) for s in stages])
                )
            )
        )
    return query


def template_payload(campaign, contact: Contact) -> dict:
    payload = {
        "name": campaign.template_name,
        "language": {"code": campaign.template_language or "en"},
    }
    if campaign.template_variables:
        values = {
            "{{name}}": contact.name or "there",
            "{{phone}}": contact.phone,
            "{{city}}": contact.city or "",
        }
        parameters = []
        for variable in campaign.template_variables:
            text = str(variable)
            for placeholder, value in values.items():
                text = text.replace(placeholder, value)
            parameters.append({"type": "text", "text": text or "-"})  # Meta rejects empty text
        payload["components"] = [{"type": "body", "parameters": parameters}]
    return payload
