# Proposal 0001: car-assistant — a daily helper for a used-car salesperson

- Status: Draft, ready for review
- Author: Lei
- Date: 2026-12-16
- Repo: realLeiMeng/car-assistant
- Chinese version: `0001-car-assistant.zh.md`

## 1. Summary

A Python tool runs every morning at 07:00. It scrapes the dealership's website inventory, diffs it against yesterday, and generates bilingual (Chinese/English) listing posts and canned replies. It sends everything in one email to a used-car salesperson (the "user"). All the user does is read the email, copy, and post.

Phase 1 covers only the inventory → posts → email pipeline. Phase 1.5 adds a bilingual (Chinese/English) inventory site, regenerated daily: posts pull customers in, the site catches them. A customer follow-up sheet comes in Phase 2. Monitoring public "wanted" posts is out of scope for now.

## 2. Background and motivation

- The user recently joined Motor One Auto Sales (Richmond, BC) as a used-car salesperson. She is non-technical and her English is not fluent.
- The dealership has no CRM; it tracks customers in Excel. Salespeople may post on Xiaohongshu (RED), Facebook Marketplace and Kijiji from personal accounts.
- The dealership tried AI-written posts before. The AI invented features and condition details, and customers who came in found the cars didn't match. **Preventing this is the primary constraint of this design.**
- The user has a ChatGPT subscription. Codex CLI can sign in with a ChatGPT account, so there is no separate API bill.

## 3. Goals and non-goals

### Goals

1. The user does only two things each day: read one email, and (from Phase 2) log customers in Google Sheets.
2. Every fact in a post matches the dealership's website.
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
| Facts come only from code | Year/model, mileage, colour, features, condition, price, stock #, VIN and DL# are templated from website data. The LLM writes only one or two fact-free lead-in sentences, which are filtered. |
| LLM failure never blocks the email | If Codex times out, runs out of quota, or returns invalid output, fall back to a fixed template, still send the email, and alert Lei. |
| Complexity stays with the maintainer | The user never touches the server, ChatGPT settings, or any config. |
| Compliance enforced in code | Before sending, check that every post has DL#, stock # or VIN, and a price line; a post missing any of them is left out of the email. |
| Better to send nothing than something wrong | If scraping looks abnormal (0 vehicles, a sudden drop in count), alert Lei only; never tell the user "everything sold". |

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

**Detail page** `https://<domain>/cars/used/<year>-<make>-<model>-<id>`

- Visible on the page: body type, exterior and interior colour, engine size, cylinders, transmission, drivetrain, doors, seats, title status, selling-points description, Carfax link.
- Motor One: Doc Fee $699; listed price excludes tax and licensing.
- Newmate: $799 documentation fee; DL#D50306.
- **Photos (verified 2026-12-16 on a Motor One 2022 Tesla Model Y)**: the detail page's `__NEXT_DATA__` `props.pageProps` has `data`, `data2` and `similarData`. Image paths look like `/motoroneautosales/2022-Tesla-ModelY-<uuid>.jpg`; a `thumb-` prefix marks the thumbnail. Full-size URL = `https://hillzcdn.ca` + the path without `thumb-`. That car had about 12–13 photos. Take images only from `data` / `data2`; `similarData` holds recommended similar vehicles and must be excluded.
- **Detail-page slugs are irregular**: observed `/cars/used/2022-tesla-model%20y-664658` and `/cars/used/2024-Jeep-2024%20Jeep%20Wrangler%20Sahara-588477` — inconsistent case and spaces, so don't build them by rule.
- **Motor One's vehicle descriptions are dealership-wide boilerplate** (marketing lines like "multi-point inspection, excellent condition"), not per-car selling points. The description ends with `Dealer #: 41711 | Doc Fee: $699`.
- **Hours**: per the website, Mon–Sat 10:00–18:00, Sun 11:00–17:00.

**Sold page** `https://<domain>/cars/sold`

**Unverified — confirm first in M1:**

- [ ] Whether a plain `curl` (no JS) returns `__NEXT_DATA__` on the listing page (Next.js SSR usually does).
- [x] The photo list is in the detail page's `__NEXT_DATA__`; the CDN prefix is `https://hillzcdn.ca` (see above).
- [ ] The exact keys for the other detail fields (colour, transmission, drivetrain, etc.) in `data` / `data2`.
- [ ] How to get the detail URL: slugs are irregular, so don't build them. First check whether the listing data carries a slug or URL field; if not, test whether `/cars/used/x-<id>` (any slug, correct `id`) resolves.
- [ ] Whether `/cars/sold` uses the same structure and can be matched by `id`.

