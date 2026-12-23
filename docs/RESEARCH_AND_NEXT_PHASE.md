# 公司与开源移动端自动化测试调研

## 调研范围与可访问性

已读取本机公司 GitLab checkout `kwai-mobile-mirror`，分支 `feat/run-failure-followups`，HEAD `60401be`；Android 客户端 checkout `android-client`，分支 `develop/DEV_14.11.40`，HEAD `ef4523f9`；iOS 客户端 checkout `ios-client`，分支 `develop/DEV_14.11.40`，HEAD `ea875126`。这些是本机实际可读的三个相关仓库，不能据此认定已检索公司全部权限仓库。Mobile Mirror 参考文档、规格、ADR 和测试夹具。Android/iOS 主站只用于盘点测试资产和内部文档入口，没有尝试构建或运行主站测试，也没有拷贝内部实现。

用户提供的 KStack 文档 URL 在当前网络请求中重定向到公司 SSO，当前会话没有可用的 KStack 或企业文档连接器，未能读取正文。没有把文档标题或 URL 推断成技术结论，也没有在仓库记录任何认证材料。后续窗口若具备已登录文档访问，可先核对该文档的实际产品名、版本、权限模型和引用范围，再决定是否补充。

本次也通过 GitLab 项目 API 试查 mobile、mobile-mirror、maestro、appium、uitest、mobile-test 和 airtest，当前请求均返回空列表，连本地已有的镜像也没有命中，无法据此判定用户的成员项目范围。本机 checkout 之外的仓库、远端尚未拉取的更新和访问受限文档不能确认。以下研究对这三个可读 checkout 的具体范围负责，不表示已完成用户全部权限仓库枚举。

### 主站客户端仓库能确认的事实

