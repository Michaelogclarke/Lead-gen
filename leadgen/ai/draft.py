"""Claude: personalised outreach drafts. Never sent automatically."""

from __future__ import annotations

from pydantic import BaseModel, Field

from leadgen.ai.llm import ask
from leadgen.config import settings


class OutreachDraft(BaseModel):
    email_subject: str
    email_body: str = Field(description="Plain text email, under 140 words, signed off with the sender's details")
    fb_message: str = Field(description="Facebook/Messenger version, under 80 words, casual, no subject")


SYSTEM = """You write short, friendly cold outreach for a local freelance web developer in
Ireland / Northern Ireland, to small business owners.

Sender: {name}, {business}. Phone: {phone}. Email: {email}. Portfolio: {portfolio}.
What they offer: {pitch}

Rules:
- Open with something specific to this business (one of the hooks), never "I hope this finds you well".
- Mention at most two concrete problems, stated kindly and factually. Never invent facts.
- If they have no website: offer to put together a free one-page mock-up so they can see it first.
- If the offer is a booking system / CRM / custom system, lead with the time it saves them.
- One clear, low-pressure call to action (a quick reply or a 10-minute call).
- Plain, warm Irish/NI English. No hype, no emojis, no exclamation-mark spam.
- The email must end with this line: "If this isn't of interest, just reply 'no thanks' and I won't contact you again."
- Leave out any sender detail that is blank."""


def write(facts: str, offer: str, hooks: list[str]) -> OutreachDraft:
    me = settings().get("me", {})
    system = SYSTEM.format(
        name=me.get("name", ""), business=me.get("business", ""), phone=me.get("phone", ""),
        email=me.get("email", ""), portfolio=me.get("portfolio_url", ""),
        pitch=(me.get("pitch") or "").strip(),
    )
    prompt = f"{facts}\n\nOffer to lead with: {offer}\nHooks:\n" + "\n".join(f"- {h}" for h in hooks)
    return ask(system, prompt, OutreachDraft, max_tokens=4000)
