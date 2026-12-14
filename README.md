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

New registrations are filtered twice:
- **Industry.** Only customer-facing industries are imported (trades, food, beauty, fitness, retail and so on). The list is `register_industries` in `config.yaml`, keyed by NACE/SIC code prefix.
- **Online presence.** Before scoring, Claude searches the web for the company's own site (including "coming soon" pages), Facebook, Instagram, a Google listing or directory entries. Companies with none are parked under **not online yet** and re-checked every `presence_recheck_days` (30). Leads you captured yourself skip this check.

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

### Database (optional: Neon Postgres)

By default leads are kept in `data/leads.db` on your PC. To keep them in a hosted Postgres
database instead (needed before deploying to a host like Render, which wipes local files):

1. Create a free project at https://neon.tech, choosing a European region (e.g. London or Frankfurt).
2. Click **Connect** and copy the connection string (`postgresql://...neon.tech/neondb?sslmode=require`).
3. Paste it into `.env` as `DATABASE_URL=...`.
4. Copy your existing leads across:

```powershell
uv run leadgen db copy-to-postgres
```

```powershell
uv run leadgen db status
```

From then on the app uses Neon. `data/leads.db` is left untouched as a backup.
If the copy is interrupted, run it again with `--replace`.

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

## Deploy to Render

Runs the dashboard online so it works with your PC off and you can check leads from your phone.
Leads are stored in Neon (see "Database" above), so set that up first.

1. In Render: **New > Blueprint**, connect GitHub and pick this repo. Render reads `render.yaml`.
2. Fill in the environment values it asks for:
   - `DATABASE_URL`: your Neon connection string
   - `DASHBOARD_PASSWORD`: a strong password for the dashboard login
   - `ANTHROPIC_API_KEY`, plus `GOOGLE_PLACES_KEY` / `COMPANIES_HOUSE_KEY` / `PAGESPEED_KEY` if you have them
   - `CAPTURE_KEY` is generated for you. Copy it from the service's **Environment** tab.
3. Deploy. The address will be something like `https://lead-gen.onrender.com`. The browser asks for a
   login: any username, plus your `DASHBOARD_PASSWORD`.
4. In the extension popup, set **Dashboard address** to that URL and paste the **Capture key**.
   The popup should say "Dashboard connected". (Reload the extension first if you loaded it before
   this change, so it gets permission for onrender.com.)

The app refuses to start on Render without `DASHBOARD_PASSWORD` and `CAPTURE_KEY`, because the
dashboard holds people's contact details.

**Free plan vs paid.** `render.yaml` uses the free plan. It sleeps after ~15 minutes idle, so:
- the first page load or capture after a quiet spell takes up to a minute while it wakes;
- its built-in 2am timer can't fire. Instead, `.github/workflows/nightly.yml` wakes it at 02:00 UTC,
  starts the run and keeps it awake. Add two GitHub repository secrets (Settings > Secrets and
  variables > Actions): `RENDER_URL` (your Render address) and `CAPTURE_KEY`. You can also start it
  by hand from GitHub's Actions tab.

On a paid instance (change `plan: free` to `plan: starter`) it stays on, and the built-in timer works
by itself.

## Costs

- **Claude:** two short calls per qualified lead (score + draft), plus one per Facebook capture. Model and effort are in `config.yaml` (`claude-opus-5-5` at low effort; `claude-sonnet-5-5` is cheaper). `process_per_run` caps the nightly volume.
- **Presence checks:** one web-search call per new registration (up to `presence_max_searches` searches at about $10 per 1,000, plus tokens), so roughly 1–3p each. Parked companies are re-checked monthly.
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
  db.py       models; SQLite or Postgres (DATABASE_URL)
  migrate.py  copy SQLite -> Postgres
  pipeline.py enrich -> score -> draft; Facebook capture
  discovery.py nightly job
  web/        FastAPI dashboard + /api/capture
extension/    Chrome MV3 extension
data/         SQLite database and CRO download (git-ignored)
```
