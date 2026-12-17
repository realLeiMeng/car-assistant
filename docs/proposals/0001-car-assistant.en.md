# Proposal 0001: car-assistant — a daily helper for a used-car salesperson

- Status: Draft v7, incorporating six rounds of Claude Code review (see section 15)
- Author: Lei
- Date: 2026-12-16
- Repo: realLeiMeng/car-assistant
- Chinese version: `0001-car-assistant.zh.md`

## 1. Summary

A Python tool runs every morning at 07:00. It scrapes the dealership's website inventory, diffs it against the previous run, and generates bilingual (Chinese/English) listing posts and canned replies. It sends everything in one email to a used-car salesperson (the "user"). All the user does is read the email, copy, and post.

Phase 1 covers only the inventory → posts → email pipeline. **The copy-ready post contains no LLM text**: code fills in the facts, and lead-in sentences rotate through a human-reviewed library. Codex separately writes a labelled "AI reference draft" shown below the official post, for the user to draw on (7.5). The bilingual inventory site (7.9) is **deferred as a TODO**: the user doesn't need it for now, and the design stays in this document. A customer follow-up sheet comes in Phase 2. Monitoring public "wanted" posts is out of scope for now.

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
| Compliance enforced in code | Before sending, check that each post's required fields are present and non-empty, plus Dealer # and stock # or VIN; priced cars must have a price line, price-on-request cars get none. A car missing a required field is left out of the email. |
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
- [ ] Exact keys for the other detail fields (colour, transmission, drivetrain, seats, fuel type, title status) in `data` / `data2`, and the actual fuel-type values (how Hillz spells plug-in hybrid; `Plug-in Hybrid` in `claims.yaml` is a guess).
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
  → write this run's observations (prices, last-seen, etc.)
  → send daily email to the user → on success, commit the "reported to user" state and the "sent for date X" record in one transaction
  → (TODO, deferred) build and deploy the bilingual site (independent of the email)
  → ping the external heartbeat when the email succeeds (both email and site, once the site is enabled)