## 6. Architecture

```
systemd timer 07:00 (America/Vancouver)
  → fetch listing → diff vs yesterday (SQLite) → fetch details and photos for changed vehicles
  → codex exec writes lead-ins ──on failure──→ fixed template lead-ins
  → code builds fact block + compliance check
  → send daily email to the user
any failure / missing compliance field / abnormal count → alert email to Lei only
```

| Component | Choice | Why |
| --- | --- | --- |
| Language | Python 3.11+ | Mature libraries for scraping, email and images |
| Scraping | httpx + parse `__NEXT_DATA__` | Data is server-rendered; Playwright only as a fallback |
| Storage | Single-file SQLite | Inventory snapshots, price history, run log |
| LLM | `codex exec` on the user's ChatGPT account | Zero API cost; one batched call per day |
| Email | smtplib + app password on a dedicated Gmail; Jinja2 | Free; renders well in mobile mail apps |
| Images | Pillow, long edge 1280px, ≤ 9 per new vehicle, ≤ 20MB total attachments | Gmail's 25MB per-message limit; 3×3 grid suits Xiaohongshu |
| Runtime | Ubuntu VM on ESXi, systemd timer | Ubuntu's default cron generally ignores `CRON_TZ` |

## 7. Detailed design

### 7.1 Diff rules

- **New**: an `id` seen for the first time.
- **Price drop**: price lower than last run; increases are recorded but not reported.
- **Sold**: absent from the listing for 2 consecutive runs, or present on `/cars/sold`. Absent once → marked `missing`, not reported.
- **Price on request**: `sell_price` empty or 0 — excluded from price-drop logic; no price in the post.
- The first run uses `--bootstrap` to build a baseline only.

### 7.2 Post structure

Each post = **title (code) + lead-in (Codex) + fact block (code) + compliance footer (code) + hashtags**.

