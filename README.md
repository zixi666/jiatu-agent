# 驾途智排 Agent

汽车陪练教练智能助手：通过对话完成「建档 → 排课 → 通知 → 回执确认」业务闭环。

## 当前功能

- **教练登录**：手机号 + 验证码，签名 Cookie 会话；开发模式验证码直接显示并自动填入。
- **设置页**：登录后可维护姓名、手机号、出发点地址、上下班时间、每日最大授课时长；出发点变更时会重新解析坐标。
- **对话 Agent**：LangGraph 多 Agent 编排（确认节点 + 调度器 + 学员/课程/排课专职 Agent + 通用兜底），支持查学员、改学员资料、改学员状态、加课、改课、取消课、删除课程、按状态查课、个人行程、排课；写操作先生成确认卡，A/B/C 确认后才落库。
- **排课页**：选周期、勾学员、配置时长与周次，CP-SAT 求解后按天展示方案，确认落库；支持学员硬性/软性时间偏好。
- **日历页**：按天展示课程与时间分布，支持前后切换、日期选择、当前时间线；窄屏切换为日程列表。
- **地图页**：以教练出发点为中心展示学员点位，地图可拖动缩放；坐标读库不重复调用地理编码，未配置 JS Key 时降级为点位清单。
- **今日路线**：地图页按当天课程时间顺序，从出发点依次连线到当天有课的学员（高德驾车路径规划），每段标注公里数与耗时，右侧汇总当天总里程与总耗时；无当天课程时不显示路线。
- **学员建档**：姓名、手机号、地址、购买课时必填；课程通知发送到学员手机号。
- **图片识别**：上传图片自动判断场景——识别到姓名/手机号按学员资料生成建档输入，否则回退地址识别并解析坐标；支持 Mock、OpenAI 兼容和 TeleAI 星辰多模态。
- **图片场景二**：纸质登记表/名片拍照识别姓名、手机号、地址、购买课时、时间偏好，教练确认后直接建档。
- **语音输入**：对话页点麦克风录音，浏览器转 16k 单声道 PCM，TeleAI 短语音识别后自动发送；最长 60 秒。
- **语音播报**：右上角可开关自动播报，回复会用浏览器中文语音朗读；每条回复也可点「朗读」重播。
- **课时累计入口**：日历点课程打开详情，可「完成课程」累计课时或「撤销完成」回退；课程支持两段式确认删除。
- **按状态查课**：对话可按 pending / confirmed / completed / cancelled 或中文状态过滤课表。
- **个人行程**：对话创建/修改/取消吃饭、休息等行程，按 30 分钟粒度；日历单独样式展示，排课自动避让，不占教学课时、不发通知。
- **短信通知闭环**：排课落库后发送 Mock 短信，学员通过回执链接或页面按钮确认/取消；发送失败自动重试，排课页可手动重试；已确认课程改期/取消自动通知学员。
- **数据隔离**：学员、课程、通知均按 coach_id 隔离；页面需要登录。

## 技术栈

- Python 3.14 + FastAPI + Jinja2
- MySQL 8（远程实例）+ SQLAlchemy 2.x
- LangGraph + OpenAI 兼容模型
- OR-Tools CP-SAT
- 高德地图（可切 Mock）+ 地图缓存
- 原生 HTML/CSS/JS，无 Node 构建链

## 目录结构

```
app/
  agent/         LangGraph 状态图、工具、LLM 封装
  api/           对话、排课、日历、地图、通知、登录接口
  db/            ORM 模型与 Session
  integrations/  地图、短信渠道
  services/      学员、课程、冲突、排课、通知
  templates/     登录、对话、排课、日历、地图、设置、回执页
  static/        页面样式、脚本、字体与图片
scripts/         建表、种子、快速检查、命令行对话
tests/           服务层、Agent、登录、通知测试
docs/            领域模型、ER、对话状态、选型、排课模型
design/          视觉方向与截图
```

## 快速开始

```powershell
# 1. 虚拟环境
.\.venv\Scripts\Activate.ps1

# 2. 安装依赖
pip install -r requirements.txt

# 3. 环境变量
Copy-Item .env.example .env

# 4. 建表（开发期新增表时重复执行）
python -m scripts.init_db

# 5. 种子数据（会清空 coaches/students/lessons/coach_accounts）
python -m scripts.seed

# 6. 启动
uvicorn app.main:app --reload
```

打开 http://127.0.0.1:8000/login。

**登录演示账号**：`13800000000`，获取验证码后登录；开发模式下验证码会显示并自动填入。

## 离线 Demo（推荐）

远程数据库不稳定时，用独立 SQLite 库演示，不依赖 MySQL：

```powershell
$env:DATABASE_URL='sqlite:///./data/day7_demo.db'
$env:MAP_PROVIDER='mock'
python -m scripts.init_db
python -m scripts.seed
uvicorn app.main:app --reload
```

打开 http://127.0.0.1:8000/login，用 `13800000000` 获取验证码登录。种子数据以运行当天为基准：明天有 3 节课，学员 5 位、教练 1 位；重复执行会重置演示库。

## 生产部署（Docker + Nginx）

前置：服务器已安装 Docker / Docker Compose，MySQL 可用且已建好 `jiatu` 库。

