# 提案 0001：car-assistant 二手车销售每日助手

- 状态：草案，待评审
- 作者：Lei
- 日期：2026-12-16
- 仓库：realLeiMeng/car-assistant
- 英文版：`0001-car-assistant.en.md`

## 1. 摘要

做一个每天早上 7 点自动运行的 Python 工具：抓取车行官网库存，和昨天比对，生成中英双语的车辆帖子和标准回复，以一封邮件发给一位二手车销售（下称"使用者"）。使用者只需读邮件、复制、发帖。

第一期只做库存 → 帖子 → 邮件这条链路。客户跟进表放第二期，求购帖监控暂不做。

## 2. 背景与动机

- 使用者刚入职 Motor One Auto Sales（Richmond, BC）做二手车销售，技术小白，英文不算流利。
- 车行没有 CRM，用 Excel 跟踪客户；销售可以用个人账号在小红书、Facebook Marketplace、Kijiji 发帖。
- 车行以前用 AI 写过帖子，AI 编造配置和车况，客户到店发现对不上。**本方案的首要约束就是杜绝这一点。**
- 使用者有 ChatGPT 订阅；Codex CLI 可以用 ChatGPT 账号登录，不另付 API 费用。

## 3. 目标与非目标

### 目标

1. 使用者每天只做两件事：读一封邮件；（第二期起）在 Google Sheets 记客户。
2. 帖子里的每一个事实都和车行官网一致。
3. 零 API 费用。
4. 出错时告警给维护者（Lei），绝不给使用者发误导性内容。
5. 换一家 Hillz 平台车行只改配置。

### 非目标

- **不自动发帖、不自动回复私信。** 平台都没有给个人开放的发帖接口，自动化只能靠模拟浏览器，封号风险落在使用者的个人账号上；并且人工发帖前扫一眼，是拦截官网录入错误的最后一道关。
- 不批量抓取联系方式，不群发消息（加拿大 CASL 反垃圾信息法）。
- 不替代车行的 Excel。

## 4. 设计原则

| 原则 | 说明 |
| --- | --- |
| 事实只由代码生成 | 年份车型、里程、颜色、配置、车况、价格、库存号、VIN、DL# 全部从官网数据按模板拼接。LLM 只写一两句不含事实的引导语，并经过过滤。 |
| LLM 失败不影响发信 | Codex 超时、额度用完、输出非法时退回固定模板文案，邮件照发，同时告警。 |
| 复杂度在维护者这边 | 使用者不碰服务器、ChatGPT 或任何配置。 |
| 合规由代码把关 | 发信前校验每条帖子都有 DL#、库存号或 VIN、价格行，缺任何一项就不放进邮件。 |
| 宁可不发，不发错 | 抓取结果异常（0 台车、车数骤减）时只告警，不给使用者发"全部已售"。 |

## 5. 数据源（2026-12-16 在浏览器里实际看到的情况）

Motor One（motorone.ca）和 Newmate（newmateauto.com）都跑在 Hillz Dealer 平台上，前端是 Next.js。

**列表页** `https://<domain>/cars`

- 库存在 HTML 内嵌 `<script id="__NEXT_DATA__">` 的 `props.pageProps.vehiclesData2.data`，是全量数组：Motor One 51 台，Newmate 121 台。
- `vehiclesData` 只有当前页的 10 台，不用它。
- 字段示例（来自 Newmate，Motor One 字段相同）：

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

- `stock_NO` 按字符串处理：Motor One 带 M 前缀（如 M180241），Newmate 是纯数字且有前导零。

**详情页** `https://<domain>/cars/used/<year>-<make>-<model>-<id>`