- **Title formula**: Chinese "area + year/model + selling-point words + price band"; English "Year Make Model Trim · mileage". Selling-point words may only come from the suffix of the dealership's own vehicle title (e.g. "| No Accidents", "|DUAL MOTOR"); Motor One's description body is boilerplate, so no selling points are extracted from it.
- **Lead-in**: one or two sentences per vehicle in each language, about who and what the car suits.
- **Fact block**: year/model, mileage, colour, transmission, drivetrain, title status, detail-page and Carfax links.
- **"No Accidents" rule (dealership requirement)**: cars with no accidents say "No Accidents"; cars with accidents say nothing about accidents. Write it **only when the dealership data explicitly marks it** (currently the suffix of the dealership's own vehicle title, e.g. "| No Accidents"). **Never infer "no accidents" from the absence of accident information**, and never let Codex write such claims. When in doubt, leave it out.
- **Compliance footer**: price line (per configured style), stock #, VIN, dealership name, DL#, address.
- **Contact details by platform, always steering to text** (the user's spoken English is not fluent; a fluent colleague helps once customers come in): Marketplace and Kijiji versions list two numbers: "Text/WhatsApp: <user's phone> · Call: <colleague name> <colleague phone>" — messages go to the user, calls go to an English-fluent colleague; the Xiaohongshu version omits phone, WeChat and QR codes (Xiaohongshu treats these as off-platform solicitation) and says "DM for details" instead. Wording lives in config `contact_cta`.
- **Hashtags** (Xiaohongshu only): code always adds fixed location tags (e.g. #温哥华二手车 #温哥华买车 #列治文); Codex adds 2–3 more.
- **Marketplace / Kijiji field checklist**: list the structured fields to fill in so the user can follow it.

### 7.3 Codex call constraints

- Batch all vehicles needing posts that day (new, price drops, daily picks) into **one call** that must return JSON.
- Put the data directly in the prompt; Codex reads/writes no files; sandbox read-only (the input contains website text); 10-minute outer timeout; confirm exact flags with `codex exec --help`.
- Hard prompt rules: use only the input data; never invent features, condition or accident history; never write prices, rates or monthly payments.
- **Output filter**: if a lead-in contains any digit, year, colour or feature keyword (regex + keyword list), drop the sentence and use the fixed lead-in.

### 7.4 Canned replies

Each vehicle gets 4 replies, templated by code (no Codex):

| Customer asks | Reply covers |
| --- | --- |
| Is it still available? | Year/model, mileage, price line, invitation to test drive, address |
| Can you go lower? | Polite, no specific price commitment, invite them in to talk |
| Can I finance? | Link to the dealership's finance application; no rates or payments, no approval promises |
| Do you have the Carfax? | Carfax link |

Every reply comes in Chinese and English, and **each English reply shows its Chinese meaning underneath in small grey text** (for the user only, not to be copied). Lei writes and reviews the English templates once, in `templates/replies.yaml`. The end of the email adds general replies: hours, address, booking a test drive, trade-ins, plus one line for moving a phone call to text (e.g. "Thanks for calling! Can I text you the details and photos right now?").

### 7.5 Daily email

- Subject: `【今日车源 12/17】新到 3 台 · 降价 1 台 · 已售 2 台` ("Today's stock 12/17: 3 new · 1 price drop · 2 sold").
- Opens with a posting schedule: 1–2 vehicles per slot; prepare Xiaohongshu posts during work hours and use the creator platform's scheduled publishing for 12:00 and 20:00; post to Marketplace and Kijiji directly during work hours.
- Body order: new vehicles → price drops → 3 daily picks (rotating through the longest-in-stock vehicles) → sold, please delete posts → (Phase 2) customers to contact today.
- Posts and replies sit in `white-space: pre-wrap` blocks so long-press copy keeps line breaks; font ≥ 16px.
- Photos as attachments, named `<stock#>_<n>.jpg`, so the user never has to save images from the website. New and price-drop vehicles get the first 9 of their photos (a Xiaohongshu 3×3 grid); daily picks get the first 3. Resize to a 1280px long edge (~200KB each). If attachments would exceed 20MB, overflow vehicles get only the cover photo, with a note that the rest follow tomorrow.
- `--dry-run` writes `data/preview.html` and sends nothing.

### 7.6 Reply-assistant GPT (no code)

For messages the canned replies don't cover, a custom GPT on the user's ChatGPT subscription first explains in Chinese what the customer is asking, then drafts a reply in the customer's language (English drafts include the Chinese meaning). It can also turn the user's Chinese into polished English. Hard rules: vehicle facts only from the email block the user pastes in; if a customer asks about accidents and the block doesn't say "No Accidents", reply only "happy to show you the Carfax report" or "let me confirm" — never "no"; if unknown, reply "let me confirm that for you"; no commitments on price, rates or condition; hand complaints to the manager. Web browsing is off.

### 7.7 Bilingual inventory site (Phase 1.5)

The dealership's website is English-only, which is hard going for Chinese-speaking customers; English-speaking customers also benefit from one page that shows every car and leads straight to the user. After each daily run, the same data and templates generate a **Chinese/English** static site hosted on GitHub Pages.

**Purpose**: if the car in a post is sold by another salesperson, a customer who clicks through still sees the rest of the inventory instead of a dead end. The user can attach the link to posts and DM replies: "the rest of our cars are here".

**Positioning**: it is the user's personal inventory page, e.g. "<Name>'s Picks at Motor One" — **never a copy of the dealership website, and never something that could be mistaken for it**. Every page footer states Motor One Auto Sales, Dealer # 41711 and the address. Photos come from the dealership's website, so the user should mention it to her manager before launch.

**Bilingual**: one set of Chinese pages and one of English pages, under `/zh/` and `/en/`; a toggle on each page switches language and stays on the same car or category. The home page redirects by browser language, defaulting to Chinese. English category names, field labels and button text are written and reviewed once by Lei in the templates — no runtime translation. Xiaohongshu and Chinese DMs get `/zh/` links; Marketplace, Kijiji and English DMs get `/en/` links.

**Page structure**:

- Home: cards for every in-stock vehicle (cover photo, title, price line, mileage), newest first.
- Category pages, grouped by *who is buying*, assigned automatically from data fields; a car may fall into several:
    - Under $10k (`sell_price` < 10,000): international students, newcomers
    - Family SUVs & 7-seaters (body type SUV, or seats ≥ 7): families with kids
    - Electric (fuel type Electric)
    - Luxury (make in a configured luxury list, or price ≥ a configured threshold)
    - Category names, rules and thresholds live in config, not code.
- Vehicle page: photos (linked straight to the original hillzcdn.ca URLs, not copied into the repo), fact block, price line, Carfax link, contact details.
- **Sold vehicles keep their page**: marked "Sold", with 3 in-stock vehicles of the same category and similar price recommended below, so customers arriving from old posts can keep browsing. Sold pages are removed after 30 days (configurable).

**Same rules as the posts** (same code, not a second implementation):

- Facts come only from code; the site contains no Codex output.
- Price line "$X + $699 doc fee + tax & licensing"; Dealer #, stock # and VIN shown.
- "No Accidents" only where the dealership explicitly marks it.
- Contact: text/WhatsApp to the user, calls to the colleague (per `contact_cta`).

**Where links go**: Marketplace and Kijiji posts and canned replies include the vehicle-page link. Xiaohongshu posts carry no external links (counted as off-platform solicitation); send the link when the customer DMs.

**Hosting**: a separate public repo (or a `gh-pages` branch), pushed automatically after each run. A custom domain can be added later. The site holds only inventory data the dealership already publishes — no customer data.

## 8. Milestones

| Milestone | Scope | Acceptance |
| --- | --- | --- |
| M0 Environment (~30 min) | VM, venv, Codex CLI login, dedicated Gmail | `codex exec "reply OK"` prints output; test email arrives |
| M1 Scrape & diff (~1–1.5 h) | Parsing, SQLite, diff, `--bootstrap`, polite scraping (UA, ≥ 1 s spacing, 3 retries) | Two runs → second shows 0 changes; delete a row → shows as new; raise a price → shows as price drop |
| M2 Details & posts (~1.5 h) | Details, photos, title formula, Codex lead-ins, fact block, compliance check, canned replies, template fallback | Facts checked line by line on 3 real vehicles; forced Codex failure still sends email |
| M3 Daily email (~1 h) | Template, posting schedule, daily picks, attachment cap | Renders in Gmail on iPhone and Android; pasting into Xiaohongshu keeps line breaks and emoji; user tries saving photos to her camera roll |
| M3.5 Bilingual inventory site (~0.5–1 day, after M3 is stable) | Home, category, vehicle and sold-with-recommendations pages in zh and en; generated with the daily email and pushed to GitHub Pages | Chinese and English home and category pages open on a phone, and the language toggle stays on the same page; facts and price line checked on 3 cars; a car marked sold shows "Sold" plus 3 similar cars; footer shows Motor One, Dealer # and address |
| M4 Scheduling & alerts (~30 min) | systemd timer, flock, exception alerts, sanity checks, log rotation | Wrong domain → only Lei gets an alert; after 3 clean days, add the user as recipient |
| M5 Phase 2 | Google Sheets customer list (service-account access, never "publish to web"), follow-up reminders, needs-to-inventory matching, 7-day renewal reminders | User adds a row on her phone; that customer appears in the next day's email |

Tonight's target: M0–M3. If time runs short, secure M0 → M1 → M2 in order, and review M3 via `--dry-run`.

## 9. Layout and config

```
car-assistant/
├── config.yaml            # not in git; commit config.example.yaml
├── .env                   # Gmail app password; not in git
├── car_assistant/
│   ├── main.py            # python -m car_assistant [--bootstrap] [--dry-run]
│   ├── hillz.py           # listing / detail scraping and parsing
│   ├── store.py           # SQLite and diff
│   ├── photos.py          # download and resize images
│   ├── writer.py          # codex exec, JSON parsing, output filter, template fallback
│   ├── compliance.py      # title, fact block, compliance footer, pre-send checks
│   ├── mailer.py          # Jinja2 + SMTP
│   ├── site.py            # build and push the bilingual inventory site (M3.5)
│   └── alert.py           # alerts
├── prompts/posts.md
├── templates/site/       # site templates: home, category, vehicle pages, zh and en (M3.5)
├── templates/daily.html
├── templates/replies.yaml # canned replies (zh + en + Chinese gloss), human-reviewed
├── data/                  # car.db, image cache, logs; not in git
└── tests/                 # real HTML as fixtures, offline tests
```

```yaml
dealer:
  name: Motor One Auto Sales
  domain: motorone.ca
  address: "128-8571 Alexandra Rd, Richmond, BC V6X 1C3"
  dl_number: "41711"           # Dealer # the dealership publishes on its own website
  doc_fee: 699
  hours:                       # per the dealership website
    mon_sat: "10:00–18:00"
    sun: "11:00–17:00"
  price_style: plus_fees       # use the website price (sell_price), followed by + $699 doc fee + tax & licensing, as the website does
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
email:
  to: ["<Lei's email>"]        # add the user after M4
  alert_to: ["<Lei's email>"]
  send_when_no_change: true
posts:
  max_photos: 9                # new and price-drop vehicles
  max_photos_pick: 3           # daily picks
  photo_long_edge: 1280
  daily_picks: 3
  max_attach_mb: 20
  languages: [zh, en]
site:                          # M3.5 bilingual inventory site
  title:
    zh: "<姓名>的精选车源"
    en: "<English name>'s Picks at Motor One"
  repo: "realLeiMeng/<site-repo>"
  base_url: "https://<user>.github.io/<site-repo>/"   # custom domain later
  sold_keep_days: 30
  categories:
    - {zh: "一万以下代步车", en: "Under $10k", max_price: 10000}
    - {zh: "家用 SUV 和七座", en: "Family SUVs & 7-Seaters", body_types: [SUV], min_seats: 7}
    - {zh: "电车", en: "Electric", fuel_types: [Electric]}
    - {zh: "豪华车", en: "Luxury", makes: [Mercedes Benz, BMW, Audi, Lexus, Porsche, Land Rover, Tesla], min_price: 50000}
schedule_tz: America/Vancouver
```

## 10. Compliance

- BC's Vehicle Sales Authority (VSA): dealers are responsible for ads staff post on social media; any ad showing a price must show the total including all dealer fees; every ad must clearly include dealer numbers, stock numbers or VIN. Source: [VSA Industry Bulletin, 2022-08-31](https://vsabc.ca/salespeople/salesperson-resources/bulletins-alerts/vsa-industry-bulletin-august-31-2022/).
- Price style decided: use the website price, with the price line written as "$46,995 + $699 doc fee + tax & licensing" — matching the website and stating the doc fee explicitly.
- The bilingual inventory site is advertising too and follows all of the above; it is positioned as the user's personal page, names the dealership and Dealer #, and does not pass itself off as the dealership website.
- This section is not legal advice.

## 11. Risks and mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Hillz redesign | No data, or false "all sold" | Sanity checks; alert Lei only |
| Codex quota shared with the user's own ChatGPT use | Occasional generation failure | One call per day; template fallback |
| Codex login expires | Generation fails | Alert states the cause; Lei re-logs in |
| LLM invents facts | False advertising | Facts from code; lead-in filter; user glances at detail page before posting |
| Website data-entry errors | Post doesn't match the car | Dealership's responsibility; include detail and Carfax links; (optional) cross-check year/make via VIN decoding |
| Email lands in spam | User misses it | Mark first email "not spam"; add sender to contacts |
| VM down | No email that day | User tells Lei; add external heartbeat monitoring later |
| Site goes stale (a daily run fails) | Sold cars still listed | "Updated <date>" banner at the top; alert Lei if not updated for 2 days |
| Dealership objects to photo use or a personal page | Site must change or come down | Mention it to the manager before launch; name the dealership clearly; never imitate its website |

## 12. Alternatives rejected

| Alternative | Why rejected |
| --- | --- |
| OpenAI API | Extra cost; Codex CLI works on the ChatGPT account |
| Playwright for all scraping | Data is already server-rendered |
| LLM writes the whole post | Exactly what failed for the dealership before |
| Bot posts and answers DMs | Ban risk on the user's personal accounts; removes the human check |
| Telegram bot or web dashboard | Another thing for the user to learn; email needs no learning (the M3.5 site is for customers; the user never operates it) |
| Publish Google Sheet as CSV | Exposes customer phone numbers publicly |

## 13. Open questions

- [ ] The user's receiving email address and phone mail app
- [ ] Whether to also post to WeChat Moments (would need a shorter format)
- [ ] Whether the call-handling colleague agrees to list their number, and how commission is split on deals that come in by phone (agree up front)
- [ ] Whether the manager is fine with a personal inventory page using the dealership's photos
- [ ] Site title and whether to buy a custom domain later

## 14. Review focus

Claude Code, please concentrate on the following and point out problems or better approaches:

1. **Diff and sold detection**: any missing cases (delisted then relisted, `id` changes, same car with a new stock #)?
2. **Does "facts only from code" really hold?** In 7.2–7.4, is there any path by which LLM output could carry a fact? Is the lead-in filter sufficient, and will it over-reject?
3. **Codex invocation**: flags for unattended `codex exec`, read-only sandbox, timeout, reliability of JSON output — is there a sturdier approach?
4. **Failure modes**: at each step, what do the user and Lei each see on failure? Can any failure send the user wrong content?
5. **Scraping politeness and robustness**: request rate, retries, redesign detection.
6. **Secrets and data**: storage of the ChatGPT credentials, Gmail app password, and (Phase 2) customer phone numbers.
7. **Milestone split and estimates**: is M0–M3 tonight realistic, and is the dependency order right?
8. **Unverified items in section 5**: the fastest way to check each one.
9. **Bilingual inventory site (7.7)**: are the fields the category rules need (seats, fuel type, body type) available in the data; same repo as the main program or separate; GitHub Pages deployment (direct push or Actions).
