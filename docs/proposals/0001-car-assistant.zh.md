# 提案 0001：car-assistant 二手车销售每日助手

- 状态：草案 v2，已吸收 Claude Code 第一轮评审意见（见第 15 节）
- 作者：Lei
- 日期：2026-12-16
- 仓库：realLeiMeng/car-assistant
- 英文版：`0001-car-assistant.en.md`

## 1. 摘要

做一个每天早上 7 点自动运行的 Python 工具：抓取车行官网库存，和上一次比对，生成中英双语的车辆帖子和标准回复，以一封邮件发给一位二手车销售（下称"使用者"）。使用者只需读邮件、复制、发帖。

第一期只做库存 → 帖子 → 邮件这条链路，**流水线里不用任何 LLM**：事实由代码填，引导语从人工审过的句库里轮换。第一期半加一个每天自动更新的中英双语车源静态站，帖子负责引流，静态站负责接住客户。客户跟进表放第二期，求购帖监控暂不做。

## 2. 背景与动机

- 使用者刚入职 Motor One Auto Sales（Richmond, BC）做二手车销售，技术小白，英文不算流利。
- 车行没有 CRM，用 Excel 跟踪客户；销售可以用个人账号在小红书、Facebook Marketplace、Kijiji 发帖。
- 车行以前用 AI 写过帖子，AI 编造配置和车况，客户到店发现对不上。**本方案的首要约束就是杜绝这一点。**
- 使用者有 ChatGPT 订阅，用在回复助手 GPT 上（7.6），不另付 API 费用。

## 3. 目标与非目标

### 目标

1. 使用者每天只做两件事：读一封邮件；（第二期起）在 Google Sheets 记客户。
2. 帖子和静态站上的每一个事实都和车行官网一致。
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
| 事实只由代码生成 | 年份车型、里程、颜色、配置、车况、价格、库存号、VIN、Dealer # 全部从官网数据按模板拼接。引导语和话题标签来自人工审过的固定句库和白名单，**没有任何 LLM 生成的文字进入帖子或静态站**，这条原则靠构造成立，不靠过滤。 |
| 不翻译，只映射 | 颜色、变速箱、驱动、车身类型、Title Status、车名后缀等的中文，来自人工维护的映射表；表里没有的词保留英文原文，绝不让 LLM 翻译。 |
| 复杂度在维护者这边 | 使用者不碰服务器、ChatGPT 或任何配置。 |
| 合规由代码把关 | 发信前校验每条帖子的事实块完整，并且有 Dealer #、库存号或 VIN、价格行；缺任何一项，这台车就不放进邮件。 |
| 宁可不发，不发错 | 抓取结果异常时只告警，不给使用者发"全部已售"，也不写入快照。 |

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

**详情页** `https://<domain>/cars/used/<slug>-<id>`

- 页面上能看到：车身类型、外观和内饰颜色、排量、气缸数、变速箱、驱动方式、门数、座位数、燃料类型、Title Status、卖点描述、Carfax 链接。
- Motor One：Doc Fee $699，标价注明不含税和牌照费。Newmate：$799 documentation fee，DL#D50306。
- **图片（已验证，Motor One 一台 2022 Tesla Model Y）**：详情页 `__NEXT_DATA__` 的 `props.pageProps` 有 `data`、`data2`、`similarData`。图片路径形如 `/motoroneautosales/2022-Tesla-ModelY-<uuid>.jpg`，带 `thumb-` 前缀的是缩略图；原图 URL = `https://hillzcdn.ca` + 去掉 `thumb-` 的路径。这台车约 12–13 张图。只取 `data` / `data2` 里的图片，`similarData` 是推荐的相似车辆，必须排除。
- **slug 不规整**：实际看到 `/cars/used/2022-tesla-model%20y-664658` 和 `/cars/used/2024-Jeep-2024%20Jeep%20Wrangler%20Sahara-588477`，不能按规则自己拼。
- **Motor One 车辆描述是车行统一的模板文字**（"经过多点检测、状态极佳"之类），不是每台车的真实卖点。描述末尾写着 `Dealer #: 41711 | Doc Fee: $699`。
- **营业时间**：以网站为准，Mon–Sat 10:00–18:00，Sun 11:00–17:00。