- 页面上能看到：车身类型、外观和内饰颜色、排量、气缸数、变速箱、驱动方式、门数、座位数、Title Status、卖点描述、Carfax 链接。
- Motor One：Doc Fee $699，标价不含税和牌照费。
- Newmate：$799 documentation fee，DL#D50306。
- **图片（2026-12-16 已验证，Motor One 一台 2022 Tesla Model Y）**：详情页 `__NEXT_DATA__` 的 `props.pageProps` 有 `data`、`data2`、`similarData`。图片路径形如 `/motoroneautosales/2022-Tesla-ModelY-<uuid>.jpg`，带 `thumb-` 前缀的是缩略图；原图 URL = `https://hillzcdn.ca` + 去掉 `thumb-` 的路径。这台车约 12–13 张图。只取 `data` / `data2` 里的图片，`similarData` 是推荐的相似车辆，必须排除。
- **详情页 URL 的 slug 不规整**：实际看到 `/cars/used/2022-tesla-model%20y-664658` 和 `/cars/used/2024-Jeep-2024%20Jeep%20Wrangler%20Sahara-588477`，大小写和空格都不统一，不能按规则自己拼。
- **Motor One 车辆描述是车行统一的模板文字**（"经过多点检测、状态极佳"之类的营销话术），不是每台车的真实卖点。描述末尾写着 `Dealer #: 41711 | Doc Fee: $699`。
- **营业时间**：以网站为准，Mon–Sat 10:00–18:00，Sun 11:00–17:00。

**已售页** `https://<domain>/cars/sold`

**未验证，M1 第一步先确认：**

- [ ] 不跑 JS、直接 `curl` 列表页，能否拿到 `__NEXT_DATA__`（Next.js SSR 一般可以）。
- [x] 详情页的图片列表在 `__NEXT_DATA__` 里；CDN 前缀是 `https://hillzcdn.ca`（见上）。
- [ ] 详情页其余字段（颜色、变速箱、驱动等）在 `data` / `data2` 里的具体键名。
- [ ] 详情页 URL 怎么得到：slug 不规整，不能自己拼。先确认列表数据里有没有现成的 slug 或 URL 字段；没有的话，测试 `/cars/used/x-<id>` 这种随便写 slug、只给对 `id` 的地址能否打开。
- [ ] `/cars/sold` 的数据结构是否相同，能否按 `id` 匹配。

## 6. 架构

```
systemd timer 07:00 (America/Vancouver)
  → 抓列表页 → 和昨天比对 (SQLite) → 抓新车详情和照片
  → codex exec 写引导语 ──失败──→ 固定模板引导语
  → 代码拼事实块 + 合规校验
  → 发每日邮件给使用者
任何一步出错 / 缺合规字段 / 车数异常 → 告警邮件只发给 Lei
```

| 部件 | 选型 | 理由 |
| --- | --- | --- |
| 语言 | Python 3.11+ | 抓取、邮件、图片的库都现成 |
| 抓取 | httpx + 解析 `__NEXT_DATA__` | 数据在服务端渲染；Playwright 只作后备 |
| 存储 | SQLite 单文件 | 库存快照、价格历史、运行记录 |
| LLM | `codex exec`，使用者的 ChatGPT 账号 | 零 API 费用；每天 1 次批量调用 |
| 邮件 | smtplib + 专用 Gmail 应用专用密码；Jinja2 | 免费；手机邮件 App 显示正常 |
| 图片 | Pillow，长边 1280px，新车每台 ≤ 9 张，附件合计 ≤ 20MB | Gmail 单封上限 25MB；九宫格适配小红书 |
| 运行 | ESXi 上的 Ubuntu VM，systemd timer | Ubuntu 默认 cron 一般不支持 `CRON_TZ` |

## 7. 详细设计

### 7.1 diff 规则

- **新车**：`id` 首次出现。
- **降价**：价格比上次低；涨价只记录，不提醒。
- **已售**：连续 2 次运行都不在列表里，或出现在 `/cars/sold` 上。只消失 1 次的标记为 missing，不提醒。
- **价格待询**：`sell_price` 为空或为 0 时，不参与降价判断，帖子里不写价格。
- 首次运行用 `--bootstrap` 只建立基线。

### 7.2 帖子结构

每条帖子 = **标题（代码）+ 引导语（Codex）+ 事实块（代码）+ 合规尾部（代码）+ 话题标签**。

