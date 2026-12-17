# Proposal 0001: car-assistant — a daily helper for a used-car salesperson

- Status: Draft v2, incorporating Claude Code's first review (see section 15)
- Author: Lei
- Date: 2026-12-16
- Repo: realLeiMeng/car-assistant
- Chinese version: `0001-car-assistant.zh.md`

## 1. Summary

A Python tool runs every morning at 07:00. It scrapes the dealership's website inventory, diffs it against the previous run, and generates bilingual (Chinese/English) listing posts and canned replies. It sends everything in one email to a used-car salesperson (the "user"). All the user does is read the email, copy, and post.

Phase 1 covers only the inventory → posts → email pipeline. **The copy-ready post contains no LLM text**: code fills in the facts, and lead-in sentences rotate through a human-reviewed library. Codex separately writes a labelled "AI reference draft" shown below the official post, for the user to draw on (7.5). Phase 1.5 adds a bilingual inventory site, regenerated daily: posts pull customers in, the site catches them. A customer follow-up sheet comes in Phase 2. Monitoring public "wanted" posts is out of scope for now.

## 2. Background and motivation

- The user recently joined Motor One Auto Sales (Richmond, BC) as a used-car salesperson. She is non-technical and her English is not fluent.
- The dealership has no CRM; it tracks customers in Excel. Salespeople may post on Xiaohongshu (RED), Facebook Marketplace and Kijiji from personal accounts.
- The dealership tried AI-written posts before. The AI invented features and condition details, and customers who came in found the cars didn't match. **Preventing this is the primary constraint of this design.**
- The user has a ChatGPT subscription; it powers the reply-assistant GPT (7.8), with no separate API bill.

## 3. Goals and non-goals

### Goals

1. The user does only two things each day: read one email, and (from Phase 2) log customers in Google Sheets.
2. Every fact in a post or on the site matches the dealership's website.
3. Zero API cost.
4. On failure, alert the maintainer (Lei); never send the user misleading content.
5. Switching to another Hillz-platform dealership requires only a config change.

### Non-goals

