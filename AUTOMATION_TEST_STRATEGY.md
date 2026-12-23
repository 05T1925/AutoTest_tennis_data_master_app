# 网球数据系统 App 自动化测试调研与路线图

本方案基于项目代码、产品文档、现有测试和公开工具资料，面向 Expo React Native App 的功能操作和前后端闭环。按需求，不验证网球分析指标或 CV 算法输出的数值准确性。分析相关检查只覆盖上传、任务状态、结果页导航和失败恢复。
项目目录职责、数据流和各测试资产归属见同仓库的 PROJECT_ARCHITECTURE.md。
AutoTest 为测试开发主仓库，当前可运行入口见 README.md，AI 设备操作方案见 docs/AI_TESTING_APPROACH.md。flow、编排和夹具适配器均在本仓库迭代，产品 checkout 通过 --app-repo 接入。
首阶段 Maestro 游客 smoke 的执行提示语见 EXECUTION_PROMPT.md。当前设备与双账号消息里程碑的执行提示语见 NEXT_PHASE_EXECUTION_PROMPT.md。

## 1. 调研结论

App 使用 Expo SDK 54、React Native 0.81、Expo Router 和 TypeScript。当前页面覆盖球员首页、训练入口、动态发布、球友搜索、私信、个人资料、活动与视频、球员课程，以及教练工作台、学员、课程、课程体系、日程和教学笔记。后端是 FastAPI 与 PostgreSQL，消息包括 REST 同步、历史、reconcile 和前台 WebSocket 唤醒。

现有测试包括 App Node/TypeScript 逻辑与导航检查、静态契约检查、Expo Web 流程、Web 分析工作台 Playwright，以及后端 API、隔离 PostgreSQL schema、迁移、媒体和权限测试。已增加根目录 Maestro 游客 smoke 与本地双账号消息 fixture，但尚无 Android 模拟器执行证据；Detox/Appium 配置和仓库级 GitHub Actions workflow 也未发现。现有结果仍无法证明真实 Android/iOS 页面操作、系统权限弹窗和原生媒体选择行为可用。

建议保留现有测试分层，以 Maestro 添加黑盒移动端流程，以只读 API 查询独立核验重要写操作。AI 可协助提出场景、生成 YAML 草稿、分析失败证据和发现覆盖差距。执行结果必须由可重复的 UI 与 API 条件判定。

产品的核心业务边界应体现在 fixture、断言和清理中。视频是原始素材，Activity 是用户自己的网球记录，课程是教练与学员的教学场景，Post 是用户主动发布的社交内容。

产品规格中的较早代码摘要与后文及当前代码部分不一致。飞书短期开发计划页目前无正文。实现状态以当前 App 路由、API、模块测试计划和近期测试报告为准。规划中的分析 App 接入、视频批注和战术功能先列为候选，不能计作已实现覆盖。

## 2. 功能范围

| 领域 | 当前适合纳入的操作 | 检查重点 |
| --- | --- | --- |
| 登录与资料 | 手机开发登录、会话恢复、编辑资料/头像、退出和登录失效 | 身份、来源返回、退出后个人数据不可访问 |
| 首页与动态 | 推荐/关注/附近、详情、赞、评论、收藏、发布和个人页回看 | Feed/详情一致、状态反馈、未登录提示 |
| 球友关系 | 搜索球友、查看主页、关注、互关联系人、消息请求 | 关系变化、请求接受/拒绝及权限 |
| 消息与通知 | 文本/图片/视频、未读/已读、搜索、撤回、重试、分享卡片 | 收发账号、会话摘要、未读水位、权限和持久化 |
| 活动与视频 | 无视频记录、多视频上传、草稿保护/取消、详情和播放 | 类型、数量、可见性、状态、失败恢复和清理 |
| 球员课程 | 课程列表、周/月历、日期切换、详情和关联活动 | 课表一致、分页、空态、刷新和重试 |
| 教练身份与学员 | 申请状态、搜索邀请、接受/拒绝、档案、关系和标签 | 身份门控、教练之间及学员权限隔离 |
| 教练课程与日程 | 单人/多人课程、编辑、节点树、排课、冲突、完成/取消 | 参与者、课程/场次状态、历史保留和返回上下文 |
| 教学笔记与标签 | 新建/编辑/冲突/草稿恢复、媒体、标签 CRUD 和筛选 | 版本、关联、AND/OR 筛选、创建人权限 |
| 系统与异常 | 无网、慢网、错误、前后台、权限拒绝、键盘、系统返回 | 明确加载/失败/重试，不能假成功 |
| 后续分析接入 | 上传、排队、处理中、失败恢复、进入详情 | 只验证功能状态，不断言分析指标数值 |