- **标题公式**：中文"地区 + 年份车型 + 卖点词 + 价位"；英文"年份 品牌 型号 配置 · 里程"。卖点词只能取自车行自己写的车辆标题后缀（如 "| No Accidents"、"|DUAL MOTOR"）；Motor One 的描述正文是统一模板话术，不从中提取卖点。
- **引导语**：每台车中英文各一两句，讲这台车适合什么人、什么场景。
- **事实块**：年份车型、里程、颜色、变速箱、驱动、Title Status、详情页和 Carfax 链接。
- **"No Accidents" 规则（车行要求）**：无事故的车写 "No Accidents / 无事故"，有事故的车不提事故。只有车行数据里**明确标注**无事故时（目前的来源是车行自己写的车名后缀，如 "| No Accidents"）才写；**不能因为数据里没提到事故就推断为无事故**，也绝不允许 Codex 写这类内容。拿不准时宁可不写。
- **合规尾部**：价格行（按配置的口径）、Stock #、VIN、车行名称、DL#、地址。
- **联系方式按平台区分，统一引导文字沟通**（使用者英文口语不流利，到店环节由英文流利的同事协助）：Marketplace 和 Kijiji 版结尾留两个号："Text/WhatsApp: <使用者电话> · Call: <同事名> <同事电话>"，发消息找使用者，打电话找英文流利的同事；小红书版不写电话、微信、二维码（小红书把这些算作引流违规），改为"私信咨询"。措辞放在配置 `contact_cta`。
- **话题标签**（仅小红书）：代码固定加上地区标签（如 #温哥华二手车 #温哥华买车 #列治文），Codex 再补 2–3 个。
- **Marketplace / Kijiji 字段清单**：列出要填的结构化字段，让使用者照着填。

### 7.3 Codex 调用约束

- 当天所有需要写帖子的车（新车、降价车、在库推荐）打包，**一次调用**，要求输出 JSON。
- 数据直接写进 prompt；不让 Codex 读写文件；sandbox 设为只读（输入里有官网文字）；外层加 10 分钟超时；具体参数以 `codex exec --help` 为准。
- Prompt 硬性规则：只用输入数据；不编造配置、车况、事故记录；不写价格、利率、月供。
- **输出过滤**：引导语里只要出现数字、年份、颜色或配置词（正则加关键词表），就丢弃整句，换成固定引导语。

### 7.4 标准回复

每台车附 4 条回复，由代码按模板生成，不用 Codex：

| 客户问 | 回复要点 |
| --- | --- |
| 还在吗 | 年份车型、里程、价格行、欢迎试驾、地址 |
| 能便宜吗 | 礼貌，不承诺具体价格，邀请到店谈 |
| 能贷款吗 | 给贷款申请链接；不写利率、月供，不承诺一定能批 |
| 有 Carfax 吗 | 给 Carfax 链接 |

每条回复都有中文和英文两版，**英文版下面用灰色小字附中文意思**（只给使用者看，不复制）。英文模板由 Lei 一次性写好、审过，放在 `templates/replies.yaml`。邮件末尾另附一组通用回复：营业时间、地址、预约试驾、置换，以及一句接到电话时把对话转成短信的话术（如 "Thanks for calling! Can I text you the details and photos right now?"）。

### 7.5 每日邮件

- 标题：`【今日车源 12/17】新到 3 台 · 降价 1 台 · 已售 2 台`。
- 开头给出发布节奏建议：每个时段发 1–2 台；小红书在上班时间准备好，用创作平台的定时发布设到 12:00 和 20:00；Marketplace 和 Kijiji 上班时间直接发。
- 正文顺序：今日新车 → 降价 → 每日 3 台在库推荐（从在库最久的车里轮流挑）→ 已售请删帖 →（第二期）今天该联系的客户。
- 帖子和回复放在 `white-space: pre-wrap` 的块里，长按复制不丢换行；字号 ≥ 16px。
- 照片作附件，文件名为 `<库存号>_<序号>.jpg`，使用者不用再去网站存图。新车和降价车附该车全部照片中的前 9 张（正好凑成小红书九宫格），在库推荐车附前 3 张；缩到长边 1280px（每张约 200KB）。附件合计超过 20MB 时，超出的车只附封面图，并在邮件里提示"其余照片明天补发"。
- `--dry-run` 只生成 `data/preview.html`，不发邮件。

### 7.6 回复助手 GPT（不写代码）

