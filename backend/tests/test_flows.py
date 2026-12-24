"""End-to-end behaviour: webhook -> bot -> inbox, campaigns, billing, auth."""
import hashlib
import hmac
import json
import uuid
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import func, select, update

from app.core import tasks
from app.core.utils import normalize_phone, utcnow
from app.database.models import (
    Campaign, Contact, Conversation, FormResponse, Lead, Message, Subscription, User,
)


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class Customer:
    """A person writing to a workspace's WhatsApp number."""

    def __init__(self, client, phone_number_id):
        self.client = client
        self.phone_number_id = phone_number_id
        self.phone = f"91{uuid.uuid4().int % 9 * 10**9 + uuid.uuid4().int % 10**9:010d}"

    async def post(self, value):
        body = json.dumps({"entry": [{"changes": [{"value": {
            "metadata": {"phone_number_id": self.phone_number_id}, **value,
        }}]}]}).encode()
        res = await self.client.post(
            "/api/whatsapp/webhook", content=body,
            headers={"X-Hub-Signature-256": "sha256=" + sign("test-app-secret", body)},
        )
        assert res.status_code == 200, res.text

    async def say(self, text=None, message_id=None, **msg):
        msg = msg or {"type": "text", "text": {"body": text}}
        await self.post({
            "contacts": [{"wa_id": self.phone, "profile": {"name": "Priya"}}],
            "messages": [{"id": message_id or f"in.{uuid.uuid4()}", "from": self.phone, **msg}],
        })

    async def status(self, wa_message_id, status):
        await self.post({"statuses": [{"id": wa_message_id, "status": status}]})


@pytest.fixture
async def customer(client, auth_headers, whatsapp):
    pnid = f"pn_{uuid.uuid4().hex}"
    res = await client.post("/api/whatsapp/accounts", headers=auth_headers, json={
        "phone_number": "+911234567890", "phone_number_id": pnid, "waba_id": "w", "access_token": "t",
    })
    assert res.status_code == 201
    return Customer(client, pnid)


@pytest.fixture
async def tenant_id(registered_tenant):
    return uuid.UUID(registered_tenant["user"]["tenant_id"])


async def live_flow(client, headers, nodes):
    res = await client.post("/api/bot/flows", headers=headers, json={"name": "F", "flow_data": {"nodes": nodes}})
    flow_id = res.json()["id"]
    res = await client.post(f"/api/bot/flows/{flow_id}/activate", headers=headers)
    assert res.status_code == 200, res.text
    return flow_id


def menu(*options, id="m"):
    return {"id": id, "type": "menu", "data": {
        "body": "Pick:", "options": [{"label": l, "target_node_id": t} for l, t in options],
    }}


WELCOME = {"id": "w", "type": "welcome", "data": {"text": "Welcome!"}}