**已售页** `https://<domain>/cars/sold`

**M1 第一步先确认：**

- [ ] 看 `robots.txt`，确认允许抓取列表页和详情页。
- [ ] 不跑 JS、直接 `curl` 列表页，能否拿到 `__NEXT_DATA__`。
- [ ] `vehiclesData2.data` 是否真的是全量：找 `pageProps` 里有没有总数字段，对比数组长度。
- [x] 详情页的图片列表在 `__NEXT_DATA__` 里；CDN 前缀是 `https://hillzcdn.ca`。
- [ ] 详情页其余字段（颜色、变速箱、驱动、座位数、燃料类型、Title Status）在 `data` / `data2` 里的具体键名。
- [ ] 详情页 URL 怎么得到：先确认列表数据里有没有现成的 slug 或 URL 字段；没有的话，测试 `/cars/used/x-<id>` 能否打开。
- [ ] `/cars/sold` 的数据结构是否相同，能否按 VIN 或 `id` 匹配。

## 6. 架构

```
systemd timer 07:00 America/Vancouver（Persistent=true）
  → 抓列表页 → 健全性检查 ──异常──→ 只告警 Lei，不写快照，不发邮件
  → 和上次比对（SQLite，按 VIN 识别车辆）
  → 每台在库车重新抓详情页，下载新照片
  → 代码拼标题 + 事实块（映射表）+ 句库引导语 + 白名单标签 + 合规尾部
  → 完整性与合规校验 ──不通过──→ 这台车不进邮件，告警 Lei
  → 发每日邮件给使用者 → 发送成功后才提交本次 diff，记录"某日已发送"
  → （M3.5）生成中英双语静态站并部署
  → ping 外部心跳监控
任何一步出错 → 告警邮件只发给 Lei；心跳没按时到 → 心跳服务另行通知 Lei
```

| 部件 | 选型 | 理由 |
| --- | --- | --- |
| 语言 | Python 3.11+ | 抓取、邮件、图片的库都现成 |
| 抓取 | httpx + 解析 `__NEXT_DATA__` | 数据在服务端渲染；Playwright 只作后备 |
| 存储 | SQLite 单文件 | 车辆（按 VIN）、价格历史、运行记录、发送记录 |
| 文案 | Jinja2（StrictUndefined）+ 人工审过的句库和映射表 | 没有 LLM 进入帖子；任何字段缺失都直接报错，不会输出 "None" |
| 邮件 | smtplib + 专用 Gmail 应用专用密码 | 免费；手机邮件 App 显示正常 |
| 图片 | Pillow，长边 1280px，新车每台 ≤ 9 张，附件合计 ≤ 17MB | Gmail 25MB 上限按 base64 编码后计算，约多出 33% |
| 静态站 | Cloudflare Pages（直接上传） | GitHub Pages 不允许主要用于商业交易的网站；直接上传也不会把电话号码留在公开的 git 历史里 |
| 心跳监控 | healthchecks.io 之类的外部服务（免费档） | VM 或 Gmail 挂了时，告警邮件也发不出去，需要一个不依赖它们的通道 |
| 运行 | ESXi 上的 Ubuntu VM，专用 Unix 用户，systemd timer | Ubuntu 默认 cron 一般不支持 `CRON_TZ` |

## 7. 详细设计

### 7.1 车辆识别与 diff 规则

- **车辆按 VIN 识别**，VIN 缺失时退回用列表 `id`。同一辆车下架后重新上架、换了 `id`、换了库存号，都算同一台车，不会变成"已售 + 新车"。
- **新车**：VIN 首次出现。
- **重新上架**：已标记为已售的 VIN 又出现在列表里，标为"重新上架"，不当成新车。
- **降价**：和**上一次报告给使用者的价格**比，降幅 ≥ $100 才报告（门槛可配置）；涨价只记录，不提醒。
- **价格补上**：价格从空或 0 变成实际数字，标为"已标价"，不算降价。
- **价格待询**：`sell_price` 为空或为 0 时，不参与降价判断，帖子里不写价格。
- **已售**：连续 2 次**正常**运行都不在列表里，或者出现在 `/cars/sold` 上。只消失 1 次的标记为 missing，不提醒。
- **同时出现在列表和已售页**：以列表为准（仍在售），同时告警 Lei 人工看一眼。
- **首次运行**用 `--bootstrap` 只建立基线；所有车的上架日期相同，"在库最久"和"最新上架"按列表里的原始顺序和 `id` 大小打破平局。