标准回复覆盖不了的留言，用使用者的 ChatGPT 订阅建一个自定义 GPT 处理：先用中文解释客户在问什么，再给出用客户语言写的回复草稿（英文草稿附中文意思）；也可以把使用者的中文翻成得体的英文。规则写死：车辆信息只用使用者贴进来的邮件信息块；客户问有没有事故而信息块里没写时，只回答"可以给您看 Carfax 报告"或"我帮您确认"，绝不回答"没有"；不知道就回"我帮您确认一下"；不承诺价格、利率、车况；投诉交给经理处理。网页搜索关闭。

## 8. 里程碑

| 里程碑 | 内容 | 验收 |
| --- | --- | --- |
| M0 环境（约 30 分钟） | VM、venv、Codex CLI 登录、专用 Gmail | `codex exec "回复 OK"` 有输出；测试邮件能收到 |
| M1 抓取与 diff（约 1–1.5 小时） | 解析、SQLite、diff、`--bootstrap`、礼貌抓取（UA、≥1 秒间隔、重试 3 次） | 连跑两次，第二次 0 变化；删一行显示新车；改高价格显示降价 |
| M2 详情与帖子（约 1.5 小时） | 详情、照片、标题公式、Codex 引导语、事实块、合规校验、标准回复、退回模板 | 3 台真实车逐项核对事实；故意让 Codex 失败，邮件照发 |
| M3 每日邮件（约 1 小时） | 模板、发布节奏、在库推荐、附件上限 | iPhone 和 Android 的 Gmail 显示正常；粘贴到小红书不丢换行和 emoji；使用者试一次存图到相册 |
| M4 定时与告警（约 30 分钟） | systemd timer、flock、异常告警、健全性检查、日志轮转 | 域名改错时只有 Lei 收到告警；连续 3 天正常后加上使用者为收件人 |
| M5 第二期 | Google Sheets 客户表（服务账号读取，不用"发布到网络"）、跟进提醒、需求与库存匹配、7 天续期提醒 | 使用者在手机上加一行，次日邮件里出现这位客户 |

今晚目标：M0–M3。时间不够的话，按 M0 → M1 → M2 的顺序保底，M3 先用 `--dry-run` 看效果。

## 9. 目录结构与配置

```
car-assistant/
├── config.yaml            # 不进 git，提交 config.example.yaml
├── .env                   # Gmail 应用专用密码，不进 git
├── car_assistant/
│   ├── main.py            # python -m car_assistant [--bootstrap] [--dry-run]
│   ├── hillz.py           # 列表页 / 详情页抓取与解析
│   ├── store.py           # SQLite 与 diff
│   ├── photos.py          # 下载与缩放图片
│   ├── writer.py          # codex exec、JSON 解析、输出过滤、退回模板
│   ├── compliance.py      # 标题、事实块、合规尾部、发信前校验
│   ├── mailer.py          # Jinja2 + SMTP
│   └── alert.py           # 告警
├── prompts/posts.md
├── templates/daily.html
├── templates/replies.yaml # 标准回复（中英 + 中文意思），人工审过
├── data/                  # car.db、图片缓存、日志，不进 git
└── tests/                 # 真实 HTML 做 fixture，离线测试
```

```yaml
dealer:
  name: Motor One Auto Sales
  domain: motorone.ca
  address: "128-8571 Alexandra Rd, Richmond, BC V6X 1C3"
  dl_number: "41711"           # 车行自己在网站上公布的 Dealer #
  doc_fee: 699
  hours:                       # 以车行网站为准
    mon_sat: "10:00–18:00"
    sun: "11:00–17:00"
  price_style: plus_fees       # 价格取官网标价 sell_price，后面注明 + $699 doc fee + 税和牌照费，与官网写法一致
salesperson:
  name_zh: "<中文名>"
  name_en: "<英文名>"
  phone_text: "<使用者电话>"      # 短信 / WhatsApp，只用于 Marketplace / Kijiji
call_contact:                  # 留空或与 phone_text 相同时，结尾只显示一个号码
  name: "<同事英文名>"           # 英文流利的同事，需本人同意
  phone: "<同事电话>"
contact_cta:
  en: "Message me here · Text/WhatsApp: {phone_text} · Call: {call_name} {call_phone}"
  xhs: "私信咨询"
email:
  to: ["<Lei 的邮箱>"]          # M4 之后加上使用者
  alert_to: ["<Lei 的邮箱>"]
  send_when_no_change: true
posts:
  max_photos: 9                # 新车、降价车
  max_photos_pick: 3           # 在库推荐车
  photo_long_edge: 1280
  daily_picks: 3
  max_attach_mb: 20
  languages: [zh, en]
schedule_tz: America/Vancouver
```