- Android 主站 README 提供公司内部[自动化测试接入和使用](https://docs.corp.kuaishou.com/d/home/fcABTfRKDVQt2D0QFIGBaoevF)入口。`ks-testing` 可见 `auto-test`、`framework-test`、test utils、instrumentation/Robolectric/Espresso 测试和 River test config/Executor/跨 DSL 等模块。它表明主站具有原生单元、instrumentation 和测试工具分层。由于没有读取内部接入文档正文，不推测它当前使用的设备农场、用例编排、账号注入或结果平台。
- iOS 主站 README 也列有公司自动化测试接入资料。checkout 可见 XCTest 风格模块、KIF 测试和组件级测试目录。大仓文件和流程绑定 iOS 主站工程，不应当作 Expo/React Native 测试仓库模板。
- Android Gradle 的主站 `applicationId` 是 `com.smile.gifmaker`，只属于主站。它与 tennis Expo App 无关，不能用于对方 build 或 Maestro appId。
- 两个 README 暴露的内部测试文档和用户给出的 KStack 页面均受公司 SSO 限制。代码里存在测试模块只能证明目录与依赖存在，不能证明某个内部平台当前可用或授权可复用。

公开上游参考使用正式项目与文档：

- [Maestro CLI 2.14.0 源码与 MCP](https://github.com/mobile-dev-inc/Maestro/tree/cli-2.14.0/maestro-cli/src/main/java/maestro/cli/mcp) 和 [MCP 使用文档](https://docs.maestro.dev/get-started/maestro-mcp)。这是本项目当前计划中的 Android/iOS UI 执行器和 Agent 工具协议。
- [Appium](https://github.com/appium/appium) 与 [Appium MCP](https://github.com/appium/appium-mcp)。适合作为跨平台驱动生态对照，只有 Maestro 有明确原生能力缺口时才进入实测。
- [Detox](https://github.com/wix/Detox) 和 [React Native 测试文档](https://reactnative.dev/docs/testing-overview)。适合作为 React Native 深度同步、组件行为及原生集成问题的对照。现有逻辑、API 与 Maestro 分层可以先覆盖当前目标。
- [Midscene](https://github.com/web-infra-dev/midscene)。适合作为无障碍树无法表达具体场景时的视觉定位对照，不自动成为第二个默认 runner。

测试仓库只维护自身的脚本和流程。官方 Expo Go 客户端仅用于本机模拟器。

## Mobile Mirror 的可借鉴设计

Mobile Mirror 把固定 YAML 回归、Agent 入口、设备控制和业务真值放在清晰边界内。Agent 只可启动明确登记且通过项目、设备、App 和材料白名单的流程，运行结果由既有工作台判定；MCP/Agent 不能直接提交任意 YAML 或代码。对网球 App 当前阶段，安全而有用的简化形式是 Agent 先在游客场景探索，再把候选操作整理为 AutoTest flow，经评审后由固定 runner 重放。消息等业务写操作先继续通过显式 AutoTest runner 与测试 fixture 执行，暂不把它们开放为任意 Agent 写操作。

| Mobile Mirror 设计 | AutoTest 当前已有对应做法 | 下一阶段处理 |
| --- | --- | --- |
| 同一设备需要明确控制 owner | 双设备 runner 串行按 A/B 阶段执行，ADB/Maestro 命令指定 serial | 保留每台设备单执行器规则，补 MCP/CLI 交接的实际释放和占用证据 |
| Agent 只运行受限、登记的测试目标 | Flow 是仓库版本控制的 Maestro YAML，runner 只接受项目入口与 fixture 参数 | Agent PoC 只允许游客只读探索；候选 flow 审核后进入回归 |
| 接受请求与测试通过是不同状态 | API probe、Maestro syntax、UI JUnit、只读 DB verifier 分开记录 | 报告继续分开列 UI、业务核验、evidence 与清理状态 |
| 写请求幂等和失败后不隐式重放 | 消息发送失败保留尝试记录，runner 不自动重发 | Agent 不在发送结果未知时重复点击；先查询唯一 run_id 对应状态 |
| verifier 与 cleanup 需要独立结果 | PostgreSQL verifier 只读查询，fixture 停止后独立检查 schema 和临时文件 | 继续保留 API/DB 只读证据和 teardown 回读，不用 UI 提示代替 |
| MCP 证据和设备输入有范围 | 本项目 Maestro MCP 采用真实 Agent 工具调用门槛和私有产物 | 首个 PoC 不输入凭据；消息账号仅由 fixture 私有文件供 runner 使用，不送入模型提示 |
| Mock、设备和模型结论分级 | 本项目已有 unit、API、flow syntax 和设备验收分层 | 按实际来源记录每个阶段，Mock/协议通过不升级为设备通过 |

### 暂不复用的部分

Mobile Mirror 使用 Appium/MirrorService、自有工作台、Agent 工具和证据存储。AutoTest 已选择 Maestro YAML，iOS 先用 Expo Go 验证页面交互，独立构建另验。迁移整套 Appium provider、Viewer、运行历史数据库、MCP 工具注册框架或双槽调度，会引入第二套设备 owner 和新的运维面。没有出现明确能力缺口前，不移植该实现。

Mobile Mirror 的通用报告、证据 hash、套件 journal 和跨次对照也远超当前首个游客/Messages gate。当前只需要记录 Maestro 现有 JUnit/debug/screenshots、build/hash、设备代号、run_id、verifier 和 teardown 回读。若后续需要多人共享历史报告，再基于真实用法补不可变证据清单与脱敏流程。

Android/iOS 主站测试模块和 KStack/内部自动化接入文档不直接复用：主站有独立 applicationId、Gradle/Xcode 构建、内部测试依赖和访问规则。能转化为本项目设计检查项的是分层覆盖、开发测试构建身份、可注入合成数据、可验证的 runner 与结果报告；要确认具体做法，需读到 KStack 正文并核实其是否支持本项目账号、Expo build 和当前开发环境。不能从主站测试目录推断出 KStack API 或迁用权限。

## 对 AutoTest 路线的调整

1. 继续以 Maestro 2.14.0 做固定 UI 流程，不因公司原生主站使用不同测试层或 Mobile Mirror 使用 Appium 就更换引擎。Android 和 iOS 共用游客流程语义，各自使用可信 package/bundle ID、设备健康检查和本地 API origin。明确 Appium、Detox 和 Midscene 的触发条件，发生具体能力缺口后做同场景、同构建、同设备对照。
2. AI PoC 必须先验证当前交互 Agent 的工具目录确实包含 Maestro，并通过宿主正常交互式审批调用。`codex exec` 中的 `interactive approval is unavailable in exec mode` 是非交互审批阻断。不能通过跳过审批、永久改成自动批准或把协议探针计作设备操作来绕过。
3. PoC 仅允许本地游客页面观察和导航。消息流程写入后端，仍由固定 runner 执行。Agent 不获得数据库凭据、fixture 文件内容或自由调用 API 的能力。
4. 用当前 fixture 为前台消息做两台设备正向 UI 检查与独立只读 verifier。先验证 B 登录和空会话，再由 A 发一个唯一 run_id，B 确认正文，之后确认仅一条服务端记录及清理完成。后台恢复用新 fixture/new run_id，与前台结果分别报告。
5. 产品方先确定 Expo 正式 Android applicationId 或 iOS bundleIdentifier、构建配置或可核验来源的 debug build。Google 官方 SDK 包现已安装，但 system-image license 尚未由用户接受，不能创建 AVD。用户在交互终端审阅并决定条款后，再准备设备。先在 iOS Simulator 或 Android AVD 完成单设备游客 smoke，再做双设备消息。安装包的 build origin、内部身份、签名与 API origin 都要留下证据。
6. AutoTest 回归与产品 App 测试可先做静态基线。产品消息静态检查的 async-storage 断言失败继续标为基线缺口，不扩成无关产品代码修改。

## 下一阶段执行出口

| 阶段 | 进入条件 | 通过证据 | 失败或阻塞时的状态 |
| --- | --- | --- | --- |
| 环境复核 | AutoTest main、产品 checkout 与工具版本可读取 | 版本、工作区状态、flow syntax 和回归记录 | 只记录阻塞，沿用已有后端 probe，不重复无变化的写测试 |
| iOS Expo Go 游客 | SDK 54、专用 Simulator 和同 checkout 的本地 Metro | 主流程与消息、我的游客提示，JUnit 和截图 | 宿主引导或网络配置异常时留证，独立构建另验 |
| Android 产品身份与 SDK 许可 | 产品方提供 applicationId/配置或来源可信 APK；用户自行审阅并接受所需 Android image license | Expo 配置与 APK 内部 ID 匹配；license 已由用户决定；SDK 安装回读 | 不猜包名、不使用竞赛 Capacitor ID；没有 license 决定则不创建 AVD |
| Android AVD 与构建 | 已创建专用 AVD；产品来源可信的 build 可安装 | APK 来源、签名、SHA-256、Android/serial、API origin | 应用或设备条件缺失时留在 Gate 0 |
| iOS Simulator 与构建 | 已创建专用 Simulator；产品来源可信的 build 可安装 | bundle ID、build 来源、iOS 版本/UDID、API origin、JUnit/截图 | bundle ID、Simulator 或 build 缺失时留在 iOS Gate 0 |
| 游客固定流程 | 专用 iOS Simulator 或已装可信 APK 的单台专用 AVD | Maestro JUnit、步骤日志和实际截图 | 保留首个失败和产物，再决定有界复跑 |
| Agent + Maestro PoC | 交互会话公开工具，宿主审批已生效，游客 smoke 通过 | Agent 真实调用 inspect/run、实际页面断言，退出后 CLI 能接管 | 若 MCP 审批不能在该会话交互完成则标未执行，不降级成 CLI 冒充 AI |
| 双设备前台消息 | 同 APK 安装在 A/B、fixture health 正常 | 两端 UI 证据、A/B 身份、唯一 DB 记录、teardown 回读 | 发送结果不明时查询，不自动重发；隔离异常 fixture |
| 后台恢复 | 前台 gate 与清理均通过 | 新 run_id 页面恢复、独立 DB 记录及新 fixture 清理 | 只按观测报告页面恢复，不推断 APNs/FCM 或未收集到的传输方式 |

运行顺序、命令和产品交接问题以 [NEXT_PHASE_EXECUTION_PROMPT.md](../NEXT_PHASE_EXECUTION_PROMPT.md) 为执行入口。设备结果分别记录在 [iOS](IOS_VALIDATION.md) 和 [Android](ANDROID_VALIDATION.md)。

## iOS 实测设计与复用范围

| 复查材料 | 在网球 App 上怎样验证 |
| --- | --- |
| Mobile Mirror 本地镜像的 iOS 验收、语义操作规格和运行时断言 | 观察后只执行一次操作。转场、弹窗或重新激活后重新读树。空树先记采集失败。登录页标题消失后还必须看到关注提示和去登录按钮，防止把白屏算作成功。 |
| iOS 主站 KIF 社交页面测试按无障碍标签等待可点击控件，Android 主站将 mock、资源测试、原生框架测试分开 | 在 React Native 层优先用现有语义标签和 testID。用替身验证工具选错设备时能否阻止执行，用模拟器验证真实选择器。两类结果独立记账。 |
| Expo SDK 54 的项目 manifest 和 iOS 系统弹窗 | Expo Go 的 bundle ID 只能标识宿主。额外核对 Metro projectRoot、SDK、API origin、iOS bundle URL 和 dev 模式；遇到宿主弹窗仅处理已观察的白名单文案。独立构建走原生入口。 |
| 消息、活动和视频 | B 在聊天页先确认空会话。发消息只点一次，读取 B 页面及独立数据库结果。恢复前记录后台状态，恢复后重新读取页面。视频先测取消选择和权限拒绝，再用受控短片测发布、可见性与删除。 |

Apple XCUIElement 同时提供等待出现、消失及属性变化的接口。Maestro iOS 使用可访问层，现有正反断言可直接表达登录页退出场景。Expo 官方提供匹配 SDK 的 Simulator 客户端，独立 EAS Simulator 构建可用 ios.simulator 配置。当前产品未提供独立构建身份。[Apple XCUIElement](https://developer.apple.com/documentation/xcuiautomation/xcuielement) · [Maestro iOS](https://docs.maestro.dev/platform-support/ios) · [Expo Simulator](https://docs.expo.dev/workflow/ios-simulator/) · [Expo 构建](https://docs.expo.dev/build-reference/simulators/)

复查上游 README 后，保留三种有具体触发条件的对照。原生应用生命周期或设备控制缺口用 Appium XCUITest Driver 对照。若 React Native 异步任务反复造成提前点击，在可控原生构建上对照 Detox 自动同步。视频画布缺少语义节点时才试 Midscene，使用合成帧验证定位，并由既有业务断言裁决。当前没有对这些引擎做性能或稳定性排名。[Appium XCUITest](https://github.com/appium/appium-xcuitest-driver) · [Detox](https://github.com/wix/Detox) · [Midscene](https://github.com/web-infra-dev/midscene)

## 来源定位

- 公司 GitLab [Mobile Mirror](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror)：[`agent-test-run-control.md`](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/agent-test-run-control.md)（登记测试、requestId 幂等、证据授权）；[`business-test-fixture.md`](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/business-test-fixture.md)（合成业务、只读验证与按 ID 清理）；[`mcp-hosts.md`](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/mcp-hosts.md)（Codex 审批及非交互调用限制）；[`adoption-guide.md`](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/adoption-guide.md)（Mock、固定 YAML、业务真值分级）；[ADR 0011](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/decisions/0011-plugin-friendly-application-runtime.md)、[ADR 0012](https://git.corp.kuaishou.com/merchant-dynamic/kwai-mobile-mirror/-/blob/feat/run-failure-followups/docs/decisions/0012-evidence-consumer-and-executor-boundaries.md)（设备 runtime、执行消息和证据引用边界）。
- 公司 GitLab [Android 主站 README](https://git.corp.kuaishou.com/gif/android-client/-/blob/develop/DEV_14.11.40/README.md) 链接内部自动化测试接入资料，仓库可读 `ks-testing/` 原生测试模块；[iOS 主站 README](https://git.corp.kuaishou.com/ios/ios-client/-/blob/develop/DEV_14.11.40/README.md) 链接 iOS 自动化测试资料，可读 XCTest/KIF 相关测试目录。内部文档正文本轮未能访问。
- 公开项目：Maestro、Appium、Appium MCP、Detox、React Native testing、Midscene，详见本节上方链接。
- 公司 KStack 文档：链接要求公司 SSO；当前无可读取的正文，不列为已核验技术来源。

Mobile Mirror 的可登记执行入口进一步确认了五个适合转化到 AutoTest 的约束。catalog revision 防止项目变化后继续使用旧流程，requestId 幂等防止宿主重试导致设备重复动作，设备 owner 防止两个执行器同时控制同一台设备，fresh observation 防止陈旧 nodeId 被重新解释，accepted 与最终 verdict 分离防止把受理当成通过。AutoTest 已有设备文件锁、失败不自动重发、独立 verifier 和 cleanup 回读，下一步把其余约束集中到 AI MCP 执行规范，不引入第二个设备 runner。
