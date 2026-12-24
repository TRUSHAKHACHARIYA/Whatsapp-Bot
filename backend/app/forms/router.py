from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database.session import get_db
from app.database.models import Form, FormField, FormResponse, Contact, FormFieldType, User
from app.auth.dependencies import get_current_user, require_admin_or_owner
from app.core.utils import normalize_phone, phone_variants
from app.forms.service import record_response, validate_answer

router = APIRouter(prefix="/forms", tags=["forms"])


class FormFieldSchema(BaseModel):
    label: str
    field_type: FormFieldType
    is_required: bool = True
    order: Optional[int] = None  # defaults to the end of the form
    options: list[str] = []
    placeholder: Optional[str] = None
    maps_to: Optional[str] = None  # name, email, phone, city


class FormCreate(BaseModel):
    name: str
    description: Optional[str] = None
    fields: list[FormFieldSchema] = []


class FormUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None


class FormFieldUpdate(BaseModel):
    label: Optional[str] = None
    field_type: Optional[FormFieldType] = None
    is_required: Optional[bool] = None
    order: Optional[int] = None
    options: Optional[list[str]] = None
    placeholder: Optional[str] = None
    maps_to: Optional[str] = None


class FormResponseSubmit(BaseModel):
    answers: dict  # field_id -> value
    contact_phone: Optional[str] = None


@router.get("/")
async def list_forms(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Form)
        .where(Form.tenant_id == current_user.tenant_id)
        .options(selectinload(Form.fields))
        .order_by(Form.created_at.desc())
    )
    forms = result.scalars().all()
    return [
        {
            "id": str(f.id),
            "name": f.name,
            "description": f.description,
            "is_active": f.is_active,
            "response_count": f.response_count,
            "field_count": len(f.fields),
            "created_at": f.created_at.isoformat(),
        }
        for f in forms
    ]


@router.get("/{form_id}")
async def get_form(
    form_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Form)
        .where(Form.id == form_id, Form.tenant_id == current_user.tenant_id)
        .options(selectinload(Form.fields))
    )
    form = result.scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Form not found.")
    return {
        "id": str(form.id),
        "name": form.name,
        "description": form.description,
        "is_active": form.is_active,
        "response_count": form.response_count,
        "fields": [
            {
                "id": str(ff.id),
                "label": ff.label,
                "field_type": ff.field_type,
                "is_required": ff.is_required,
                "order": ff.order,
                "options": ff.options,
                "placeholder": ff.placeholder,
                "maps_to": ff.maps_to,
            }
            for ff in sorted(form.fields, key=lambda x: x.order)
        ],
    }