## 10. 合规

- BC 省 VSA 要求：员工在社交媒体上发的广告由车行负责；广告出现价格时须写明含全部车行费用的总价；每条广告须写明车行编号、库存号或 VIN。来源：[VSA Industry Bulletin, 2022-08-31](https://vsabc.ca/salespeople/salesperson-resources/bulletins-alerts/vsa-industry-bulletin-august-31-2022/)。
- 价格口径已定：使用官网标价，价格行写成 "$46,995 + $699 doc fee + 税和牌照费"，与官网一致，并把 doc fee 明确写出。
- 本节不构成法律意见。

## 11. 风险与应对

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| Hillz 改版 | 抓不到数据或误判全部已售 | 健全性检查；只告警 Lei |
| Codex 额度与使用者日常使用 ChatGPT 共享 | 偶尔生成失败 | 每天 1 次调用；退回模板 |
| Codex 登录凭据过期 | 生成失败 | 告警写明原因，Lei 重新登录 |
| LLM 编造事实 | 虚假广告 | 事实由代码生成；引导语过滤；使用者发帖前扫一眼详情页 |
| 官网数据录入错误 | 帖子与实车不符 | 责任在车行；附详情页和 Carfax 链接；（可选）用 VIN 解码交叉核对年份和品牌 |
| 邮件进垃圾箱 | 使用者看不到 | 首封标记"不是垃圾邮件"，把发件地址加为联系人 |
| VM 宕机 | 当天没邮件 | 使用者告诉 Lei；以后加外部心跳监控 |

## 12. 被否决的方案

| 方案 | 否决原因 |
| --- | --- |
| OpenAI API | 要额外付费；Codex CLI 用 ChatGPT 账号即可 |
| 全程 Playwright 抓取 | 数据已经在服务端渲染好，没必要 |
| 让 LLM 写完整帖子 | 车行以前就是这样踩的坑 |
| 机器人自动发帖、回私信 | 封号风险落在使用者的个人账号上；少了人工核对 |
| Telegram bot 或网页后台 | 使用者要多学一样东西；邮件零学习成本 |
| Google Sheets 发布为 CSV | 客户电话等于公开在网上 |

## 13. 待确认事项

- [ ] 使用者的收件邮箱和手机上的邮件 App
- [ ] 是否还发微信朋友圈（要的话再加一种更短的写法）
- [ ] 接电话的同事是否同意留号码，以及电话来的客户成交后提成怎么算（建议事先说好）

## 14. 请评审的重点

请 Claude Code 重点看以下几点，指出问题或给出更好的做法：

1. **diff 与已售判定**：规则有没有漏掉的情况（下架后重新上架、`id` 变化、同一辆车换了库存号）？
2. **"事实只由代码生成"是否真的成立**：在 7.2–7.4 的设计里，还有没有哪条路径能让 LLM 生成的内容带出事实？引导语过滤规则是否够用，会不会误杀太多？
3. **Codex 调用方式**：`codex exec` 在无人值守场景下的参数、只读 sandbox、超时、输出 JSON 的可靠性；有没有更稳的做法？
4. **失败模式**：每一步失败时，使用者和 Lei 各自会看到什么？有没有哪种失败会给使用者发出错误内容？
5. **抓取的礼貌与稳定性**：请求频率、重试、改版检测是否足够。
6. **数据与凭据安全**：ChatGPT 凭据、Gmail 应用专用密码、（第二期）客户电话的存放方式。
7. **里程碑切分和时间估算**：今晚完成 M0–M3 是否现实，依赖顺序是否合理。
8. **第 5 节的未验证项**：建议用什么最快的方式逐一验证。
