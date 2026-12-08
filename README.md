![驾途智排 Agent](app/static/login/hero-road.jpg)

# 驾途智排 Agent

> 汽车陪练教练的智能排课助手 —— 一句话完成「建档 → 排课 → 通知 → 回执」全流程。

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white">
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-1.x-1C3C3C">
  <img alt="OR-Tools" src="https://img.shields.io/badge/OR--Tools-CP--SAT-EE4C2C">
  <img alt="MySQL" src="https://img.shields.io/badge/MySQL-8.0-4479A1?logo=mysql&logoColor=white">
  <img alt="Docker" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white">
  <img alt="License" src="https://img.shields.io/badge/License-Proprietary-lightgrey">
</p>

陪练教练每天面对的是：学员课时各不相同、住处分散全城、还要避开自己的吃饭和休息时间。
这个项目把这件事交给一个能听懂人话的 Agent——**说一句「明天上午给张伟加一节课」，它完成校验、冲突检测、落库、发通知、收回执**。

---

## 目录

- [为什么不用表格](#为什么不用表格)
- [核心能力](#核心能力)
- [业务流程](#业务流程)
- [页面一览](#页面一览)
- [系统架构](#系统架构)
- [技术栈](#技术栈)
- [快速开始](#快速开始)
- [语音模型权重](#语音模型权重)
- [配置项](#配置项)
- [生产部署](#生产部署)
- [测试](#测试)
- [常见问题](#常见问题)
- [已知限制](#已知限制)
- [路线图](#路线图)
- [目录结构](#目录结构)

---

## 为什么不用表格

教练的真实工作状态是**在车里、在路边、单手拿手机**。表格要求他先想清楚"哪一行哪一列"，对话只需要他说出他已经知道的事：

| | 传统排课表 | 驾途智排 |
|---|---|---|
| 录入学员 | 填 6 个字段的表单 | 拍一张登记表照片，或说「新学员李娜，住 XX 路，买了 20 课时」 |
| 加课 | 找行、找列、避冲突、保存 | 「明天上午九点给张伟加一节 60 分钟的课」 |
| 排一周 | 逐格手动填，20 分钟起 | 勾学员 → 求解 → 确认，30 秒 |
| 查课时 | 翻表格 | 「张伟还剩多少课时？」 |
| 通知 | 逐个复制粘贴发微信 | 落库即发，学员点回执链接确认 |

所有写操作都不会直接落库：Agent 先给一张 **A/B/C 确认卡**，教练点 A 才真正写入。

---

## 核心能力

### 🤖 对话即操作

LangGraph 编排的多 Agent 体系，按意图路由到专职 Agent：

| 能力 | 触发示例 |
|---|---|
| 查学员 / 查课时 | 「张伟还剩多少课时」 |
| 改资料 / 改状态 | 「把李娜的手机号改成 139…」 |
| 加课 / 改课 / 取消 | 「明天上午 9 点给张伟加一节 60 分钟的课」 |
| 按状态查课 | 「这周还有哪些课没确认」 |
| 个人行程 | 「周三中午 12 点留一小时吃饭」 |
| 排课 | 「帮我把下周的课排一下」 |

写操作一律走**确认卡**，二次确认后才落库；删除课程还要经过两段式确认。

### 📅 排课求解

OR-Tools CP-SAT 建模，一次把教练的约束解完：

- 学员**硬性**时间偏好（只能周末 / 只能晚上）与**软性**偏好（尽量上午）
- 教练上下班时间、每日最大授课时长
- 课程间通勤时间按地址实际驾车时长估算
- 吃饭、休息等个人行程自动避让
- 求解结果按天预览，教练确认后才写库

### 🗺️ 地图与今日路线

以教练出发点为中心展示全部学员点位；按当天课程顺序连线，每段标注公里数与耗时，右侧汇总总里程与总耗时。坐标入库缓存，不重复调用地理编码。

### 📸 图片识别建档

上传任意图片，自动判断场景：

| 识别到 | 走哪条路径 |
|---|---|
| 姓名 + 手机号（登记表 / 名片） | 直接生成建档输入，教练确认后落库 |
| 纯地址截图 | 地址识别 → 地理编码 → 补齐坐标 |

支持 `mock` / `openai` / `teleai`（星辰多模态）三种 Provider。

### 🎙️ 语音输入与播报

对话页点麦克风说话，浏览器转 16k 单声道 PCM 上传，TeleAI 短语音识别后自动发送（最长 60 秒）。回复支持浏览器中文语音朗读，可开关自动播报。

### 📲 通知与回执闭环

排课落库 → 发通知 → 学员点链接确认或取消 → 课程状态流转 → 已确认课程改期自动再通知。发送失败自动重试，排课页可手动重试。

### 🔒 数据隔离

学员、课程、通知全部按 `coach_id` 隔离，页面需登录。手机号 + 验证码登录，签名 Cookie 会话。

---

## 业务流程

```text
                    ┌──────────────────────────────────────────────┐
   教练一句话        │              LangGraph 状态图                │
「明天9点给张伟  ───▶│                                              │
  加一节课」         │   ┌──────────┐   意图路由                    │
                    │   │  确认节点  │◀──────────────┐             │
                    │   └────┬─────┘               │             │
                    │        │                     │             │
                    │   ┌────▼─────┐  ┌──────────┐  ┌──────────┐  │
                    │   │  调度器   │─▶│ 学员 Agent│  │ 课程 Agent│ │
                    │   └────┬─────┘  └──────────┘  └──────────┘  │
                    │        │        ┌──────────┐  ┌──────────┐  │
                    │        └───────▶│ 排课 Agent│  │ 兜底 Agent│ │
                    │                 └────┬─────┘  └──────────┘  │
                    └──────────────────────┼───────────────────────┘
                                           │
                    ┌──────────────────────▼───────────────────────┐
                    │           服务层（冲突校验 / 求解 / 通知）      │
                    └──────────────────────┬───────────────────────┘
                                           │
        ┌──────────────┬───────────────────┼──────────────────┬─────────────┐
        ▼              ▼                   ▼                  ▼             ▼
   ┌─────────┐   ┌──────────┐       ┌────────────┐     ┌──────────┐  ┌─────────┐
   │  学员   │   │   课程   │       │  CP-SAT    │     │ 短信渠道 │  │ 高德地图 │
   │  建档   │   │ 增删改查 │       │  排课求解  │     │ 发送/重试│  │ 编码/路径│
   └─────────┘   └──────────┘       └────────────┘     └────┬─────┘  └─────────┘
                                                           │
                                                    ┌──────▼──────┐
                                                    │ 学员回执链接 │
                                                    │ 确认 / 取消  │
                                                    └─────────────┘
```

---

## 页面一览

| 页面 | 路由 | 说明 |
|---|---|---|
| 登录 | `/login` | 手机号 + 验证码，开发模式验证码自动填入 |
| 对话 | `/chat` | Agent 主入口，支持文字 / 图片 / 语音三种输入 |
| 排课 | `/schedule` | 选周期 → 勾学员 → CP-SAT 求解 → 按天预览 → 落库 |
| 日历 | `/calendar` | 按天展示课程与通勤分布，窄屏自动切日程列表 |
| 地图 | `/map` | 学员点位 + 今日路线连线，未配 JS Key 时降级为清单 |
| 设置 | `/settings` | 姓名、手机号、出发点、上下班时间、每日最大时长 |
| 回执 | `/receipt/{token}` | 学员侧确认 / 取消，无需登录 |

所有页面共用一套原生 HTML / CSS / JS，无 Node 构建链，改样式即改文件即生效。

| 对话页视觉素材 | 排课页视觉素材 |
|---|---|
| ![对话页](app/static/chat/rail-map.jpg) | ![排课页](app/static/schedule/ledger.jpg) |

---

## 系统架构

```text
                    ┌─────────────────────────────────────┐
   Browser  ──────▶ │  FastAPI（uvicorn，单 worker）        │
   HTTPS            │  Jinja2 模板 + REST API              │
                    └───┬──────────────┬──────────────┬───┘
                        │              │              │
              ┌─────────▼───┐  ┌───────▼─────┐  ┌────▼─────────┐
              │  api/ 路由层 │  │ services/   │  │ integrations │
              │ auth chat   │  │ 学员·课程   │  │ 高德 · 短信  │
              │ schedule    │  │ 冲突·排课   │  │ 星辰 · ASR   │
              │ calendar    │  │ 通知        │  │ TTS          │
              │ map notify  │  └───────┬─────┘  └────┬─────────┘
              └─────────────┘          │             │
                        ┌──────────────▼──┐   ┌──────▼───────┐
                        │  db/ ORM         │   │  外部服务     │
                        │  SQLAlchemy 2.x  │   │ 高德 / 阿里云 │
                        └───────┬──────────┘   │ TeleAI       │
                                │              └──────────────┘
                ┌───────────────┴───────────────┐
                ▼                               ▼
          ┌──────────┐                   ┌─────────────┐
          │  MySQL 8 │                   │ Redis（可选）│
          └──────────┘                   └─────────────┘
```

**单 worker 约束**：验证码与对话检查点默认在进程内 / SQLite，多实例需先接 Redis。

---

## 技术栈

| 层 | 选型 | 说明 |
|---|---|---|
| Web | FastAPI + Jinja2 | 页面与 API 同进程，无前端构建 |
| Agent | LangGraph 1.x | 确认节点 + 调度器 + 3 个专职 Agent + 兜底 |
| LLM | OpenAI 兼容接口 | 可换任意兼容网关 |
| 求解 | OR-Tools CP-SAT | 硬/软约束统一建模 |
| 数据 | MySQL 8 + SQLAlchemy 2.x | 开发可退化为 SQLite |
| 地图 | 高德 Web 服务 + JS API | 可切 Mock |
| 语音 | sherpa-onnx / TeleAI | ASR 本地推理，TTS 浏览器合成 |
| 短信 | Mock / 阿里云 | 开发打印控制台 |
| 部署 | Docker Compose | 单容器 + Nginx 反代 |

Python **3.14**，不需要 Node。

---

## 快速开始

### 方式一：Docker 一键起

```bash
git clone git@github.com:zixi666/jiatu-agent.git
cd jiatu-agent

bash scripts/fetch_models.sh          # 拉语音模型（200M 压缩包，可跳过）

cp .env.example .env                  # 至少改 SESSION_SECRET 与 DATABASE_URL
docker compose up -d --build
docker compose exec app python -m scripts.init_db
docker compose exec app python -m scripts.seed

curl http://127.0.0.1:8000/health     # {"status":"ok"}
```

打开 <http://127.0.0.1:8000/login>，用 `13800000000` 获取验证码（开发模式自动填入）。

### 方式二：本地裸机

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
cp .env.example .env

python -m scripts.init_db            # 建表
python -m scripts.seed               # 种子数据（会清空 coaches/students/lessons）

uvicorn app.main:app --reload        # http://127.0.0.1:8000/login
```

### 方式三：离线 SQLite 演示（不依赖 MySQL）

远程库不稳，或只想快速看效果：

```bash
export DATABASE_URL='sqlite:///./data/demo.db'
export MAP_PROVIDER='mock'

python -m scripts.init_db
python -m scripts.seed
uvicorn app.main:app --reload
```

种子数据以运行当天为基准：明天 3 节课、5 位学员、1 位教练。重复执行会重置演示库。

> **演示路径**：登录 → 说「张伟还剩多少课时」→ 说「明天上午 9 点给张伟加一节 60 分钟的课」→ 点确认卡 A → 排课页求解落库 → 发送通知（控制台打印 Mock 短信）→ 打开回执链接确认 → 课程出现在日历与地图路线里。

---

## 语音模型权重

ASR / TTS 模型共 **453M**，超过 GitHub 单文件限制，放在 Release 里单独分发：

```bash
bash scripts/fetch_models.sh
```

脚本从 `models-v1` Release 下载 200M 压缩包，校验 sha256 后解包：

| 目录 | 用途 | 体积 |
|---|---|---|
| `models/sensevoice/` | 短语音识别（多语种，int8 量化） | 229M |
| `models/tts-aishell3/` | 中文多说话人 TTS（109 说话人） | 204M |
| `models/tts-xiaoya/` | 中文女声 medium（小雅） | 20M |

未下载时 `ASR_PROVIDER=mock` / `TTS_PROVIDER=browser` 会自动降级，其余功能完全可用。

---

## 配置项

复制 `.env.example` 后按需修改，关键项：

| 变量 | 取值 | 作用 |
|---|---|---|
| `DATABASE_URL` | `mysql+pymysql://user:pass@host:3306/jiatu?charset=utf8mb4` | 数据库连接；容器内可用 `host.docker.internal` |
| `SESSION_SECRET` | 随机长字符串 | **必须替换**，否则会话签名可伪造 |
| `APP_ENV` | `dev` / `prod` | `dev` 下验证码显示在页面 |
| `APP_BASE_URL` | `https://你的域名` | 回执链接前缀 |
| `LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | — | OpenAI 兼容模型 |
| `MAP_PROVIDER` | `mock` / `amap` | 地图来源 |
| `AMAP_API_KEY` | 高德 Web 服务 Key | 服务端地理编码 / 驾车路径 |
| `AMAP_JS_API_KEY` / `AMAP_JS_SECURITY_CODE` | 高德 Web端 JS API Key | 浏览器地图；不配则降级为点位清单 |
| `SMS_PROVIDER` | `mock` / `aliyun` | 短信渠道 |
| `VISION_PROVIDER` | `mock` / `openai` / `teleai` | 图片识别 |
| `ASR_PROVIDER` | `mock` / `local` / `teleai` | 语音识别 |
| `TTS_PROVIDER` | `browser` / `local` | 语音播报 |
| `LOCAL_ASR_MODEL_DIR` / `LOCAL_TTS_MODEL_DIR` | 路径 | 本地模型目录 |
| `DEMO_COACH_PHONE` | 手机号 | 演示登录账号 |

完整 53 项见 [`.env.example`](.env.example)。

---

## 生产部署

```bash
cp .env.example .env
#  APP_ENV=dev（先验证登录）→ 确认后再改 prod
#  SESSION_SECRET=$(openssl rand -hex 32)
#  APP_BASE_URL=https://你的域名

docker compose up -d --build
docker compose exec app python -m scripts.init_db
curl http://127.0.0.1:8000/health
```

Nginx 反向代理要点：

```nginx
server {
    server_name 你的域名;
    client_max_body_size 20m;                 # 图片 / 语音上传

    location / {
        proxy_pass http://127.0.0.1:8011;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;              # 排课求解耗时较长
    }
}
```

**上线前四条硬性检查**：

1. `SESSION_SECRET` 已换成随机值
2. 单 worker（验证码与会话在进程内），要多实例先接 Redis
3. 短信渠道从 `mock` 换成真实服务商，否则 `prod` 下收不到验证码
4. 切 `APP_ENV=prod` 前先用 `dev` 走通登录流程

数据库与应用**部署在同一台机器**时，查询从公网往返变回本机回环，学员列表、排课与日历读取会恢复到毫秒级。

---

## 测试

```bash
python -m pytest -q
```

开发环境当前 **128 passed**，覆盖：

- 冲突校验、排课求解与落库、时间偏好硬/软约束
- Agent 确认词、工具动作、多 Agent 分流
- 学员资料修改、状态流转、个人行程
- 课程删除、状态查询、课时完成与回退
- 手机号验证码登录、会话签名
- 短信通知发送 / 重试 / 回执 / 自动通知
- 地图点位读取、图片地址识别、学员资料识别（含 TeleAI Provider）
- 语音识别

> `tests/` 未纳入本仓库快照，需要时从开发环境同步。

---

## 常见问题

<details>
<summary><b>高德报 <code>INVALID_USER_SIGNATURE</code></b></summary>

Web 服务 Key 开启了「数字签名」。要么在高德控制台关闭签名，要么在服务端实现签名逻辑。
</details>

<details>
<summary><b>地图页只有清单，看不到地图</b></summary>

`AMAP_JS_API_KEY` / `AMAP_JS_SECURITY_CODE` 未配置时，浏览器地图降级为点位清单。去高德控制台创建 **Web端(JS API)** Key。
</details>

<details>
<summary><b>麦克风按钮点了没反应</b></summary>

录音需要 `localhost` 或 HTTPS 环境（浏览器安全上下文限制）。
</details>

<details>
<summary><b>语音播报没有声音</b></summary>

依赖浏览器 Web Speech API 与系统中文语音包。Chrome / Edge 一般自带，Linux 需装系统语音包。
</details>

<details>
<summary><b>第一次进排课页卡几十秒</b></summary>

需要为学员地址做地理编码，带缓存后第二次就快。可先跑 `python -m scripts.geocode_students` 预热。
</details>

<details>
<summary><b>验证码收不到短信</b></summary>

默认 `SMS_PROVIDER=mock`，验证码打在服务端控制台，且 `APP_ENV=dev` 时页面直接显示。
</details>

---

## 已知限制

- 验证码存进程内存，适合单进程；多实例需接 Redis / 数据库
- 短信渠道默认 Mock，正式环境需接入真实服务商
- 学员必须填手机号才能收到课程通知
- 远程 MySQL / 高德接口偶发超时，首次排课可能需要几十秒
- 语音播报依赖系统语音包；录音需要安全上下文

---

## 路线图

- [x] 项目骨架与领域模型设计
- [x] 数据表、学员/课程 CRUD、冲突校验
- [x] 地图接入与坐标缓存
- [x] CP-SAT 排课求解
- [x] LangGraph 编排、多轮对话
- [x] 短信 Mock 与学员回执闭环
- [x] 自动化测试与离线 Demo
- [x] 图片场景一（地址截图识别）、课时完成入口
- [x] 图片场景二（纸质资料拍照建档）
- [x] 语音输入与语音播报
- [x] 手机号验证码登录、通知与回执
- [x] 教练设置页
- [ ] 真实短信服务商接入
- [ ] Redis 会话，支持多实例横向扩展
- [ ] 微信小程序端
- [ ] 学员自助改约

---

## 目录结构

```text
app/
├── main.py              应用入口、页面路由、中间件
├── agent/               LangGraph 状态图、工具、LLM 封装
├── api/                 auth · chat · schedules · calendar · map · lessons · notifications · profile · tts
├── db/                  ORM 模型与 Session
├── integrations/        map · sms · vision · asr · tts · email
├── services/            学员 · 课程 · 冲突 · 排课 · 通知
├── templates/           7 个 Jinja2 页面
└── static/              页面样式、脚本、字体、图片
scripts/                 init_db · seed · plan_week · geocode_students · fetch_models · chat_cli
models/                  ASR / TTS 权重（Release 分发，不入库）
Dockerfile · docker-compose.yml · requirements.txt · .env.example
```

---

<p align="right">
  <sub>驾途智排 · 让教练专注开车，排课交给 Agent</sub>
</p>
