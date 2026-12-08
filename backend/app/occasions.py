"""Occasion messages: wording (Claude or built-in), placeholders, quality fixes, the message block, the calendar.

A message is plain text with {{placeholders}}; it is filled in and HTML-escaped by SignGuard, so neither
the AI nor a person can put markup into an email. The message block sits at the top of the email body;
the signature goes below it through the usual signature path (signature.build), so it stays sealed,
rule-checked and locked at Send.
"""
from __future__ import annotations

import html
import json
import logging
import re
from datetime import date, timedelta
from typing import Any

import httpx

from . import designer
from .config import settings

log = logging.getLogger("signguard.occasions")

OCCASIONS: dict[str, str] = {
    "birthday": "Birthday",
    "work_anniversary": "Work anniversary",
    "wedding_anniversary": "Wedding anniversary",
    "festival": "Festival",
    "onboarding": "Welcome / onboarding",
    "promotion": "Promotion",
    "achievement": "Achievement",
    "farewell": "Farewell",
    "retirement": "Retirement",
    "congratulations": "Congratulations",
    "customer_appreciation": "Customer appreciation",
    "announcement": "Company announcement",
    "meeting_reminder": "Meeting reminder",
    "meeting_follow_up": "Meeting follow-up",
    "business_introduction": "Business introduction",
    "marketing": "Marketing campaign",
    "professional": "Professional communication",
    "custom": "Custom prompt",
}
# How the prompt library groups the purposes.
CATEGORIES: dict[str, list[str]] = {
    "Celebrations": ["birthday", "work_anniversary", "wedding_anniversary", "festival"],
    "Team moments": ["onboarding", "promotion", "achievement", "congratulations", "farewell", "retirement"],
    "Business": ["customer_appreciation", "meeting_reminder", "meeting_follow_up", "business_introduction", "marketing",
                 "announcement", "professional"],
    "Your own": ["custom"],
}
# Written to someone (a customer, a contact), not about a colleague.
TO_SOMEONE = {"customer_appreciation", "meeting_reminder", "meeting_follow_up", "business_introduction", "marketing", "professional"}
MAX_PROMPT = 1000
TONES: dict[str, str] = {
    "warm": "Warm", "formal": "Formal", "celebratory": "Celebratory", "heartfelt": "Heartfelt", "concise": "Short and simple",
}
LANGUAGES = ("English", "Hindi", "Telugu", "Tamil", "Kannada", "Marathi", "Bengali", "Spanish", "French", "German", "Arabic")
PLACEHOLDERS: dict[str, str] = {
    "honoree_name": "Full name of the person the message is about",
    "honoree_first_name": "Their first name",
    "honoree_title": "Their job title",
    "honoree_department": "Their department",
    "occasion_date": "The date, e.g. 12 December",
    "years": "Number of years (anniversaries)",
    "festival_name": "Name of the festival or day",
    "sender_name": "Your full name",
    "sender_first_name": "Your first name",
    "sender_title": "Your job title",
    "company": "Company name",
    "meeting_subject": "The meeting's title (meeting reminders)",
    "meeting_time": "When the meeting starts, e.g. Tue 9 Dec, 3:00 PM",
    "meeting_place": "Where: the room, or the Teams/online link",
    "event_note": "The detail HR recorded for the moment, e.g. the new role or the award",
}
MAX_SUBJECT = 120
MAX_MESSAGE = 3000
# "[add the details here]": text left for the sender to fill in; blocks inserting until replaced.
_GAP = re.compile(r"\[(?:add|insert|your)\b[^\]]*\]", re.I)
_VAR = re.compile(r"\{\{\s*(\w+)\s*\}\}")
_TAGS = re.compile(r"<[^>]+>")


# ---------------------------------------------------------------- quality: what we fix automatically