- **No automated posting and no automated replies to DMs.** None of the platforms offers a posting API for individuals, so automation would mean browser emulation, and the ban risk would fall on the user's personal accounts. The user's quick look before posting is also the last check against data-entry errors on the website.
- No harvesting of contact details and no bulk messaging (Canada's CASL anti-spam law).
- Not a replacement for the dealership's Excel sheet.

## 4. Design principles

| Principle | What it means |
| --- | --- |
| Facts come only from code | Year/model, mileage, colour, features, condition, price, stock #, VIN and Dealer # are templated from website data. Lead-ins and hashtags in the official post come from a human-reviewed sentence library and whitelist. **No LLM-generated text reaches the official post or the site** — the rule holds by construction, not by filtering. Codex only produces a clearly labelled "AI reference draft", which never reaches the site. |
| Map, don't translate | Chinese for colour, transmission, drivetrain, body type, title status and title suffixes comes from a human-maintained mapping table; anything unmapped stays in English. No LLM translation, ever. |
| Complexity stays with the maintainer | The user never touches the server, ChatGPT settings, or any config. |
| Compliance enforced in code | Before sending, check that each post has a complete fact block plus Dealer #, stock # or VIN, and a price line; a car missing any of them is left out of the email. |
| Better to send nothing than something wrong | If scraping looks abnormal, alert Lei only — never tell the user "everything sold", and don't write the snapshot. |

## 5. Data source (as observed in a browser on 2026-12-16)

Motor One (motorone.ca) and Newmate (newmateauto.com) both run on the Hillz Dealer platform with a Next.js front end.

**Listing page** `https://<domain>/cars`

- Inventory sits in `props.pageProps.vehiclesData2.data` inside the inline `<script id="__NEXT_DATA__">`, as the full array: 51 vehicles at Motor One, 121 at Newmate.
- `vehiclesData` holds only the 10 vehicles on the current page; don't use it.
- Example record (from Newmate; Motor One has the same fields):

```json
{
  "id": 575949,
  "stock_NO": "004979",
  "sell_price": 11999,
  "odometer": 132613,
  "cover_image": "/newmateautogroupltd/thumb-2014-Audi-Q5-646174872071607.jpg",
  "frk_dealership_id": 930,
  "Vehicle": {
    "id": 645625,
    "model_year": 2014,
    "make": "Audi",
    "model": "Q5",
    "vin_number": "WA1VFCFP8EA004979"
  }
}
```

- Treat `stock_NO` as a string: Motor One uses an M prefix (e.g. M180241); Newmate uses digits with leading zeros.

**Detail page** `https://<domain>/cars/used/<slug>-<id>`

- Visible on the page: body type, exterior and interior colour, engine size, cylinders, transmission, drivetrain, doors, seats, fuel type, title status, selling-points description, Carfax link.
- Motor One: Doc Fee $699; listed price excludes tax and licensing. Newmate: $799 documentation fee; DL#D50306.
- **Photos (verified on a Motor One 2022 Tesla Model Y)**: the detail page's `__NEXT_DATA__` `props.pageProps` has `data`, `data2` and `similarData`. Image paths look like `/motoroneautosales/2022-Tesla-ModelY-<uuid>.jpg`; a `thumb-` prefix marks the thumbnail. Full-size URL = `https://hillzcdn.ca` + the path without `thumb-`. That car had about 12–13 photos. Take images only from `data` / `data2`; `similarData` holds recommended similar vehicles and must be excluded.
- **Irregular slugs**: observed `/cars/used/2022-tesla-model%20y-664658` and `/cars/used/2024-Jeep-2024%20Jeep%20Wrangler%20Sahara-588477` — don't build them by rule.
- **Motor One's vehicle descriptions are dealership-wide boilerplate** ("multi-point inspection, excellent condition"), not per-car selling points. The description ends with `Dealer #: 41711 | Doc Fee: $699`.
- **Hours**: per the website, Mon–Sat 10:00–18:00, Sun 11:00–17:00.

**Sold page** `https://<domain>/cars/sold`

**Confirm first in M1:**

- [ ] Check `robots.txt` allows the listing and detail pages.
- [ ] Whether a plain `curl` (no JS) returns `__NEXT_DATA__` on the listing page.
- [ ] Whether `vehiclesData2.data` is really complete: look for a total-count field in `pageProps` and compare with the array length.
- [x] The photo list is in the detail page's `__NEXT_DATA__`; the CDN prefix is `https://hillzcdn.ca`.
- [ ] Exact keys for the other detail fields (colour, transmission, drivetrain, seats, fuel type, title status) in `data` / `data2`.
- [ ] How to get the detail URL: check whether the listing data carries a slug or URL field; if not, test whether `/cars/used/x-<id>` resolves.
- [ ] Whether `/cars/sold` uses the same structure and can be matched by VIN or `id`.

## 6. Architecture

```
systemd timer 07:00 America/Vancouver (Persistent=true)
  → fetch listing → sanity check ──abnormal──→ alert Lei only; no snapshot, no email
  → diff against last run (SQLite, vehicles keyed by VIN)
  → re-fetch the detail page of every in-stock car; download new photos
  → code builds title + fact block (mapping table) + library lead-in + whitelisted tags + compliance footer
  → completeness and compliance checks ──fail──→ car left out of the email; alert Lei
  → send daily email to the user → commit this run's diff and record "sent for date X" only after a successful send
  → (M3.5) build and deploy the bilingual site
  → ping external heartbeat monitor
any failure → alert email to Lei only; missed heartbeat → the heartbeat service notifies Lei separately
```

| Component | Choice | Why |
| --- | --- | --- |
| Language | Python 3.11+ | Mature libraries for scraping, email and images |
| Scraping | httpx + parse `__NEXT_DATA__` | Data is server-rendered; Playwright only as a fallback |
| Storage | Single-file SQLite | Vehicles (by VIN), price history, run log, send log |
| Copy | Jinja2 (StrictUndefined) + human-reviewed sentence library and mapping table | No LLM text in posts; any missing field raises instead of printing "None" |
| Email | smtplib + app password on a dedicated Gmail | Free; renders well in mobile mail apps |
| Images | Pillow, long edge 1280px, ≤ 9 per new vehicle, ≤ 17MB total attachments | Gmail's 25MB limit applies after base64 encoding, which adds ~33% |
| Site | Cloudflare Pages (direct upload) | GitHub Pages disallows sites aimed mainly at commercial transactions; direct upload also keeps phone numbers out of public git history |
| Heartbeat | External service such as healthchecks.io (free tier) | If the VM or Gmail is down, alert emails can't go out either; need a channel that doesn't depend on them |
| Runtime | Ubuntu VM on ESXi, dedicated Unix user, systemd timer | Ubuntu's default cron generally ignores `CRON_TZ` |

## 7. Detailed design

### 7.1 Vehicle identity and diff rules

- **Vehicles are keyed by VIN**, falling back to listing `id` if the VIN is missing. A car that is delisted and relisted, gets a new `id`, or gets a new stock # stays one car, not "sold + new".
- **New**: a VIN seen for the first time.
- **Back in stock**: a VIN previously marked sold reappears in the listing — labelled "back in stock", not "new".
- **Price drop**: compared with **the price last reported to the user**; only drops ≥ $100 are reported (configurable). Increases are recorded but not reported.
- **Price added**: price goes from empty/0 to a real number — labelled "now priced", not a drop.
- **Price on request**: `sell_price` empty or 0 — excluded from price-drop logic; no price in the post.
- **Sold**: absent from the listing for 2 consecutive **normal** runs, or present on `/cars/sold`. Absent once → `missing`, not reported.
- **On both the listing and the sold page**: the listing wins (still for sale), and Lei gets an alert to check by hand.
- **First run** uses `--bootstrap` to build a baseline only. All cars share one first-seen date, so "longest in stock" and "newest first" break ties by original listing order, then `id`.

### 7.2 Order of writes

- **Sanity check**: in-stock count of 0, fewer than 10, more than 30% below the last run, or required keys (`vehiclesData2`, VIN, price, ...) missing → abnormal (thresholds configurable).
- **An abnormal run writes no snapshot** and doesn't count toward "absent twice → sold"; otherwise the next normal run would report every car as new.
- **The diff is committed only after the email is sent.** If SMTP fails today, tomorrow's run still reports today's new cars.
- **Record "sent for date X"** so a same-day rerun doesn't send a second email. `flock` only prevents concurrent runs, not reruns.

### 7.3 Post structure

Each post = **title + lead-in + fact block + compliance footer + hashtags**, all generated by code.

- **Title formula**: Chinese "area + year/model + selling-point words + price band"; English "Year Make Model Trim · mileage". Selling-point words come only from the suffix of the dealership's own vehicle title (e.g. "| No Accidents", "|DUAL MOTOR"), mapped to Chinese via the mapping table and kept in English if unmapped. Motor One's description body is boilerplate, so no selling points are extracted from it.
- **Lead-in**: Chinese and English sentences per audience group (commuter, family, electric, luxury, general) in `templates/leadins.yaml`. **5–6 per group is enough to start**; a starter draft is in `docs/drafts/leadins.yaml` for Lei to review and copy over. The library grows over time: good lines from AI reference drafts (7.5) that carry no highlighted claims are added after Lei reviews them. Code rotates within the group and avoids repeating the same line for the same car back-to-back; with a small library, repeats are fine. Sentences make no claims about the car (not "fuel-efficient", "spacious", "well maintained") — only use cases, e.g. "great for the daily commute".
- **Fact block**: year/model, mileage, colour, transmission, drivetrain, title status, detail-page and Carfax links. Chinese via the mapping table; unmapped values stay in English. **Title statuses such as Rebuilt or Salvage are always shown in the original English with a Chinese explanation; the table is reviewed by Lei, since a mistranslation would be a material misstatement.**
- **Completeness**: templates use Jinja2 `StrictUndefined`; if any fact-block field is missing, the car is left out of the email and Lei is alerted — never a blank line or "None".
- **"No Accidents" rule (dealership requirement)**: cars with no accidents say "No Accidents"; cars with accidents say nothing about accidents. Write it **only when the dealership data explicitly marks it** (currently the title suffix). **Never infer "no accidents" from the absence of accident information.** When in doubt, leave it out.
- **Compliance footer**: price line (see 7.4), stock #, VIN, dealership name, Dealer #, address.
- **Contact details by platform, always steering to text** (the user's spoken English is not fluent; a fluent colleague helps once customers come in): Marketplace and Kijiji versions list "Text/WhatsApp: <user's phone> · Call: <colleague name> <colleague phone>"; the Xiaohongshu version omits phone, WeChat and QR codes (Xiaohongshu treats these as off-platform solicitation) and says "DM for details". Wording lives in config `contact_cta`.
- **Hashtags** (Xiaohongshu only): all from the whitelist in `templates/hashtags.yaml`, chosen by area and category. The whitelist **contains no tag that implies condition**, such as #无事故 (no accidents), #低里程 (low mileage), #一手车 (one owner) or #七座 (7-seater) — those tags are claims in themselves.
- **Marketplace / Kijiji field checklist**: list the structured fields to fill in so the user can follow it.

### 7.4 Price line

- **Default (`price_style: all_in`)**: `$47,694 (incl. $699 doc fee) + tax & licensing`; Chinese `$47,694（含 $699 doc fee）+ 税和牌照费`. That is, the website price plus the doc fee as one total, stating that it includes the fee.
- Why: VSA's April 2026 bulletin says the advertised price must be the total price and **any additional fees must be included in the advertised price** ([VSA Industry Bulletin, 2026-04-21](https://vsabc.ca/salespeople/salesperson-resources/bulletins-alerts/vsa-industry-bulletin-april-21-2026/)). VSA's consumer self-help pages do list "price plus a document fee" as an acceptable form, but following the newer, stricter bulletin is safer. Matching the dealership's website is no defence, since the website may not comply either.
- `price_style: plus_fees` ("$46,995 + $699 doc fee + tax & licensing") stays available as a config option. **The user should confirm which form with her manager once.**
- **Read the doc fee from the detail-page description** (`Doc Fee: $699`) and alert Lei if it differs from config, so posts don't show a stale fee after a change.
- The site's "Under $10k" category uses the fee-inclusive total: a $9,999 car totals $10,698 and doesn't qualify.

### 7.5 Codex: AI reference draft (M2.5, optional)

v1 had Codex write the official post's lead-ins and hashtags. The review showed Codex text can still carry condition claims ("fuel-efficient", "one owner", "#七座") and Chinese numerals slip past digit filters. So in v2 the official post uses no Codex at all.

But a human publishes every post, so Codex copy is useful as a **reference** that makes posts livelier and more varied:

- **Reference, never default**: for each car the email shows the code-generated official post first, then a separate "AI reference draft" in a differently shaded box headed "Written by AI, for reference only, may contain errors — check against the facts above before posting".
- **Compliance stays with code**: the AI draft is only a body paragraph (zh and en) plus a few hashtag suggestions. Price line, Dealer #, stock #, VIN and contact details are still appended by code, so even if the user uses the AI paragraph wholesale, no compliance item is missing.
- **Code highlights suspicious claims instead of silently deleting them**: scan the draft for numerals (Chinese numerals included), years, colours, condition and feature words (e.g. 无事故, 一手, 省油, 低里程, 空间大, 车况好, 四驱, 七座, no accidents, one owner, low mileage, fuel-efficient, AWD). Anything not backed by the car's structured data is highlighted, with a note: "highlighted claims are not on the dealership website — delete or verify". Suggested hashtags are checked the same way; any outside the whitelist are marked "use your judgement".
- **"No Accidents" stays a red line**: if the dealership data doesn't explicitly mark it and the draft contains any "no accidents"-type claim, the whole AI draft is suppressed.
- **Structured input only**: make, model, year, mileage, colour, transmission, drivetrain, fuel, seats, category and the dealership's title suffix — **never the website's description text**, to avoid prompt injection.
- **Invocation** (flags confirmed present in codex-cli 0.178.0): `codex exec --ephemeral --skip-git-repo-check --ignore-user-config --ignore-rules -s read-only -C <empty temp dir> --output-schema schema.json -o out.json - < prompt.txt`. One batched call per day; Python re-validates the output per car and simply omits a car's draft if its entry is bad.
- **Isolation**: Codex runs as a separate Unix user that can't read `.env` or project data; on a 10-minute timeout the whole process group is killed.
- **Failure never blocks the email**: on timeout, exhausted quota or expired login, the email goes out without AI drafts and Lei is alerted.
- **Account and terms**: `~/.codex/auth.json` is full access to the user's ChatGPT account; keeping it on Lei's VM needs her agreement. Also check whether OpenAI's terms allow unattended use of a personal subscription.
- **Schedule**: after M2, as M2.5, so it doesn't affect tonight's M0–M2 path.

### 7.6 Canned replies

Each vehicle gets 4 replies, templated by code:

| Customer asks | Reply covers |
| --- | --- |
| Is it still available? | Year/model, mileage, price line, invitation to test drive, address |
| Can you go lower? | Polite, no specific price commitment, invite them in to talk |
| Can I finance? | Link to the dealership's finance application; no rates or payments, no approval promises |
| Do you have the Carfax? | Carfax link |

Every reply comes in Chinese and English, and **each English reply shows its Chinese meaning underneath in small grey text** (for the user only, not to be copied). Lei writes and reviews the English templates once, in `templates/replies.yaml`. The end of the email adds general replies: hours, address, booking a test drive, trade-ins, plus one line for moving a phone call to text (e.g. "Thanks for calling! Can I text you the details and photos right now?").

### 7.7 Daily email

- Subject: `【今日车源 12/17】新到 3 台 · 降价 1 台 · 已售 2 台` ("Today's stock 12/17: 3 new · 1 price drop · 2 sold").
- Opens with a posting schedule: 1–2 vehicles per slot; prepare Xiaohongshu posts during work hours and use the creator platform's scheduled publishing for 12:00 and 20:00; post to Marketplace and Kijiji directly during work hours.
- Body order: new → back in stock → price drops → 3 daily picks (rotating through the longest-in-stock vehicles) → sold, please delete posts → (Phase 2) customers to contact today.
- Posts and replies sit in `white-space: pre-wrap` blocks so long-press copy keeps line breaks; font ≥ 16px.
- Photos as attachments, named `<stock#>_<n>.jpg`. New and price-drop vehicles get the first 9 (a Xiaohongshu 3×3 grid); daily picks get the first 3; long edge 1280px. **Total attachments ≤ 17MB** (~23MB after base64, under Gmail's 25MB); overflow vehicles get only the cover photo, with a note that the rest follow tomorrow.
- **Photo cache keyed by VIN (or `id`) plus a hash of the image URL**, not stock #, so a renumbered car never gets the wrong photos.
- **Re-fetch every in-stock car's detail page daily** (~50 requests at 1–2 s apart, about a minute) rather than trusting a cache. If the dealership removes "| No Accidents" from a title, the next day's post follows.
- `--dry-run` writes `data/preview.html`, sends nothing, and commits no diff.

### 7.8 Reply-assistant GPT (no code)

For messages the canned replies don't cover, a custom GPT on the user's ChatGPT subscription first explains in Chinese what the customer is asking, then drafts a reply in the customer's language (English drafts include the Chinese meaning). It can also turn the user's Chinese into polished English. Hard rules: vehicle facts only from the email block the user pastes in; if a customer asks about accidents and the block doesn't say "No Accidents", reply only "happy to show you the Carfax report" or "let me confirm" — never "no"; if unknown, "let me confirm that for you"; no commitments on price, rates or condition; hand complaints to the manager. Web browsing is off.

**This is the only place in the design where an LLM writes freely and no code can enforce the rules — the closest thing to the dealership's earlier AI failure.** The rules live only in the GPT's instructions. The user must read every draft before sending and should prefer canned replies (see section 11).

### 7.9 Bilingual inventory site (Phase 1.5)

The dealership's website is English-only, which is hard going for Chinese-speaking customers; English-speaking customers also benefit from one page that shows every car and leads straight to the user. After each daily run, the same data and templates generate a **Chinese/English** static site.

**Purpose**: if the car in a post is sold by another salesperson, a customer who clicks through still sees the rest of the inventory instead of a dead end; and customers browsing here contact the user directly, so the lead stays hers.

**Positioning**: it is the user's personal inventory page, e.g. "<Name>'s Picks at Motor One" — **never a copy of the dealership website, and never something that could be mistaken for it**. Every page footer states Motor One Auto Sales, Dealer # 41711 and the address. Photos come from the dealership's website, so the user should mention it to her manager before launch.

**Bilingual**: one set of Chinese pages and one of English pages, under `/zh/` and `/en/`; a toggle switches language and stays on the same car or category. The home page redirects by browser language, defaulting to Chinese. Interface text is written and reviewed once by Lei; fact fields use the same mapping table; no runtime translation. Xiaohongshu and Chinese DMs get `/zh/` links; Marketplace, Kijiji and English DMs get `/en/` links.

**Page structure**:

- Home: cards for every in-stock vehicle (cover photo, title, price line, mileage), newest first, with an "Updated <date>" banner.
- Category pages, grouped by *who is buying*, assigned automatically from data fields; a car may fall into several:
    - Under $10k (fee-inclusive total < 10,000): international students, newcomers
    - Family SUVs & 7-seaters (body type SUV, or seats ≥ 7): families with kids
    - Electric (fuel type Electric)
    - Luxury (make in a configured luxury list, or total ≥ a configured threshold)
    - Category names, rules and thresholds live in config.
- Vehicle page: photos (original hillzcdn.ca URLs), fact block, price line, Carfax link, contact details.
- **Sold vehicles keep their page**: marked "Sold", with 3 in-stock vehicles of the same category and similar price recommended below. hillzcdn photos likely disappear once a car sells, so **the tool keeps its own cover thumbnail for every car** for use on sold pages. Sold pages are removed after 30 days (configurable).

**Same rules as the posts** (same code): facts only from code; price line per 7.4; Dealer #, stock # and VIN shown; "No Accidents" only where explicitly marked; contact per `contact_cta`.

**Where links go**: Marketplace and Kijiji posts and canned replies include the vehicle-page link. Xiaohongshu posts carry no external links (counted as off-platform solicitation); send the link when the customer DMs.

**Hosting**: **Cloudflare Pages via direct upload of the built files** (Netlify also works). Not GitHub Pages, for two reasons: GitHub doesn't allow Pages for sites aimed primarily at facilitating commercial transactions ([GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)), which a car-sales inventory page is; and a public repo would keep the user's and colleague's phone numbers in git history forever. A custom domain can be added later. The site holds no customer data.

## 8. Milestones

| Milestone | Scope | Acceptance |
| --- | --- | --- |
| M0 Environment (~30 min) | VM, dedicated Unix user, venv, dedicated Gmail (2FA on, app password), `.env` mode 600 | Test email arrives |
| M1 Scrape & diff (~1.5–2 h) | robots.txt, parsing, completeness check, VIN keying, SQLite, all diff rules, sanity check, write order, `--bootstrap`, polite scraping (UA, ≥ 1 s spacing; backoff retry on 5xx and timeouts, no retry on 4xx) | Two runs → second shows 0 changes; delete a row → shows as new; raise a price → shows as price drop; simulated abnormal run leaves the snapshot unchanged; simulated send failure → reported again next day |
| M2 Details & posts (~2 h) | Daily detail re-fetch, photo cache, mapping table, sentence library, hashtag whitelist, title formula, StrictUndefined, compliance check, price line, doc-fee check, canned replies | Facts checked line by line on 3 real cars; remove a field → that car is left out and Lei is alerted |
| M2.5 AI reference draft (~1–1.5 h, optional) | Codex call, separate Unix user, structured input, suspicious-claim highlighting, "no accidents" red line, graceful failure | On 3 cars, every claim not on the website is highlighted; a forced "no accidents" claim suppresses the whole draft; Codex failure still sends the email |
| M3 Daily email (~1 h) | Template, posting schedule, daily picks, 17MB attachment cap, "sent for date" record | Renders in Gmail on iPhone and Android; pasting into Xiaohongshu keeps line breaks and emoji; user tries saving photos to her camera roll; same-day rerun sends no second email |
| M3.5 Bilingual inventory site (~0.5–1 day, after M3 is stable) | Home, category, vehicle and sold-with-recommendations pages (own cover thumbnails); built daily and deployed to Cloudflare Pages | Chinese and English home and category pages open on a phone, and the toggle stays on the same page; facts and price line checked on 3 cars; a car marked sold shows "Sold", its cover image, and 3 similar cars; footer shows Motor One, Dealer # and address |
| M4 Scheduling & alerts (~1 h) | systemd timer (`OnCalendar=*-*-* 07:00 America/Vancouver`, `Persistent=true`), flock, exception alerts, external heartbeat, log rotation | Wrong domain → only Lei gets an alert; VM stopped for a day → heartbeat service notifies Lei; after 3 clean days, add the user as recipient |
| M5 Phase 2 | Google Sheets customer list (service-account access, key outside the repo, never "publish to web"), follow-up reminders, needs-to-inventory matching, 7-day renewal reminders | User adds a row on her phone; that customer appears in the next day's email |

Tonight's target: M0–M2, with M3 reviewed via `--dry-run`. v2 drops Codex but adds diff rules to M1, so the estimates were adjusted.

## 9. Layout and config

```
car-assistant/
├── config.yaml            # not in git; commit config.example.yaml
├── .env                   # Gmail app password; mode 600; not in git
├── car_assistant/
│   ├── main.py            # python -m car_assistant [--bootstrap] [--dry-run]
│   ├── hillz.py           # listing / detail scraping and parsing; required-key checks
│   ├── store.py           # SQLite, VIN keying, diff, write order
│   ├── photos.py          # download, resize, cache by VIN + URL hash
│   ├── compose.py         # title, fact block, mapping table, sentence library, tags, price line
│   ├── compliance.py      # completeness and compliance checks; doc-fee check
│   ├── ai_draft.py        # Codex reference draft; suspicious-claim highlighting (M2.5)
│   ├── mailer.py          # Jinja2 + SMTP; send log
│   ├── site.py            # build and deploy the bilingual site (M3.5)
│   ├── heartbeat.py       # external heartbeat ping
│   └── alert.py           # alerts
├── templates/daily.html
├── templates/site/        # site templates, zh and en (M3.5)
├── templates/replies.yaml # canned replies (zh + en + Chinese gloss), human-reviewed
├── templates/leadins.yaml # lead-in library by category, zh + en, human-reviewed
├── templates/hashtags.yaml # Xiaohongshu hashtag whitelist
├── templates/mapping.yaml # English field values → Chinese, human-reviewed
├── data/                  # car.db, image cache, logs; not in git
└── tests/                 # real HTML as fixtures, offline tests
```

```yaml
dealer:
  name: Motor One Auto Sales
  domain: motorone.ca
  address: "128-8571 Alexandra Rd, Richmond, BC V6X 1C3"
  dl_number: "41711"           # Dealer # the dealership publishes on its own website
  doc_fee: 699                 # checked against the detail-page description each run; alert on mismatch
  hours:                       # per the dealership website
    mon_sat: "10:00–18:00"
    sun: "11:00–17:00"
  price_style: all_in          # all_in: $47,694 (incl. $699 doc fee); plus_fees: $46,995 + $699 doc fee. Manager to confirm
salesperson:
  name_zh: "<Chinese name>"
  name_en: "<English name>"
  phone_text: "<user's phone>"   # text / WhatsApp; Marketplace / Kijiji only
call_contact:                    # if empty or same as phone_text, render a single number
  name: "<colleague name>"       # English-fluent colleague, with their consent
  phone: "<colleague phone>"
contact_cta:
  en: "Message me here · Text/WhatsApp: {phone_text} · Call: {call_name} {call_phone}"
  xhs: "私信咨询"
diff:
  min_price_drop: 100
  abnormal_min_count: 10
  abnormal_drop_ratio: 0.3
email:
  to: ["<Lei's email>"]        # add the user after M4
  alert_to: ["<Lei's email>"]
  send_when_no_change: true
posts:
  max_photos: 9                # new and price-drop vehicles
  max_photos_pick: 3           # daily picks
  photo_long_edge: 1280
  daily_picks: 3
  max_attach_mb: 17            # ~23MB after base64, under Gmail's 25MB
  languages: [zh, en]
site:                          # M3.5 bilingual inventory site
  title:
    zh: "<姓名>的精选车源"
    en: "<English name>'s Picks at Motor One"
  host: cloudflare_pages
  project: "<Cloudflare Pages project name>"
  base_url: "https://<project>.pages.dev/"   # custom domain later
  sold_keep_days: 30
  stale_alert_days: 2
  categories:                  # prices always use the fee-inclusive total
    - {zh: "一万以下代步车", en: "Under $10k", max_total: 10000}
    - {zh: "家用 SUV 和七座", en: "Family SUVs & 7-Seaters", body_types: [SUV], min_seats: 7}
    - {zh: "电车", en: "Electric", fuel_types: [Electric]}
    - {zh: "豪华车", en: "Luxury", makes: [Mercedes Benz, BMW, Audi, Lexus, Porsche, Land Rover, Tesla], min_total: 50000}
heartbeat_url: "<healthchecks.io ping URL>"
schedule_tz: America/Vancouver
```

## 10. Compliance

- BC's Vehicle Sales Authority (VSA): dealers are responsible for ads staff post on social media; every ad must clearly include dealer numbers, stock numbers or VIN ([VSA Industry Bulletin, 2022-08-31](https://vsabc.ca/salespeople/salesperson-resources/bulletins-alerts/vsa-industry-bulletin-august-31-2022/)); the advertised price must be the total price, with additional fees included in it ([VSA Industry Bulletin, 2026-04-21](https://vsabc.ca/salespeople/salesperson-resources/bulletins-alerts/vsa-industry-bulletin-april-21-2026/)). Price line per 7.4, pending the manager's confirmation.
- On a used-car sale, the dealership must declare damage repairs over $2,000 in the written agreement. That is the dealership's legal duty; posts only copy the dealership's "No Accidents" marking, and customers who ask are never told "no accidents" unless the dealership explicitly marks it.
- The bilingual site is advertising too and follows all of the above; it is positioned as the user's personal page, names the dealership and Dealer #, and does not pass itself off as the dealership website.
- The Phase 2 customer list is personal information under BC's Personal Information Protection Act (PIPA) and the dealership's own policy; ask the manager first. Customer phone numbers stay out of SQLite and logs.
- This section is not legal advice.

## 11. Risks and mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Hillz redesign | No data, or false "all sold" | Validate required keys and count; on abnormal runs alert Lei only and write no snapshot |
| Website data-entry errors | Post doesn't match the car | Dealership's responsibility; include detail and Carfax links; (optional) cross-check year/make via VIN decoding |
| Mapping-table mistranslation (especially title status) | Material misstatement | Lei reviews the table; unmapped words stay in English; Rebuilt/Salvage shown verbatim with explanation |
| AI reference draft contains a claim not on the website | Missed during review | The user rewrites drafts before posting; suspicious claims are auto-highlighted to speed up her check; any "no accidents"-type claim suppresses the draft; compliance appended by code |
| Reply GPT invents information | Same failure the dealership had before | The only LLM path code can't enforce; rules in the GPT instructions; prefer canned replies; user reads every draft |
| Alerts share the email channel | If the VM or Gmail is down, no alert goes out | External heartbeat in M4 |
| hillzcdn photos removed after a sale | Broken images on sold pages | Keep an own cover thumbnail per car |
| Email lands in spam | User misses it | Mark first email "not spam"; add sender to contacts |
| Site goes stale | Sold cars still listed | "Updated <date>" banner; alert Lei after 2 days without an update |
| Dealership objects to photo use or a personal page | Site must change or come down | Mention it to the manager before launch; name the dealership clearly; never imitate its website |

## 12. Alternatives rejected

| Alternative | Why rejected |
| --- | --- |
| OpenAI API | Extra cost |
| Codex writes the official post's lead-ins and hashtags (v1) | Tags and lead-ins can still carry condition claims; Chinese numerals evade filters; replaced by a separately labelled reference draft (7.5) |
| LLM translates fields | Mistranslating title status is a material misstatement; a mapping table is reliable |
| Playwright for all scraping | Data is already server-rendered |
| LLM writes the whole post | Exactly what failed for the dealership before |
| Bot posts and answers DMs | Ban risk on the user's personal accounts; removes the human check |
| Telegram bot or web dashboard | Another thing for the user to learn; email needs no learning (the site is for customers; the user never operates it) |
| GitHub Pages for the site | Disallowed for sites aimed mainly at commercial transactions; phone numbers would stay in public git history |
| Publish Google Sheet as CSV | Exposes customer phone numbers publicly |

## 13. Open questions

- [ ] **Price line**: all_in ($47,694 incl. doc fee) or plus_fees ($46,995 + $699 doc fee) — the user to confirm with her manager
- [ ] The user's receiving email address and phone mail app
- [ ] Whether to also post to WeChat Moments (would need a shorter format)
- [ ] Whether the call-handling colleague agrees to list their number, and how commission is split on deals that come in by phone (agree up front)
- [ ] Whether the manager is fine with a personal inventory page using the dealership's photos
- [ ] Site title and whether to buy a custom domain later
- [ ] Phase 2: whether the dealership has rules about salespeople keeping customer information personally

## 14. Review focus (round 2)

1. **In the official post**, does "facts only from code" now hold by construction? Any gaps left in the sentence library, hashtag whitelist or mapping table?
2. **AI reference draft (7.5)**: how to design the suspicious-claim keyword list so it doesn't miss too much; how to detect the "no accidents" red line; is Codex isolated enough?
3. **Diff rules and write order (7.1–7.2)**: any contradictions or remaining gaps?
4. **Price line**: is the default in 7.4, and its reasoning, sound?
5. **Site hosting**: Cloudflare Pages direct-upload deployment and where its credentials live.
6. **Estimates**: is M0–M2 tonight realistic?

## 15. Review log

**Round 1 (Claude Code, 2026-12-16)** — adopted:

- Price line defaults to the fee-inclusive total (7.4), citing VSA's 2026-04-21 bulletin.
- Site moved from GitHub Pages to Cloudflare Pages (7.9).
- Attachment cap lowered from 20MB to 17MB, accounting for base64 overhead.
- No Codex in the official post; lead-ins from a rotating human-written library, hashtags from a whitelist, Chinese field values from a mapping table (7.3). Lei chose to keep Codex for a separately labelled "AI reference draft" with suspicious claims auto-highlighted (7.5, M2.5).
- Sanity check made quantitative; abnormal runs write no snapshot and don't count toward "sold"; diff committed after a successful send; send date recorded (7.2).
- Vehicles keyed by VIN; "back in stock" and "now priced" added; $100 drop threshold against the last reported price; precedence for listing vs sold page; bootstrap tie-break (7.1).
- StrictUndefined guarantees complete fact blocks; daily detail re-fetch; photos cached by VIN + URL hash; doc fee checked against the detail page (7.3, 7.4, 7.7).
- Reply GPT named as the only LLM path code can't enforce (7.8, section 11).
- External heartbeat moved into M4; systemd `Persistent=true`; backoff retries only on 5xx; required-key validation; own cover thumbnails for sold pages; `.env` mode 600 and a dedicated Unix user; PIPA noted for Phase 2.