class TestBot:
    async def test_menu_text_and_lead_capture(self, client, auth_headers, customer, whatsapp, db, tenant_id):
        await live_flow(client, auth_headers, [
            WELCOME,
            menu(("Opening hours and location", "t"), ("Book", "c")),
            {"id": "t", "type": "text", "data": {"text": "10 to 8"}},
            {"id": "c", "type": "collect_info", "data": {"prompt": "Your name?", "confirmation": "Booked"}},
        ])
        # A keyword that also appears in the customer's answer below
        await client.post("/api/faqs/", headers=auth_headers, json={
            "question": "Q", "answer": "FAQ ANSWER", "keywords": ["delivery"]})

        await customer.say("hello there")
        assert whatsapp.sent[0]["content"] == "Welcome!"
        buttons = whatsapp.sent[1]["content"]["action"]["buttons"]
        assert len(buttons) == 2

        # Tapping sends a shortened title; the id identifies the option
        await customer.say(type="interactive", interactive={
            "type": "button_reply", "button_reply": buttons[0]["reply"]})
        assert whatsapp.texts[-1] == "10 to 8"

        await customer.say("2")
        assert whatsapp.texts[-1] == "Your name?"
        await customer.say("Asha, for delivery on Monday")
        assert whatsapp.texts[-1] == "Booked"
        lead = await db.scalar(select(Lead).where(Lead.tenant_id == tenant_id))
        assert lead.notes == "Asha, for delivery on Monday"

        await customer.say("do you do DELIVERY?")
        assert whatsapp.texts[-1] == "FAQ ANSWER"

    async def test_form_in_chat(self, client, auth_headers, customer, whatsapp, db, tenant_id):
        res = await client.post("/api/forms/", headers=auth_headers, json={"name": "Enquiry", "fields": [
            {"label": "Email", "field_type": "email", "maps_to": "email", "order": 1},
            {"label": "Phone", "field_type": "number", "maps_to": "phone", "order": 2},
            {"label": "Budget", "field_type": "dropdown", "options": ["Low", "High"], "order": 3},
            {"label": "City", "field_type": "text", "is_required": False, "maps_to": "city", "order": 4},
        ]})
        assert res.status_code == 201, res.text
        form_id = res.json()["id"]
        await live_flow(client, auth_headers, [
            WELCOME, menu(("Enquire", "f")), {"id": "f", "type": "form", "data": {"form_id": form_id}},
        ])
        await customer.say("hi")
        await customer.say("1")
        assert whatsapp.texts[-1].startswith("Email")
        await customer.say("not an email")
        assert "valid email" in whatsapp.texts[-1]
        await customer.say("p@example.com")
        assert whatsapp.texts[-1].startswith("Budget")  # phone is known, so not asked
        await customer.say("7")
        assert "choose one" in whatsapp.texts[-1]
        await customer.say("2")
        await customer.say("skip")
        assert whatsapp.texts[-1].startswith("Thanks!")

        contact = await db.scalar(select(Contact).where(Contact.tenant_id == tenant_id))
        assert (contact.email, contact.name, contact.city) == ("p@example.com", "Priya", None)
        response = await db.scalar(select(FormResponse).where(FormResponse.tenant_id == tenant_id))
        assert "High" in response.answers.values() and len(response.answers) == 3
        lead = await db.scalar(select(Lead).where(Lead.tenant_id == tenant_id))
        assert lead.source == "whatsapp_form" and "Budget: High" in lead.notes

        res = await client.get(f"/api/forms/{form_id}/responses", headers=auth_headers)
        assert {"label": "Budget", "value": "High"} in res.json()[0]["answers_by_label"]
        assert (await client.get("/api/forms/", headers=auth_headers)).json()[0]["response_count"] == 1
        # Deleting a form with fields and responses used to violate a constraint
        assert (await client.delete(f"/api/forms/{form_id}", headers=auth_headers)).status_code == 204

    async def test_handoff_silences_bot_until_resolved(self, client, auth_headers, customer, whatsapp, db, tenant_id):
        await live_flow(client, auth_headers, [
            WELCOME, menu(("Human", "h")), {"id": "h", "type": "agent_handoff", "data": {"message": "One moment"}},
        ])
        await customer.say("hi")
        await customer.say("human")
        count = len(whatsapp.sent)
        await customer.say("are you there?")
        assert len(whatsapp.sent) == count

        conv = await db.scalar(select(Conversation).where(Conversation.tenant_id == tenant_id))
        await client.patch(f"/api/chat/conversations/{conv.id}/status", headers=auth_headers, json={"status": "resolved"})
        await customer.say("a new question")
        assert whatsapp.sent[count]["content"] == "Welcome!"

    async def test_flow_with_dead_end_cannot_go_live(self, client, auth_headers):
        res = await client.post("/api/bot/flows", headers=auth_headers, json={
            "name": "F", "flow_data": {"nodes": [WELCOME, menu(("Nowhere", None))]}})
        res = await client.post(f"/api/bot/flows/{res.json()['id']}/activate", headers=auth_headers)
        assert res.status_code == 400 and "Nowhere" in res.json()["detail"]

    async def test_templates_are_activatable(self, client, auth_headers):
        for t in (await client.get("/api/bot/templates", headers=auth_headers)).json():
            res = await client.post("/api/bot/flows/from-template", headers=auth_headers, json={"template_key": t["key"]})
            res = await client.post(f"/api/bot/flows/{res.json()['id']}/activate", headers=auth_headers)
            assert res.status_code == 200, res.text

    async def test_dry_run_follows_the_menu(self, client, auth_headers, db, tenant_id):
        flow = await live_flow(client, auth_headers, [
            WELCOME, menu(("Book", "c")), {"id": "c", "type": "collect_info", "data": {"prompt": "Name?"}}])
        state = {}
        for text, expected in [("hi", "welcome"), ("1", "collect_info"), ("Asha", "collect_info")]:
            res = await client.post(f"/api/bot/flows/{flow}/test", headers=auth_headers, json={"message": text, "state": state})
            assert res.json()["matched"] == expected
            state = res.json()["state"]
        assert await db.scalar(select(func.count(Lead.id)).where(Lead.tenant_id == tenant_id)) == 0

    async def test_without_a_flow_greets_once(self, customer, whatsapp):
        await customer.say("hi")
        await customer.say("anyone?")
        assert len(whatsapp.sent) == 1


