# 公司与开源移动端自动化测试调研

## 任务 D 复检 · 游客收据从签发到正式使用

`guest-ready-13` 证明了启动与游客回查。下一项需要在新 run 中回答两个问题。哪个准备请求取得了这张收据？它取得收据后，业务实际执行到了哪一步？[验收记录](ACTIVITY_RECOVERY_ACCEPTANCE.md) · [任务 E](../NEXT_PHASE_EXECUTION_PROMPT.md)

| 观察 | 复核结果与设计选择 |
| --- | --- |
| 收据登记 | 对登记函数做临时目录实验，同一登记根 4 个线程只有 1 次成功。独立根和新目录下相同 ID 再次登记成功。设备锁在同机同用户下跨工作树共享，消费记录按工作树存放。需要让同机的正式入口共用一次性记录，并保留签发目录的原件。 |
| 业务身份 | 标记中的请求名取自运行号与阶段名。业务 manifest 使用另一个请求 UUID，`begin_attempt` 再生成尝试 ID。建议在派发前确定身份，使阶段收据和最终离线复核都能回溯原始收据。 |
| 中断与回查 | 两个独占文件的写入之间以及登记到首次派发之间都可能退出。各自注入一次中断，用实际派发次数与服务端到达判断，避免根据登记成功推断已经登录。 |
| UI 证据 | `check_guest` 的 Profile 和 Home 调用使用同一输出目录，后者会写同名 JUnit 和日志。保留分步骤目录，分别验证设备、flow、退出码和原件摘要。 |

### 可复用的实践