```bash
# 0. 把项目上传到 MySQL 所在服务器（推荐同机部署，数据库访问走本机回环）
# 服务器需安装 Docker 与 Docker Compose

# 1. 准备配置（.env 不要提交到仓库）
cp .env.example .env
# 修改：APP_ENV=dev（先验证登录流程）、SESSION_SECRET=随机长字符串、
#       APP_BASE_URL=https://你的域名
# DATABASE_URL 指向同机 MySQL：容器内用 host.docker.internal:13306
# 例：mysql+pymysql://root:密码@host.docker.internal:13306/jiatu?charset=utf8mb4

# 2. 构建并启动
docker compose up -d --build

# 3. 首次建表
docker compose exec app python -m scripts.init_db

# 4. 健康检查
curl http://127.0.0.1:8000/health

# 5. 打开 https://你的域名/login，用手机号获取验证码并登录
# 6. 登录流程确认后，把 APP_ENV 改成 prod，重启：
docker compose up -d
```

Nginx 反向代理参考 `deploy/nginx.conf.example`，证书用 certbot 或宝塔申请。

没有域名时可以先按 IP 暴露：应用容器用 `APP_BIND_HOST=127.0.0.1`、`APP_HOST_PORT=8011` 启动，Nginx 增加一个 `server_name 你的服务器IP` 的 80 端口站点，`proxy_pass http://127.0.0.1:8011`。这种方式没有 HTTPS，正式使用前建议换成域名 + 证书。

同机部署后，数据库查询会从公网往返变成本机回环，学员列表、排课和日历读取都会恢复到毫秒级。

注意：

- 必须单 worker：登录验证码与 LangGraph 会话都保存在进程内存；要多实例需先接 Redis。
- 不要一上来设 `APP_ENV=prod`：先用 `dev` 验证登录与验证码流程，再切 `prod`。
- 当前短信渠道是 Mock：生产环境需要接入真实短信服务商，否则 `prod` 下收不到验证码。
- `SESSION_SECRET` 必须替换默认值，否则会话签名可被伪造。

## 演示路径

1. **登录**：手机号 `13800000000` → 获取验证码 → 登录，进入对话页。
2. **对话查询**：输入「查一下张伟还剩多少课时」。
3. **对话写操作**：输入「给张伟明天上午 9 点加一节 60 分钟的课」，出现 A/B/C 确认卡，点 A 落库。
4. **排课**：进入 `/schedule`，勾选学员，求解方案，确认并落库。
5. **通知**：落库后点「发送通知」，Mock 短信打印到服务端控制台；页面出现通知卡。
6. **回执**：打开回执页或点「模拟确认」，课程状态变为 confirmed；课程随后出现在 `/calendar`。
7. **日历**：切换日期查看当天课程与通勤分布。
8. **地图**：进入 `/map`，以教练出发点为中心查看学员分布，点右侧清单可定位到对应点位。
9. **设置**：进入 `/settings`，修改姓名、手机号、出发点与授课时间，保存后立即生效。

## 测试

```powershell
python -m pytest -q
```

当前：`128 passed`。覆盖冲突校验、排课求解与落库、时间偏好解析与硬/软约束、Agent 确认词与工具动作、多 Agent 分流、学员资料修改与状态流转、个人行程、课程删除与状态查询、手机号验证码登录、会话签名、短信通知发送/重试/回执与自动通知、地图点位读取、图片地址识别与学员资料识别（含 TeleAI Provider）、语音识别、课程完成与课时回退。

## 环境变量

见 `.env.example`。关键项：

- `DATABASE_URL`：MySQL 连接串
- `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`：模型配置
- `MAP_PROVIDER=mock|amap`、`AMAP_API_KEY`（服务端地理编码/驾车）
- `AMAP_JS_API_KEY`、`AMAP_JS_SECURITY_CODE`（浏览器地图，需在高德控制台创建 Web端 JS API Key）
- `SMS_PROVIDER=mock|aliyun`、`APP_BASE_URL`（回执链接前缀）、`SMS_MAX_RETRIES`、`SMS_RETRY_DELAY_SECONDS`
- `ASR_PROVIDER=mock|teleai`、`TELEAI_APP_ID`、`TELEAI_ASR_URL`、`MOCK_ASR_TEXT`（语音识别）
- `TTS_PROVIDER=browser`（浏览器语音合成，前端使用 Web Speech API）
- `VISION_PROVIDER=mock|openai|teleai`、`VISION_MODEL`、`TELEAI_API_KEY`、`TELEAI_VISION_URL`、`MOCK_OCR_ADDRESS`、`MOCK_OCR_MODE=address|student`（图片识别）
- `SESSION_SECRET`、`DEMO_COACH_PHONE`

## 已知限制

- 登录验证码存在进程内存，适合单进程开发；生产需 Redis/数据库。
- 短信渠道目前是 Mock，只打印控制台；正式环境需接入真实短信服务商。
- 学员必须填写手机号才能收到课程通知；历史数据中手机号为空的学员需要先补全。
- 远程 MySQL 与高德地图偶发超时；地图首次排课可能需要几十秒。
- 高德 Web服务 Key 若开启「数字签名」，需在控制台配置签名密钥或在服务端实现签名；否则地理编码/驾车会报 `INVALID_USER_SIGNATURE`。
- 语音播报依赖浏览器语音合成和系统中文语音包；录音需要 localhost 或 HTTPS 环境。

## 开发进度

- [x] Day 1 项目骨架与设计文档
- [x] Day 2 数据表、学员/课程 CRUD、冲突校验
- [x] Day 3 地图接入与缓存
- [x] Day 4 CP-SAT 排课求解
- [x] Day 5 LangGraph 编排、多轮对话与多页应用
- [x] Day 6 短信 Mock 与学员回执闭环
- [x] Day 7 自动化测试、README 与 Demo
- [x] 图片场景一（地址截图识别）与课时完成入口
- [x] 图片场景二（纸质资料拍照建档）
- [x] 语音输入（TeleAI 短语音识别）与语音播报（浏览器 TTS）
- [x] 手机号验证码登录、Mock 短信通知与回执
- [x] 教练设置页（资料、出发点、授课时间）