@router.post("/", status_code=201)
async def create_form(
    payload: FormCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    form = Form(
        tenant_id=current_user.tenant_id,
        name=payload.name,
        description=payload.description,
    )
    db.add(form)
    await db.flush()

    for i, field_data in enumerate(payload.fields):
        field = FormField(
            form_id=form.id,
            order=field_data.order if field_data.order is not None else i,
            **field_data.model_dump(exclude={"order"}),
        )
        db.add(field)

    await db.commit()
    await db.refresh(form)
    return {"id": str(form.id), "name": form.name}


@router.patch("/{form_id}")
async def update_form(
    form_id: UUID,
    payload: FormUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    form = await db.get(Form, form_id)
    if not form or form.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Form not found.")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(form, field, value)
    await db.commit()
    return {"id": str(form.id)}


@router.delete("/{form_id}", status_code=204)
async def delete_form(
    form_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    form = await db.get(Form, form_id)
    if not form or form.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Form not found.")
    await db.delete(form)
    await db.commit()


class FieldOrder(BaseModel):
    field_ids: list[UUID]


@router.put("/{form_id}/fields/order")
async def reorder_fields(
    form_id: UUID,
    payload: FieldOrder,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    form = await db.get(Form, form_id)
    if not form or form.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Form not found.")
    result = await db.execute(select(FormField).where(FormField.form_id == form_id))
    fields = {f.id: f for f in result.scalars()}
    if set(payload.field_ids) != set(fields) or len(payload.field_ids) != len(fields):
        raise HTTPException(status_code=400, detail="List every field of the form exactly once.")
    for position, field_id in enumerate(payload.field_ids):
        fields[field_id].order = position
    await db.commit()
    return {"message": "Fields reordered."}


@router.post("/{form_id}/fields", status_code=201)
async def add_field(
    form_id: UUID,
    payload: FormFieldSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    form = await db.get(Form, form_id)
    if not form or form.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Form not found.")
    order = payload.order
    if order is None:
        last = await db.scalar(select(func.max(FormField.order)).where(FormField.form_id == form_id))
        order = 0 if last is None else last + 1
    field = FormField(form_id=form_id, order=order, **payload.model_dump(exclude={"order"}))
    db.add(field)
    await db.commit()
    await db.refresh(field)
    return {"id": str(field.id)}


@router.patch("/{form_id}/fields/{field_id}")
async def update_field(
    form_id: UUID,
    field_id: UUID,
    payload: FormFieldUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    form = await db.get(Form, form_id)
    if not form or form.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Form not found.")
    field = await db.get(FormField, field_id)
    if not field or field.form_id != form_id:
        raise HTTPException(status_code=404, detail="Field not found.")
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(field, k, v)
    await db.commit()
    return {"id": str(field.id)}


@router.delete("/{form_id}/fields/{field_id}", status_code=204)
async def delete_field(
    form_id: UUID,
    field_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    form = await db.get(Form, form_id)
    if not form or form.tenant_id != current_user.tenant_id:
        raise HTTPException(status_code=404, detail="Form not found.")
    field = await db.get(FormField, field_id)
    if not field or field.form_id != form_id:
        raise HTTPException(status_code=404, detail="Field not found.")
    await db.delete(field)
    await db.commit()


@router.post("/{form_id}/responses", status_code=201)
async def submit_response(
    form_id: UUID,
    payload: FormResponseSubmit,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Submit a form response. Optionally links to a contact by phone."""
    result = await db.execute(
        select(Form)
        .where(Form.id == form_id, Form.tenant_id == current_user.tenant_id, Form.is_active == True)
        .options(selectinload(Form.fields))
    )
    form = result.scalar_one_or_none()
    if not form:
        raise HTTPException(status_code=404, detail="Form not found or inactive.")

    answers = {}
    for field in form.fields:
        value, error = validate_answer(field, payload.answers.get(str(field.id)))
        if error:
            raise HTTPException(status_code=422, detail=f"{field.label}: {error}")
        if value is not None:
            answers[str(field.id)] = value

    # The phone number identifies the contact: given directly, or through a mapped field.
    phone_raw = payload.contact_phone or next(
        (answers[str(f.id)] for f in form.fields if f.maps_to == "phone" and str(f.id) in answers), None
    )
    contact = None
    if phone_raw:
        phone = normalize_phone(str(phone_raw))
        if not phone:
            raise HTTPException(status_code=422, detail="Enter a valid phone number.")
        contact = await db.scalar(
            select(Contact)
            .where(
                Contact.tenant_id == current_user.tenant_id,
                Contact.phone.in_(phone_variants(phone)),
            )
            .limit(1)
        )
        if not contact:
            contact = Contact(tenant_id=current_user.tenant_id, phone=phone, source="whatsapp_form")
            db.add(contact)
            await db.flush()

    response = await record_response(db, form, answers, contact)
    await db.commit()
    return {"id": str(response.id), "contact_id": str(contact.id) if contact else None}


@router.get("/{form_id}/responses")
async def list_responses(
    form_id: UUID,
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
):
    form = await db.scalar(
        select(Form)
        .where(Form.id == form_id, Form.tenant_id == current_user.tenant_id)
        .options(selectinload(Form.fields))
    )
    if not form:
        raise HTTPException(status_code=404, detail="Form not found.")
    labels = {str(f.id): f.label for f in form.fields}
    result = await db.execute(
        select(FormResponse, Contact)
        .outerjoin(Contact, Contact.id == FormResponse.contact_id)
        .where(FormResponse.form_id == form_id)
        .order_by(FormResponse.created_at.desc())
        .offset(skip)
        .limit(limit)
    )
    return [
        {
            "id": str(r.id),
            "contact_id": str(r.contact_id) if r.contact_id else None,
            "contact": {"name": c.name, "phone": c.phone} if c else None,
            "answers": r.answers,
            # Same answers by question, for display. Fields deleted since keep their id.
            "answers_by_label": [
                {"label": labels.get(key, "Deleted field"), "value": value}
                for key, value in r.answers.items()
            ],
            "created_at": r.created_at.isoformat(),
        }
        for r, c in result.all()
    ]