class TestWebhook:
    async def test_rejects_bad_signature(self, client):
        res = await client.post("/api/whatsapp/webhook", content=b"{}", headers={"X-Hub-Signature-256": "sha256=00"})
        assert res.status_code == 403

    async def test_redelivery_is_ignored(self, customer, db, tenant_id):
        await customer.say("hi", message_id="same")
        await customer.say("hi", message_id="same")
        inbound = select(func.count(Message.id)).where(Message.tenant_id == tenant_id, Message.wa_message_id == "same")
        assert await db.scalar(inbound) == 1

    async def test_matches_contact_saved_with_plus(self, client, auth_headers, customer, db, tenant_id):
        await client.post("/api/contacts/", headers=auth_headers, json={"phone": f"+{customer.phone[:2]} {customer.phone[2:]}"})
        await customer.say("hi")
        contacts = (await db.scalars(select(Contact).where(Contact.tenant_id == tenant_id))).all()
        assert [c.phone for c in contacts] == [f"+{customer.phone}"]
        assert contacts[0].name == "Priya"

    async def test_stop_and_start(self, customer, whatsapp, db, tenant_id):
        await customer.say("STOP")
        assert await db.scalar(select(Contact.opted_out).where(Contact.tenant_id == tenant_id)) is True
        await db.rollback()
        await customer.say("start")
        assert await db.scalar(select(Contact.opted_out).where(Contact.tenant_id == tenant_id)) is False

    async def test_media_message(self, client, auth_headers, customer, monkeypatch, db, tenant_id):
        await customer.say(type="image", image={"id": "media1", "mime_type": "image/jpeg", "caption": "this one"})
        conv = await db.scalar(select(Conversation).where(Conversation.tenant_id == tenant_id))
        msgs = (await client.get(f"/api/chat/conversations/{conv.id}/messages", headers=auth_headers)).json()
        assert msgs[0]["has_media"] and msgs[0]["content"] == "this one"

        async def fake_download(media_id, token):
            return b"bytes-of-" + media_id.encode(), "image/jpeg"
        monkeypatch.setattr("app.chat.router.download_media", fake_download)
        res = await client.get(f"/api/chat/messages/{msgs[0]['id']}/media", headers=auth_headers)
        assert res.content == b"bytes-of-media1"

    async def test_number_cannot_be_claimed_twice(self, client, customer):
        other = await client.post("/api/auth/signup", json={
            "company_name": f"Other {uuid.uuid4()}", "owner_name": "O", "owner_email": "o@example.com", "password": "testpass123"})
        res = await client.post("/api/whatsapp/accounts", headers={"Authorization": f"Bearer {other.json()['access_token']}"}, json={
            "phone_number": "+91", "phone_number_id": customer.phone_number_id, "waba_id": "w", "access_token": "t"})
        assert res.status_code == 400