def tidy(subject: str, message: str) -> tuple[str, str, list[str]]:
    """Fix what would look wrong in an email, and say what was fixed."""
    fixes: list[str] = []
    s, m = str(subject or ""), str(message or "")
    if _TAGS.search(s) or _TAGS.search(m):
        s, m = _TAGS.sub("", s), _TAGS.sub("", m)
        fixes.append("Removed HTML tags (messages are plain text)")
    unknown = sorted({k for k in _VAR.findall(s + " " + m) if k not in PLACEHOLDERS})
    if unknown:
        s = _VAR.sub(lambda x: x.group(0) if x.group(1) in PLACEHOLDERS else "", s)
        m = _VAR.sub(lambda x: x.group(0) if x.group(1) in PLACEHOLDERS else "", m)
        fixes.append("Removed unknown placeholders: " + ", ".join(unknown))
    s2 = re.sub(r" +([!?.,;:])", r"\1", re.sub(r"\s+", " ", s)).strip()
    m2 = "\n\n".join(re.sub(r"[ \t]+", " ", p).strip() for p in re.split(r"\n\s*\n", m.replace("\r", "")) if p.strip())
    m2 = re.sub(r" +([!?.,;:])", r"\1", re.sub(r" *\n *", "\n", m2))
    if (s2, m2) != (s.strip(), m.strip()):
        fixes.append("Tidied spacing")
    s, m = s2, m2
    if re.search(r"!{2,}", s + m):
        s, m = re.sub(r"!{2,}", "!", s), re.sub(r"!{2,}", "!", m)
        fixes.append("Reduced repeated exclamation marks")
    letters = re.sub(r"[^A-Za-z]", "", _VAR.sub("", s))
    if len(letters) > 8 and letters.isupper():
        s = s.capitalize()
        fixes.append("Changed an all-capitals subject to normal case")
    if len(s) > MAX_SUBJECT:
        s = s[:MAX_SUBJECT - 1].rsplit(" ", 1)[0] + "…"
        fixes.append(f"Shortened the subject to {MAX_SUBJECT} characters")
    if len(m) > MAX_MESSAGE:
        m = m[:MAX_MESSAGE].rsplit(" ", 1)[0] + "…"
        fixes.append(f"Shortened the message to {MAX_MESSAGE} characters")
    return s, m, fixes


def problems(subject: str, message: str) -> list[str]:
    """What blocks submitting a template for approval."""
    out = []
    if not subject.strip():
        out.append("The subject is empty")
    if not message.strip():
        out.append("The message is empty")
    unknown = sorted({k for k in _VAR.findall(subject + " " + message) if k not in PLACEHOLDERS})
    if unknown:
        out.append("Unknown placeholders: " + ", ".join(unknown))
    return out


def blocking(subject: str, message: str, values: dict[str, str]) -> list[str]:
    """What must be fixed before the filled-in message goes into an email (checked again at insert)."""
    out = []
    if not subject.strip():
        out.append("Add a subject")
    if not message.strip():
        out.append("Add a message")
    missing = sorted({k for k in _VAR.findall(subject + " " + message) if not values.get(k)})
    if missing:
        out.append("No value for: " + ", ".join(k.replace("_", " ") for k in missing) + ". Fill it in or edit the text")
    gaps = sorted(set(_GAP.findall(subject + " " + message)))
    if gaps:
        out.append("Replace the text in brackets: " + ", ".join(gaps[:3]))
    return out


# ---------------------------------------------------------------- filling in

def first_name(name: str) -> str:
    return (name or "").strip().split(" ")[0] if name else ""


def fill(text: str, values: dict[str, str]) -> str:
    """Placeholders replaced by values (plain text, not escaped). Missing values become empty."""
    return _VAR.sub(lambda m: str(values.get(m.group(1), "") or ""), text or "")