未来视频批注、战术板、训练真实数据和分析 App 接入，应在代码落地后按实际页面与 API 增补流程。未实现能力不能虚构为自动化覆盖。

## 3. 测试分层与工具

| 层级/工具 | 作用 | 选择依据 |
| --- | --- | --- |
| App/后端单测与集成 | 状态机、筛选、日期/时区、重试、权限、事务和迁移 | 延续现有 Node、TypeScript、Python、隔离 PostgreSQL 测试 |
| Playwright | Web 工作台和 Expo Web | 继续覆盖 Web，不能替代原生 iOS/Android |
| Maestro | Android/iOS 黑盒端到端 UI | 首选。YAML、系统无障碍语义、自动等待、Studio 辅助编写、支持 React Native/Expo |
| Detox | React Native 深度集成与同步 | 若 Maestro 在原生构建、长任务或媒体场景有持续能力缺口，再做小范围验证 |
| Appium | 多平台与驱动生态 | 设备/平台矩阵很广或团队已有 Appium 能力时再评估 |
| EAS Workflows/Maestro Cloud | 构建和云设备执行 | 本地稳定后，按并发、设备覆盖、费用和维护成本评估 |

Maestro 通过平台可访问性树操作控件。项目已有部分 accessibilityLabel，可继续补充语义稳定的 testID，优先覆盖登录输入、联系人行、发送消息、发布动态、保存活动、课程行。testID 表达控件用途，不包含用户姓名、动态文案或数据库 ID。面向用户的状态仍用可访问标签断言。

EAS Maestro 示例的构建 profile 需要 Android APK 或 iOS Simulator App，并在 Maestro flow 声明 appId。当前 app/app.json 没有声明 android.package 或 ios.bundleIdentifier，app/app.config.ts 也没有补充它们。Android Emulator 本地准备可先进行，但原生构建和 EAS flow 需先查找现有发布/签名配置并确认稳定 ID。若整个代码与发布记录都没有可信 ID，必须明确报告并取得产品方决定，不能猜一个值。EAS Workflows 触发 GitHub PR 还要求 Expo 项目关联 GitHub 仓库。远端关联、创建 Expo 项目或云构建接入不属于本地 Maestro 文件配置本身。

Expo SDK 54 支持 development build 及 Android Emulator/iOS Simulator。回归应以固定依赖和项目自身原生构建为基线，Expo Go 仅用于开发试跑。待模拟器流程可靠后再加入真机专项。

## 4. 高价值用户旅程

### P0 首轮设备回归

1. 登录与恢复：冷启动、手机号登录、打开个人页、重启恢复、退出后回到未登录状态。
2. 双端私聊：A 给 B 发带运行标识的消息；B 收到并打开；API 确认 sender、conversation、正文和仅一条持久化记录。
3. Post 闭环：A 发布文字或小图动态，Feed 和个人页能重新看到，B 按可见性授权查看。
4. Activity/视频闭环：创建无视频练习记录；用固定小 MP4 创建带视频 Activity，检查上传、完成提交、个人列表和详情。
5. 权限负向：B 不能打开 A 私有 Activity/Video；已删、失效或无权的引用不能展示旧内容。

### P1 社交、消息异常和球员课程

- 搜索/关注后出现在互关联系人，陌生人消息请求接受与拒绝。
- 通知与聊天未读计数、已读、早期消息、搜索和撤回。
- 断网、重连、发送失败重试和幂等验证，最终不重复写入。
- 消息媒体选择、发送、取消与重试。
- 球员查看周/月课表、打开详情和关联 Activity，覆盖空列表与错误重试。
- B 后台或离线后恢复，确认 REST history/reconcile 可补齐消息。

### P2 教练工作流

