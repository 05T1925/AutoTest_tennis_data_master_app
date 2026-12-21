# App 自动化测试下一阶段执行提示语

把本文件交给执行窗口。本阶段从真实 Android 设备验收开始，目标是完成游客启动检查和双账号文字消息闭环，并建立可清理的本地后端 fixture。不要把未执行的 YAML 或静态检查报告成端到端通过。

执行前先阅读本文件、同目录的 AUTOMATION_TEST_STRATEGY.md、PROJECT_ARCHITECTURE.md 和第一阶段的 EXECUTION_PROMPT.md。目标产品仓库为 https://github.com/annanliannan/tennis_data_master_app.git。

## 当前基线

- 第一阶段 Maestro 基础在产品分支 codex/app-maestro-foundation，提交 bf857b2。该分支已推送到产品仓库。
- 分支包含根目录 .maestro/android-guest-smoke.yaml、运行脚本和本地指南。流程检查游客首页、关注登录提示及登录页关闭返回。
- 产品 app.json 与 app.config.ts 没有已确认的 android.package。不能自行猜包名。iOS bundle identifier 也未确认。
- 上一轮本机检查中，JDK 17 已安装但默认 Java 为 11；adb 可用，Maestro CLI、Android Emulator 命令及已启动模拟器不可用。开始任务时重新检查。
- 当前后端已有 backend/tests/postgres_test_support.py 的隔离 PostgreSQL schema harness、backend/tests/coach_system_web_fixture.py 的 development-only 服务 fixture，以及 backend/tests/message_sync_postgres.py 的双账号消息、关注关系和消息同步 API 测试模式。
- 消息当前使用 REST 历史/恢复能力、App 前台轮询和已接入的 WebSocket 唤醒。APNs、FCM 和真实系统 Push 不在本阶段验收范围。

## 目标与交付

在本地隔离环境完成以下结果：

1. 用可信的原生 Android package、本地 debug build 和专用模拟器执行现有游客 Maestro smoke。
2. 在 backend/tests/ 下增加或完善仅供本机开发使用的移动端 E2E fixture，创建隔离 PostgreSQL schema、两个合成账号和满足产品消息权限的关系，并在退出时确认本次 schema 已移除。
3. 用两个专用 Android 模拟器和 App 正常登录流程执行 A 给 B 发送带唯一 run_id 的文字消息。B 在前台看到该消息，隔离数据库中确认消息只写入一次，发送者、会话和正文均正确。
4. 若前台闭环稳定，再验证 B 进入后台、A 发消息、B 返回前台后通过产品已有恢复路径收到消息。只验收 UI 与 REST/同步状态，不声称 Push 已送达。
5. 交付可复制命令、失败产物位置、准确检查结果和仍受阻的事项。

本阶段只实现游客启动和单向文字私聊。图片/视频消息、群聊、撤回、未读角标、Post、Activity/视频、教练流程、iOS、CI 和云设备均留待后续阶段。

## 开始前复核

1. 分别检查工作目录、HEAD、分支、远端和已暂存/未暂存内容。保留所有现有改动。产品工作从 codex/app-maestro-foundation 最新远端 HEAD 开新工作分支，不能改写 main 或覆盖产品分支上的其他工作。
2. 读取仓库 AGENTS.md、根 README、app/README.md、backend/README.md、app/package.json、app/app.json、app/app.config.ts、消息模块技术框架、实时架构、相关 App 页面和后端 PostgreSQL smoke。
3. 搜索全部可信的应用 ID 来源，包括 release 分支、原生工程、签名/发布配置和历史构建配置。只有证据明确的 Android package 可用于构建。没有证据时取消任何会询问包名的 Expo 命令，并在继续 fixture 工作后报告此依赖。
4. 检查 JDK 17、Android SDK 组件、系统镜像、模拟器、adb 设备、Maestro 2.14.0、Node 22/24、Expo 依赖和本地 PostgreSQL。读取状态即可。缺少工具时提供准确准备步骤，不通过系统界面安装软件。
5. 复核产品 Maestro 脚本、临时网络配置及游客 YAML。确认两个终端都指向同一配置文件。Android Emulator 访问宿主机 API 使用 10.0.2.2；API 只监听 127.0.0.1。绝不连接生产或共享测试服务器做写操作。
6. 对消息状态以当前实现为准。确认 App 的 MessageRealtimeBridge、聊天轮询/恢复路径、FastAPI 消息接口和隔离 PostgreSQL 测试之间的真实关系。区分页面实时更新、服务端持久化和操作系统 Push。