class TestInbox:
    @pytest.fixture
    async def conv_url(self, client, auth_headers, customer):
        await customer.say("hi")
        conv = (await client.get("/api/chat/conversations", headers=auth_headers)).json()[0]
        return f"/api/chat/conversations/{conv['id']}"

    async def test_reply_and_note(self, client, auth_headers, conv_url, whatsapp):
        before = len(whatsapp.sent)
        res = await client.post(f"{conv_url}/messages", headers=auth_headers, json={"content": "secret", "is_internal_note": True})
        assert res.status_code == 201 and len(whatsapp.sent) == before
        res = await client.post(f"{conv_url}/messages", headers=auth_headers, json={"content": "hello"})
        assert res.json()["status"] == "sent" and whatsapp.texts[-1] == "hello"

    async def test_failed_send_is_reported(self, client, auth_headers, conv_url, whatsapp):
        whatsapp.error = httpx.HTTPStatusError("x", request=httpx.Request("POST", "http://m"), response=httpx.Response(
            400, json={"error": {"code": 131047, "message": "Re-engagement message"}}))
        res = await client.post(f"{conv_url}/messages", headers=auth_headers, json={"content": "hello"})
        assert res.json()["status"] == "failed" and "24 hours" in res.json()["error"]

    async def test_send_media(self, client, auth_headers, conv_url, whatsapp, monkeypatch):
        async def fake_upload(*args):
            return "up1"
        monkeypatch.setattr("app.chat.router.upload_media", fake_upload)
        res = await client.post(f"{conv_url}/media", headers=auth_headers,
                                files={"file": ("a.pdf", b"%PDF", "application/pdf")}, data={"caption": "Quote"})
        assert res.status_code == 201, res.text
        assert whatsapp.sent[-1]["content"] == {"id": "up1", "caption": "Quote", "filename": "a.pdf"}
        res = await client.post(f"{conv_url}/media", headers=auth_headers, files={"file": ("a.html", b"x", "text/html")})
        assert res.status_code == 400


class TestCampaigns:
    async def add(self, client, headers, phone, **kw):
        res = await client.post("/api/contacts/", headers=headers, json={"phone": phone, **kw})
        assert res.status_code == 201, res.text
        return res.json()["id"]

    async def test_broadcast(self, client, auth_headers, customer, whatsapp, db):
        await self.add(client, auth_headers, "+919000000001", name="Asha", tags=["vip"])
        await self.add(client, auth_headers, "+919000000002", tags=["vip", "x"])
        await self.add(client, auth_headers, "+919000000003", tags=["other"])
        out = await self.add(client, auth_headers, "+919000000004", tags=["vip"])
        await client.post(f"/api/contacts/{out}/opt-out", headers=auth_headers)

        assert (await client.get("/api/contacts/?tag=vip", headers=auth_headers)).json()["total"] == 3
        assert (await client.get("/api/contacts/tags", headers=auth_headers)).json() == ["other", "vip", "x"]
        res = await client.post("/api/campaigns/audience-preview", headers=auth_headers, json={"tags": ["vip"]})
        assert res.json() == {"count": 2}

        res = await client.post("/api/campaigns/", headers=auth_headers, json={
            "name": "C", "template_name": "promo", "template_variables": ["Hi {{name}}"], "audience_filter": {"tags": ["vip"]}})
        cid = uuid.UUID(res.json()["id"])
        result = await tasks.broadcast_campaign(cid)
        assert (result["sent"], result["failed"]) == (2, 0)
        sent_text = {m["content"]["components"][0]["parameters"][0]["text"] for m in whatsapp.sent}
        assert sent_text == {"Hi Asha", "Hi there"}
        assert "error" in await tasks.broadcast_campaign(cid)  # never twice
        assert len(whatsapp.sent) == 2

        # Delivery updates: out of order and repeated
        wa_id = (await db.scalars(select(Message.wa_message_id).where(Message.campaign_id == cid))).first()
        for status in ("read", "delivered", "read"):
            await customer.status(wa_id, status)
        campaign = await db.get(Campaign, cid)
        assert (campaign.sent_count, campaign.delivered_count, campaign.read_count) == (2, 1, 1)
        await db.rollback()
        assert (await client.delete(f"/api/campaigns/{cid}", headers=auth_headers)).status_code == 204

    async def test_resume_skips_contacts_already_sent(self, client, auth_headers, customer, whatsapp, db):
        await self.add(client, auth_headers, "+919000000001")
        await self.add(client, auth_headers, "+919000000002")
        res = await client.post("/api/campaigns/", headers=auth_headers, json={"name": "C", "template_name": "p"})
        cid = uuid.UUID(res.json()["id"])

        real_send, calls = whatsapp.send, []
        async def crash_on_second(*args):
            calls.append(args)
            if len(calls) == 2:
                raise RuntimeError("worker died")
            return await real_send(*args)
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("app.whatsapp.client.send_whatsapp_message", crash_on_second)
            with pytest.raises(RuntimeError):
                await tasks.broadcast_campaign(cid)
        assert "error" in await tasks.broadcast_campaign(cid)
        assert (await tasks.broadcast_campaign(cid, resuming=True))["sent"] == 2
        assert len({m["to"] for m in whatsapp.sent}) == len(whatsapp.sent) == 2

    async def test_schedule(self, client, auth_headers):
        body = {"name": "C", "template_name": "p"}
        soon = (utcnow() + timedelta(hours=1)).isoformat()
        res = await client.post("/api/campaigns/", headers=auth_headers, json={**body, "scheduled_at": soon})
        assert res.json()["status"] == "scheduled"
        cid = res.json()["id"]
        assert (await client.post(f"/api/campaigns/{cid}/unschedule", headers=auth_headers)).status_code == 200
        assert (await client.post(f"/api/campaigns/{cid}/unschedule", headers=auth_headers)).status_code == 400
        past = (utcnow() - timedelta(hours=1)).isoformat()
        res = await client.post("/api/campaigns/", headers=auth_headers, json={**body, "scheduled_at": past})
        assert res.status_code == 422

    async def test_blocked_after_trial(self, client, auth_headers, db, tenant_id):
        res = await client.post("/api/campaigns/", headers=auth_headers, json={"name": "C", "template_name": "p"})
        await db.execute(update(Subscription).where(Subscription.tenant_id == tenant_id).values(
            current_period_end=utcnow() - timedelta(minutes=1)))
        await db.commit()
        res = await client.post(f"/api/campaigns/{res.json()['id']}/send", headers=auth_headers)
        assert res.status_code == 402
        await tasks.remind_and_expire()
        assert (await client.get("/api/subscriptions/me", headers=auth_headers)).json()["status"] == "past_due"