any failure → alert email to Lei only; missed heartbeat → the heartbeat service notifies Lei separately
```

| Component | Choice | Why |
| --- | --- | --- |
| Language | Python 3.11+ | Mature libraries for scraping, email and images |
| Scraping | httpx + parse `__NEXT_DATA__` | Data is server-rendered; Playwright only as a fallback |
| Storage | Single-file SQLite | Vehicles (by VIN), price history, run log, send log |
| Copy | Jinja2 (StrictUndefined) + empty-value checks in compliance.py + human-reviewed sentence library and mapping table | No LLM text in official posts; StrictUndefined catches missing keys only, so compliance.py catches null and empty strings — never "None" or a blank line |
| Email | smtplib + app password on a dedicated Gmail | Free; renders well in mobile mail apps |
| Images | Pillow, long edge 1280px, ≤ 9 per new vehicle, ≤ 17MB total attachments | Gmail's 25MB limit applies after base64 encoding, which adds ~33% |
| Site | Cloudflare Pages (direct upload via `wrangler pages deploy`) | GitHub Pages disallows sites aimed mainly at commercial transactions; direct upload also keeps phone numbers out of public git history |
| Heartbeat | External service such as healthchecks.io (free tier) | If the VM or Gmail is down, alert emails can't go out either; need a channel that doesn't depend on them |
| Runtime | Ubuntu VM on ESXi, dedicated Unix user, systemd timer | Ubuntu's default cron generally ignores `CRON_TZ` |

## 7. Detailed design

### 7.1 Vehicle identity and diff rules

- **Vehicles are matched on VIN or listing `id`, whichever matches**: a car that is relisted, gets a new `id` or stock #, has its VIN added later, or has a VIN typo fixed stays one car, not "sold + new". If the VIN and `id` point to different cars, alert Lei to decide.
- **New**: matches no known VIN or `id`.
- **Back in stock**: a car previously marked sold **or delisted** reappears in the listing — labelled "back in stock", not "new", so she reposts it. A delisted car may have been under repair, moved to another lot, or held for a deal that fell through.
- **Price drop**: compared with **the price last reported to the user**; only drops ≥ $100 are reported (configurable). Increases are recorded but not reported.
- **Price added**: price goes from empty/0 to a real number — labelled "now priced", not a drop.
- **Price on request**: `sell_price` empty or 0 — excluded from price-drop logic; no price in the post.
- **"2 consecutive runs" means distinct days**: two observations count as two only if at least 20 hours apart (configurable). A same-day rerun (Lei retrying after an SMTP failure, or a `Persistent=true` catch-up followed by a manual run) counts once; otherwise a car missing for a few hours would be reported sold. Every "2 consecutive" rule below uses this.
- **Delisted vs sold**:
    - **Delisted**: absent from the listing on 2 consecutive normal runs (distinct days). Absent once → `missing`, not reported; **absent once and then back is not reported either**.
    - **Sold**: delisted **and** backed by positive evidence — listed on `/cars/sold`, or explicitly marked sold in the detail data. A 404 or error page is **not evidence**, since a site redesign or routing change would make every car's detail page fail.
    - In the email both go in one section, "Delisted on the website — please delete posts": cars with evidence are labelled "Sold", the rest "Delisted". For the user the action is the same — stop promoting the car; the distinction just avoids calling a car sold without evidence.
    - **Control check**: before verifying sales, fetch the detail pages of 2–3 cars still listed. If those fail too, the verification step itself is broken: stop and alert Lei.
- **On both the listing and the sold page**: the listing wins (still for sale), and Lei gets an alert to check by hand.
- **Posts and the site show only the current price** — never "was $X, now $Y", since a comparison is itself a price claim. The old → new change appears only in the email to the user, for her reference.
- **First run** uses `--bootstrap` to build a baseline only. All cars share one first-seen date, so "longest in stock" and "newest first" break ties by original listing order, then `id`.

### 7.2 Order of writes

- **Two levels of checks**:
    - **Page-level abnormal** (the whole run is void): 0 in-stock cars, or required page keys such as `vehiclesData2` missing.
    - **Car-level gaps** (that car only): a car missing a VIN, price or other field is just left out of that day's posts; the run continues. A missing VIN falls back to `id`; an empty price means price on request.
- **A sudden drop is accepted only manually**: fewer than 10 in-stock cars, or more than 30% below the last normal run, is suspicious (thresholds configurable). Persistent scraping faults (Hillz starts paginating, the default filter changes to "featured" only, a CDN serves a stale partial page) are exactly the ones that repeat, so automatic acceptance would easily let one through. There is no automatic acceptance:
    - **New cars and price drops still go to the user**: a partial page can't create fake new cars or fake price drops — those are still real cars with real prices.
    - **The delisted section is held back**: cars not seen this run stay missing, don't count toward "2 consecutive", and aren't reported as delisted.
    - **Lei is alerted** and accepts with `--accept-snapshot` once satisfied; after that, vanished cars go through the sold verification above.
    - A mass sale or transfer happens maybe once or twice a year, so one manual step is cheap.
- **Observations and "reported" state are stored separately**:
    - Observations (each car's price, last-seen time, missing flag): **written on every normal run**.
    - "Reported to the user" state (which new cars, drops and sales she has been told about): **committed only after a successful send**, in the same database transaction as the "sent for date X" record.
- **A page-level abnormal run** (0 cars or required keys missing) writes neither and doesn't count toward "2 consecutive"; **the user gets no email that day**, only Lei is alerted (once the site is enabled, it also keeps yesterday's site rather than deploying). A sudden drop is not in this class; see the previous item.
- **"Delisted — please delete posts" lists only cars that were reported to her**: a car that never made it into an email (e.g. left out for a missing field) and then sells doesn't appear, so she isn't sent hunting for a post she never made.
- **The daily-pick rotation position** is reported state too and is committed in the same transaction as the send log.
- **SMTP failure**: observations are written but the reported state isn't, so tomorrow's email still reports today's new cars.
- **Crash after sending, before committing**: since both are in one transaction, a rerun treats the email as unsent and may send it again; rare and acceptable.
- **Same-day rerun**: if "sent for date X" exists, no email is sent. `flock` only prevents concurrent runs, not reruns. `--force-send` lets Lei resend the same day after fixing something like the mapping table.
- **Site deploy and email are independent**: if the email fails, the site still updates and sold cars still come off. The heartbeat is pinged only when both succeed.

### 7.3 Post structure

Each post = **title + lead-in + fact block + compliance footer + hashtags**, all generated by code.

- **Category priority**: a car may fall into several categories (a Tesla is both Electric and Luxury). For lead-ins and hashtags, take the first by priority: Electric > Luxury > Family > Commuter > General (configurable). On the site it can still appear on several category pages.
- **Title formula**: Chinese "area + year/model + selling-point words + price band" (price band from the fee-inclusive total); English "Year Make Model Trim · mileage". Selling-point words come only from the suffix of the dealership's own vehicle title (e.g. "| No Accidents", "|DUAL MOTOR"), mapped to Chinese via the mapping table and kept in English if unmapped. Motor One's description body is boilerplate, so no selling points are extracted from it.
- **Lead-in**: Chinese and English sentences per audience group (commuter, family, electric, luxury, general) in `templates/leadins.yaml`. **5–6 per group is enough to start**; a starter draft is in `docs/drafts/leadins.yaml` for Lei to review and copy over. The library grows over time: good lines from AI reference drafts (7.5) that carry no highlighted claims are added after Lei reviews them. Code rotates within the group and avoids repeating the same line for the same car back-to-back; with a small library, repeats are fine. Sentences make no claims about condition, features or capability (not "fuel-efficient", "spacious", "well maintained", "a practical pick", "great in snow") and **state no quantities or specs** — only use cases and audiences, e.g. "great for the daily commute". The character 一 in everyday phrases such as 一家人 ("the whole family"), 第一台车 ("first car") or 第一次 ("first time") is not a quantity. A test scans `leadins.yaml` against the 7.5 claim list and fails if the library contains a claim. The allow-list removes only the idiom's own text before scanning — **it never skips the whole line**, or a 一台 in a line would hide anything else in it.
- **Fact block**: year/model, mileage, colour, transmission, drivetrain, title status, detail-page and Carfax links. Chinese via the mapping table; unmapped values stay in English. **Title statuses such as Rebuilt or Salvage are always shown in the original English with a Chinese explanation; the table is reviewed by Lei, since a mistranslation would be a material misstatement.**
- **Required and optional fields**:
    - Required: year, make, model, mileage, stock # or VIN; plus price for priced cars. If any is missing (null and empty string included), the car is left out of the email and Lei is alerted.
    - Optional: exterior and interior colour, transmission, drivetrain, Carfax link, etc. When empty, the whole line is omitted — never a blank line or "None".
    - **Placeholder values count as empty**: odometer 0, model year 0, or a price under $500 or over $500,000 (configurable).
    - **Title status is special**: omitted when empty; whenever it has a value it must be shown, with Rebuilt, Salvage etc. verbatim plus a Chinese explanation.
    - **Title-status conflict check**: because an empty title status shows nothing, a rebuilt car with the field blank would look clean. If the title, suffix or description contains `\brebuilt\b|\bsalvage\b|\bflood|\blien\b|out of province` while title status is empty or "Clean", the car is left out and Lei is alerted. **Strip the boilerplate shared by every car's description before scanning**: dealership boilerplate often says something like "free Carfax and lien search", which would otherwise match lien on every car and leave them all out. Method:
        - Split each description into lines; a line that appears in at least 80% of in-stock cars' descriptions is boilerplate.
        - Compare whole lines: a line mixing boilerplate with car-specific words like "Rebuilt" is not boilerplate and is still scanned.
        - Only do this with at least 10 in-stock cars; below that the 80% test isn't reliable.
        - Store the boilerplate set and alert Lei when it changes, which means the dealership edited its template.
        - The trailing `Dealer #: 41711 | Doc Fee: $699` drops out as boilerplate automatically.
    - **Prior use (rental, taxi, police) and out-of-province fields**, if the data has them, work like title status: shown whenever they have a value. BC's ad rules on these haven't been checked; the user should ask her manager.
    - StrictUndefined catches missing keys only, not null or empty strings, so the empty-value checks live in compliance.py.