def message_html(message: str, values: dict[str, str], *, image_url: str = "", image_alt: str = "",
                 cta_text: str = "", cta_url: str = "", font: str = "Arial, Helvetica, sans-serif",
                 color: str = "#2878d0") -> str:
    """The block at the top of the email: greeting image, paragraphs, button. Everything escaped."""
    font = font if font in designer.SAFE_FONTS else designer.SAFE_FONTS[0]
    color = designer.color(color, "#2878d0")
    rows = []
    img = designer.safe_url(image_url)
    if img and not img.startswith("{{"):
        rows.append(
            f'<tr><td style="padding:0 0 16px 0"><img src="{img}" alt="{html.escape(image_alt or "")}" width="560" '
            f'style="display:block;width:100%;max-width:560px;height:auto;border:0" /></td></tr>')
    for para in fill(message, values).split("\n\n"):
        lines = "<br>".join(html.escape(line) for line in para.split("\n"))
        rows.append(f'<tr><td style="padding:0 0 12px 0;font-family:{font};font-size:14px;line-height:1.55;color:#1f2933">{lines}</td></tr>')
    link = designer.safe_url(cta_url)
    if cta_text.strip() and link and not link.startswith("{{"):
        rows.append(
            f'<tr><td style="padding:4px 0 16px 0"><table role="presentation" cellpadding="0" cellspacing="0" border="0">'
            f'<tr><td style="background:{color};border-radius:4px"><a href="{link}" target="_blank" '
            f'style="display:inline-block;padding:10px 18px;font-family:{font};font-size:14px;font-weight:bold;'
            f'color:#ffffff;text-decoration:none">{html.escape(cta_text.strip())}</a></td></tr></table></td></tr>')
    return ('<!--sg:occasion--><table role="presentation" cellpadding="0" cellspacing="0" border="0" '
            f'style="width:100%;max-width:600px">{"".join(rows)}</table><!--/sg:occasion-->')


# ---------------------------------------------------------------- wording: built-in

_OPEN = {"formal": "Dear {{honoree_first_name}},", "warm": "Hi {{honoree_first_name}},",
         "celebratory": "Hi {{honoree_first_name}}!", "heartfelt": "Dear {{honoree_first_name}},",
         "concise": "Hi {{honoree_first_name}},"}
_CLOSE = {"formal": "With best regards,", "warm": "Warm wishes,", "celebratory": "Cheers,",
          "heartfelt": "With heartfelt wishes,", "concise": "Best,"}