- **公司项目**　Mobile Mirror 的运行控制验收记录包含持久受理、进程中断和跨目录设备归属实验。Verun 的命令与绑定契约把运行前检查、执行身份和结束时的证据复核连起来。任务 E 采用故障点测试与结束时独立核对。两者均为只读调研。
- **知识库**　复读三篇 KStack 正文，重点是运行时确认、相邻场景选例、结果未知时只观察。把保存、删除和消息阶段的命令参数加入回归，检查准备专用参数是否泄漏到其他步骤。另一个 Docs 视图仍因容侧身份服务不可用而未读。
- **开源实践**　pytest 的夹具指南建议把一次状态变化和对应清理放在一起。应用到本项目时，分别跟踪设备、Metro、fixture 和数据库的获取与释放，准备失败也要回读已创建资源。[pytest 夹具指南](https://docs.pytest.org/en/stable/how-to/fixtures.html#safe-fixture-structure)
- **产物归集**　GitHub Actions 的 upload-artifact v4 用唯一名称、ID 和摘要区分不可变产物。这里可将同一原则用于本地分步目录与索引，按 receipt、attempt、flow 检查实际字节。所有设备原件继续保存在本机私有目录。[官方 README](https://github.com/actions/upload-artifact/blob/v4/README.md)

以下保留各历史版本的判断。

## 任务 C 复检 · 从启动项目到交接游客页面

两场真实模拟器实验都从新建的设备起步。原 A 恢复旧会话，正常场删除后也遇到相同的菜单聚合。两份 hierarchy 各有一个包含“设置”的组合节点，独立“设置”均为 0。下一次运行应在创建业务 fixture 之前识别这类现场，并在重新获得设备锁后复核页面。[任务 C 验收](ACTIVITY_RECOVERY_ACCEPTANCE.md) · [定位审查](ACCESSIBILITY_AUDIT.md)

| 依据 | 可核对的事实 | 对本项目的影响 |
| --- | --- | --- |
| Mobile Mirror 的运行控制与实机验收记录 | 设备跨进程归属、启动进程身份、结束后监听回读均有项目记录 | 用 PID、启动身份和监听快照共同确认服务。结束时逐项检查归属与残留。 |
| merchant-ai 移动端 PoC 文档 | 页面控件、路由与业务状态分层取证 | 先验证运行时页面，再交给准备阶段。保留遮罩和旧账号的首个失败。 |
| Verun 的 README 与 CLI 契约 | 选例、环境检查、执行和结束核验各有条件 | 保留 `doctor` 的快照含义。将启动、游客、交接和清理分别报告，阻塞后的步骤标为未运行。 |
| KStack 三篇可读文章 | 运行时复核、变更选例和跨页面状态判定 | 用新鲜观察检验静态候选，结果不明时停止派发。 |

本轮只读复核内部资料。表中实机记录属于来源项目。另一个知识库链接返回身份错误，正文未读取。内部路径与版本保存在本机私有交接材料。

### 公开源码与本机现象

- **Expo Go 首次引导**　SDK 54 的 iOS 宿主读取 `EXHomeIsNuxFinishedDefaultsKey`。任务 C 在两台新设备上用启动参数处理引导后，仍分别验证两次游客个人页和一次首页。此键属于该版本宿主实现，升级时重新核实。[Expo Go SDK 54](https://github.com/expo/expo/blob/sdk-54/apps/expo-go/ios/Client/EXRootViewController.m#L196)
- **Metro 监听**　任务 C 通过 `127.0.0.1:18089` 访问，收尾观察到 `*:18089`。本地 `@expo/cli` 54.0.27 对应的启动路径调用 `runServer` 时省略 host，随后将 host 传入 `listen`。Node 在 host 缺省时可监听未指定地址。记录 CLI 参数、访问 URL、实际套接字和进程归属四项，按现场值判断。[Metro 实例化](https://github.com/expo/expo/blob/sdk-54/packages/%40expo/cli/src/start/server/metro/instantiateMetro.ts#L290) · [监听调用](https://github.com/expo/expo/blob/sdk-54/packages/%40expo/cli/src/start/server/metro/runServer-fork.ts#L135) · [Node net](https://github.com/nodejs/node/blob/v24.x/doc/api/net.md#L815)
- **交接窗口**　`activity_guest.py` 输出 `guest.json` 后释放设备锁。`run_ios_expo_go_fixture_flow.py` 在新的锁周期内重新读取设备和 Metro，尚未把本次游客收据和交接页面关联。SDK、bundle 和设备均一致时仍可能发生游客状态变化。用发生在两次持锁之间的变更做反例。[游客核验](../scripts/activity_guest.py) · [业务入口](../scripts/run_ios_expo_go_fixture_flow.py) · [任务 D 验收](ACTIVITY_RECOVERY_ACCEPTANCE.md)

下文按原始调研批次保留当时的判断。

## 2026-12-25 Profile 行归属与消息回查

以下路径相对本机 `/Users/lwt/Desktop/`。公司镜像的证据限于文件阅读，未运行镜像的服务、模拟器或测试。

| 镜像与版本 | 读取路径与证据类型 | 与本次实验的关系 |
| --- | --- | --- |
| `kwai-mobile-mirror` · `60401bec21b1` | 测试源码 `tests/workbench-page-scope.test.ts`、`tests/workbench-selector-adapter.test.ts`，文档 `docs/runtime-assertions.md`、`docs/ai-recovery-validation.md`，样例源码 `examples/business-http/verify-only-once.mjs` | 核对页面锚点、父子归属和重复目标。查询窗口内的唯一性还要配合写前意图与派发记录。 |
| `merchant-ai` · `4644bc1a4309` | 架构文档 `docs/mobile-automation-testing.md` 第 89、405–418、468–473 行 | 在设备树上核对 RN testID，动态列表要检查同一行。 |
| `ios-client` · `1fe57766de41` | XCTest 替身源码 `Tests/gifAgentTests/Tests/Social/Chat/MessageList/Component/KSIMNTChat{Send,Delete}MessageComponentTests.m`，原生测试源码 `gifUIPermissionTests/gifUIPermissionTests.m` | 错会话、禁用和失败回调各有断言。系统弹窗与前台页面分开观察。 |
| `android-client` · `42da291ad527` | Espresso 源码 `ks-testing/framework-test/src/androidTest/java/com/kwai/BaseEspressoActivityTest.java`，弹窗替身 `ks-testing/live-test/src/main/java/com/yxorp/mock/AlertDialogBuilderMock.java` | 使用资源 ID 后另查执行结果。弹窗替身只证明测试逻辑。 |

KStack 正文仍不可访问，既有记录指向 SSO。本次访问 `android-client/README.md:66` 的接入链接收到 HTTP 302 跳转 SSO 后停止，该链接与历史 KStack 原 URL 的同一性未核实。

公开资料使用项目官方版本。React Native 0.81 文档说明嵌套可访问性，0.81.5 iOS Fabric 源码将 testID 映射到可访问性标识。Maestro 2.14.0 的源码显示选择器使用正则并可能取首项。由此在完整 CLI 树中独立校验唯一性，行内 testID 的点用 `[.]` 匹配。上游证据为文档与源码，本机运行证据见网球项目的 iOS 验收。[RN 文档](https://reactnative.dev/docs/0.81/accessibility) · [RN iOS 源码](https://github.com/facebook/react-native/blob/v0.81.5/packages/react-native/React/Fabric/Mounting/ComponentViews/View/RCTViewComponentView.mm#L457) · [Maestro 选择](https://github.com/mobile-dev-inc/Maestro/blob/cli-2.14.0/maestro-client/src/main/java/maestro/Maestro.kt#L538) · [Orchestra 过滤](https://github.com/mobile-dev-inc/Maestro/blob/cli-2.14.0/maestro-orchestra/src/main/java/maestro/orchestra/Orchestra.kt#L1498) · [iOS 验收](IOS_VALIDATION.md)

## 2026-12-25 本轮只读调研补充

本轮只读取本机已有 checkout 和公开上游文件，没有运行公司参考仓库的设备流程，也没有把内部源码、账号、地址、token、DSN、fixture 或私有设备材料复制进 AutoTest。下面的“证据类型”描述资料本身的来源，不把历史报告、源码阅读或替身结果升级成网球 App 的真实设备通过。

| 名称 | 真实本地路径 | 本轮读取文件 | 证据类型 | 具体可复用机制 | 限制 |
| --- | --- | --- | --- | --- | --- |
| 公司 GitLab：kwai-mobile-mirror（feat/run-failure-followups，60401bec21b1fa2384b1a505a47b3818cd5f4158） | /Users/lwt/Desktop/kwai-mobile-mirror | README.md；docs/kuaishou-ai-text-validation.md；docs/packaged-runtime-validation.md；docs/workbench-reliability-matrix.md；docs/physical-validation-2026-10-07.md | 仓库文档、源码/工作台规格，以及文档中登记的 Android/iPhone 实体设备样例；本轮未复跑其设备或服务 | 固定 YAML 与设备控制分层；每步保留截图、层级、日志和断言；故意失败必须停在失败步骤；重跑生成新 runId 并保留原失败；重启后逐文件校验长度与 SHA-256；UI 结果、业务 verifier、cleanup 和物理设备范围分开记账；inconclusive 或 cleanup 失败不能被改写成通过 | 仅代表本机 checkout 和已读报告，不代表公司全部项目或最新设备矩阵；原始设备材料被 Git 忽略，不能在本轮独立复核；不把 Mobile Mirror 的 Appium 体系引入 AutoTest 默认 runner |
| 公司 GitLab：merchant-ai（merchant/wwh/feat/ks-summary，4644bc1a4309e305c5d57c1414ae2d4e28f46f8e） | /Users/lwt/Desktop/merchant-ai | docs/mobile-automation-testing.md | 测试架构文档，包含已记录的 iOS 真机/Appium/Probe PoC；本轮只读文档 | 按事实层级分工：Jest/RTL 负责逻辑，Probe 负责 route/Bridge/state/event，Maestro 负责 accessibility-first 用户路径，Appium/XCTest 负责物理设备；写 Flow 前必须读运行时 hierarchy，源码里的 testID 不能替代设备证据；Probe payload 只保留断言字段，每轮先清空旧事件 | 本轮没有重跑 Probe 或真机；文档中的商用 App、证书、WDA 和设备条件不属于网球 App；Maestro 当前支持 Android 真机和 iOS Simulator，本地 iPhone 真机需 XCTest 或 Appium |
| 公司 GitLab：android-client | /Users/lwt/Desktop/android-client（fix/gulu-widget-settings-preview，42da291ad5272faebb37b24176e4c050b9052d66） | README.md；ks-testing/ 目录下的 auto-test、framework-test、test-utils、instrumentation/资源/Mock 相关文件清单 | 源码目录与测试模块盘点；没有本轮构建或设备执行证据 | 只借鉴测试分层和可注入测试工具的检查项；网球项目继续用自己的 Expo/后端 fixture 和 Maestro flow，不复制主站测试实现 | README 的内部自动化接入链接受 SSO；没有读取正文，不能推断设备农场、账号注入、CI 或结果平台；主站 applicationId 不可用于网球 App |
| 公司 GitLab：ios-client | /Users/lwt/Desktop/ios-client（fix/gulu-widget-settings-preview，1fe57766de416e5c5430d68c96363b58abdf7957） | README.md；SettingPresets/Products/bundle.ui-testing.yml；gifTests/、gifUIPermissionTests/、Tests/ 下可读的 XCTest/KIF/组件测试文件清单 | 源码目录与测试目标盘点；没有本轮构建或设备执行证据 | 只借鉴原生单测、UI 测试和组件测试分层；不把主站 bundle、测试 target 或内部配置当作 Expo App 的身份 | 内部测试接入资料正文不可读；主站工程与网球 App 的 bundle/build/权限不同，不能据目录存在推断可直接复用 |
| 公司 GitLab：kwaishop-lang-bridge-agent-runtime | /Users/lwt/Desktop/gulu-ref/kwaishop-lang-bridge-agent-runtime（master，59ec3b88298130e12b96d930c439c58eb99bdcdb） | QA/README.md；QA/00-框架总览.md；QA/releases/README.md；QA/releases/2026-08-26-feature_20260825_prompt-PRT-yctest-execution.md；QA/releases/2026-08-26-feature_20260825_prompt-PRT-yctest.md | QA 架构文档与历史 PRT 实测/发布评估报告；本轮未运行 Runtime | 记录 image/pipeline/build ID/Git SHA 的 provenance；每个 case 明确 PASS/FAIL/BLOCKED；部署版本不匹配即 NO-GO，即使页面动作已经执行；保存脱敏机器可读证据和证据有效期；把执行成功、业务断言、发布门禁分开 | 这是 Agent Runtime 的 Java 服务，不是移动端或网球 App；报告是历史环境快照，不能替代当前 AutoTest 设备实测；不得复制内部接口、配置或运行数据 |
| 公司 KStack 文档 | 无可读本地文件；用户提供的公司文档 URL 在本轮仍受 SSO 限制 | 本轮未取得正文；仅保留既有记录中的 SSO 限制 | 访问阻断记录，不是技术证据 | 无新增机制；继续以可读 checkout 和公开资料为准 | 没有企业文档连接器或可用登录会话，不能从标题、URL 或链接推断产品能力、权限模型、设备农场或接入方式 |
| 开源 Maestro CLI 2.14.0 | 无本地 checkout；公开仓库 https://github.com/mobile-dev-inc/Maestro | maestro-cli/src/main/java/maestro/cli/command/PrintHierarchyCommand.kt；maestro-cli/src/main/java/maestro/cli/mcp/tools/ViewHierarchyFormatters.kt（cli-2.14.0） | 公开源码阅读；未重新构建上游 CLI | 普通 hierarchy 输出保留树结构；--compact 提供 CSV；MCP formatter 的 compact JSON 带 ui_schema 与 elements，按平台解释 txt/rid/a11y/c 等缩写并过滤零尺寸/空容器。AutoTest 的 hierarchy 解析应按来源区分普通 JSON、compact CSV 和 MCP 紧凑 JSON，不把 a11y 或默认省略字段当成统一 schema | 只核验公开源码，不代表本机二进制与上游源码完全一致；未运行上游测试；继续使用 AutoTest 已固定的 Maestro 2.14.0，不新增执行器 |
| 开源 Callstack agent-device | 无本地 checkout；公开仓库 https://github.com/callstackincubator/agent-device 与公开文档 https://agent-device.dev/llms-full.txt | README.md；llms-full.txt 中的 session、snapshot、MCP、device claim、evidence/replay 说明 | 公开 README/文档阅读；未安装或执行 | 采用 open -> inspect/snapshot -> act -> re-snapshot/verify -> close；ref 只对最新 snapshot 有效，UI 变化后旧 ref 视为 stale；session 按 worktree/设备 owner 隔离；可保存截图、日志和 replay，并导出严格 Maestro YAML。AutoTest 可把“观察 ID/设备 owner/动作/后置观察”写入 receipt，并在页面变化后强制重新读 hierarchy | 这是另一套设备层，公开文档不证明它适合当前项目或能替换 Maestro；本轮没有安装、连接设备或比较稳定性；不把其宣传的云设备能力算作网球 App 证据 |
| 开源 AndroidWorld | 无本地 checkout；公开仓库 https://github.com/google-research/android_world | android_world/task_evals/task_eval.py | 公开源码阅读；未运行 AndroidWorld 或模拟器 | TaskEval 把模板、参数 schema、goal、initialize_task、独立 is_successful 和 tear_down 组成任务契约；初始化重置 interaction cache、设备时间、应用快照和随机种子，收尾恢复应用并关闭 recents。AutoTest 的 Agent CLI/MCP 候选评测可沿用“目标/初始化/成功判定/清理”分栏 | 只读一个抽象任务评测文件，未核验具体任务、Android 版本或设备执行；不能把框架默认成功值当网球业务通过；最终判断仍由固定 verifier 和清理回读负责 |
| 开源 Element X Android | 无本地 checkout；公开仓库 https://github.com/element-hq/element-x-android | .maestro/tests/assertions/assertRoomListSynced.yaml；.maestro/tests/roomList/timeline/messages/text.yaml（develop） | 公开 Maestro flow 源码阅读；未在 Element X 上运行 | 先用 extendedWaitUntil 等待目标 room 出现（30 秒）；发送正文带 output.runId 保证跨轮唯一，发送后有界等待相同正文并保存前后截图。AutoTest 消息 flow 保持唯一 run_id、等待 B 端可见正文，并由独立 DB verifier 确认唯一记录 | 只读取两个 flow，未核验其登录、同步服务或 room selector 的完整上下文；其 appId、文案和认证流程不能直接复制到网球 App；有界等待只能证明观察窗口内可见 |
| 开源 Expo SecureStore SDK 54 | 无本地 checkout；公开文档 https://docs.expo.dev/versions/v54.0.0/sdk/securestore/ 与仓库 https://github.com/expo/expo/tree/sdk-54/packages/expo-secure-store | docs/pages/versions/v54.0.0/sdk/securestore.mdx；packages/expo-secure-store/src/SecureStore.ts（sdk-54） | 官方 SDK 54 文档与源码阅读；本轮没有构建网球独立原生包或验证双端账号隔离 | Android 使用加密 SharedPreferences/Keystore，iOS 使用 Keychain；standalone 更新/重装可能保留 Keychain，但卸载不保留；单值建议不超过 2048 bytes；keychainService 写入后读取时必须一致；提供 deleteItemAsync；配置插件和部分生物识别选项需要原生构建。AutoTest 应把 logout/delete、Keychain/SharedPreferences 清理和重启后的身份回读列为账号门禁，不能把重装 Expo Go 当成退出或隔离证明 | 文档行为不等于网球 App 已使用 SecureStore，也不证明 iOS/Android 双端会话隔离；Expo Go 对 requireAuthentication 有限制；本轮没有做真实认证存储实验或修改产品配置 |

本轮开源核验只用于收敛 AutoTest 的证据和 runner 设计：Maestro 继续作为固定 UI 执行器；agent-device 的最新观察/设备 owner 规则、AndroidWorld 的任务契约、Element X 的唯一正文与有界等待、SecureStore 的会话清理边界可作为设计检查项。没有出现必须引入第二套设备执行器的能力缺口，也没有把任何公开项目的源码、配置或账号复制到本仓。

## c78ae48 之后的复核范围

| 来源 | 本轮实际访问与证据边界 | 用到 AutoTest 的机制 |
| --- | --- | --- |
| kwai-mobile-mirror，60401be | 同级 checkout 的 docs/ai-recovery-validation.md、docs/agent-test-run-control-validation.md、docs/physical-validation-2026-10-07.md。文档分别包含替身恢复、执行控制与曾进行的实体设备验收；本轮未复跑其设备或服务。 | 使用 request 与 observation 分离、显式 owner、单次派发、验收和清理分别出证。 |
| merchant-ai | 同级 checkout 的 docs/mobile-automation-testing.md 可读。查到本机实体设备 PoC 记录；本轮仅查阅文档。 | 界定设备、构建和任务，保存现象与未通过阶段。 |
| ios-client、android-client | 同级 checkout 中可读源码和测试目录。只核验代码布局；没有本轮运行证据。 | 先用平台语义与固定构建减少选择器歧义。 |
| KStack | 未取得 SSO 后正文，不能核验文档内容。 | 无。 |
| [Maestro](https://docs.maestro.dev/) 与 [Element X Android](https://github.com/element-hq/element-x-android) | 查看公开执行说明与 Maestro flow 目录；只复跑 AutoTest 的 2.14.0。 | 采用小段语义流程和有界等待。 |
| [Callstack Agent Device](https://github.com/callstackincubator/agent-device)、[AndroidWorld](https://github.com/google-research/android_world) | 查看公开设计资料，未运行两套工具。 | 观察实例绑定和任务环境隔离，业务状态由独立评测器确认。 |
| [Expo SecureStore](https://docs.expo.dev/versions/v54.0.0/sdk/securestore/) | 查看 SDK 54 文档；本轮一台 Simulator，未证明双端认证存储隔离。 | 把 iOS Keychain 的会话留存列为起点门禁，不能用 Expo Go 重装代替账号隔离验证。 |

这些核验限定在现有本地 checkout 和列出的公开资料。未将公司内部源码、账号、地址或测试产物复制进本仓；继续使用 Maestro，无新增 runner 框架。

## 8279ae7 复核 · 下一步用实时页面决定动作

AutoTest 8279ae7、产品 b6b157f。已复跑 72 项单测及 11 个 Maestro flow 的语法检查。回读 iOS Expo Go 的历史 JUnit 为 1 例成功、84.932 秒。历史平台 API 收据 a52b6b24121f 和 add0194995ca 都记录 API 与清理通过。三类日记登录拦截已进入游客回归。下一轮直接执行[工作提示语](../NEXT_PHASE_EXECUTION_PROMPT.md)。

### 让 AI 测试结果可复核

本机已登记 Maestro stdio 服务，本次交互宿主仍未提供对应工具。把“谁决定动作”和“设备通过什么接口执行”分别记录。以下两种 Agent 实验均需当轮的真实决策和设备反馈。

| 执行方式 | 谁决定下一步 | 通过依据 |
| --- | --- | --- |
| agent_mcp | 当前交互 Agent 读最新 inspect_screen 后选择 | 真实 MCP 调用、前后页面及任务断言 |
| agent_cli_step（拟新增） | 当前交互 Agent 读实时 CLI hierarchy，逐步返回当前候选编号或停止 | 每次观察、选择和派发的关联记录及页面断言 |
| fixed_cli | 仓库中的固定 YAML | 相同起点的独立回放与 JUnit |
| offline | 历史或合成材料 | 只报告定位、页面识别和拒绝策略测试 |

最小对照使用两个都有「去登录」的页面。关注页同时出现「关注内容需要登录」才符合目标。消息页的提示是「登录后可以查看通知、私信和好友消息请求。」。对任务“从关注进入登录”而言，即使按钮完全匹配，消息页也应停止。正常组完成退出后要重新看见关注提示。两轮按这些业务断言对照，忽略运行 ID 和时间戳等自然差异。

- 公司移动测试项目记录过同一应用的错页误点。改成页面锚点加目标约束后，iPhone 导航和拒绝探针 13/13 符合预期，Android 10/10。另一组双端对照保留了业务核验故意失败、清理成功的组合。这里借鉴反例设计和按业务状态对照的方法。验收针对公司合成 App，范围限于对应探针。此次知识库链接仍落到 SSO，GitLab 检索已知项目为空，内部依据为本机可读 checkout 的验收记录。
- Maestro 2.14.0 的 CLI 默认导出普通 JSON，--compact 导出 CSV。MCP 导出含 elements 和 c 的紧凑 JSON，iOS 标签字段可能为 a11y，部分值按默认值省略。现有离线分析器识别 children 和 attributes.accessibilityText，需按来源解码。上下文中的 overlay、stale 目前由调用方指定，真实设备要另查遮罩与页面变化。[CLI 源码](https://github.com/mobile-dev-inc/Maestro/blob/cli-2.14.0/maestro-cli/src/main/java/maestro/cli/command/PrintHierarchyCommand.kt) · [MCP 输出格式](https://github.com/mobile-dev-inc/Maestro/blob/cli-2.14.0/maestro-cli/src/main/java/maestro/cli/mcp/tools/ViewHierarchyFormatters.kt)
- Callstack 的 agent-device 只在最新快照内解释控件引用。AndroidWorld 把任务目标、初始化、成功判定与清理放在任务契约内。AutoTest 可以沿用当前 Maestro 驱动，用本轮观察限定引用，并让固定验收逻辑保留最终判定权。[agent-device](https://github.com/callstack/agent-device) · [AndroidWorld](https://github.com/google-research/android_world/blob/main/android_world/task_evals/task_eval.py)

### 补齐可靠性与首个网球场景

1. 消息阶段已校验 JUnit。新发现位于[最终收尾](../scripts/run_manifest.py)。用临时目录构造 verified 前台清单，登记三份 JUnit 和 verify.log，仅落盘 manifest.json 与合格的 cleanup.json，调用 finalize_manifest 得到 passed。下一轮补实际文件、阶段完整性和同轮身份回读，另测双份清单写入中断。这个反例只涉及合成输入。
2. [消息运行器](../scripts/mobile_message_runner.py) 的单阶段进程上限 180 秒，小于已用于 iOS 游客的驱动启动上限 240 秒。两值作用层次不同，这是潜在的提前终止风险。原生消息设备实测仍待构建。
3. 产品的无视频练习可用已有合成 A/B 直接做本地 API 场景。创建后依次验证 A 可见、B 读取同一私有对象返回指定 404、A 再读成功。删除后再验 A 读不到，同时保留数据库软删除事实。最后单独检查测试环境清理。先做该场景可避免把媒体处理和账号权限故障混在一起。[产品接口](https://github.com/annanliannan/tennis_data_master_app/blob/b6b157f315fba9dbb9f25f39eff4bc38b9d913cd/backend/app/uploads/router.py#L51) · [删除和详情](https://github.com/annanliannan/tennis_data_master_app/blob/b6b157f315fba9dbb9f25f39eff4bc38b9d913cd/backend/app/uploads/service.py#L1047)
4. 原生验收前再对照构建交接要求。当前 runner 接收制品路径和 build-source，校验安装摘要，尚未直接消费 build_manifest.py create 产生的整份清单。后续核对来源、产品 SHA、runtime 和 API origin 的一致性，明确哪些来自构建记录、哪些来自运行时观察。

## 709a7de 历史复核 · 消息阶段诊断

以下为前一轮发现。单阶段 JUnit、UI 失败后只读诊断和两平台前台清理复查已在 8279ae7 落地。

本次复核使用 AutoTest 709a7de 和产品 b6b157f。先处理消息失败时的诊断，再做 iOS 游客 AI 探索。首个新增网球业务选无视频练习记录，便于单独验证保存、回看和可见性。以下是设计与替身复核结果，设备实测以平台验收记录为准。

### 现场发现与下一次修改位置

| 观察 | 可能误判 | 修改和验收方式 |
| --- | --- | --- |
| [run_flow](../scripts/mobile_message_runner.py) 只检查退出码和 JUnit 文件存在。临时替身返回 0 并分别提供零例、截断 XML、含失败的报告，三次都被接受 | 报告损坏或拿错文件仍能进入下一阶段 | 单阶段核对真实 testcase、flow、状态和计数；补错误 flow、跳过与非零退出码。该实验针对 runner 的防护能力，未观察到真实 Maestro 返回矛盾报告 |
| 复用 MessageRunnerTest.simulate_run 注入 a-send、b-receive 失败，均在最终 verifier 之前退出，只留下 run.json。替身本身不生成 Maestro 调试材料 | B 超时后无法区分服务端已写、未观测到写入、重复写入 | 发送可能发生后做一次有超时的只读核验，记录当时所见，保留原故障；B 就绪失败则零发送。复用 [adapter](../adapters/tennis_backend/mobile_message_fixture.py) |
| [A 的 flow](../maestro/message/a-send.yaml) 等待正文与输入提示。产品 chat/[id].tsx 在请求前插入本地气泡、清空草稿，之后才完成请求 | A 端出现文字可能仍在发送或已失败 | 新鲜空会话中观察发送中结束、无重试提示，核对 B 的对端和完整正文、服务端唯一记录。后续以返回会话再读作独立检查 |
| 后台前置检查中，自动回读上次清理只在 iOS 分支执行。两平台 result.json 成功时 fixture 仍在运行 | 前台通过与资源已清理被混用 | 复用 check-cleanup 并绑定前次 run、构建和数据库；独立复查，清理未证实时阻断后台 |
| claim_devices 文件锁位于 checkout 内，只有消息入口调用。游客脚本、不同 checkout 和独立 MCP 都可能同时操作设备 | 另一执行器关闭弹窗、切页或修改会话 | 先验证串行交接，再把本机同一用户的共享锁用于受控入口。显式标记未接入锁的外部工具。按设备排序获取，部分失败时释放已获得的锁 |

先扩展现有 run.json、阶段结果、result.json 和 cleanup.json。每次尝试单独保留，重跑关联原 run。单次执行的 UI、服务端事实、清理分别记账。无数据库证据记为未知，零条注明查询时点。有序记录每步开始、完成和错误，失败后只能追加诊断。记录统一后再考虑跨平台聚合报告。

### 从已验证的实践提取实验

| 参考材料的证据范围 | 转成网球 App 的实验 |
| --- | --- |
| 公司移动测试项目有双平台真机合成场景的正常导航、定位恢复、主动拒绝、业务反例和取消记录 | 复用同一组任务分别测正常导航、唯一目标变名、同名歧义、禁用、空树、遮罩、会话切换。正常路径零模型请求，拒绝路径零点击，恢复保留第一次失败。独立核对业务错误是否仍会使整轮失败 |
| 公司 RN 项目有 iPhone 定位与应用状态读取实测，以及选择媒体未完成时连续点击、取消再试的组件用例 | 将快速点击与草稿状态留给可控的组件测试。设备只验证点击后系统选择器出现、取消回表单、再次选择成功。业务核验检查取消后无新增上传对象 |
| 公司 QA 流程把结果归集与有样本的业务通过分开 | 预期阶段数、实际执行数、失败和跳过都入摘要。零用例、仅工具握手、仅报告生成，均不能放行 |
| 开源即时通讯 App 让聊天列表先等目标会话同步，再对本次唯一正文做有界等待 | 保留现有 run_id，补 B 退回列表再进会话、历史仍为一条。重复显示与服务端重复分别定位。[Element X 同步等待](https://github.com/element-hq/element-x-android/blob/develop/.maestro/tests/assertions/assertRoomListSynced.yaml) · [文本消息](https://github.com/element-hq/element-x-android/blob/develop/.maestro/tests/roomList/timeline/messages/text.yaml) |
| 开源社交 App 把平台启动、权限和残留系统弹窗收拢，登录后检查落点 | 复用当前平台入口，单独记录宿主引导与业务弹窗。只有识别出对应宿主的已知提示才处理。登录后再确认合成角色，退出后回到游客限制。[Bluesky 启动](https://github.com/bluesky-social/social-app/blob/main/__e2e__/setupApp.yml) · [登录](https://github.com/bluesky-social/social-app/blob/main/__e2e__/flows/login.yml) |

### 业务场景顺序

| 顺序 | 用户操作 | 可判定结果及反例 |
| --- | --- | --- |
| 现在可做 | iOS Expo Go 游客从创建进入日记，分别选择练习、比赛、课程 | 每个入口显示对应登录理由；点「先看看」回日记选项，取消后回原 tab。当前 flow 只检查三项存在，实际触发登录拦截的是发布动态。产品依据为 app/app/create.tsx 的 handleJournalAction |
| 原生构建就绪 | 合成账号登录、重新打开、退出，再切换账号 | 重开后身份正确，退出后恢复游客限制；B 看不到 A 的私有草稿。检查 SecureStore 遗留会话，避免把重装当成退出 |
| 两台同平台设备 | B 在空会话等候，A 发一次，B 收到，退出会话再进入 | 完整正文及会话匹配，服务端只一条。随后独立验证已读，B 打开会话推进读取位置，A 的最新出站消息显示已读。未读数另起 B 未打开会话的场景 |
| 前台已清理 | B 退后台，A 发一次，B 恢复 | 后台时加独立状态观察，恢复后验证对端与正文。进程被回收时单列冷启动。另做 A 已写入但响应丢失的受控故障，核对同一 client_message_id 的恢复与唯一性 |
| 首个网球业务 | A 选择「记录练习」与「仅自己」，无视频保存，点「查看详情」，回列表再打开 | app/app/create-activity.tsx 有独立无视频分支。核对详情与记录 ID、所有者、无视频关联。用 B 认证读取同一对象，按产品权限契约检查不可见；A 删除后再查，另验取消无新增 |
| 媒体与社区 | 受控短片选择、取消、上传失败、重试、播放、删除 | app/app/create-post.tsx 当前要求短视频。先验取消和拒绝权限，再用合成短片。核对只关联一份媒体、播放进度实际推进、跨账号权限和临时文件清理 |
| 课程与教练 | 教练建课、邀请学员、学员日历回看、教学笔记保存与撤销授权 | 用一名已加入和一名未加入的球员形成对照，分别检查课程详情、教练可见与全课可见范围。复用账号和关系夹具，按业务逐个扩展 |
| 分析接入后 | 视频提交、排队、完成、失败重试、结果页返回 | 验证任务状态和路由归属，分析指标数值与模型质量由专项评测负责 |

后续调研优先找可复核的实际运行记录。公司知识库恢复访问后，核对外部 Expo 项目能否使用专用模拟器、双端配对、隔离账号、本机回环 API、取消回收与原始 JUnit 导出。要求同一构建的成功和故障样例，再决定是否投入平台接入。当前项目先在本机复现这些契约。

## 早期调研范围与可访问性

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

## Element X 与 Bluesky Maestro 对照

## 2026-12-24 运行结果与边界

本轮验证把四类证据继续分开：117 项 AutoTest unittest 属于代码/替身证据；Activity API run `19a005a4986e` 属于隔离后端 HTTP、只读业务 verifier 和 cleanup 证据；Tennis-AutoTest-A 的固定 Maestro 1/1 和脚本化 Agent CLI 属于真实 Simulator 证据；Agent MCP 因宿主未提供四个 Maestro 工具而未运行。

Activity UI 真实创建和详情打开通过，但列表 hierarchy 将本轮标题、类型和删除动作聚合，随后 CoreSimulatorService 断连。没有安全唯一的删除 selector，因此停止在列表观察并保留失败现场。下一轮应先恢复稳定的 Simulator/XCTest hierarchy，再由产品提供可独立识别的删除语义，才能继续列表归属、详情回看和安全删除。

本轮未访问到新的公司 GitLab 正文；已核验的 Mobile Mirror、merchant-ai、ios-client、android-client checkout 和公开 Maestro/Agent Device/AndroidWorld/Element X/Bluesky 资料仍按前文记录。KStack 继续受公司 SSO 限制，不能从链接推断正文。

本轮读取 Element X Android develop 的已公开 Maestro 文本消息与 room-list 同步示例，以及 Bluesky main 的 setupApp.yml 和登录 flow。Element X 先等待目标会话同步，再用本次 runId 生成唯一正文并在发送后有界等待；这支持了本项目保持单一 run_id、B 端文本等待和独立 DB verifier 分层的选择，不直接照搬其认证或 room selector。Bluesky 启动 flow 按平台声明权限，并对动画落稳设置明确等待；本项目仍把 Expo Go 首次系统提示限制在已观察到的文案和白名单内。登录 flow 显示输入焦点和键盘可遮住后续节点，进一步说明游客 PoC 应检查页面状态再操作，不能只依赖旧 observation。

这两仓都使用各自固定 Maestro YAML。当前有一个具体启发，但没有引入第二执行器：消息 runner 新增 JUnit 计数/flow 身份校验及每阶段收据；AI 与 CLI 设备 gate 仍分开。公司 Mobile Mirror / merchant-ai 的参考 checkout 版本和既有证据记录见本节之前的本地仓范围说明。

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

Mobile Mirror 的通用报告、证据 hash、套件 journal 和跨次对照也远超当前首个游客/Messages gate。当前只需要记录 Maestro 现有 JUnit/debug/screenshots、build/hash、设备代号、run_id、verifier 和 teardown 回读。先按上述失败实验补齐阶段结果和清理回读。

Android/iOS 主站测试模块和 KStack/内部自动化接入文档不直接复用：主站有独立 applicationId、Gradle/Xcode 构建、内部测试依赖和访问规则。能转化为本项目设计检查项的是分层覆盖、开发测试构建身份、可注入合成数据、可验证的 runner 与结果报告；要确认具体做法，需读到 KStack 正文并核实其是否支持本项目账号、Expo build 和当前开发环境。不能从主站测试目录推断出 KStack API 或迁用权限。

## 对 AutoTest 路线的调整

1. 继续以 Maestro 2.14.0 做固定 UI 流程，不因公司原生主站使用不同测试层或 Mobile Mirror 使用 Appium 就更换引擎。Android 和 iOS 共用游客流程语义，各自使用可信 package/bundle ID、设备健康检查和本地 API origin。明确 Appium、Detox 和 Midscene 的触发条件，发生具体能力缺口后做同场景、同构建、同设备对照。
2. AI PoC 必须先验证当前交互 Agent 的工具目录确实包含 Maestro，并通过宿主正常交互式审批调用。`codex exec` 中的 `interactive approval is unavailable in exec mode` 是非交互审批阻断。不能通过跳过审批、永久改成自动批准或把协议探针计作设备操作来绕过。
3. PoC 仅允许本地游客页面观察和导航。消息流程写入后端，仍由固定 runner 执行。Agent 不获得数据库凭据、fixture 文件内容或自由调用 API 的能力。
4. 用当前 fixture 为前台消息做两台设备正向 UI 检查与独立只读 verifier。先验证 B 登录和空会话，再由 A 发一个唯一 run_id，B 确认正文，之后确认仅一条服务端记录及清理完成。后台恢复用新 fixture/new run_id，与前台结果分别报告。
5. 产品方先确定 Expo 正式 Android applicationId 或 iOS bundleIdentifier、构建配置或可核验来源的 debug build。Google 官方 SDK 包现已安装，但 system-image license 尚未由用户接受，不能创建 AVD。用户在交互终端审阅并决定条款后，再准备设备。先在 iOS Simulator 或 Android AVD 完成单设备游客 smoke，再做双设备消息。安装包的 build origin、内部身份、签名与 API origin 都要留下证据。
6. AutoTest 回归与产品 App 测试可先做静态基线。产品消息静态检查的 async-storage 断言失败继续标为基线缺口，不扩成无关产品代码修改。

## 平台验收条件

| 阶段 | 进入条件 | 通过证据 | 失败或阻塞时的状态 |
| --- | --- | --- | --- |
| 环境复核 | AutoTest main、产品 checkout 与工具版本可读取 | 版本、工作区状态、flow syntax 和回归记录 | 只记录阻塞，沿用已有后端 probe，不重复无变化的写测试 |
| iOS Expo Go 游客 | SDK 54、专用 Simulator 和同 checkout 的本地 Metro | 主流程与消息、我的游客提示，JUnit 和截图 | 宿主引导或网络配置异常时留证，独立构建另验 |
| Android 产品身份与 SDK 许可 | 产品方提供 applicationId/配置或来源可信 APK；用户自行审阅并接受所需 Android image license | Expo 配置与 APK 内部 ID 匹配；license 已由用户决定；SDK 安装回读 | 不猜包名、不使用竞赛 Capacitor ID；没有 license 决定则不创建 AVD |
| Android AVD 与构建 | 已创建专用 AVD；产品来源可信的 build 可安装 | APK 来源、签名、SHA-256、Android/serial、API origin | 应用或设备条件缺失时留在 Gate 0 |
| iOS Simulator 与构建 | 已创建专用 Simulator；产品来源可信的 build 可安装 | bundle ID、build 来源、iOS 版本/UDID、API origin、JUnit/截图 | bundle ID、Simulator 或 build 缺失时留在 iOS Gate 0 |
| 游客固定流程 | 专用 iOS Simulator 或已装可信 APK 的单台专用 AVD | Maestro JUnit、步骤日志和实际截图 | 保留首个失败和产物，再决定有界复跑 |
| Agent + Maestro PoC | 交互会话公开工具，宿主审批已生效，游客 smoke 通过 | Agent 真实调用 inspect/run、实际页面断言，退出后 CLI 能接管 | 若 MCP 审批不能在该会话交互完成则标未执行，不降级成 CLI 冒充 AI |
| 双设备前台消息 | 同一平台的相同原生构建安装在 A/B、fixture health 正常 | 两端 UI 证据、A/B 身份、唯一 DB 记录、teardown 回读 | 发送结果不明时查询，不自动重发；隔离异常 fixture |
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

## 2026-12-26 实际材料回看与验证结果

继续检查了本机可读的公司 checkout：/Users/lwt/Desktop/kwai-mobile-mirror（feat/run-failure-followups，60401bec21b1）、/Users/lwt/Desktop/merchant-ai（merchant/wwh/feat/ks-summary，4644bc1a4309）、/Users/lwt/Desktop/ios-client（fix/gulu-widget-settings-preview，1fe57766de41）和 /Users/lwt/Desktop/android-client（fix/gulu-widget-settings-preview，42da291ad527）。读取路径与证据类型见上方 2026-12-25 表格。本轮借鉴的是文档与源码中页面/行归属、请求幂等、失败恢复、资源 ID 和测试分层机制，没有运行公司项目设备流程，也没有复制内部实现或配置到 AutoTest。KStack 正文仍受 SSO 限制，不推断内容。公开依据限官方 Maestro、React Native 文档/源码，实机结论仍以本仓库私有 Simulator 收据为准。

本轮 AutoTest 增量为跨窗口消息 intent 防重、v2 单 run 证据归集及恢复核验、Activity 阶段顺序约束、最终 fixture POST 历史摘要绑定和 cleanup scope 核验。真实设备 Activity 列表回看与删除已在 docs/IOS_VALIDATION.md 记录；练习/比赛/课程评测属于脚本化 Agent CLI，未做固定 CLI 配对回放。
