# Lead-gen

Finds small businesses in Ireland and Northern Ireland that need a website (or a better one,
or a booking/CRM system), checks their online presence, scores them with Claude and writes a
personalised outreach draft. **You** review and send every message; nothing is sent automatically.

## Where leads come from

| Source | How | Needs |
|---|---|---|
| Facebook groups | Chrome extension adds a **+ Lead** button to posts and comments while *you* scroll. Right-click menus save selected text, a page, or a profile link. | nothing |
| Google Maps | Searches "trade in town" and flags listings with no website | `GOOGLE_PLACES_KEY` |
| New NI companies | Companies House advanced search (BT postcodes / NI numbers) | `COMPANIES_HOUSE_KEY` (free) |
| New IE companies | CRO open-data bulk file, refreshed weekly | nothing |
| Anything else | CSV import (Discover page or `leadgen run import`) | nothing |

The extension doesn't scroll, crawl or message on its own. It only reads what's on your
screen when you click, so your Facebook account is no more at risk than when you browse normally.
Golden Pages and Yell aren't scraped: Golden Pages' robots.txt disallows crawling, and Yell
blocks automated access. Use the CSV import for lists you copy by hand.

## What happens to each lead

1. **Merge.** The same business found twice (same phone, domain, Facebook page or near-identical name in the same town) becomes one lead.
2. **Site check.** If there's no known website it looks one up on Google Maps and tries likely domains. Then it audits the site: HTTPS, mobile-friendliness, free builder subdomains (wixsite etc.), stale copyright year, contact form, online booking, load time and an optional PageSpeed score. Result: `none`, `social_only`, `poor` or `ok`.
3. **Score.** Claude scores 0–100, picks the best offer (new website / redesign / booking system / CRM / custom system) and lists factual hooks.
4. **Draft.** Leads scoring 50 or more get an email and a Facebook message that cite real findings and include an opt-out line.
5. **Pipeline.** new → qualified → drafted → contacted → replied → won/lost. "Mark contacted" sets a follow-up date, and due follow-ups show on the dashboard.

Processing order: Facebook and manual leads first, then CSV, then Maps leads without a website, then new registrations.

## Setup (Windows)

```powershell
winget install astral-sh.uv
```

```powershell
uv sync
```

```powershell
copy .env.example .env
```

Claude credentials, either:
- `ant auth login` (browser sign-in, no key to manage), or
- put an `ANTHROPIC_API_KEY` from https://platform.claude.com in `.env`.

(If you also use Claude Code and it says its own `/login` is expiring, run `/login` there first.)

Optional keys in `.env`: `GOOGLE_PLACES_KEY`, `COMPANIES_HOUSE_KEY`, `PAGESPEED_KEY`.

Then edit `config.yaml`: your name, business, phone, email, portfolio link and pitch (used in every draft), plus the trades and towns to search.

### Chrome extension

1. Go to `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and choose the `extension` folder.
3. Keep the dashboard running while you browse groups.

## Use

```powershell
uv run leadgen serve
```

Open http://localhost:8000. The nightly job (02:00, configurable) runs while `serve` is running: the next batch of Maps searches, new registrations, then processing of up to 60 leads.

Command line equivalents:

```powershell
uv run leadgen run places --trade plumber --town Newry --limit 10
uv run leadgen run places-batch
uv run leadgen run registers --days 14
uv run leadgen run import leads.csv
uv run leadgen run process --limit 30
uv run leadgen run all
```

Tests: `uv run pytest`

## Costs

- **Claude:** two short calls per qualified lead (score + draft), plus one per Facebook capture. Model and effort are in `config.yaml` (`claude-opus-5-5` at low effort; `claude-sonnet-5-5` is cheaper). `process_per_run` caps the nightly volume.
- **Google Places:** asking for phone and website puts searches in a higher price tier. Google's monthly free credit covers a few thousand searches, so keep `places_per_run` modest and set a budget alert in Google Cloud.

## Outreach rules (IE ePrivacy Regulations / UK PECR)

- Cold **email** to limited companies at their business address is generally OK with a clear opt-out. Cold email to **sole traders and partnerships** needs prior consent. The dashboard flags leads that may be sole traders: phone them, or reply to their own post.
- Phone calls: don't call numbers on the NDD opt-out list (IE) or registered with TPS/CTPS (NI/UK).
- "Do not contact" on a lead stops it being drafted. Honour every opt-out.
- Each lead records its source and lawful basis.

This is general guidance, not legal advice.

## Layout

```
leadgen/
  sources/    places.py, companies_house.py, cro.py, csv_import.py
  enrich/     dedupe.py, find_site.py, audit.py, contacts.py
  ai/         llm.py (structured-output calls), score.py, draft.py
  pipeline.py enrich -> score -> draft; Facebook capture
  discovery.py nightly job
  web/        FastAPI dashboard + /api/capture
extension/    Chrome MV3 extension
data/         SQLite database and CRO download (git-ignored)
```