# Three wordings per occasion: (subject, middle paragraph). Opening and closing follow the tone.
_PHRASES: dict[str, list[tuple[str, str]]] = {
    "birthday": [
        ("Happy birthday, {{honoree_first_name}}!", "Wishing you a very happy birthday. Thank you for everything you bring to the {{honoree_department}} team; I hope the year ahead brings you good health, happiness and success."),
        ("Many happy returns, {{honoree_first_name}}", "On behalf of everyone at {{company}}, happy birthday! I hope you get to take a moment today to celebrate and enjoy time with the people who matter most."),
        ("Birthday wishes for {{honoree_first_name}}", "Happy birthday! It's a pleasure working with you, and I hope today is as bright as the energy you bring to work every day."),
    ],
    "work_anniversary": [
        ("Happy {{years}}-year work anniversary, {{honoree_first_name}}!", "Today marks {{years}} years since you joined {{company}}. Thank you for your dedication and for everything you've contributed as {{honoree_title}}; we're lucky to have you."),
        ("Congratulations on {{years}} years at {{company}}", "Congratulations on reaching {{years}} years with us. Your work in {{honoree_department}} has made a real difference, and I look forward to many more years together."),
        ("Celebrating your {{years}} years with us", "Thank you for {{years}} wonderful years. Your commitment and the way you support your colleagues set an example for all of us."),
    ],
    "wedding_anniversary": [
        ("Happy anniversary, {{honoree_first_name}}!", "Wishing you and your partner a very happy wedding anniversary. May the year ahead be full of love, laughter and shared adventures."),
        ("Warm wishes on your anniversary", "Congratulations on your wedding anniversary! I hope you both have a lovely day together."),
        ("Celebrating your special day", "Happy anniversary to you and your partner. Wishing you many more happy years together."),
    ],
    "festival": [
        ("Warm wishes for {{festival_name}}", "Wishing you and your family a joyful {{festival_name}}. May this season bring you happiness, good health and prosperity."),
        ("Happy {{festival_name}} from {{company}}", "On behalf of all of us at {{company}}, happy {{festival_name}}! Thank you for being part of our journey this year."),
        ("Season's greetings: {{festival_name}}", "As we celebrate {{festival_name}}, I wanted to send my warmest wishes to you and your loved ones."),
    ],
    "onboarding": [
        ("Welcome to {{company}}, {{honoree_first_name}}!", "A warm welcome to the {{honoree_department}} team! We're delighted to have you join us as {{honoree_title}}. Please don't hesitate to reach out if you need anything as you settle in."),
        ("Welcome aboard, {{honoree_first_name}}", "We're excited to have you on board. Over the next few days you'll meet the team and get set up; we're here to help with anything you need."),
        ("Great to have you with us", "Welcome to {{company}}! Everyone is looking forward to working with you, and I'm sure you'll make a great addition to the team."),
    ],
    "promotion": [
        ("Congratulations on your promotion, {{honoree_first_name}}!", "Congratulations on your new role as {{honoree_title}}. It's a well-deserved recognition of your hard work and the impact you've made."),
        ("Well deserved, {{honoree_first_name}}", "I was delighted to hear about your promotion to {{honoree_title}}. Your dedication has been an inspiration, and I'm excited to see what you achieve next."),
        ("Celebrating your new role", "Congratulations on stepping up as {{honoree_title}}! Wishing you every success in this next chapter."),
    ],
    "achievement": [
        ("Congratulations on a great achievement, {{honoree_first_name}}", "Congratulations on this achievement. It reflects your hard work and commitment, and the whole team is proud of you."),
        ("Well done, {{honoree_first_name}}!", "Fantastic work! Your effort and persistence have truly paid off, and it's great to see it recognised."),
        ("A big thank you and congratulations", "I wanted to take a moment to recognise your achievement. Thank you for setting such a high standard for all of us."),
    ],
    "farewell": [
        ("Farewell and best wishes, {{honoree_first_name}}", "As you move on to your next chapter, thank you for everything you've contributed at {{company}}. You'll be greatly missed, and I wish you every success."),
        ("Thank you and goodbye, {{honoree_first_name}}", "It's been a pleasure working with you. Thank you for your support and friendship; please stay in touch."),
        ("All the best for what's next", "Wishing you all the very best in your new journey. Your contributions to {{honoree_department}} will be remembered."),
    ],
    "retirement": [
        ("Happy retirement, {{honoree_first_name}}!", "Congratulations on your retirement! Thank you for your many years of dedication to {{company}}. Wishing you a happy, healthy and well-deserved rest."),
        ("Celebrating your retirement", "As you begin this new chapter, thank you for everything you've given to the team. Enjoy every moment of your retirement."),
        ("Thank you for all the years, {{honoree_first_name}}", "Your experience and kindness have shaped so many of us. Wishing you a wonderful retirement filled with the things you love."),
    ],
    "congratulations": [
        ("Congratulations, {{honoree_first_name}}!", "Many congratulations! This is wonderful news, and you thoroughly deserve it."),
        ("Great news, {{honoree_first_name}}", "I was so pleased to hear your news. Congratulations, and best wishes for what comes next."),
        ("Warm congratulations", "Congratulations! Wishing you continued success and happiness."),
    ],
    "customer_appreciation": [
        ("Thank you, {{honoree_first_name}}", "Thank you for your continued trust in {{company}}. It's a pleasure working with you, and we look forward to supporting you in the year ahead."),
        ("With our appreciation", "On behalf of the team at {{company}}, thank you for your partnership. Your feedback and collaboration help us improve every day."),
        ("A note of thanks from {{company}}", "We truly value our relationship with you. Thank you for choosing {{company}}; please let me know whenever there's anything we can do for you."),
    ],
    "announcement": [
        ("An update from {{company}}", "I'm pleased to share some news from {{company}}. [Add the details of the announcement here.]"),
        ("Important news from {{company}}", "I wanted to let you know about an important update. [Add the details of the announcement here.]"),
        ("Announcing: [add the headline]", "We're excited to announce [add the details here]. Please reach out if you have any questions."),
    ],
    "meeting_reminder": [
        ("Reminder: {{meeting_subject}} on {{meeting_time}}", "A quick reminder about our meeting, {{meeting_subject}}, on {{meeting_time}}. Join here: {{meeting_place}}. Looking forward to speaking with you."),
        ("See you soon: {{meeting_subject}}", "Just a reminder that we're meeting on {{meeting_time}} for {{meeting_subject}} ({{meeting_place}}). Let me know if the time no longer works for you."),
        ("Coming up: {{meeting_subject}}", "I'm looking forward to our conversation on {{meeting_time}}. Details: {{meeting_subject}}, {{meeting_place}}. If anything changes, just reply to this email."),
    ],
    "meeting_follow_up": [
        ("Following up on our meeting", "Thank you for your time today. As discussed, [add the agreed next steps]. Please let me know if I've missed anything."),
        ("Next steps from today's meeting", "It was good to speak with you. Here is a short summary of what we agreed: [add the summary]. I'll follow up by [add the date]."),
        ("Thank you for meeting with {{company}}", "Thank you for meeting with us. I've noted your questions and will come back to you on [add the open points] shortly."),
    ],
    "business_introduction": [
        ("Introducing {{company}}", "I'm {{sender_name}}, {{sender_title}} at {{company}}. I'm reaching out because [add why you're contacting them]. Would you be open to a short call?"),
        ("A quick introduction from {{company}}", "I'd like to introduce myself and {{company}}. We help organisations like yours with [add what you offer]. I'd welcome the chance to learn about your priorities."),
        ("Could we help with [add the topic]?", "I'm {{sender_name}} from {{company}}. Based on [add the reason], I think we could help with [add the topic]. Are you free for a 20-minute conversation next week?"),
    ],
    "marketing": [
        ("[add the headline] from {{company}}", "We're pleased to share [add the offer or news]. [Add one line on why it matters to them.] Take a look and let me know if you'd like to know more."),
        ("Something new from {{company}}", "I wanted you to be among the first to hear about [add the product, event or offer]. It's designed to [add the benefit]."),
        ("You're invited: [add the event]", "We'd love you to join us for [add the event] on {{occasion_date}}. [Add what they'll get from it.] Reply to this email to reserve your place."),
    ],
    "professional": [
        ("[add the subject]", "I hope you're well. I'm writing about [add the topic]. [Add the details or your request.] Thank you for your help."),
        ("Quick update: [add the topic]", "A short update on [add the topic]: [add the update]. Please let me know if you have any questions."),
        ("Request: [add what you need]", "Could you please help with [add what you need] by [add the date]? Let me know if you need anything from me."),
    ],
    "custom": [
        ("[add the subject]", "[Add your message here.]"),
    ],
}