class FakeRazorpay:
    def __init__(self):
        self.cancelled = []
        self.customer = self.subscription = self

    def create(self, data):
        return {"id": f"rz_{uuid.uuid4().hex}"}

    def cancel(self, sub_id, data):
        self.cancelled.append(sub_id)


class TestBilling:
    @pytest.fixture
    def razorpay(self, monkeypatch):
        fake = FakeRazorpay()
        monkeypatch.setattr("app.subscriptions.router.get_razorpay_client", lambda: fake)
        return fake

    def payment(self, sub_id):
        return {"razorpay_payment_id": "pay", "razorpay_subscription_id": sub_id,
                "razorpay_signature": sign("test-razorpay-secret", f"pay|{sub_id}".encode())}

    async def checkout(self, client, headers):
        res = await client.post("/api/subscriptions/create", headers=headers, json={"plan": "growth", "billing_cycle": "annual"})
        assert res.status_code == 200, res.text
        return res.json()["razorpay_subscription_id"]

    async def me(self, client, headers):
        return (await client.get("/api/subscriptions/me", headers=headers)).json()

    async def test_plan_changes_only_when_paid(self, client, auth_headers, razorpay):
        sub_id = await self.checkout(client, auth_headers)
        assert (await self.me(client, auth_headers))["plan"] == "starter"
        # A genuine signature for somebody else's subscription is not enough
        res = await client.post("/api/subscriptions/verify-payment", headers=auth_headers, json=self.payment("rz_other"))
        assert res.status_code == 400
        res = await client.post("/api/subscriptions/verify-payment", headers=auth_headers, json=self.payment(sub_id))
        assert res.status_code == 200
        me = await self.me(client, auth_headers)
        assert (me["plan"], me["status"], me["max_agents"]) == ("growth", "active", 10)
        assert me["current_period_end"] > (utcnow() + timedelta(days=360)).isoformat()

        # Upgrading again stops the old subscription
        second = await self.checkout(client, auth_headers)
        await client.post("/api/subscriptions/verify-payment", headers=auth_headers, json=self.payment(second))
        assert razorpay.cancelled == [sub_id]

    async def test_webhook(self, client, auth_headers, razorpay):
        sub_id = await self.checkout(client, auth_headers)

        async def send(event, secret="test-razorpay-webhook-secret"):
            body = json.dumps({"event": event, "payload": {"subscription": {"entity": {"id": sub_id}}}}).encode()
            return await client.post("/api/subscriptions/webhook", content=body, headers={"X-Razorpay-Signature": sign(secret, body)})

        assert (await send("subscription.activated", secret="")).status_code == 400
        await send("subscription.cancelled")  # abandoned checkout
        assert (await self.me(client, auth_headers))["status"] == "trialing"
        await send("subscription.activated")
        assert (await self.me(client, auth_headers))["plan"] == "growth"
        await send("subscription.halted")
        assert (await self.me(client, auth_headers))["is_usable"] is False