## A. 跑通现有游客 smoke

1. 按产品 .maestro/README.md 准备专用 AVD、JDK 17、Maestro 和本地 API 地址。
2. 不得添加或猜测 Android package。若没有可信 ID，停止设备构建，只记录依赖和可继续执行的本地 fixture 工作。
3. 确认 API 配置经 app.config.ts 解析后是 Android Emulator 可访问的本机地址，并且不会指向远端。
4. 构建并安装本地 debug build，保持 Metro 使用同一临时网络配置。
5. 先执行 maestro check-syntax，再执行游客 smoke。保留脚本生成的日志、JUnit、Maestro debug 和截图，分别报告静态语法结果与设备执行结果。
6. 若失败，保留原始失败证据并定位最早失败步骤。只在原因已修复后进行有界重跑，不以重复重跑掩盖不稳定。

## B. 隔离双账号 fixture

在 backend/tests/ 下新增与现有 coach_system_web_fixture.py 风格一致的 mobile fixture 入口，不在生产 API 或共享服务器添加 fixture endpoint。

- 运行时必须验证 settings.is_development。只绑定 127.0.0.1，并使用专用空闲端口。
- 使用 open_isolated_database() 创建一次性 test schema，禁止默认数据库、生产 DSN 和共享 schema。进入 fixture 时查询 current_database/current_schema，确认连接实际处于本次 schema。
- 生成唯一 run_id 和两个合成手机号。通过产品现有 development 登录路径/服务创建用户。不得调用真实短信服务、写入个人手机号或使用员工账号。
- 按 backend/tests/message_sync_postgres.py 的真实成功条件建立关系。当前可复用做法是互相关注，并为 B 设置允许来自关注者的私信策略。启动前核对 direct conversation 创建接口可用。不要假设互关自动满足默认好友策略。
- 准备 A、B 登录手机号、开发验证码、user ID 和 conversation ID。仅写入本次专用临时 fixture 文件，限制文件权限为当前用户可读写。测试账号凭据、DSN、token 和环境变量值不进 Git、报告或常规日志。
- 让 App 用真实 UI 走手机号登录；fixture 只负责合成数据和关系。服务器端通过已有 API 或业务服务准备夹具，不增加万能 token、认证旁路或发布构建可启用的测试接口。
- fixture 停止服务后退出 schema context。现有 harness 的 teardown 会尝试删除 schema但可能吞掉异常；fixture 必须用独立管理员连接核对本次 schema 确实已删除。失败时只报告本次 run_id/schema 并给出精确清理方法，禁止宽范围 DROP。
- 为日志、存储和临时文件指定本次 run_id 对应目录。停止服务后只清理本次目录和 schema。

## C. 双账号文字消息设备流程

先复核现有 selector 和路由。可以优先使用已有页面文案、accessibilityLabel 和 placeholder。仅当目标控件没有稳定语义时，为单个控件增加用途明确的 accessibilityLabel 或 testID。

测试过程：

1. 启动 B 模拟器，清除本次 App 本地状态，以 UI 登录 B，打开与 A 的会话并保持前台。
2. 在 A 模拟器清除本次状态，以 UI 登录 A，从现有会话列表进入与 B 的会话。
3. 生成唯一消息正文，例如包含 run_id 的短文本。用 UI 输入并发送一次。
4. B 页面等待该条唯一正文出现。用条件等待，禁止长固定 sleep。
5. 使用 B 的只读消息历史 API 或本次 schema 内只读查询核验唯一消息行的 sender、conversation、正文和数量。读取操作不得直接更新业务状态。API 归属验证不得使用发送账号 token 冒充 B。
6. 仅当端到端唯一性可由真实发送路径验证时才断言数据库仅一行。记录客户端幂等键和服务端 message ID，避免通过脚本重复 POST 代替真实 UI 操作。