def builtin(occasion: str, tone: str, count: int = 3) -> list[dict[str, str]]:
    tone = tone if tone in TONES else "warm"
    out = []
    for subject, middle in _PHRASES.get(occasion, _PHRASES["congratulations"])[:count]:
        if tone == "concise":
            middle = middle.split(". ")[0].rstrip(".") + "."
        greeting = _OPEN[tone]
        if occasion == "customer_appreciation" and tone != "celebratory":
            greeting = "Dear {{honoree_first_name}},"
        elif occasion in TO_SOMEONE - {"customer_appreciation"}:
            greeting = "Dear {{honoree_first_name}}," if tone in ("formal", "heartfelt") else "Hi {{honoree_first_name}},"
        elif occasion == "announcement":  # to a group, not one person
            greeting = {"formal": "Dear colleagues,", "concise": "Hi all,"}.get(tone, "Hi everyone,")
        out.append({"subject": subject, "message": f"{greeting}\n\n{middle}\n\n{_CLOSE[tone]}"})
    return out


# ---------------------------------------------------------------- wording: Claude

SYSTEM = """You write short, professional workplace email messages: occasions (birthdays, anniversaries,
festivals, farewells), and business emails (follow-ups, introductions, campaigns, updates). Reply with JSON only: {"variants": [{"subject": "...", "message": "..."}]}.
Rules: plain text only, no HTML or markdown. Use these placeholders exactly where the real values belong,
never invent names or numbers: %s. Where the email needs a fact you don't know (a date, a product, next steps),
write a short gap in square brackets starting with "add", e.g. [add the agreed next steps]. Begin the message with a greeting line, then one or two short paragraphs,
then a closing line such as "Warm wishes," (no name after it; the email signature follows). Paragraphs are
separated by a blank line. Keep each message under 120 words and each subject under 80 characters. Be inclusive
and respectful; never mention age, religion beyond the festival itself, health, or anything private."""