class TestAccounts:
    async def test_password_reset(self, client, registered_tenant, monkeypatch, db):
        mails = []
        async def fake_send(to, subject, body, tenant=None):
            mails.append(body)
            return True
        monkeypatch.setattr("app.auth.router.send_email", fake_send)
        user = registered_tenant["user"]
        login = {"email": user["email"], "tenant_slug": user["tenant_slug"]}

        unknown = await client.post("/api/auth/password-reset/request", json={**login, "email": "no@example.com"})
        res = await client.post("/api/auth/password-reset/request", json=login)
        assert res.json() == unknown.json() and len(mails) == 1
        token = mails[0].split("token=")[1].split()[0]
        stored = await db.scalar(select(User.reset_token).where(User.id == uuid.UUID(user["id"])))
        assert stored and stored != token

        confirm = {"token": token, "new_password": "brandnew123"}
        assert (await client.post("/api/auth/password-reset/confirm", json={**confirm, "new_password": "short"})).status_code == 422
        assert (await client.post("/api/auth/password-reset/confirm", json=confirm)).status_code == 200
        assert (await client.post("/api/auth/password-reset/confirm", json=confirm)).status_code == 400
        assert (await client.post("/api/auth/login", json={**login, "password": "brandnew123"})).status_code == 200

    async def test_refresh_token_is_not_an_access_token(self, client, registered_tenant):
        res = await client.get("/api/tenants/me", headers={"Authorization": f"Bearer {registered_tenant['refresh_token']}"})
        assert res.status_code == 401

    async def test_admin_cannot_become_or_touch_owner(self, client, registered_tenant, auth_headers, db, tenant_id):
        await db.execute(update(Subscription).where(Subscription.tenant_id == tenant_id).values(max_agents=5))
        await db.commit()
        ids = {}
        for role in ("admin", "agent"):
            res = await client.post("/api/tenants/team", headers=auth_headers, json={
                "name": role, "email": f"{role}@example.com", "role": role, "password": "testpass123"})
            ids[role] = res.json()["id"]
        res = await client.post("/api/auth/login", json={
            "email": "admin@example.com", "password": "testpass123", "tenant_slug": registered_tenant["user"]["tenant_slug"]})
        admin = {"Authorization": f"Bearer {res.json()['access_token']}"}
        owner_id = registered_tenant["user"]["id"]
        assert (await client.patch(f"/api/tenants/team/{owner_id}", headers=admin, json={"is_active": False})).status_code == 403
        assert (await client.patch(f"/api/tenants/team/{ids['agent']}", headers=admin, json={"role": "owner"})).status_code == 403
        assert (await client.patch(f"/api/tenants/team/{ids['agent']}", headers=admin, json={"role": "admin"})).status_code == 200

    async def test_branding(self, client, auth_headers):
        domain = f"{uuid.uuid4().hex}.example.com"
        ok = {"custom_domain": domain, "primary_color": "#112233", "logo_url": "", "email_from_address": ""}
        assert (await client.patch("/api/tenants/me", headers=auth_headers, json=ok)).status_code == 200
        res = await client.get("/api/tenants/branding", params={"domain": domain})
        assert res.json()["primary_color"] == "#112233"
        for bad in ({"primary_color": "red"}, {"logo_url": "javascript:x"}, {"custom_domain": "https://a.b"}, {"name": " "}):
            assert (await client.patch("/api/tenants/me", headers=auth_headers, json=bad)).status_code == 422