- 教练邀请学员、学员接受、教练建单人/二人/团体课。
- 筛选、修改和取消课程/日程，覆盖相邻、冲突、跨日/月、完成及历史保留。
- 编辑课程体系节点后检查课程和教学笔记关联及逐层返回。
- 学员档案、标签、笔记版本冲突和媒体权限，检查不同教练隔离。
- 创建表单在返回键、网络失败、重复点击下保持一致。

### P3 真机和未来能力

- iOS/Android 相册与定位权限差异、视频播放方向、键盘、系统返回、后台恢复。
- 分析接入后验证排队、完成/失败状态和详情导航，不验证指标准确性。
- 视频批注、战术板和数据系统 App 化时新增真实主流程和异常用例。

## 5. 双账号消息 E2E 设计

使用两台 Android 模拟器，或 Android + iOS。fixture 预建 A、B 和所需关系，运行时生成唯一 run_id。B 在发送前已登录并保持前台，才能覆盖前台实时接收。

流程为：fixture 准备 A、B 和关系；Maestro-A 登录并打开 B 会话，发送带 run_id 的消息；Maestro-B 等待会话摘要或未读变化，打开会话并断言正文；只读 API 确认恰有一条对应消息、发送者为 A、会话包含 A/B；最后按 run_id 清理或保留有期限的隔离记录。

另建 B 离线/后台后的恢复场景。服务端保存、B 的 UI 更新、OS Push 送达是三个独立结果。当前架构文档指出 APNs/FCM 尚未实现，不把系统 Push 作为当前通过条件。

## 6. 环境、测试数据与清理

- 本机、CI、共享测试服务器分别使用 API 地址、数据库 schema、媒体目录和测试账号。配置和凭据不提交到 Git。
- 准备普通球员 A/B、认证教练 C、学员 D/E，需要时再有第二名教练。手机号和验证码由 CI Secret 或测试环境注入。
- 用测试 fixture 创建关系、课程和媒体元数据，API 断言保持只读。每个写操作加 run_id，避免重跑命中旧数据。
- 维护小型固定 PNG/MP4，记录文件哈希和用途。另用定期弱网用例覆盖较大文件。
- 模拟器控制权限和固定测试位置，不使用员工真实位置、照片或个人账号。
- 并行作业使用独立 schema、账号命名空间和媒体目录。清理失败保留证据并报告，不清空共享数据库。
- E2E 不连接生产身份服务、真实 Push 或真实用户内容。无法在模拟器验证的系统行为进入真机专项。

开发固定验证码只适用于隔离测试环境，不能进入发布构建。测试服务凭据不要写入流程 YAML、示例输出或版本库。

## 7. 稳定性和失败证据

失败时保留 Maestro 命令日志、截图/录屏、App build ID、OS、后端 request ID 和 run_id。项目已有请求 ID 诊断机制，可用于关联前后端证据。失败先保留为失败，经诊断后允许有界重跑，不使用无限重试掩盖回归。

等待页面条件或控件状态，不用固定长 sleep 同步。选择器优先 testID 或可访问标签，不依赖屏幕坐标、动态时间或列表序号。媒体和网络任务有明确超时，并保留服务端状态作为诊断证据。

正向操作要配权限反向断言，例如另一账号不可见、未授权操作被拒、删除/失效引用不可打开。破坏性操作只针对隔离测试数据。

## 8. AI 的职责

AI 可从产品规格和真实路由提议场景，生成 Maestro YAML 初稿和 testID 建议；也可根据截图、日志、request ID 分类失败，汇总模块覆盖，并找出文档与代码差异。生成和修复的流程应作为代码评审内容，依赖稳定断言确认。

AI 不单独判定通过/失败，也不在共享服务器上自行探索并执行未知写操作。敏感测试数据不发送给未获批准的模型服务。

## 9. 实施路线

### A. 基线

1. 固定 Node/依赖环境，验证 SDK 54 development build 和独立测试 backend 可用。
2. 固定 Maestro CLI 版本，在 Android 模拟器跑通启动、登录和页面断言。
3. 为登录、创建、消息、Feed、活动和课程关键控件补充稳定无障碍标签/testID。
4. 建立 fixture 初始化/清理约定和媒体样本。
5. 将现有 App Node、TypeScript 和后端测试命令纳入 CI job。

### B. P0 闭环

完成会话恢复、双端消息、Post 发布、活动/视频上传和私有数据隔离。本地连续运行以识别不稳定定位，再接入 CI。