### 7.2 运行结果的写入顺序

- **健全性检查**：在售车数为 0、少于 10 台、比上次少 30% 以上，或者必需的键（`vehiclesData2`、VIN、价格等）不存在，判定为异常（门槛可配置）。
- **异常运行**不写快照，也不计入"连续 2 次不在列表 → 已售"的次数，否则下一次正常运行会把所有车都报成新车。
- **diff 在邮件发送成功之后才提交**。今天 SMTP 失败的话，明天的运行仍会报告今天的新车。
- **记录"某日已发送"**。同一天手动重跑不会再发一封；`flock` 只防止两个进程同时运行，防不了重跑。

### 7.3 帖子结构

每条帖子 = **标题 + 引导语 + 事实块 + 合规尾部 + 话题标签**，全部由代码生成。

- **标题公式**：中文"地区 + 年份车型 + 卖点词 + 价位"；英文"年份 品牌 型号 配置 · 里程"。卖点词只能取自车行自己写的车名后缀（如 "| No Accidents"、"|DUAL MOTOR"），中文按映射表转换，表里没有的保留英文原文。Motor One 的描述正文是统一模板话术，不从中提取卖点。
- **引导语**：Lei 按人群分类（代步、家用、电车、豪华等）写好中英文句子，每类 20–40 句，一次性审过，放在 `templates/leadins.yaml`。代码按车辆所属分类轮换选用，同一句不连续使用。句子里不写任何关于车况的说法（如"省油""空间大""车况好"），只讲场景，例如"适合上下班通勤"。
- **事实块**：年份车型、里程、颜色、变速箱、驱动、Title Status、详情页和 Carfax 链接。中文用映射表，表里没有的保留英文。**Title Status 的 Rebuilt、Salvage 等必须原样照抄英文并加中文说明，映射表由 Lei 审过，译错属于重大失实。**
- **完整性**：模板用 Jinja2 `StrictUndefined`，事实块任何一个字段缺失，这台车就不进邮件，并告警 Lei，绝不输出空行或 "None"。
- **"No Accidents" 规则（车行要求）**：无事故的车写 "No Accidents / 无事故"，有事故的车不提事故。只有车行数据里**明确标注**时（目前的来源是车名后缀）才写；**不能因为数据里没提到事故就推断为无事故**。拿不准时宁可不写。
- **合规尾部**：价格行（见 7.4）、Stock #、VIN、车行名称、Dealer #、地址。
- **联系方式按平台区分，统一引导文字沟通**（使用者英文口语不流利，到店环节由英文流利的同事协助）：Marketplace 和 Kijiji 版结尾留两个号："Text/WhatsApp: <使用者电话> · Call: <同事名> <同事电话>"；小红书版不写电话、微信、二维码（小红书把这些算作引流违规），改为"私信咨询"。措辞放在配置 `contact_cta`。
- **话题标签**（仅小红书）：全部来自 `templates/hashtags.yaml` 白名单，按地区和分类选用。白名单里**不放任何带车况含义的标签**，如 #无事故、#低里程、#一手车、#七座，因为这些标签本身就是对车况的声明。
- **Marketplace / Kijiji 字段清单**：列出要填的结构化字段，让使用者照着填。

### 7.4 价格行