使用 Maestro 时为 A/B 明确指定各自 adb serial。两台设备须使用同一 build、同一 API 配置和不同合成账号。若采用并行 runner，确认两个 Maestro 进程均绑定正确 serial，并捕获两个进程的退出码和独立产物。不能安全并行时，使用清楚的分段流程和人工同步点，不能靠猜测时间的 sleep 协调。

## D. 前后台恢复检查

仅在 C 的前台消息闭环稳定后执行。

1. B 登录并进入目标聊天后将 App 放入 Android 后台。
2. A 从前台 UI 发送另一条带新 run_id 的消息。
3. 恢复 B App，等待页面通过当前 REST/同步/轮询恢复链路显示该正文。
4. 用独立的只读核验确认服务端唯一记录和消息身份。
5. 只有存在可核验诊断证据时，才分别报告 WebSocket 唤醒和 REST 恢复情况；其余标记为未知，不从 UI 结果推断传输来源。此阶段没有 APNs/FCM 送达验收。

不得在无证据时把后台恢复归因于某一种传输。若 B 没有恢复，保留时间线、App 截图、Maestro 日志和脱敏 request ID，分别检查 AppState 生命周期、WebSocket 连接和 REST fallback。

## 测试与评审

- 只运行与变更相关的测试。若新增 fixture 或后端逻辑，运行相应 Python/隔离 PostgreSQL 测试。若改 App 路由或逻辑，运行相应 Node 测试和 TypeScript 检查。
- 真正执行 Maestro flow 需要已安装 Maestro、可信 package、构建完成的 App 和启动的模拟器。缺少任一条件时如实报告，不用 YAML 解析、Expo config 或 unit test 替代设备证据。
- 执行并记录 bash -n、git diff --check、相关测试及 fixture teardown 验证。
- 检查 diff、权限范围、账号/令牌泄露、媒体路径和清理对象。日志中不保留手机号、访问 token、完整 DSN、私人消息正文或存储密钥。消息正文只包含本次合成 run_id。
- 不修改 Expo/EAS/GitHub 关联，不添加 CI workflow，不引入云构建或计费设备服务。

## 完成报告

用中文交付：

1. 改动文件、分支和提交状态。
2. 本阶段真实执行的命令与结果，明确分开逻辑检查、Maestro 语法、Android 设备执行、双端 UI 和数据库断言。
3. 每条设备流程的 build、Android 版本、serial 别名、run_id、fixture schema、日志和 JUnit 产物位置。报告脱敏，不列手机号和 token。
4. fixture 创建、退出和 schema 删除核验结果。
5. 未完成事项和具体外部依赖。若 package ID 不存在，明确说明其阻塞的是原生构建，不填入虚构 ID。
6. 下一阶段可执行建议。Post、视频、活动和权限矩阵仍按后续独立里程碑规划。

## 本阶段不做的事情

- 不向真实或共享用户发送消息。
- 不在产品发布包加入开发登录开关、万能 token 或测试 API。
- 不连接生产 API、测试服务器或共享数据库执行写操作。
- 不在自动化里调用直接 SQL 修改来伪造产品动作。
- 不上传真实视频或依赖用户相册。
- 不将统计或 CV 结果数值准确性纳入验收。
- 不提交到产品仓库 main，不强推产品分支，不建立 PR，除非用户之后明确安排。

阶段完成标准是至少一个本地设备流程由 Maestro 实际执行成功，且一条双账号文字消息由 A 真实 UI 发出、B 真实 UI 收到，服务端隔离数据核验一致。设备环境阻塞时，完成独立的 fixture 代码和逻辑验证，并准确报告无法跨过的设备门槛。