### C. 功能扩展

添加关系、通知、消息异常、球员课程、教练学员、课程日程、标签与笔记流程。固定 fixture 覆盖分页、空态、错误、重试和权限边界。

### D. 真机和发布质量

加入 iOS Simulator 和发布前真机矩阵，覆盖权限、弱网、后台恢复、键盘、媒体方向。按维护成本评估 EAS Workflows、Maestro Cloud 或设备云。Expo 的 EAS Maestro 示例使用 e2e-test build profile 生成 APK/Simulator App，再由 .eas/workflows/*.yml 中的 Maestro job 执行 .maestro/*.yml。PR 自动触发需将 GitHub 仓库链接到 Expo 项目。只有本地流程稳定且 Expo 项目/平台 ID 已确认后，再接入云执行。

### 下一阶段执行入口

产品 b6b157f 中的 flow、两个运行器和测试 fixture 入口已迁入 AutoTest，以本仓库为后续维护入口。本地 PostgreSQL/API 验证来自产品阶段，iOS Expo Go 游客流程已实际覆盖关注、登录、消息、我的和创建菜单，原生 iOS/Android 构建及双端 UI 尚未执行。下一阶段先完成 Agent + Maestro MCP 探索 PoC，再复核跨仓 fixture 与可信构建，执行前台消息和后台恢复。执行细节见 NEXT_PHASE_EXECUTION_PROMPT.md。

## 10. 首轮交付验收

- 同一 Android development build 能由本机和 CI 使用同样配置构建。
- Maestro 可从清洁状态执行登录，失败时保留截图/日志。
- 双账号消息可重复运行，UI 与只读 API 确认正确归属和只写入一次。
- Feed/Post 与 Activity/视频各至少有一条创建或发布闭环。
- 至少一个跨账号私有资源不可见用例通过。
- 写操作按 run_id 隔离且有清理策略，不污染共享数据库和账号。
- 没有固定长等待和无限重试。
- CI 报告分别列逻辑/API、Web UI、Android UI 和待真机验收能力。

## 11. 调研来源

- 项目： [仓库 AGENTS.md](https://github.com/annanliannan/tennis_data_master_app/blob/main/AGENTS.md)，[产品规格](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/PRODUCT_FEATURE_SPEC.md)，[App README](https://github.com/annanliannan/tennis_data_master_app/blob/main/app/README.md)。
- 现有测试： [App tests](https://github.com/annanliannan/tennis_data_master_app/tree/main/app/tests)，[Playwright 配置](https://github.com/annanliannan/tennis_data_master_app/blob/main/web/playwright.config.ts)，[教练系统测试计划](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/development/coach-system/COACH_SYSTEM_TEST_PLAN.md)，[教学笔记测试计划](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/development/teaching-notes/TEACHING_NOTE_TEST_PLAN.md)。
- 消息： [模块技术框架](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/messages/MESSAGE_MODULE_TECHNICAL_FRAMEWORK.md)，[实时架构](https://github.com/annanliannan/tennis_data_master_app/blob/main/docs/messages/MESSAGE_REALTIME_PUSH_ARCHITECTURE.md)。
- 工具： [Maestro 文档](https://docs.maestro.dev/)，[Maestro 仓库](https://github.com/mobile-dev-inc/maestro)，[Detox 文档](https://wix.github.io/Detox/)，[Detox 仓库](https://github.com/wix/Detox)，[Appium 文档](https://appium.io/docs/en/latest/)。
- Expo： [Development Builds](https://docs.expo.dev/develop/development-builds/introduction/)，[Android Emulator](https://docs.expo.dev/workflow/android-studio-emulator/)，[iOS Simulator](https://docs.expo.dev/workflow/ios-simulator/)，[EAS Workflows Maestro E2E](https://docs.expo.dev/eas/workflows/examples/e2e-tests/)，[EAS Workflow syntax](https://docs.expo.dev/eas/workflows/syntax/)。

## 调研限制

依据为可读取的 GitHub 代码与文档、测试计划/报告和公开工具文档。没有登录测试服务器、运行 iOS/Android 模拟器或使用测试账号。因此，设备构建耗时、服务器可达性、原生权限弹窗与双端消息流程需要在阶段 A 验证。