- **默认写法（`price_style: all_in`）**：`$47,694（含 $699 doc fee）+ 税和牌照费`，英文 `$47,694 (incl. $699 doc fee) + tax & licensing`。即官网标价加 doc fee 的合计，并注明其中包含 doc fee。
- 理由：VSA 2026 年 4 月的公告要求广告价格必须是总价，**任何额外费用都要包含在广告价格里**（[VSA Industry Bulletin, 2026-04-21](https://vsabc.ca/salespeople/salesperson-resources/bulletins-alerts/vsa-industry-bulletin-april-21-2026/)）。VSA 的消费者自助页面虽然把"价格后面写 plus doc fee"列为可以接受的写法之一，但以较新、较严格的公告为准更稳妥。官网自己的写法不能作为依据，因为官网也可能不合规。
- 保留 `price_style: plus_fees`（"$46,995 + $699 doc fee + 税和牌照费"）作为配置选项。**用哪种写法请使用者跟经理确认一次**。
- **doc fee 从详情页描述里读**（`Doc Fee: $699`），和配置不一致时告警 Lei，以免车行调价后帖子还写旧数字。
- 静态站的"一万以下"分类按含 doc fee 的总价计算：标价 $9,999 的车总价 $10,698，不算一万以下。

### 7.5 Codex（第一期不使用）

v1 打算用 Codex 写引导语和标签。评审指出：Codex 生成的标签和引导语照样能带出车况说法（如"省油""一手车"），中文数字（七座、一手）也躲得过数字过滤；加上让 Codex 读官网文字有提示注入风险，而只读 sandbox 仍然能读到整台 VM，包括 `.env` 和 `~/.codex/auth.json`。改用人工句库之后，Codex 唯一的价值只剩"文案多样"，句库轮换也能做到。

所以**第一期流水线不使用 Codex**。以后若要接回，限制如下：

- 只让它从句库里**选句子编号**，不生成文字；输入只给品牌、型号、分类，不给任何官网原文。
- 调用方式（codex-cli 0.178.0 已验证存在这些参数）：`codex exec --ephemeral --skip-git-repo-check --ignore-user-config --ignore-rules -s read-only -C <空临时目录> --output-schema schema.json -o out.json - < prompt.txt`。
- 用单独的 Unix 用户运行，读不到 `.env`；子进程超时后杀掉整个进程组；Python 再校验一次输出，逐台车退回句库默认句，一台出错不影响整批。
- `~/.codex/auth.json` 等于使用者 ChatGPT 账号的完整权限，放在 Lei 的 VM 上要先征得使用者同意；还要查一下 OpenAI 条款是否允许个人订阅无人值守使用。

### 7.6 标准回复

每台车附 4 条回复，由代码按模板生成：

| 客户问 | 回复要点 |
| --- | --- |
| 还在吗 | 年份车型、里程、价格行、欢迎试驾、地址 |
| 能便宜吗 | 礼貌，不承诺具体价格，邀请到店谈 |
| 能贷款吗 | 给贷款申请链接；不写利率、月供，不承诺一定能批 |
| 有 Carfax 吗 | 给 Carfax 链接 |

每条回复都有中文和英文两版，**英文版下面用灰色小字附中文意思**（只给使用者看，不复制）。英文模板由 Lei 一次性写好、审过，放在 `templates/replies.yaml`。邮件末尾另附一组通用回复：营业时间、地址、预约试驾、置换，以及一句接到电话时把对话转成短信的话术（如 "Thanks for calling! Can I text you the details and photos right now?"）。

### 7.7 每日邮件

- 标题：`【今日车源 12/17】新到 3 台 · 降价 1 台 · 已售 2 台`。
- 开头给出发布节奏建议：每个时段发 1–2 台；小红书在上班时间准备好，用创作平台的定时发布设到 12:00 和 20:00；Marketplace 和 Kijiji 上班时间直接发。
- 正文顺序：今日新车 → 重新上架 → 降价 → 每日 3 台在库推荐（从在库最久的车里轮流挑）→ 已售请删帖 →（第二期）今天该联系的客户。
- 帖子和回复放在 `white-space: pre-wrap` 的块里，长按复制不丢换行；字号 ≥ 16px。
- 照片作附件，文件名为 `<库存号>_<序号>.jpg`。新车和降价车附前 9 张（小红书九宫格），在库推荐车附前 3 张；缩到长边 1280px。**附件合计不超过 17MB**（base64 编码后约 23MB，低于 Gmail 25MB 上限）；超出的车只附封面图，并提示"其余照片明天补发"。
- **照片缓存按 VIN（或 `id`）加图片 URL 的哈希做键**，不按库存号，避免换号后附错照片。
- **每天重新抓每台在库车的详情页**（约 50 个请求，间隔 1–2 秒，一分钟左右），不依赖缓存。车行如果删掉了车名里的 "| No Accidents"，第二天的帖子就会跟着变。
- `--dry-run` 只生成 `data/preview.html`，不发邮件，不提交 diff。

### 7.8 回复助手 GPT（不写代码）

标准回复覆盖不了的留言，用使用者的 ChatGPT 订阅建一个自定义 GPT 处理：先用中文解释客户在问什么，再给出用客户语言写的回复草稿（英文草稿附中文意思）；也可以把使用者的中文翻成得体的英文。规则写死：车辆信息只用使用者贴进来的邮件信息块；客户问有没有事故而信息块里没写时，只回答"可以给您看 Carfax 报告"或"我帮您确认"，绝不回答"没有"；不知道就回"我帮您确认一下"；不承诺价格、利率、车况；投诉交给经理处理。网页搜索关闭。

**这是整个方案里唯一由 LLM 自由生成、而代码管不到的环节，和车行以前用 AI 出问题的情形最接近。** 规则只能写在 GPT 的指令里，没有代码强制。使用者发出前必须自己看一遍，并且优先用标准回复（见第 11 节）。

### 7.9 中英双语车源静态站（第一期半）

车行官网是全英文的，华人客户看着费劲；英文客户也需要一个能直接看全部车、能直接联系使用者的页面。每天跑完库存后，用同一份数据和同一套模板生成一个**中英双语**静态站。

**作用**：帖子里的车被别的销售卖掉时，客户点进来还能看到其他车，不会扑空；客户从这里看车，联系的就是使用者本人，业绩不会被分走。

**页面定位**：做成使用者个人的车源页，例如"<姓名>的精选车源"，**不能做成车行官网的翻版，也不能让人以为这就是车行官网**。每页底部写明：Motor One Auto Sales、Dealer # 41711、地址。照片来自车行网站，上线前请使用者跟经理打声招呼。

**双语**：中文页和英文页各一套，路径分别为 `/zh/` 和 `/en/`，每页可以切换语言，切换后停在同一台车或同一个分类。首页按浏览器语言自动跳转，默认中文。界面文字由 Lei 一次性写好、审过，事实字段用同一张映射表，不动态翻译。小红书和中文私信发 `/zh/` 链接，Marketplace、Kijiji 和英文私信发 `/en/` 链接。

**页面结构**：

- 首页：全部在库车辆的卡片列表（封面图、标题、价格行、里程），按上架时间排序，顶部显示"更新于 <日期>"。
- 分类页：按"谁来买"分类，由代码根据字段自动归类，一台车可以属于多个分类：
    - 一万以下代步车（含 doc fee 的总价 < 10,000）：留学生、刚落地的新移民
    - 家用 SUV 和七座（车身类型为 SUV，或座位数 ≥ 7）：带孩子的家庭
    - 电车（燃料类型为 Electric）
    - 豪华车（品牌在配置的豪华品牌表里，或总价 ≥ 配置的门槛）
    - 分类名称、规则、门槛都放在配置里。
- 车辆详情页：照片（引用 hillzcdn.ca 的原图地址）、事实块、价格行、Carfax 链接、联系方式。
- **已售车辆不删页面**：标"已售"，下面自动推荐 3 台同分类、价位相近的在库车。车卖掉后 hillzcdn 上的照片很可能会被删，所以**每台车自己保存一张封面缩略图**，已售页用这张。已售页保留 30 天后删除（天数可配置）。

**规则与帖子完全一致**（同一套代码生成）：事实只由代码生成；价格行同 7.4；Dealer #、库存号、VIN 照写；"No Accidents" 只照抄车行的明确标注；联系方式按 `contact_cta` 配置。

**链接怎么用**：Marketplace 和 Kijiji 的帖子、标准回复里附上车辆页链接。小红书帖子不放外链（会被算作引流违规），客户私信时再发链接。

**托管**：**Cloudflare Pages，直接上传构建好的文件**（也可用 Netlify）。不用 GitHub Pages，原因有二：一是 GitHub 规定 Pages 不能用于主要目的是促成商业交易的网站（[GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)），卖车的库存页正属于此类；二是用公开仓库托管，使用者和同事的电话号码会永远留在 git 历史里。以后想要好记的网址，再买一个域名绑定上去。站上没有任何客户数据。

## 8. 里程碑

| 里程碑 | 内容 | 验收 |
| --- | --- | --- |
| M0 环境（约 30 分钟） | VM、专用 Unix 用户、venv、专用 Gmail（开两步验证，生成应用专用密码）、`.env` 权限 600 | 测试邮件能收到 |
| M1 抓取与 diff（约 1.5–2 小时） | robots.txt、解析、全量校验、按 VIN 识别、SQLite、diff 全部规则、健全性检查、写入顺序、`--bootstrap`、礼貌抓取（UA、≥ 1 秒间隔；5xx 和超时退避重试，4xx 不重试） | 连跑两次，第二次 0 变化；删一行显示新车；改高价格显示降价；模拟异常运行，快照不变；模拟发信失败，次日仍报告 |
| M2 详情与帖子（约 2 小时） | 每日重抓详情、照片缓存、映射表、句库、标签白名单、标题公式、StrictUndefined、合规校验、价格行、doc fee 核对、标准回复 | 3 台真实车逐项核对事实；删掉一个字段，这台车不进邮件并告警 |
| M3 每日邮件（约 1 小时） | 模板、发布节奏、在库推荐、17MB 附件上限、"某日已发送"记录 | iPhone 和 Android 的 Gmail 显示正常；粘贴到小红书不丢换行和 emoji；使用者试一次存图到相册；同一天重跑不重复发信 |
| M3.5 中英双语车源静态站（约半天到一天，排在 M3 稳定之后） | 首页、分类页、车辆详情页、已售推荐页（自存封面图）；每天生成并部署到 Cloudflare Pages | 手机上能打开中英文首页和每个分类，语言切换停在同一页；任挑 3 台车核对事实和价格行；把一台车标成已售，显示"已售"、封面图正常并推荐 3 台同类车；页面底部有 Motor One、Dealer # 和地址 |
| M4 定时与告警（约 1 小时） | systemd timer（`OnCalendar=*-*-* 07:00 America/Vancouver`，`Persistent=true`）、flock、异常告警、外部心跳监控、日志轮转 | 域名改错时只有 Lei 收到告警；停掉 VM 一天，心跳服务通知 Lei；连续 3 天正常后加上使用者为收件人 |
| M5 第二期 | Google Sheets 客户表（服务账号读取，密钥不进仓库，不用"发布到网络"）、跟进提醒、需求与库存匹配、7 天续期提醒 | 使用者在手机上加一行，次日邮件里出现这位客户 |

今晚目标：M0–M2，M3 先用 `--dry-run` 看效果。v2 去掉了 Codex，但 M1 的 diff 规则变多了，时间估算相应调整。

## 9. 目录结构与配置

```
car-assistant/
├── config.yaml            # 不进 git，提交 config.example.yaml
├── .env                   # Gmail 应用专用密码，权限 600，不进 git
├── car_assistant/
│   ├── main.py            # python -m car_assistant [--bootstrap] [--dry-run]
│   ├── hillz.py           # 列表页 / 详情页抓取与解析、必需键校验
│   ├── store.py           # SQLite、按 VIN 识别、diff、写入顺序
│   ├── photos.py          # 下载、缩放、按 VIN + URL 哈希缓存
│   ├── compose.py         # 标题、事实块、映射表、句库、标签、价格行
│   ├── compliance.py      # 完整性与合规校验、doc fee 核对
│   ├── mailer.py          # Jinja2 + SMTP、发送记录
│   ├── site.py            # 生成中英双语静态站并部署（M3.5）
│   ├── heartbeat.py       # 外部心跳 ping
│   └── alert.py           # 告警
├── templates/daily.html
├── templates/site/        # 静态站模板，zh 和 en（M3.5）
├── templates/replies.yaml # 标准回复（中英 + 中文意思），人工审过
├── templates/leadins.yaml # 引导语句库，按分类，中英，人工审过
├── templates/hashtags.yaml # 小红书标签白名单
├── templates/mapping.yaml # 英文字段值 → 中文映射表，人工审过
├── data/                  # car.db、图片缓存、日志，不进 git
└── tests/                 # 真实 HTML 做 fixture，离线测试
```

```yaml
dealer:
  name: Motor One Auto Sales
  domain: motorone.ca
  address: "128-8571 Alexandra Rd, Richmond, BC V6X 1C3"
  dl_number: "41711"           # 车行自己在网站上公布的 Dealer #
  doc_fee: 699                 # 每次运行与详情页描述核对，不一致就告警
  hours:                       # 以车行网站为准
    mon_sat: "10:00–18:00"
    sun: "11:00–17:00"
  price_style: all_in          # all_in：$47,694（含 $699 doc fee）；plus_fees：$46,995 + $699 doc fee。待经理确认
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
diff:
  min_price_drop: 100
  abnormal_min_count: 10
  abnormal_drop_ratio: 0.3
email:
  to: ["<Lei 的邮箱>"]          # M4 之后加上使用者
  alert_to: ["<Lei 的邮箱>"]
  send_when_no_change: true
posts:
  max_photos: 9                # 新车、降价车
  max_photos_pick: 3           # 在库推荐车
  photo_long_edge: 1280
  daily_picks: 3
  max_attach_mb: 17            # base64 编码后约 23MB，低于 Gmail 25MB 上限
  languages: [zh, en]
site:                          # M3.5 中英双语车源静态站
  title:
    zh: "<姓名>的精选车源"
    en: "<English name>'s Picks at Motor One"
  host: cloudflare_pages
  project: "<Cloudflare Pages 项目名>"
  base_url: "https://<项目名>.pages.dev/"   # 以后可换成自己的域名
  sold_keep_days: 30
  stale_alert_days: 2
  categories:                  # 价格一律按含 doc fee 的总价
    - {zh: "一万以下代步车", en: "Under $10k", max_total: 10000}
    - {zh: "家用 SUV 和七座", en: "Family SUVs & 7-Seaters", body_types: [SUV], min_seats: 7}
    - {zh: "电车", en: "Electric", fuel_types: [Electric]}
    - {zh: "豪华车", en: "Luxury", makes: [Mercedes Benz, BMW, Audi, Lexus, Porsche, Land Rover, Tesla], min_total: 50000}
heartbeat_url: "<healthchecks.io ping 地址>"
schedule_tz: America/Vancouver
```

## 10. 合规

- BC 省 VSA 要求：员工在社交媒体上发的广告由车行负责；每条广告须写明车行编号、库存号或 VIN（[VSA Industry Bulletin, 2022-08-31](https://vsabc.ca/salespeople/salesperson-resources/bulletins-alerts/vsa-industry-bulletin-august-31-2022/)）；广告价格必须是总价，额外费用要包含在广告价格里（[VSA Industry Bulletin, 2026-04-21](https://vsabc.ca/salespeople/salesperson-resources/bulletins-alerts/vsa-industry-bulletin-april-21-2026/)）。价格行写法见 7.4，待经理确认。
- 二手车成交时，车行须在书面合同里申报维修费超过 $2,000 的损伤。这是车行的法定责任；帖子只照抄车行的 "No Accidents" 标注，客户问起时绝不回答"没有事故"，除非车行明确标注。
- 中英双语车源静态站同样算广告，适用上面全部规则；页面定位为使用者个人车源页，写明车行名称和 Dealer #，不冒充车行官网。
- 第二期客户表属于个人信息，适用 BC《个人信息保护法》（PIPA）和车行自己的规定，做之前先问经理。客户电话不写进 SQLite 和日志。
- 本节不构成法律意见。

## 11. 风险与应对

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| Hillz 改版 | 抓不到数据或误判全部已售 | 校验必需键和车数；异常时只告警 Lei，不写快照 |
| 官网数据录入错误 | 帖子与实车不符 | 责任在车行；附详情页和 Carfax 链接；（可选）用 VIN 解码交叉核对年份和品牌 |
| 映射表译错（尤其 Title Status） | 重大失实 | 映射表由 Lei 审；表里没有的词保留英文；Rebuilt、Salvage 原样照抄并加说明 |
| 回复助手 GPT 编造信息 | 和车行以前 AI 出问题的情形一样 | 唯一代码管不到的环节；规则写进 GPT 指令；优先用标准回复；使用者发出前自己看 |
| 告警和邮件共用同一通道 | VM 或 Gmail 挂了，告警也发不出 | M4 加外部心跳监控 |
| hillzcdn 照片在车卖掉后被删 | 已售页图片坏掉 | 每台车自存一张封面缩略图 |
| 邮件进垃圾箱 | 使用者看不到 | 首封标记"不是垃圾邮件"，把发件地址加为联系人 |
| 静态站数据过期 | 页面上挂着已卖掉的车 | 顶部显示"更新于 <日期>"；超过 2 天没更新就告警 Lei |
| 车行对使用照片或个人车源页有意见 | 需要下线或调整 | 上线前先跟经理打招呼；明确写车行名称，不冒充官网 |

## 12. 被否决的方案

| 方案 | 否决原因 |
| --- | --- |
| OpenAI API | 要额外付费 |
| 让 Codex 写引导语和标签（v1 方案） | 标签和引导语照样能带出车况说法，中文数字躲得过过滤；有提示注入风险；句库轮换同样能做到文案多样 |
| 让 LLM 翻译字段 | 译错 Title Status 属于重大失实；映射表更可靠 |
| 全程 Playwright 抓取 | 数据已经在服务端渲染好，没必要 |
| 让 LLM 写完整帖子 | 车行以前就是这样踩的坑 |
| 机器人自动发帖、回私信 | 封号风险落在使用者的个人账号上；少了人工核对 |
| Telegram bot 或网页后台 | 使用者要多学一样东西；邮件零学习成本（静态站是给客户看的，使用者不用操作它） |
| GitHub Pages 托管静态站 | GitHub 不允许主要用于商业交易的网站；电话号码会留在公开 git 历史里 |
| Google Sheets 发布为 CSV | 客户电话等于公开在网上 |

## 13. 待确认事项

- [ ] **价格行写法**：all_in（$47,694 含 doc fee）还是 plus_fees（$46,995 + $699 doc fee），请使用者跟经理确认
- [ ] 使用者的收件邮箱和手机上的邮件 App
- [ ] 是否还发微信朋友圈（要的话再加一种更短的写法）
- [ ] 接电话的同事是否同意留号码，以及电话来的客户成交后提成怎么算（建议事先说好）
- [ ] 静态站使用车行照片、做个人车源页，经理是否同意
- [ ] 静态站的标题和以后要不要买域名
- [ ] 第二期客户表：经理对销售个人保存客户信息有没有规定

## 14. 请评审的重点（第二轮）

1. **v2 去掉 Codex 后**，"事实只由代码生成"是否已经靠构造成立？句库、标签白名单、映射表三处还有没有漏洞？
2. **7.1–7.2 的 diff 规则和写入顺序**：有没有互相矛盾或仍然遗漏的情况？
3. **价格行**：7.4 的默认写法和理由是否站得住。
4. **静态站托管**：Cloudflare Pages 直接上传的部署方式和凭据存放。
5. **里程碑估算**：今晚 M0–M2 是否现实。

## 15. 评审记录

**第一轮（Claude Code，2026-12-16）**，已采纳：

- 价格行改为默认含 doc fee 的总价（7.4），并以 VSA 2026-04-21 公告为依据。
- 静态站从 GitHub Pages 改为 Cloudflare Pages（7.9）。
- 附件上限从 20MB 改为 17MB，按 base64 编码后的大小计算。
- 第一期去掉 Codex，引导语改为人工句库轮换，标签改为白名单，字段中文改为映射表（7.3、7.5）。
- 健全性检查定量化；异常运行不写快照、不计入已售次数；diff 在发信成功后提交；记录发送日期（7.2）。
- 车辆按 VIN 识别；新增"重新上架""已标价"；降价门槛 $100，和上次报告的价格比；规定列表与已售页冲突时的处理；bootstrap 打破平局（7.1）。
- StrictUndefined 保证事实块完整；每天重抓详情页；照片按 VIN + URL 哈希缓存；doc fee 与详情页核对（7.3、7.4、7.7）。
- 回复助手 GPT 是唯一代码管不到的 LLM 环节，写进 7.8 和第 11 节。
- 外部心跳监控提前到 M4；systemd `Persistent=true`；5xx 才退避重试；校验必需键；已售页自存封面图；`.env` 权限 600、专用 Unix 用户；第二期注意 PIPA。