def _claude(occasion: str, tone: str, language: str, count: int, notes: str, prompt: str = "") -> list[dict[str, str]]:
    purpose = f"What to write (the sender's own instructions): {prompt[:MAX_PROMPT]}" if occasion == "custom" \
        else f"Purpose: {OCCASIONS.get(occasion, occasion)}"
    ask = f"{purpose}. Tone: {TONES.get(tone, tone)}. Language: {language}. Write {count} clearly different variations."
    if occasion in TO_SOMEONE:
        ask += " The email is written to {{honoree_name}} (address them by {{honoree_first_name}})."
    if notes:
        ask += f"\nExtra context from the sender (use it, but keep placeholders for names and dates): {notes[:500]}"
    resp = httpx.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": settings.anthropic_api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": settings.ai_model, "max_tokens": 2000,
              "system": SYSTEM % ", ".join("{{" + k + "}}" for k in PLACEHOLDERS),
              "messages": [{"role": "user", "content": ask}]},
        timeout=45,
    )
    resp.raise_for_status()
    text = "".join(part.get("text", "") for part in resp.json().get("content", []))
    data = json.loads(text[text.find("{"): text.rfind("}") + 1])
    out = [{"subject": str(v.get("subject") or ""), "message": str(v.get("message") or "")}
           for v in data.get("variants", [])[:count] if isinstance(v, dict)]
    if not out:
        raise ValueError("No variations in the reply")
    return out


def generate(occasion: str, tone: str = "warm", language: str = "English", count: int = 3, notes: str = "",
             prompt: str = "") -> dict[str, Any]:
    """Wordings with placeholders, each tidied. engine says who wrote them: "claude" or "built-in".
    A custom prompt (occasion "custom") needs the AI; without it a blank starting point comes back, clearly marked."""
    occasion = occasion if occasion in OCCASIONS else "congratulations"
    tone = tone if tone in TONES else "warm"
    count = max(1, min(int(count or 3), 3))
    notice = ""
    variants: list[dict[str, str]] = []
    engine = "built-in"
    if settings.anthropic_api_key:
        try:
            variants, engine = _claude(occasion, tone, language or "English", count, notes or "", prompt or ""), "claude"
        except Exception as exc:  # never leave the person without wording
            log.warning("Occasion AI failed, using built-in wording: %s", exc)
            notice = "The AI service didn't answer, so ready-made wording is shown."
    if not variants:
        variants = builtin(occasion, tone, count)
        if occasion == "custom":
            notice = notice or "Custom prompts are written by the AI service, which isn't set up (ANTHROPIC_API_KEY). Here's a blank starting point."
        elif (language or "English") != "English":
            notice = notice or f"Ready-made wording is in English only; {language} needs the AI service (ANTHROPIC_API_KEY)."
    out = []
    for v in variants:
        s, m, fixes = tidy(v["subject"], v["message"])
        out.append({"subject": s, "message": m, "fixes": fixes})
    return {"engine": engine, "variants": out, "notice": notice}


