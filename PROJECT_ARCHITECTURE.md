# 网球数据系统与 AutoTest 架构图谱

[AutoTest](https://github.com/05T1925/AutoTest_tennis_data_master_app) 维护设备执行与证据核验。[网球产品](https://github.com/annanliannan/tennis_data_master_app) 提供 App、业务服务、认证、数据模型和隔离数据库工具。下图以产品 `206b5e9` 上的私有练习为例，说明各层怎样确认同一个业务对象。产品模块与跨端集成见后续章节。

## AutoTest 执行与恢复

~~~mermaid
flowchart TD
    Plan["single_plan · 选例与环境快照"] -.-> Start["expo_go_readiness · 启动并验证项目"]
    Start --> Guest["activity_guest · 两次游客个人页与首页"]
    Guest --> Proof["guest-readiness.json · 有效期 900 秒"]
    Proof --> Recheck["重新持锁 · 核验身份并重走游客导航"]
    Recheck -->|只读回查| Observe["新观察 · 保留消费机会"]
    Recheck -->|正式使用| Reserve["登记收据与 run 的关联"]
    Reserve --> Runner["固定 Maestro · activity-prepare 及后续阶段"]
    Runner -->|UI 写操作| API["产品 API · 隔离 fixture"]
    API --> DB[(PostgreSQL 专用 schema)]
    API --> Journal["认证、Activity 与消息到达日志"]
    Runner --> Archive["RunRecorder · manifest 和原始阶段证据"]
    Runner -->|正常完成| Verify["原始业务核验"]
    Runner -->|确认成功后停住| Parent["supervisor · 核对屏障并终止 worker"]
    Parent --> Lookup["独立恢复 · GET 与只读事务"]
    Verify --> Archive
    Lookup --> Review["Activity 恢复判定"]
    Archive --> Review
    Journal --> Review
    Cleanup["独立清理回读"] --> Review
~~~

### 每一层确认什么

| 边界 | 入口与持久化事实 |
| --- | --- |
| 选例 | `single_plan.py` 将变更映射到场景。`doctor` 读取工具与设备快照，`plan` 返回 `execution=not_run`。实际运行另有收据。 |
| 游客与设备 | `device_lock.py` 按用户、平台与设备跨工作树互斥。`expo_go_readiness.py` 锁内检查唯一 Booted、Expo Go 54、API、Metro 与实际监听归属。入口受控打开项目，`activity_guest.py` 执行页面核验。 |
| 正式交接 | 传入 `--guest-receipt` 的 `activity-prepare` 在新的锁周期内复核、登记、执行。单独回查也会导航和截图，业务写入与消费次数均为零。 |
| 阶段 | `run_ios_expo_go_fixture_flow.py` 逐阶段持锁。`run_single_experiment.py` 在动作前写 `attempt-start.json`，结束后归集 receipt、JUnit、页面树和截图。`run_id` 对应 fixture，`request_id` 对应本场请求，`attempt_id` 对应一次阶段尝试。 |
| 业务 | 保存与删除各有不可覆盖的意图。`save-binding.json` 关联保存意图摘要与数据库读到的 Activity ID。删除前在“我的”内部训练列表核对 owner、标题、行内按钮和弹窗。底部训练页在该版本读取 mock 数据。 |
| 到达与状态 | fixture 分开记录认证、消息和 Activity 请求。请求到达、服务端生成响应、客户端看到结果是三个观察点。API 查询目标详情与列表，数据库按唯一行、owner、ID、软删除时间和关联视频数核验。 |
| 中断 | `activity_recovery_supervisor.py` 只在确认 JUnit、请求、阶段、设备与进程归属匹配时注入 `SIGKILL`。父进程通过管道取得已有会话，恢复期间仅做 GET 和只读事务。它独立确认 fixture 停止、设备锁释放、schema 和临时目录消失。 |

### 一张游客收据如何进入业务运行

1. **签发**　任务 D 的 `expo_go_guest_handoff_v1` 在启动成功后记录 `receipt_id`、安装容器、API、监听快照、SDK、项目根、bundle 字节数与摘要。`source_hashes` 覆盖 6 个文件，`evidence` 收录签发目录 `evidence/` 直属文件的摘要。子目录与后续回查材料须单独核对。
2. **核验**　`verify_guest_handoff` 在重新导航前检查有效期与已列出的摘要。监听比较 PID、端口、工作目录和端点集合。Metro 比较 SDK、项目、bundle 摘要及长度，允许 manifest 自身的动态字段变化。两轮核验之间设备锁已释放。
3. **占用**　正式路径先在当前工作树 `artifacts/.guest-readiness-consumed/` 按收据 ID 摘要独占建档，再在传入文件旁创建 `guest-readiness-consumed.json`。两个文件分别创建。中断时可能仅见一处记录。同一工作树内不同 run 共享登记目录，独立工作树各有自己的目录。
4. **关联**　任务 D 版先消费，再创建或读取业务 manifest。标记中的 `request_id` 取 `<run_id>:activity-prepare`，而新建 manifest 另生成 UUID。当前需按 run、设备和收据核对，正式交接与业务 request、attempt 的统一归档待任务 E 验证。

[任务 D 验收](docs/ACTIVITY_RECOVERY_ACCEPTANCE.md) 只覆盖到回查。图中的正式消费路径已有代码与离线测试，之前的 Activity 实测使用任务 C 流程。

### 归档入口与结果含义

- **Activity** 使用 `activity_recovery_adapter.py inspect` 读取原件。`recover` 追加 `.activity-recovery/NNNNNN.json`，核对前序收据摘要。正常场由 `run_single_experiment.py finalize` 归集。中断场保留原始 `started` 和 verifier 缺口，恢复结果与原始状态各自保存。[Activity 验收](docs/ACTIVITY_RECOVERY_ACCEPTANCE.md)
- **单端前台消息** 使用 `run_recovery_message.py` 和 `recovery_contract v1` 的七阶段日志、artifact index 与 `.recovery/`。A 经 API 发送，B 经 UI 接收。恢复按原 client message ID 查询，核对 B 的历史与唯一消息行。[消息恢复](docs/RECOVERY_MESSAGE_ACCEPTANCE.md)
- **独立原生双设备消息** 使用构建身份检查、双设备 runner 与 `finalize_run.py`。Expo Go 宿主身份只适用于 Expo Go 实验。[构建交接](docs/PRODUCT_BUILD_HANDOFF.md)

任务 C 的正常场 `9440cb45e5ba` 为 `passed`。中断场 `b9081acdc725` 的确认 JUnit 成功，但原始删除阶段未结束，故 `ui=unknown`、`status=evidence_incomplete`。独立业务和清理均通过且恢复写入为 0。复检时同时核对场景预期与原始状态。[运行说明](README.md)

## 1. 系统全貌

~~~mermaid
flowchart LR
    Player[Expo App 球员模式]
    Coach[Expo App 教练模式]
    Web[新版 Web 分析工作台]
    Legacy[web_legacy 旧分析与回放]
    Admin[Admin Web]
    API[FastAPI Backend /api/v1]
    CV[CV HTTP Service]
    DB[(PostgreSQL)]
    Media[(文件媒体存储)]
    Shared[shared 契约文档与共用逻辑]
    Config[scripts + 本机配置]

    Player --> API
    Coach --> API
    Web --> API
    Legacy --> API
    Admin --> API
    API --> DB
    API --> Media
    API --> CV
    CV --> API
    CV --> DB
    Shared -. contract reference .-> API
    Shared -. contract reference .-> CV
    Shared -. contract reference .-> Player
    Config -. launch/config .-> API
    Config -. launch/config .-> CV
    Config -. launch/config .-> Web
    Config -. launch/config .-> Player
~~~

Backend 是用户、认证、权限、业务对象、Post、社交、消息、课程、上传和管理 API 的事实入口。PostgreSQL 是应用运行时唯一数据库。媒体文件保存在配置的文件存储目录，数据库保存归属、状态、元数据和关联。CV 服务执行视频分析工作，不应被 App/Web 当作业务数据库或授权边界。图中的 shared 到应用连线表示契约文档被各消费者参考，不表示各语言运行时代码直接导入 shared。

新版 Web 是默认 Web 分析目标。web_legacy 保留旧分析和回放能力作为独立兼容界面。Admin Web 是独立前端，但复用 Backend 管理 API，不直接访问数据库。App 通过 Backend API 工作，不直接访问数据库或 CV 持久层。

## 2. 顶层目录职责

| 目录 | 所属面 | 主要责任 | 修改时要检查 |
| --- | --- | --- | --- |
| app/ | React Native / Expo | 球员与教练移动 UI、认证客户端、API 调用、导航和本地交互状态 | app/app 路由、api、auth、组件、模块 hook、App README 和相关逻辑/UI 测试 |
| backend/ | FastAPI | 公共与管理员 API、权限、业务事务、媒体生命周期、消息同步、分析任务协调 | 路由、schemas、service、PostgreSQL schema/Alembic、backend tests、shared API contract |
| cv/ | 视频分析服务与算法 | 解码、轨迹、分段、事件、分析产物、CV persistence 和 HTTP job service | cv README、pipeline contract、data schemas、模型环境和 CV tests |
| web/ | 新版分析 Web | React + TypeScript + Vite 的记录、上传恢复、视频详情和分析工作台 | web README、Playwright tests、Backend API contract |
| web_legacy/ | 旧 Web | 保留的分析/回放及兼容路径 | 仅在明确迁移/维护需求下修改，先核对旧行为 |
| admin/ | 管理 Web | 用户、Activity、Video、Post、教练申请等后台操作 | admin README、Backend admin API、权限和管理界面 build |
| shared/ | 跨模块契约 | API/data schema 文档、训练类型、计分逻辑和共用配置逻辑 | 所有生产消费者、契约文档和相关跨模块测试 |
| scripts/ | 开发与运行 | 配置加载、服务启动管理、数据库初始化、历史处理与开发工具 | scripts/tests、README 命令和配置模板 |
| config/ | 机器配置模板 | 端口、host、公网 API origin、运行环境样例 | example 文件和读取器；真实 network/backend/runtime 配置被忽略，不进 Git |
| docs/ | 产品与工程说明 | 产品规格、数据字典、模块设计、审计和测试方案 | 改动涉及的产品说明、API 契约、UI 命名注册表和模块计划 |
| model_lab/ | CV 实验与模型工具 | 模型调试、视频回放、标注比较 | model_lab README 与其开发依赖，不当成用户产品 API |
| backend/db/ 与 Alembic | 数据版本 | PostgreSQL 新库完整 schema 与现有数据库升级历史 | 迁移链、schema、新旧库、隔离 schema 验证和受影响服务行为 |

## 3. App 内部组织

App 使用 Expo Router 文件路由。app/app/ 主要是页面和布局；app/api/ 是后端客户端边界；app/auth/ 管理账户与会话；app/components/ 是 UI 公共组件；app/messages/、app/course/、app/teachingNotes/ 等承载领域逻辑；app/hooks/ 是跨页面状态和数据 hook；app/tests/ 包含纯逻辑、导航、静态契约和 Expo Web 流程测试。

| App 路由区域 | 用户职责 | 主要页面 |
| --- | --- | --- |
| /(tabs) | 球员主导航 | 首页、训练、创建入口、消息、我的 |
| /create* | 创建 | 发布 Post、创建练习/比赛/课程 Activity、视频选择上传 |
| /post/[id]、/activity/[id] | 社交与个人记录详情 | Post 详情、Activity/Video 详情及播放 |
| /chat/[id]、/messages/*、/friends/* | 消息和关系 | 私聊、群组创建、联系人和球友搜索 |
| /profile/*、/user/[id] | 用户资料 | 个人设置、编辑资料、标签、其他用户主页 |
| /course/* | 学员体验 | 我的课程、课程详情、周/月历 |
| /coach/(tabs) | 教练工作台主导航 | 首页、日程、学员、消息、课程 |
| /coach/course/*、/coach/curriculum/* | 教练教学管理 | 课程详情/编辑、课程体系、教学笔记 |
| /student/* | 教练学员管理 | 教学关系下的学员档案和邀请入口 |

路由归属会影响原生返回栈和 tab 状态。移动页面改动要同时检查 root Stack 和对应 Tabs layout，并运行 app/tests/coach_navigation.test.cjs 或相关导航测试。交互定位优先可访问名称与语义稳定 testID，测试不应依赖坐标或列表序号。

## 4. Backend 与数据流

Backend 入口 backend/app/main.py 装配 /api/v1 路由并管理生命周期。领域目录一般采用 router → schemas → service 的结构。路由处理 HTTP、鉴权依赖和序列化，service 承担业务校验、权限和数据库事务。变更时沿同一领域模块追踪读写，避免把业务规则写入 UI 或散落在路由函数。

~~~mermaid
sequenceDiagram
    participant App as App / Web / Admin
    participant API as FastAPI Backend
    participant DB as PostgreSQL
    participant CV as CV Service
    participant File as Media Storage

    App->>API: authenticated API request
    API->>DB: authorize and persist business state
    API-->>App: domain response + X-Request-ID
    App->>API: create upload intent / upload / complete
    API->>File: persist media and derived thumbnail
    API->>DB: update Activity, Video, Post or message-media state
    API->>CV: enqueue/submit analysis when applicable
    CV->>File: read authorized source through configured flow
    CV->>API: callback/result persistence contract
    CV->>DB: CV analysis persistence through its repository/schema
    App->>API: refresh status and retrieve authorized result
~~~

请求成功需要明确区分文件传输、媒体处理、业务对象提交和分析任务状态。上传达到 100% 不等于 Activity 已提交或 CV 已完成。API X-Request-ID 和脱敏 backend logs 可用于关联前后端排查。

### 重要业务边界

- Activity 属于一个用户。Video 通过 Activity 关联，Video 原素材与处理/分析状态不同。
- Post 是独立社交内容，可以引用来源 Activity，但发 Post 不应擅自改变原 Activity 隐私。
- Lesson 组织教练、学员、教学内容和 Schedule 场次。学生参与课程不要求有自己的视频。
- 教学关系不等于关注关系。学员标签绑定教练与学生之间的 relationship ID。
- 消息成员状态、未读、置顶、静音和隐藏是成员级；消息创建、客户端幂等和撤回必须经 Backend 权限及事务。
- CV/分析事件与球员分值来自分析链路。功能 E2E 检查任务流程，不代替算法准确性验收。

## 5. Shared 与契约来源

shared/ 不是新的业务后端，也不是可以自由复制类型的占位目录。shared/api-schema/*.md 记录公开 API 合约，shared/data-schema/ 维护 CV/网球数据形状，shared/constants/ 与 shared/training.py 提供共用枚举/常量，shared/scoring/ 维护多模块使用的计分代码。

字段、枚举、单位或跨端 payload 变更时，先查全局数据字典和对应 API schema，再同步 Backend、App、Web、CV 的真实消费者。web/src 的局部 TypeScript 类型只是客户端消费类型，不能擅自成为 canonical 合约。不要为 E2E 另造一套业务字段或 Mock 事实源。

## 6. 配置、启动和运行时依赖

仓库根 README 将服务端口和机器运行环境集中在被忽略的 config/network.json、config/runtime.json；backend DB 连接在被忽略的 config/backend.json 或环境变量。配置模板为版本控制内容，真实值为机器私有。App 的 public.apiBaseUrl 会随 Expo 配置进入客户端，不能放数据库口令、服务 token 或其他秘密。

| 服务 | 默认端口 | 运行入口 |
| --- | ---: | --- |
| Backend API | 8000 | node scripts/run_service.mjs backend 或受管 services.sh |
| CV HTTP Service | 8001 | node scripts/run_service.mjs cv 或受管 services.sh |
| 新版 Web | 8002 | npm run dev --prefix web 或 services.sh |
| Expo/Metro App | 8003 | npm run start --prefix app；此端口不是手机原生 App 监听端口 |
| Admin Web | 8004 | npm run dev --prefix admin 或 services.sh |
| model_lab | 8005 | bash model_lab/start.sh 或 services.sh |
| web_legacy | 8006 | 只在需要旧界面时单独启动 |

业务分析主线通常需要 Backend、CV、PostgreSQL、模型/视频依赖和可访问媒体。消息、Feed、用户、课程等模块的本地验证是否需要 CV 取决于路径。上传/消息媒体流程可能需要 ffmpeg 与 ffprobe。服务启动命令和健康检查应从根 README 及各模块 README 获取，不从服务器文档复制口令。

## 7. 测试资产和归属

| 测试位置 | 当前内容 | 适合新增的测试 |
| --- | --- | --- |
| app/tests/ | Node 逻辑、Router 结构、静态契约、Expo Web 浏览器流程 | 状态机、UI 组件行为、导航和平台无关逻辑 |
| AutoTest 的 maestro/、scripts/、tests/ | Android/iOS Maestro flow、游客及双设备 runner、原生构建身份 gate、统一 run manifest、cleanup finalizer、合成媒体与回归检查 | 新增场景和设备编排优先在 AutoTest 开发，通过 --app-repo 连接产品 checkout |
| AutoTest 的 adapters/tennis_backend/ | 开发模式双账号 fixture、只读核验、平台 API probe 与脱敏生命周期日志，导入产品 API 和 PostgreSQL helper | 本地夹具生命周期与产品版本适配 |
| 产品 backend/tests/ | FastAPI、PostgreSQL 隔离 helper、迁移、权限和性能 smoke | 业务/API 回归与共享 PostgreSQL helper 继续归产品仓库 |
| 产品 .maestro/ 与 mobile_message_fixture.py | b6b157f 中的旧测试资产暂留为迁移快照 | 后续测试开发使用 AutoTest，产品集成成熟后再统一处理旧副本 |
| web/tests/ | Playwright mocked/live backend 流程与测试媒体 | Web 分析与上传恢复，不用于证明原生 App |
| cv/tests/ | CV pipeline、模型、事件和算法边界 | 只在 CV 修改时补算法/服务测试，E2E 不替代 CV 正确性分析 |
| scripts/tests/ | Node 配置读取和服务管理测试 | 只测开发入口、配置验证与进程管理 |
| docs/development/* | 教练、教学笔记、迁移等模块测试计划/报告 | 每个大业务模块将业务验收标准保持在邻近文档 |

推荐每种事实只由最适合的测试层断言。Maestro 断言屏幕上的导航、输入、反馈和角色可见状态；Backend/API 测试断言授权、数据库状态、幂等和事务；Playwright 测 Web 页面；CV tests 验证算法。不要让 E2E 通过直接 SQL 操作取代产品 API，也不要只靠前端乐观状态断言服务端写入成功。

### iOS 入口

脚本 run-ios-smoke.sh 通过 ios-target.cjs 解析指定 checkout 的公开配置。默认入口检查产品 bundle ID，走 ios-guest-smoke.yaml 清状态启动。显式 --expo-go 入口另查本机 Metro manifest，结束专用模拟器上的旧宿主进程，按 exp URL 打开，走 ios-expo-go.yaml。两者共用 ios-guest-navigation.yaml，并用不同目录存放结果。Expo Go 的 bundle ID 仅属于宿主。

### 两仓库接入

AutoTest README 提供当前运行命令。产品路径由 --app-repo 显式传入，Expo 配置和后端业务模块从该路径加载，flow 与产物分别位于 AutoTest 的 maestro/ 和 artifacts/。产品配置仍有两处入口，App 读取 TENNIS_APP_NETWORK_CONFIG，后端读取产品 config/network.json，运行前核对两者 API origin 一致。

产品 `206b5e9` 提供 `login-verification-code`、`player-messages-tab`、`activity.title-input`、`activity.save` 和 `profile.activity.delete`。Profile 功能菜单的“设置”在两份 iOS 树中与父级聚合，仍需独立可访问性验收。详见 [定位审查](docs/ACCESSIBILITY_AUDIT.md)。

## 8. 开发变更检查清单

1. 识别改动是 App、Backend、API contract、数据库、Web、CV 还是运行配置，不从一个页面直接扩展到不相关层。
2. 阅读根 AGENTS.md 和涉及子系统 README、产品规格及现有测试。确认真实功能与未来计划的区别。
3. 先从当前 UI/API 追踪业务对象、权限、事务和共享契约。列出所有实际消费者。
4. 明确测试环境配置和数据所有者。每次 E2E 写操作使用隔离账号和 run_id，提供针对本次测试数据的清理方式。
5. 只修改必要层，并同步 canonical 文档。数据库变更按 Alembic 规则和现有 schema 流程处理。
6. 运行相关的逻辑、API/DB、Web 或 App 测试。运行受设备和环境限制的检查时记录实际证据，不把静态配置成功说成设备通过。
7. 审核 diff、配置凭据、fixture 清理目标、权限负向断言和是否破坏跨端契约。

## 9. 当前架构事实与待确认项

- 当前默认 App SDK 为 Expo 54 / React Native 0.81.5，Node 推荐 22 或 24 LTS。任务 C 与 D 均通过回环地址访问 Metro，实际监听均为通配地址。服务归属需结合监听套接字、PID 和项目根复核。
- App app.json 当前未见 Android package / iOS bundle identifier，App config 也未补充。构建设备测试前需查可信发布设置。
- Web 新版使用 React/TypeScript/Vite 和 Playwright；它不是 App 原生页面的验证替代。
- PostgreSQL 是运行数据库唯一选择；backend 与 CV 持久层共用 PostgreSQL 实例，但各自有 schema/repository 边界。
- 消息已有 REST sync/history/reconcile 与单实例前台 WebSocket wake-up；项目消息架构文档标注 APNs/FCM 未实现。
- 产品规格的早期现状摘要与后续正文/代码有时间差。新改动应更新真正受影响的文档，避免继续追加互相冲突的总览段落。
- 项目无仓库级 GitHub Actions workflow。新增自动化先盘点是否已有团队执行器，再避免重复建立 CI 平台。

## 10. 主要入口文档

- 项目约束与产品规格：[AGENTS.md](https://github.com/annanliannan/tennis_data_master_app/blob/main/AGENTS.md)、[README.md](https://github.com/annanliannan/tennis_data_master_app/blob/main/README.md)、[PRODUCT_FEATURE_SPEC.md](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/PRODUCT_FEATURE_SPEC.md)。
- 数据与 API：[全局数据字典](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/data/tennis_global_data_dictionary.md)、[shared/api-schema](https://github.com/annanliannan/tennis_data_master_app/tree/main/shared/api-schema)。
- App/分析迁移：[App README](https://github.com/annanliannan/tennis_data_master_app/blob/main/app/README.md)、[Web 到 App 迁移审阅](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/development/WEB_TO_APP_MIGRATION_REVIEW.md)。
- 课程/教学：[教练系统测试计划](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/development/coach-system/COACH_SYSTEM_TEST_PLAN.md)、[教学笔记测试计划](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/development/teaching-notes/TEACHING_NOTE_TEST_PLAN.md)。
- 消息：[消息技术框架](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/messages/MESSAGE_MODULE_TECHNICAL_FRAMEWORK.md)、[实时架构](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/messages/MESSAGE_REALTIME_PUSH_ARCHITECTURE.md)。

## 11. Task E 游客收据与 Activity 归档

正式 Activity 准备必须显式消费 Task D 的 `guest-readiness.json`。`guest-handoff-v1` 在同机同用户设备锁目录登记 receipt，状态按 `registered -> dispatched -> confirmed` 迁移。同一 receipt 在复制工作树、并发进程、错 run 或中断场景最多只有一个正式登记者。单边或损坏 marker 只产生诊断，不删除 marker，也不重试业务动作。

`RunRecorder._collect()` 将 `guest-handoff.json` 与 `guest-handoff-state.json` 作为根收据加入 manifest evidence index。两份文件沿用其嵌套 registration/state 身份，由 `inspect_single_run.py` 校验 run、request、attempt、设备、项目、bundle 与游客 receipt 摘要。历史数据库收据使用 `database_read_only=true` 时，Activity recovery adapter 仍可作为只读 lookup 复核。

Task E 的真实归档位于 `artifacts/ios-run/task-e-47eaa92a433f-retry/`。它保留首次私有目录权限失败、正式准备 JUnit、保存和删除阶段的 hierarchy/截图、服务端 Activity arrivals、保存绑定、数据库软删除和 cleanup receipt。正式 finalize 只有在 UI、API、数据库、cleanup 和交接归档均完整时才通过。