class TestData:
    async def test_csv_import(self, client, auth_headers):
        csv = "Phone,Name,Tags\n+91 90000-00001,Asha,\"a, b\"\n919000000001,Dup,\nabc,Bad,\n"
        res = await client.post("/api/contacts/import/csv", headers=auth_headers, files={"file": ("c.csv", csv.encode(), "text/csv")})
        data = res.json()
        assert (data["created"], data["skipped"], len(data["errors"])) == (1, 1, 1)

    async def test_delete_contact_with_history(self, client, auth_headers, customer, db, tenant_id):
        await customer.say("hi")
        contact_id = await db.scalar(select(Contact.id).where(Contact.tenant_id == tenant_id))
        await client.post("/api/leads/", headers=auth_headers, json={"contact_id": str(contact_id)})
        assert (await client.delete(f"/api/contacts/{contact_id}", headers=auth_headers)).status_code == 204

    async def test_timeseries(self, client, auth_headers, customer):
        await customer.say("hi")
        rows = (await client.get("/api/analytics/timeseries?days=7", headers=auth_headers)).json()
        assert len(rows) == 7
        assert (rows[-1]["inbound"], rows[-1]["outbound"]) == (1, 1)

    async def test_other_tenants_data_is_hidden(self, client, customer, auth_headers, db, tenant_id):
        await customer.say("hi")
        conv = await db.scalar(select(Conversation.id).where(Conversation.tenant_id == tenant_id))
        other = (await client.post("/api/auth/signup", json={
            "company_name": f"Spy {uuid.uuid4()}", "owner_name": "O", "owner_email": "o@example.com", "password": "testpass123"})).json()
        spy = {"Authorization": f"Bearer {other['access_token']}"}
        assert (await client.get("/api/chat/conversations", headers=spy)).json() == []
        for url in (f"/api/chat/conversations/{conv}", f"/api/chat/conversations/{conv}/messages"):
            assert (await client.get(url, headers=spy)).status_code == 404

    def test_normalize_phone(self):
        assert normalize_phone("0091 90000-00001") == normalize_phone("919000000001") == "+919000000001"
        assert normalize_phone("abc") == normalize_phone(None) == ""


async def test_template_is_submitted_with_examples_and_meta_errors_are_readable(client, auth_headers, customer, monkeypatch):
    from app.whatsapp import templates_router

    sent = []
    answers = [
        httpx.Response(200, json={"id": "1", "status": "PENDING"}),
        httpx.Response(400, json={"error": {"message": "Invalid parameter", "error_user_msg": "Name already used"}}),
    ]

    def meta(request):
        sent.append(json.loads(request.content))
        return answers.pop(0)

    class MetaHttpx:
        HTTPError = httpx.HTTPError
        HTTPStatusError = httpx.HTTPStatusError

        @staticmethod
        def AsyncClient():
            return httpx.AsyncClient(transport=httpx.MockTransport(meta))

    monkeypatch.setattr(templates_router, "httpx", MetaHttpx)
    template = {
        "name": "Diwali Offer",
        "header": {"format": "TEXT", "text": "Sale"},
        "body": "Hi {{1}}, {{2}} off",
        "body_examples": ["Priya", "20%"],
    }
    res = await client.post("/api/templates/", headers=auth_headers, json=template)
    assert res.status_code < 300, res.text
    assert sent[0]["name"] == "diwali_offer"
    assert sent[0]["components"] == [
        {"type": "HEADER", "format": "TEXT", "text": "Sale"},
        {"type": "BODY", "text": "Hi {{1}}, {{2}} off", "example": {"body_text": [["Priya", "20%"]]}},
    ]

    res = await client.post("/api/templates/", headers=auth_headers, json=template)
    assert res.status_code == 400
    assert res.json()["detail"] == "Name already used"