- **The mapping table reports new values**: when a field value isn't in the table, the post keeps the English and Lei is alerted to add it.
- **Title-suffix parsing**: Hillz titles are inconsistent ("|DUAL MOTOR", "| No Accidents"), so suffix parsing is one shared function; "no accidents" matches `no\s*accidents?|accident[\s-]*free`, used by both the official post and the AI draft.
- **"No Accidents" rule (dealership requirement)**: cars with no accidents say "No Accidents"; cars with accidents say nothing about accidents. Write it **only when the dealership data explicitly marks it** (currently the title suffix). **Never infer "no accidents" from the absence of accident information.** When in doubt, leave it out.
- **Compliance footer**: price line (see 7.4), stock #, VIN, dealership name, Dealer #, address.
- **Contact details by platform, always steering to text** (the user's spoken English is not fluent; a fluent colleague helps once customers come in): Marketplace and Kijiji versions list "Text/WhatsApp: <user's phone> · Call: <colleague name> <colleague phone>"; the Xiaohongshu version omits phone, WeChat and QR codes (Xiaohongshu treats these as off-platform solicitation) and says "DM for details". Wording lives in config `contact_cta`.
- **Hashtags** (Xiaohongshu only): all from the whitelist in `templates/hashtags.yaml`, chosen by area and category. **Tags derived from data are allowed**: #七座 (7-seater) when seats ≥ 7, #电车 (EV) when fuel is Electric, #无事故 (no accidents) only when the title suffix explicitly says No Accidents. Condition tags the data can't back, such as #低里程 (low mileage) or #一手车 (one owner), stay off the whitelist.
- **Marketplace / Kijiji field checklist**: list the structured fields to fill in so the user can follow it.

### 7.4 Price line

- **Default (`price_style: all_in`)**: `$47,694 (incl. $699 doc fee) + tax & licensing`; Chinese `$47,694（含 $699 doc fee）+ 税和牌照费`. That is, the website price plus the doc fee as one total, stating that it includes the fee.
- Why: VSA's April 2026 bulletin says the advertised price must be the total price and **any additional fees must be included in the advertised price** ([VSA Industry Bulletin, 2026-04-21](https://vsabc.ca/salespeople/salesperson-resources/bulletins-alerts/vsa-industry-bulletin-april-21-2026/)). VSA's consumer self-help pages do list "price plus a document fee" as an acceptable form ([VSA My Self-Help: Dealer fees must show up in the total price](https://www.myselfhelp.vsabc.ca/sites/default/files/2022-09/42_Support%2042_Dealer%20fees%20must%20show%20up%20in%20the%20total%20price%20of%20the%20vehicle.pdf)), but following the newer, stricter bulletin is safer. Matching the dealership's website is no defence, since the website may not comply either.
- `price_style: plus_fees` ("$46,995 + $699 doc fee + tax & licensing") stays available as a config option. **The user should confirm which form with her manager once.**
- **Read the doc fee from the detail-page description** and alert Lei if it differs from config, so posts don't show a stale fee after a change.
- **Every price shown uses the fee-inclusive total**: the Chinese title's price band, the "still available?" reply, site cards and vehicle pages, and category thresholds. A $9,999 car totals $10,698 and is not "Under $10k".
- **Price-on-request cars**: no price line. VSA's total-price rule applies only when a price is shown.
- **Cash vs finance price**: if the dealership's cash and finance prices differ, ads must show the higher one, or both. M1 must check whether `sell_price` is a discounted finance price (some Hillz dealers show one).
- **EV rebates**: never subtract government rebates from the price on Electric pages. If a rebate is mentioned, show it on a separate line ("You may qualify for…") without changing the total.
- **The doc-fee pattern is per-dealer config**: Motor One writes `Doc Fee: $699`, Newmate writes `documentation fee`; the regex lives in config and changes with the dealership.

### 7.5 Codex: AI reference draft (M2.5, optional)

v1 had Codex write the official post's lead-ins and hashtags. The review showed Codex text can still carry condition claims ("fuel-efficient", "one owner", "#七座") and Chinese numerals slip past digit filters. So in v2 the official post uses no Codex at all.

But a human publishes every post, so Codex copy is useful as a **reference** that makes posts livelier and more varied:

- **Chinese only**: the AI draft is produced in Chinese only, the language the user can judge best; English posts use only the code-generated official version.
- **Reference, never default**: for each car the email shows the code-generated official post first, then a separate "AI reference draft" in a differently shaded box headed "Written by AI, for reference only, may contain errors — check against the facts above before posting".
- **Compliance stays with code**: the AI draft is only one Chinese body paragraph plus a few hashtag suggestions. Price line, Dealer #, stock #, VIN and contact details are still appended by code, so even if the user uses the AI paragraph wholesale, no compliance item is missing.
- **Code highlights suspicious claims instead of silently deleting them**: scan the draft for numerals (Chinese numerals included), years, colours, condition and feature words (e.g. 无事故, 一手, 省油, 低里程, 空间大, 车况好, 四驱, 七座, no accidents, one owner, low mileage, fuel-efficient, AWD). Anything not backed by the car's structured data is highlighted, with a note: "highlighted claims are not on the dealership website — delete or verify". Suggested hashtags are checked the same way; any outside the whitelist are marked "use your judgement".
- **Claim list** lives in `templates/claims.yaml` (starter draft in `docs/drafts/claims.yaml`) and keeps growing. It covers condition and history (准新车 "almost new", 车况完美 "perfect condition", 保养记录齐全 "full service records", 女车主 "female owner", 很少开 "barely driven", 本地车 "local car", 无锈 "no rust", 无烟 "non-smoker", pets, dealer-serviced, certified, 九成新 "90% new", garage kept, ...); EV and Tesla (range, battery health, fast charging, FSD, Autopilot, self-driving); features (panoramic roof, leather, heated seats, backup camera, CarPlay, winter tires); commitments and freebies (送 "comes with", 包上牌 "registration included", warranty, free); finance and price talk (down payment, monthly payment, interest rate, zero down, special price, 捡漏 "steal", lowest price anywhere, price cut); and superlatives (最 "most", 第一 "number one", 顶级 "top-tier", 唯一 "only", 仅此一台 "just this one" — Xiaohongshu throttles absolute terms).
- **Entries are `{pattern, field, allowed_values}`**: e.g. 四驱 (4WD) is backed only when drivetrain is AWD or 4WD. "Backed by data" becomes a lookup, and **unbacked is the default** (highlighted). 第一 needs exceptions for 第一次 / 第一台车.
- **Codex lists its own claims**: besides the copy, the output must include `claims: [{text, field}]` mapping each claim to a data field; code checks each against the data. Not fully reliable, but cheap, and it complements the highlighting.
- **The "no accidents" red line is by topic, not phrasing**: phrasings can never be listed in full (零事故, 没出过险, 非事故车, 原版原漆, 无泡水, accident-free, clean history, clean Carfax…). So unless the dealership data explicitly marks no accidents, the whole draft is suppressed whenever it **touches the topic at all**. Even when the dealership marks No Accidents, only "no accidents" wording itself is unlocked; other accident-topic claims such as 原版原漆 ("original paint") or "zero ICBC claims" are still highlighted (though the draft isn't suppressed), since no accidents ≠ never repainted ≠ no claims. The topic is matched by `事故|碰撞|撞|剐|蹭|刮|出险|理赔|ICBC|泡水|淹|火烧|翻车|漆|钣金|车史|记录|报告|干净|accident|collision|damage|carfax|history|clean|claim|rebuilt|salvage`. This will suppress many drafts; drafts are optional, so that's acceptable, but track the suppression rate and tune if it gets too high.
- **Normalize before scanning**: apply NFKC (full-width digits and letters such as ２０２２ become half-width), then OpenCC traditional → simplified, then lowercase. Codex may write 出險 or 火燒 in traditional characters, which simplified patterns would miss.
- **The colour pattern is generated from the mapping table**: the zh colour values in `templates/mapping.yaml` plus the generic "…色" rule. Chinese colour names often end in the colour character (珍珠白 "pearl white", 宝石蓝 "sapphire blue", 午夜黑 "midnight black", 香槟 "champagne"), which a "…色"-only rule misses. Any colour name the tool can write is then one the scanner recognises, and a new colour is added in one place.
- **Compile every pattern with `re.ASCII`**: by default Python treats Chinese characters as word characters, so `\bawd\b` finds no boundary in "这台awd的suv" and matches nothing. Codex's Chinese drafts mix in English words, so without `re.ASCII` every English entry in the claim list silently fails. `re.ASCII` stops `\d` matching full-width digits, which is why the NFKC step is required.
- **Structured input only**: make, model, year, mileage, colour, transmission, drivetrain, fuel, seats, category and the dealership's title suffix — **never the website's description text**, to avoid prompt injection.
- **Invocation** (flags confirmed present in codex-cli 0.178.0): `codex exec --ephemeral --skip-git-repo-check --ignore-user-config --ignore-rules -s read-only -C <empty temp dir> --output-schema schema.json -o out.json - < prompt.txt`. One batched call per day; Python re-validates the output per car and simply omits a car's draft if its entry is bad.
- **Isolation**: Codex runs as a separate Unix user, invoked through a narrow sudoers rule; confirm the main user's home directory is mode 750 so Codex can't read `.env` or project data; pin the model with `-m`; on a 10-minute timeout the whole process group is killed.
- **Failure never blocks the email**: on timeout, exhausted quota or expired login, the email goes out without AI drafts and Lei is alerted.
- **Account**: `~/.codex/auth.json` is full access to the user's ChatGPT account; keeping it on Lei's VM needs her agreement. The OpenAI terms question is in section 13.
- **Schedule**: after M2, as M2.5, so it doesn't affect tonight's M0–M2 path.

### 7.6 Canned replies

Each vehicle gets 4 replies, templated by code:

| Customer asks | Reply covers |
| --- | --- |
| Is it still available? | Year/model, mileage, price line, invitation to test drive, address |
| Can you go lower? | Polite, no specific price commitment, invite them in to talk |
| Can I finance? | Link to the dealership's finance application; no rates or payments, no approval promises |
| Do you have the Carfax? | Carfax link |

**Reply for a car that's gone**: for a customer who arrives from an old post asking about a delisted car. Delisted cars get "this car is no longer available"; "it's been sold" only with evidence. The reply also suggests 2–3 in-stock cars of the same category and similar price, with their posts. While the site is deferred, this is the main way to keep customers who arrive from old posts.

**Replies that depend on optional fields need a fallback version**: for a car without a Carfax link, "Do you have the Carfax?" becomes "Happy to show you the report in person, or let me check for you" — never a blank link. The same goes for any template that uses optional fields.

Every reply comes in Chinese and English, and **each English reply shows its Chinese meaning underneath in small grey text** (for the user only, not to be copied). Lei writes and reviews the English templates once, in `templates/replies.yaml`. The end of the email adds general replies: hours, address, booking a test drive, trade-ins, plus one line for moving a phone call to text (e.g. "Thanks for calling! Can I text you the details and photos right now?").

### 7.7 Daily email

- Subject: `【今日车源 12/17】新到 3 台 · 降价 1 台 · 下架 2 台（其中已售 1 台）` ("Today's stock 12/17: 3 new · 1 price drop · 2 delisted (1 sold)"). The subject must never count a car without evidence as sold.
- Opens with a posting schedule: 1–2 vehicles per slot; prepare Xiaohongshu posts during work hours and use the creator platform's scheduled publishing for 12:00 and 20:00; post to Marketplace and Kijiji directly during work hours.
- Body order: new → back in stock → price drops (the email shows her old → new; posts show only the new price) → 3 daily picks (rotating through the longest-in-stock vehicles) → delisted, please delete posts (labelled "Sold" or "Delisted") → (Phase 2) customers to contact today.
- Posts and replies sit in `white-space: pre-wrap` blocks so long-press copy keeps line breaks; font ≥ 16px.
- Photos as attachments, named `<stock#>_<n>.jpg`. New and price-drop vehicles get the first 9 (a Xiaohongshu 3×3 grid); daily picks get the first 3; long edge 1280px. **Total attachments ≤ 17MB** (~23MB after base64, under Gmail's 25MB); overflow vehicles get only the cover photo, with a note that the rest follow tomorrow.
- **Photo cache keyed by VIN (or `id`) plus a hash of the image URL**, not stock #, so a renumbered car never gets the wrong photos.
- **Re-fetch every in-stock car's detail page daily** (~50 requests at 1–2 s apart, about a minute) rather than trusting a cache. If the dealership removes "| No Accidents" from a title, the next day's post follows.
- `--dry-run` writes `data/preview.html`, sends nothing, and commits no diff.

### 7.8 Reply-assistant GPT (no code)

For messages the canned replies don't cover, a custom GPT on the user's ChatGPT subscription first explains in Chinese what the customer is asking, then drafts a reply in the customer's language (English drafts include the Chinese meaning). It can also turn the user's Chinese into polished English. Hard rules: vehicle facts only from the email block the user pastes in; if a customer asks about accidents and the block doesn't say "No Accidents", reply only "happy to show you the Carfax report" or "let me confirm" — never "no"; if unknown, "let me confirm that for you"; no commitments on price, rates or condition; hand complaints to the manager. Web browsing is off.

**This is the only place in the design where an LLM writes freely and no code can enforce the rules — the closest thing to the dealership's earlier AI failure.** The rules live only in the GPT's instructions. The user must read every draft before sending and should prefer canned replies (see section 11).

### 7.9 Bilingual inventory site (TODO, deferred)

> **Status**: the user doesn't need it for now, so this section is not in the current milestones. The design is kept for later; before enabling it, revisit the site-related items in section 13.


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
- Vehicle page: photos (original hillzcdn.ca URLs), fact block, price line (fee-inclusive total), Carfax link, contact details. Electric pages never subtract rebates from the price.
- **Sold vehicles keep their page**: marked "Sold", with 3 in-stock vehicles of the same category and similar price recommended below. hillzcdn photos likely disappear once a car sells, so **the tool keeps its own cover thumbnail for every car** for use on sold pages. Sold pages are removed after 30 days (configurable).

**Same rules as the posts** (same code): facts only from code; price line per 7.4; Dealer #, stock # and VIN shown; "No Accidents" only where explicitly marked; contact per `contact_cta`.

**Where links go**: Marketplace and Kijiji posts and canned replies include the vehicle-page link. Xiaohongshu posts carry no external links (counted as off-platform solicitation); send the link when the customer DMs.

**Deploy**: `wrangler pages deploy ./site --project-name <project> --branch main`, which needs Node on the VM. The Cloudflare API token is scoped to Pages Edit only and is stored with the account ID in `.env`, unreadable by the Codex user.

**Prune old deployments**: Cloudflare keeps every past deployment at its own preview URL. If a phone number changes later, the old number stays visible in past deployments, so delete old deployments periodically via the API.

**Choose the domain before posting links**: Marketplace and Kijiji posts stay up for weeks, and changing `base_url` later breaks every link already posted. Decide between `*.pages.dev` and a custom domain before links go into posts.

**Hosting**: **Cloudflare Pages via direct upload of the built files** (Netlify also works). Not GitHub Pages, for two reasons: GitHub doesn't allow Pages for sites aimed primarily at facilitating commercial transactions ([GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)), which a car-sales inventory page is; and a public repo would keep the user's and colleague's phone numbers in git history forever. A custom domain can be added later. The site holds no customer data.

## 8. Milestones

| Milestone | Scope | Acceptance |
| --- | --- | --- |
| M0 Environment (~30 min) | VM, dedicated Unix user, venv, dedicated Gmail (2FA on, app password), `.env` mode 600 | Test email arrives |
| M0.5 Data checks (~30 min) | Every open item in section 5, plus: is `sell_price` a discounted finance price? | Each item has an answer, written back into this proposal |
| M1 Scrape & diff core (~1.5–2 h) | robots.txt, parsing, VIN-or-id matching, SQLite, new / delisted / sold (positive evidence, with control check) / price drop, "2 consecutive" counted by distinct days, page-level abnormal runs, holding back the delisted section on a sudden drop until manual acceptance, observations separate from reported state, `--bootstrap`, `--accept-snapshot`, polite scraping (UA, ≥ 1 s spacing; backoff retry on 5xx and timeouts, no retry on 4xx) | Two runs → second shows 0 changes; delete a row → new; raise a price → price drop; simulated abnormal run writes nothing; simulated send failure → reported again next day; simulated sudden drop → new cars and price drops still sent, delisted section held back until `--accept-snapshot`; all detail pages returning 404 → nothing reported sold and Lei alerted; two same-day runs never mark a car sold |
| M1.5 Rare cases (~1 h) | Back in stock (including after delisting), now priced, listing vs sold-page conflict, VIN/id disagreement alert, absent-once-then-back stays silent | One test per case |
| M2 Details & posts (~2 h, after Lei prepares the mapping table, hashtag whitelist and `replies.yaml`) | Daily detail re-fetch, photo cache, mapping table (new-value alerts), sentence library (with test), hashtag whitelist, category priority, title formula, required/optional fields, placeholder values, empty-value checks, title-status conflict check, price line (totals everywhere), doc-fee check, canned replies (with fallbacks for missing fields) | Facts checked line by line on 3 real cars; set a required field to an empty string → car left out and Lei alerted; set an optional field to null → that line disappears cleanly; a car whose description says rebuilt but whose title status is empty is left out; a car without a Carfax link gets the fallback reply |
| M2.5 AI reference draft (~1–1.5 h, optional) | Codex call (model pinned with `-m`), separate Unix user and sudoers rule, structured input, Chinese only, NFKC + OpenCC normalization, `re.ASCII`, `claims.yaml` (`{pattern, field, allowed_values}`), suspicious-claim highlighting, Codex self-listed claims check, accident-topic red line, suppression-rate tracking, graceful failure | On 3 cars, every claim not on the website is highlighted; a draft mentioning "original paint" or "Carfax" is suppressed; Codex failure still sends the email; `tests/test_claims.py` covers the whole lead-in library plus known-good and known-bad sentences |
| M3 Daily email (~1 h) | Template, posting schedule, daily picks (rotation committed with the send), 17MB attachment cap, "sent for date" record, `--force-send`, sold list limited to reported cars | Renders in Gmail on iPhone and Android; pasting into Xiaohongshu keeps line breaks and emoji; user tries saving photos to her camera roll; same-day rerun sends no second email |
| ~~M3.5 Bilingual inventory site~~ (TODO, deferred; ~0.5–1 day when enabled; choose the domain first) | Home, category, vehicle and sold-with-recommendations pages (own cover thumbnails); deployed daily to Cloudflare Pages with wrangler, independent of the email; periodic pruning of old deployments | Chinese and English home and category pages open on a phone, and the toggle stays on the same page; facts and price line checked on 3 cars; a car marked sold shows "Sold", its cover image, and 3 similar cars; footer shows Motor One, Dealer # and address |
| M4 Scheduling & alerts (~1 h) | systemd timer (`OnCalendar=*-*-* 07:00 America/Vancouver`, `Persistent=true`), flock, exception alerts, external heartbeat, log rotation | Wrong domain → only Lei gets an alert; VM stopped for a day → heartbeat service notifies Lei; after 3 clean days, add the user as recipient |
| M5 Phase 2 | Google Sheets customer list (service-account access, key outside the repo, never "publish to web"), follow-up reminders, needs-to-inventory matching, 7-day renewal reminders | User adds a row on her phone; that customer appears in the next day's email |

**Tonight's target: M0, M0.5 data checks, and the M1 core.** M1.5's rare cases and M2 move later: M2 depends on detail-page keys not yet verified, and needs Lei to write the mapping table, hashtag whitelist and `replies.yaml` first — content and review work, not code.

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
  doc_fee_regex: "Doc Fee:\\s*\\$([\\d,]+)"   # per dealer; Newmate writes "documentation fee"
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
  min_hours_between_runs: 20   # minimum gap for two observations to count as "2 consecutive"
  control_check_cars: 3        # listed cars whose detail pages are spot-checked before verifying sales
fields:
  min_valid_price: 500
  max_valid_price: 500000
  title_conflict_regex: "\\brebuilt\\b|\\bsalvage\\b|\\bflood|\\blien\\b|out of province"   # strip shared boilerplate before scanning
  no_accident_suffix_regex: "no\\s*accidents?|accident[\\s-]*free"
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
  category_priority: [Electric, Luxury, Family SUVs & 7-Seaters, Under $10k, General]   # for lead-ins and tags
  categories:                  # prices always use the fee-inclusive total
    - {zh: "一万以下代步车", en: "Under $10k", max_total: 10000}
    - {zh: "家用 SUV 和七座", en: "Family SUVs & 7-Seaters", body_types: [SUV], min_seats: 7}
    - {zh: "电车", en: "Electric", fuel_types: [Electric]}
    - {zh: "豪华车", en: "Luxury", makes: [Mercedes Benz, BMW, Audi, Lexus, Porsche, Land Rover, Tesla], min_total: 50000}
heartbeat_url: "<healthchecks.io ping URL>"
codex:                         # M2.5
  model: "<pinned model name>"
  unix_user: codex
  timeout_s: 600
# .env also holds: GMAIL_APP_PASSWORD, CLOUDFLARE_API_TOKEN (Pages Edit only), CLOUDFLARE_ACCOUNT_ID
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
| AI reference draft contains a claim not on the website | Missed during review | Chinese only; suspicious claims auto-highlighted; Codex's self-listed claims checked; any accident-topic mention suppresses the draft; compliance appended by code |
| The user's own rewrites | Code can't check them | Text she rewrites and posts passes no code check — stated plainly: she is the last line of defence |
| Reply GPT invents information | Same failure the dealership had before | The only LLM path code can't enforce; rules in the GPT instructions; prefer canned replies; user reads every draft |
| Alerts share the email channel | If the VM or Gmail is down, no alert goes out | External heartbeat in M4 |
| hillzcdn photos removed after a sale | Broken images on sold pages | Keep an own cover thumbnail per car |
| Email lands in spam | User misses it | Mark first email "not spam"; add sender to contacts |
| Site goes stale | Sold cars still listed | "Updated <date>" banner; alert Lei after 2 days without an update; site deploy doesn't depend on the email |
| Domain changed later | Every link in existing posts breaks | Choose the domain before posting links |
| Past deployments keep old phone numbers | Old numbers stay visible | Periodically delete old deployments via the API |
| Dealership sells many cars at once | Delisted section held back | New cars and price drops still sent; Lei accepts with `--accept-snapshot` |
| Site redesign breaks every detail page | Every car wrongly reported sold | 404s and error pages aren't evidence; a failed control check stops verification and alerts Lei |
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
- [ ] (When the site is enabled) Whether the manager is fine with a personal inventory page using the dealership's photos
- [ ] (When the site is enabled) Site title and whether to buy a custom domain later
- [ ] Phase 2: whether the dealership has rules about salespeople keeping customer information personally
- [ ] Whether OpenAI's terms allow unattended Codex use on a personal ChatGPT subscription (settle before M2.5)
- [ ] (When the site is enabled) Site on `*.pages.dev` or a custom domain (decide before links go into posts)
- [ ] Does the dealership have an internal inventory system (reachable only on its network)? If so, does it hold data the website lacks (e.g. sold status), and may salespeople export it? This tool uses only the public website and never connects to internal systems without the dealership's explicit permission
- [ ] Must ads mention prior use (rental, taxi, police) or out-of-province history? (ask the manager)
- [ ] Is `sell_price` a cash price or a discounted finance price? (check in M0.5; if finance, ask the manager how to show it)

## 14. Review focus (round 6)

1. The revised `docs/drafts/claims.yaml` (colour, condition, new-energy entries).
2. Once M0.5 is done, adjust the field names in section 5 and 7.3 accordingly.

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

**Round 2 (Claude Code, 2026-12-17)** — adopted:

- A sudden drop is accepted after 2 agreeing runs, plus `--accept-snapshot`, so the tool can't freeze (7.2).
- Sanity checks split into page-level and car-level: a car missing a field is just left out (7.2).
- Observations written on every normal run; reported state and send log committed in one transaction after a successful send; site deploy independent of the email; heartbeat only when both succeed (6, 7.2).
- Vehicles matched on VIN or id with an alert on conflict; absent-once-then-back stays silent; posts show only the current price (7.1).
- Price-on-request cars get no price line instead of being dropped (4, 7.4).
- Required vs optional fields; empty-value checks in compliance.py since StrictUndefined misses null and empty strings; mapping table alerts on new values (7.3).
- Library rule changed to "no quantities or specs" with an idiom allow-list and a test; "a practical pick" and the Whistler line removed; category priority; data-backed tags like #七座 allowed (7.3, `docs/drafts/leadins.yaml`).
- All prices fee-inclusive; cash vs finance price and EV rebate rules; per-dealer doc-fee regex (7.4).
- AI drafts in Chinese only; accident-topic red line; extended claim list; Codex self-listed claims; `-m` model pin, sudoers, home dir 750; OpenAI terms moved to section 13; the user's own rewrites stated as unchecked (7.5, section 11).
- Cloudflare: wrangler deploy, Pages-Edit-only token, pruning old deployments, choosing the domain before posting links (7.9).
- Tonight's target reset to M0, M0.5 and the M1 core; rare cases moved to M1.5 (section 8).

**Round 3 (Claude Code, 2026-12-17)** — adopted:

- Bug fix: "2 consecutive runs" now means distinct days (observations at least 20 hours apart), so a same-day rerun no longer marks a briefly missing car as sold (7.1).
- Sudden-drop auto-acceptance restricted: same VIN set, never below 10 cars, page-size detection, per-car sold verification after acceptance; expected behaviour on the accepting day stated (7.2).
- No email on abnormal days; sold list only for reported cars; daily-pick rotation committed with the send; `--force-send` added (7.2).
- Placeholder values treated as empty; title-status conflict check; prior-use and out-of-province fields shown whenever present; fallback versions for replies that use optional fields (7.3, 7.6).
- "New" redefined as matching no known VIN or id (7.1).
- Accident-topic regex extended; OpenCC and lowercase normalization; suppression-rate tracking; `claims.yaml` restructured as `{pattern, field, allowed_values}` with a starter draft; allow-list strips only the idiom text (7.3, 7.5, `docs/drafts/claims.yaml`).
- 7.4 now cites the VSA consumer self-help page (the reviewer had not verified this claim; Claude checked it on the VSA page).

**Round 4 (Claude Code, 2026-12-17)** — adopted:

- Sudden drops accepted manually only: automatic acceptance removed (`accept_after_runs`, page-size counts, VIN-set comparison); on a drop, new cars and price drops still go out, only the delisted section waits for `--accept-snapshot` (7.2).
- "Sold" requires positive evidence (`/cars/sold` or detail data); 404s and error pages don't count; a control check runs first (7.1). Claude's addition: cars absent on two distinct days without evidence are labelled "Delisted" and still flagged for post deletion, so an unreliable sold page can't leave stale posts up forever.
- `claims.yaml` rewritten: numbers, years and colours added; a No Accidents mark unlocks only no-accidents wording; shared suffix function with a broader regex; false positives fixed (电动, 雪地, range, deal, 最, ...); `\b` on English patterns; new families (trim level, performance, safety, reliability, recent service, financing approval, local price slang, urgency, superlatives); one matcher schema (`values` / `regex` / `min`); exceptions blanked with same-length filler so highlight positions stay correct (7.5, `docs/drafts/claims.yaml`).
- Title-status conflict scan strips shared description boilerplate first; `lien` gets word boundaries (7.3).

**Round 5 (Claude Code, 2026-12-17, with a prototype test)** — adopted:

- "Back in stock" also covers delisted cars; email subject now "N delisted (M sold)"; new reply for a car that's gone, suggesting similar in-stock cars (7.1, 7.6, 7.7).
- Bug fix: Python treats Chinese characters as word characters, so `\b` fails in mixed text; all patterns now compile with `re.ASCII`, with NFKC normalization before OpenCC for full-width digits (7.5). Reproduced and confirmed by Claude.
- `claims.yaml`: colours now require a following 色 or 车, fixing false hits on 银行 / 明白 / 网红 / 现金 / 蓝牙; 车况 on its own is a hit, plus 成色, 如新, 原厂, 原装, 改装; EV adds 新能源, hybrid adds 插混, PHEV, plug-in; the useless year entry removed; exceptions for 面包车, 下一任车主, 新车主.
- Method for detecting description boilerplate: by line, 80% threshold, at least 10 cars, alert on change (7.3).

**Round 6 (Claude Code, 2026-12-17, prototype rerun)** — adopted:

- Round 5's claim-list fixes confirmed by the prototype.
- Colour pattern now generated from the mapping table's zh colour values, covering names that end in the colour character such as 珍珠白 / 宝石蓝 (7.5; `claims.yaml` lists common names in the meantime).
- Actual fuel-type values added to the M0.5 checks; the ev entry's now-useless exceptions removed.
- The prototype becomes `tests/test_claims.py` at M2.5.

**Decision, 2026-12-17**: the bilingual inventory site (7.9, M3.5) is deferred as a TODO; the user doesn't need it for now.