# ---------------------------------------------------------------- calendar

def _md(value: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"(\d{2})-(\d{2})", value or "")
    if not m:
        return None
    month, day = int(m.group(1)), int(m.group(2))
    try:
        date(2000, month, day)  # 2000 is a leap year, so 02-29 is allowed
    except ValueError:
        return None
    return month, day


def valid_md(value: str) -> bool:
    return value == "" or _md(value) is not None


def next_on(month: int, day: int, today: date) -> date:
    """The next date (today or later) with this month and day. 29 Feb falls on 28 Feb in other years."""
    for year in (today.year, today.year + 1):
        try:
            d = date(year, month, day)
        except ValueError:
            d = date(year, 2, 28)
        if d >= today:
            return d
    return date(today.year + 1, month, min(day, 28))


def person_events(e: Any, today: date, until: date) -> list[dict[str, Any]]:
    """Birthday, work anniversary and (only if shared) wedding anniversary between today and until."""
    if not getattr(e, "celebrate", True) or not e.active:
        return []
    out = []
    md = _md(e.birthday)
    if md:
        out.append({"occasion": "birthday", "date": next_on(*md, today)})
    if e.joined_on:
        d = next_on(e.joined_on.month, e.joined_on.day, today)
        years = d.year - e.joined_on.year
        if years >= 1:
            out.append({"occasion": "work_anniversary", "date": d, "years": years})
    md = _md(e.wedding_anniversary)
    if md and e.wedding_shared:
        out.append({"occasion": "wedding_anniversary", "date": next_on(*md, today)})
    return [x for x in out if today <= x["date"] <= until]


def day_on(d: Any, today: date, until: date) -> date | None:
    """When a festival/company day falls between today and until, if it does."""
    on = next_on(d.day.month, d.day.day, today) if d.yearly else d.day
    return on if today <= on <= until else None


def date_label(d: date) -> str:
    return f"{d.day} {d:%B}"


def window(today: date, days: int) -> date:
    return today + timedelta(days=max(0, min(days, 366)))


# ---------------------------------------------------------------- the starter library

# One ready-made template per occasion: the tone it reads best in, and a button where one makes sense.
STARTER_TONES: dict[str, str] = {
    "birthday": "celebratory", "work_anniversary": "warm", "wedding_anniversary": "heartfelt", "festival": "warm",
    "onboarding": "warm", "promotion": "celebratory", "achievement": "celebratory", "farewell": "heartfelt",
    "retirement": "heartfelt", "congratulations": "warm", "customer_appreciation": "formal", "announcement": "formal",
}
STARTER_BUTTONS: dict[str, str] = {"customer_appreciation": "Visit our website", "announcement": "Read more"}


def starters(image_base: str, brand_hex: str, website: str) -> list[dict[str, Any]]:
    """The starter templates, ready to save as drafts. Wording from the built-in set (three variations each),
    a greeting banner SignGuard draws in the brand colour, and a button to the company website where it fits."""
    from . import greetings
    out = []
    for occasion, label in OCCASIONS.items():
        if occasion not in greetings.WORDS:  # business purposes and custom prompts have no starter
            continue
        tone = STARTER_TONES.get(occasion, "warm")
        wordings = builtin(occasion, tone, 3)
        head, *rest = wordings
        button = STARTER_BUTTONS.get(occasion, "") if website.lower().startswith("https://") else ""
        out.append({
            "name": f"{label} \u2013 starter",
            "occasion": occasion, "tone": tone, "language": "English",
            "subject": head["subject"], "message": head["message"], "variants": rest,
            "image_url": f"{image_base}/greetings/{occasion}/{brand_hex}.png",
            "image_alt": f"{greetings.WORDS[occasion][0]} banner",
            "cta_text": button, "cta_url": website if button else "",
        })
    return out
