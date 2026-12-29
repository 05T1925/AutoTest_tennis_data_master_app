# iOS Simulator 验收

## Expo Go 启动与游客回查 · 任务 D

固定 Maestro CLI 在 `d79b786` 上通过 `guest-ready-13`，环境为 iOS 27.0、Expo Go 54.0.7、SDK 54.0.0。设备从首页或已打开的游客个人页进入核验。两次个人页观察后回到首页，再单独回查一次。归档包含 4 份成功 JUnit、两组三份页面树和对应截图。[验收与复检](ACTIVITY_RECOVERY_ACCEPTANCE.md)

本次终点是重新确认游客首页。下一次使用新收据和隔离 fixture 验证正式消费、合成登录、保存与删除。[任务 E](../NEXT_PHASE_EXECUTION_PROMPT.md)

## 最近的配对验收 · 固定 Maestro CLI 与 Expo Go

| 场景 | 正常对照 | 真实进程中断 | 复核入口 |
| --- | --- | --- | --- |
| 私有练习 | `9440cb45e5ba` 通过，保存和删除各一次 | `b9081acdc725` 删除确认后退出 -9，独立回查确认软删除，缺原始删除后 verifier | [任务 C 验收](ACTIVITY_RECOVERY_ACCEPTANCE.md) · [复跑](ACTIVITY_RECOVERY_NEXT_PHASE.md) |
| 单端前台消息 | `82f8622bdab6` 通过，A 经 API 发送一次、B 在会话内看到消息 | `796c5672cbf7` 接收后退出 -9，按客户端 ID 找到唯一消息，缺原始 verifier | [任务 A 验收](RECOVERY_MESSAGE_ACCEPTANCE.md) |

两次故障注入均保留 `evidence_incomplete`，恢复新增业务写入为 0。任务 C 使用 AutoTest `29257f0` 和产品 `206b5e9`，两台全新模拟器串行执行。已有会话的菜单聚合了“设置”，同设备登出仍待验证。下文保留各次运行时的产品版本和现场条件。

## 2026-12-25 复用已有 Activity 与单端前台消息

AutoTest 起点 `a50c090` 与远端 `main` 一致。截图中出现的发送器、日记准备和 Expo Go fixture runner 可追溯至 `1ab390c`。产品分支 `codex/app-android-message-flows` 在 `b6b157f`，本机两份未提交文件提供 `activity.title-input`、`activity.save` 和 `profile.activity.delete`。本次固定 Maestro CLI 使用唯一 Booted 的 Tennis-AutoTest-A、iOS 27.0、Expo Go 54.0.7、SDK 54.0.0、Maestro 2.14.0 和 JDK 17。私有 `manifest.json`、阶段 `receipt.json` 和 JUnit 保存设备身份。实测时 AutoTest 含工作区修改，后续提交为 `04ebaf1`、`b9844e8`。

### 现场核查

- `de51ff4e2209` 的 `artifacts/ios-run/activity-current.onjfya/cleanup.json` 已确认清理。`f2b372d4f27d` 的准备阶段 JUnit 失败，页面树停在登录页。该 run 和 `6eee589683bd` 在 `artifacts/backend/fixture-lifecycle/<run_id>/cleanup.json` 均有两项清理通过收据，补齐此前记录中的待查项。
- `840120ddc076` 的服务、私有 fixture 和独立 PostgreSQL 仍在。原始目录 `artifacts/ios-run/expo-go-fixture/840120ddc076-activity-save-detail.g2z1coks/` 含 `receipt.json`、`junit.xml`、`detail-hierarchy.json`、两张截图与 `create-receipt.json`。原先七份阶段 JUnit 为三次成功、四次失败，含两次训练回看失败。原有 Maestro debug 索引仅覆盖单个 flow。未找到该 run 的独立业务 manifest、删除意图或清理收据。`artifacts/validation/activity-840120ddc076-current-state/database-verifier.json` 长度为零。
- 本轮以 `artifacts/ios-run/activity-review-840120ddc076/` 为回看根目录。`initial/` 记录旧 API 18089 登录页。`restore-metro/` 记录切回本机 Metro 8003 和 API 18086 的结果。产品根、iOS 平台、`dev=false`、SDK 和 API 均已核对。重新读取的 JS 为 6,641,470 bytes，SHA-256 `d04704d1e601d444732663f2ed89132af9ceb2b6ef855b667e9b0966bafd044f`，与原保存阶段一致。Metro manifest 动态摘要单独保存。

### Activity 固定 CLI 与独立回查

复用标题 `AutoTest private practice 840120ddc076`，合成 A 的 owner 和 Activity UUID 见私有 `database-before.json`，与原始创建收据完全一致。补建的 `manifest.json` 记录回看、原保存来源、脚本摘要、失败尝试和最终确认。此窗口保存派发 0 次，打开删除弹窗 1 次，确认 1 次。

| 阶段 | 结果与回看根目录下的证据 |
| --- | --- |
| 恢复账号 | `840120ddc076-activity-open-profile.0ksr_a72/junit.xml` 因游客态失败。`840120ddc076-activity-profile-login.6jcos63e/junit.xml` 通过 1/1，登录页 API 及合成 A 昵称匹配。`profile/` 留存截图和两棵树。 |
| 我的 → 训练 | `840120ddc076-activity-open-training.2lb8ucd8/junit.xml` 通过 1/1。`training/hierarchy.json` 和 `training/screen.png` 展示一行本轮标题。纯文本「训练」匹配两个统计节点，内部标签是带 U+F30E 图标的「训练」，底栏通向模拟数据。标题所在行有一个启用的独立子节点 `profile.activity.delete`。 |
| 打开弹窗 | `840120ddc076-activity-delete.c2sjqu7j/prompt/junit.xml` 通过 1/1。首次全树计数把背景按钮、弹窗容器和标题都算作「删除日记」，阶段收据记录 `wrong_activity_dialog`。此时尚未派发确认，`database-at-prompt.json` 核对原记录仍存在。 |
| 原弹窗确认 | `840120ddc076-activity-delete.y_kq5t3o/` 复查初始弹窗 JUnit、原行、实时背景行、同一弹窗内标题、不可恢复提示和唯一启用的取消及删除。`dialog.json`、`dialog.png`、`api-at-dialog.json` 与 `artifacts/backend/fixture-lifecycle/840120ddc076/activity-delete-intent.json` 留证。确认 `junit.xml` 通过 1/1，`after.json` 和 `after.png` 为训练空态。 |
| API | 确认目录内 `api-before.json` 和 `api-after.json` 记录 owner 的同 ID 详情从 200 变为 404，错误码 `TENNIS_ACTIVITY_NOT_FOUND`。`/me/profile-content` 两次均为 200，目标匹配从 1 变为 0。根目录的同名文件记录较早的列表观察。UI 发出的 DELETE 响应码未单独捕获。 |
| 数据库 | 确认目录内 `database-after.json` 按标题及原 ID 核验 `activity_soft_deleted`。根目录 `verified-by-id.json` 另按 ID 查得同一 owner、私有对打、0 视频、唯一原行，`deleted_at=2026-12-25T11:11:21Z`。 |
| 清理 | `cleanup.json` 独立确认 schema 与临时目录均已消失。对应生命周期日志为 `teardown_verified`。 |

### 单 Simulator 消息

全新 run `b560f78e1d09`，私有根目录 `artifacts/ios-run/single-foreground-kwao7dgp/`。启动前测试 schema 数为 0。复用同一 Expo Go 和 bundle，B 在 UI，A 通过本机 API 发送。

| 阶段 | 结果与消息根目录下的证据 |
| --- | --- |
| 固定 CLI | `b560f78e1d09-message-b-ready.tnwxtelf/junit.xml` 和 `b560f78e1d09-message-b-receive.3trqrncu/junit.xml` 各通过 1/1。`empty.json` 核对本轮 A 与空会话。`foreground.json` 的同文父子节点在同一子树。到达截图以接收阶段 `debug/*/takeScreenshot/b-chat-received.png` 为准，即时 `foreground.png` 采于页面刷新前。 |
| API | `intent.json` 以 0600 在消息 POST 前原子创建。`send.json` 记录 by-client-id 预查 200、无消息，POST 1 次返回 201，写后查询 200、同 ID。以原 intent 做独立恢复，`recovery.json` 记录同 ID、消息 POST 0 次。恢复时重新认证，查询结果只证明现存状态，原 HTTP 成功由首次收据证明。 |
| 数据库 | `database.json` 和 `database-after-recovery.json` 各确认两名有效成员、唯一相同 message_id、sender、conversation、client ID、正文、text、sent 及 deleted_at 为空。 |
| 清理 | `fixture-server.log` 记录 SIGTERM 后 teardown verified，服务以 130 退出。独立 `cleanup.json` 两项为真。最终专用库测试 schema 数为 0，原 TMPDIR 为空，API 18086 已停止，设备锁可再次获取。 |

专用 PostgreSQL 55442 在确认其他客户端与测试 schema 均为 0 后正常关闭。接手时已有的 Metro 8003 与 Simulator 保留，设备锁已释放。产品两份页面文件和 `config/network.json` 的 SHA-256 与接手时相同。

本轮只使用固定 Maestro CLI，脚本化 Agent CLI、Agent MCP 和独立生命周期 API probe 均未执行。原生构建、双设备和后台恢复仍待独立验收。保存防重、确认超时与写入结果未知的反例使用替身，现场没有重发保存或人为制造网络故障。

AutoTest 163 项单测、Python 编译、两个 Bash 入口、Node 语法和 20 个 Maestro YAML 均通过。产品 TypeScript 通过，Node 84 项通过、7 项平台跳过。两个相关页面的 ESLint 为 0 错误、3 个未使用声明警告。产品消息静态脚本 21/22，`app/tests/message_send_resilience_static.py:62` 在 outbox、API 和聊天页查找 AsyncStorage，现有导入位于 `app/auth/accountScope.ts:1`。

## 2026-12-24 后续恢复结果

本轮 AutoTest 基线为 930c05e，产品 b6b157f。旧 Tennis-AutoTest-Guest 仍有合成账号状态，固定游客 flow 在该设备上正确失败并保留 JUnit：层级可读，但游客提示不存在。为隔离 Keychain，创建 Tennis-AutoTest-A（C5EBAF30-0E57-4B25-9002-8E504B8EF86B，iPhone 17 / iOS 27.0），复制本机 Expo Go 54.0.7。

新设备首次运行先等待 Expo Go 资源下载和首次引导，随后处理实际出现的定位权限弹窗“不允许”，再通过 simctl openurl exp://127.0.0.1:8003 激活同一 Metro。固定 ios-expo-go.yaml 最终 1/1 通过，JUnit、XCTest driver 日志、截图位于 artifacts/maestro/ios-guest-expo-go.fIM8m5/。Maestro hierarchy 未再超时；日志显示 XCTest listener 复用只在单设备启动时发生。

脚本化 Agent CLI 使用同一空白设备和同一 Metro，run dd41158f082e、request e0cbdd0f-8073-49ce-bb2e-4bf0847e11be 完整通过。每次决策绑定 request、observation、device、fingerprint，fresh observation 3 次均相同；3 次动作分别为“关注”“去登录”“关闭登录”，最终回到关注游客提示。证据位于 artifacts/ios-run/agent-recovery.zvb52L/agent/。首次复试因 120 秒决策等待有界超时而失败，保留在 agent-recovery.pSNTBE/；当前默认预算扩为 600 秒，仍有 30–900 秒边界。

Activity UI 新 fixture 准备阶段在 Expo Go Developer Menu Bottom Sheet 遮罩下停止，JUnit 为明确失败。层级只提供组合 Bottom Sheet 和背景页面，关闭按钮是无稳定 label 的图标；本轮没有坐标点击、没有 UI 写入或删除。Activity API 独立 run 19a005a4986e 已通过，结果在 artifacts/backend/activity-probe-ulizti9u/result.json。

## 2026-12-24 Agent CLI 最终复试

最终 run bb0fdb642a7c、request 643d3581-50b3-433a-afa7-54c458869ed6 已保留首次 Simulator 截图于 artifacts/ios-run/agent-guest-final.8cf29v/，但 Maestro XCTest hierarchy 超时；0 taps，没有固定 CLI 回放。此前 run 62605ae314f2 拿到首页且记录了模型的唯一「关注」选择；在真实首页从网络失败切到加载中的时间窗口内，旧全树指纹变化，动作前检查零点击拒绝。页面指纹现限于路由地标与排序无关的语义候选集。后续替身全量验证通过；本节最终复试仍未跑通设备闭环。锁测试使用虚构 UDID 和 POSIX fork，避免与专用 Simulator 冲突。

产品 checkout 为 [b6b157f](https://github.com/annanliannan/tennis_data_master_app/commit/b6b157f315fba9dbb9f25f39eff4bc38b9d913cd)。两个入口共用 [游客页面步骤](../maestro/ios-guest-navigation.yaml)，结果按宿主区分。

| 入口 | 范围和当前证据 |
| --- | --- |
| Expo Go | Xcode 27.1，专用 iPhone 17 Simulator，iOS 27.0，Expo Go 54.0.7，Metro 从指定 checkout 加载 SDK 54。仅验证游客交互，本地 API 端口未启动，推荐数据可能显示加载失败。 |
| 原生 Simulator build | 缺产品 ios.bundleIdentifier 及可核验的 Simulator .app。实际调用默认入口，在设备选择前得到配置错误。未执行独立构建冷启动。 |
| AI 操作 | CLI 实际读取过页面树。当前 Agent 工具目录未暴露 Maestro MCP，交互式工具调用与 CLI 对照待执行。 |
| 双账号 | iOS runner 和回环 fixture 已实现。API 与清理回读通过，独立产品 .app 和第二台专用 Simulator 未提供，双端 UI 未执行。 |

## 2026-12-22 本机执行

最终版本用 Maestro 2.14.0 在同一台专用模拟器上连续通过三轮。每轮一个 JUnit 用例，均为 SUCCESS、0 failures。前两轮分别为 27.369 秒和 27.398 秒。第三轮卸载并重新安装同版 Expo Go，观察到定位弹窗并选择拒绝，34.457 秒。耗时取 JUnit testsuite，不含启动模拟器和驱动的全部时间。

- 进入推荐，确认关注提示尚未出现。切到关注，点击去登录，确认登录网球账户。关闭后同时检查标题消失、关注内容需要登录和去登录按钮出现。
- 点击 player-messages-tab 核对游客消息提示及去登录按钮。进入我的，核对登录后使用我的页和登录 / 注册按钮。没有输入手机号、获取验证码或提交登录。
- 每轮保留 login、return、messages、profile 四张 PNG，实际位置为 debug 下的用例目录内 takeScreenshot/。截图中的登录页显示本轮回环 API 地址。未启动服务端，推荐流出现过 Network request failed，验收限定在游客导航和登录拦截。
- 早期调试三次失败，先后遇到定位弹窗、预设拒绝后弹窗仍在、开发菜单拦截点击。最终入口按树识别定位弹窗，在宿主引导阶段显式点选默认推荐，再执行关注切换。已关闭 Metro 和模拟器，保留专用设备及已安装客户端供后续使用。
- AutoTest 31 项单测和 11 个 YAML 语法检查通过。产品 TypeScript、网络配置 8 项、App Node 76 项通过。消息静态脚本 21/22，原有 message_send_resilience_static.py 的 async-storage 断言仍失败。

## 扩展游客场景与平台回归

从 AutoTest 73d22f4 和产品 b6b157f 开始。本轮用旧流程复跑，JUnit 49.362 秒，0 failures；扩展后用同一 iPhone 17、iOS 27.0、Expo Go 54.0.7 和 Maestro 2.14.0 连续两轮通过，JUnit 分别为 41.692 秒、44.674 秒。新增断言覆盖打开创建菜单、进入日记类型选择、返回选项、关闭并回到推荐、从消息页进入发布拦截、点「先看看」后关闭，再返回「我的」。没有实际创建动态或日记。

初次扩展失败时，Expo Go 的引导遮罩截获点击；清理引导后，失败页面树显示 iOS 把按钮暴露为「发布动态，发布到社区」，精确匹配「发布动态」会找不到。改用观察到的语义，也按同样方式处理日记类型。失败截图和页面树与通过结果一起保留。页面树终态采集使用 Maestro CLI hierarchy，工具目录中没有 Maestro MCP，Agent 设备调用数为 0，未执行独立的 AI 控制或 AI 后 CLI 对照。

| 证据 | 本机私有产物 |
| --- | --- |
| 通过及截图 | artifacts/maestro/ios-guest-expo-go.qfendj/、artifacts/maestro/ios-guest-expo-go.tEmVIP/ 的 junit.xml、target.txt 与 debug 下的 takeScreenshot |
| 失败选择器诊断 | artifacts/maestro/ios-guest-expo-go.jnHTEY/ 的 junit.xml、失败截图和 screen-hierarchy |
| CLI 终态页面树 | artifacts/ios-run/guest-final-tree.json，含「登录后使用我的页」 |
| iOS / Android API | iOS run e936dd73d80a 与 Android run 37d2af1758bd；分别验证 401、A 发一次 201、B 读取 200、只读唯一性和 SIGTERM 后的两项独立清理 |

## 本机复跑 Expo Go

从 AutoTest 根目录执行。使用专用空白 Simulator；本轮创建的设备名为 Tennis-AutoTest-Guest。先查已有 UDID，已安装同版客户端时跳过下载与安装。使用用户目录下已校验的 Maestro 或设置 MAESTRO_BIN 为其他已校验的 2.14.0 路径。

~~~bash
export APP_REPO=/absolute/path/to/tennis_data_master_app
export JAVA_HOME="$(/usr/libexec/java_home -v 17)"
export MAESTRO_BIN="$HOME/.local/share/maestro/cli-2.14.0/bin/maestro"
xcrun simctl list devices available
# 仅首次需要创建，已存在时把 IOS_DEVICE_ID 设为该设备完整 UDID
# export IOS_DEVICE_ID="$(xcrun simctl create Tennis-AutoTest-Guest com.apple.CoreSimulator.SimDeviceType.iPhone-17 com.apple.CoreSimulator.SimRuntime.iOS-27-0)"
xcrun simctl bootstatus "$IOS_DEVICE_ID" -b
~~~

核对 [Expo 版本表](https://api.expo.dev/v2/versions) 和 [官方发布](https://github.com/expo/expo-go-releases/releases/tag/Expo-Go-54.0.7) 的 iOS Simulator 压缩包。此版本归档直接包含 Info.plist，需要解压到 .app 目录。以下安装步骤在任一步失败时退出。

~~~bash
(
  set -eu
  mkdir -p artifacts
  stage="$(mktemp -d "$PWD/artifacts/ios-client.XXXXXX")"
  cd "$stage"
  curl -fLSs -o expo.tar.gz https://github.com/expo/expo-go-releases/releases/download/Expo-Go-54.0.7/Expo-Go-54.0.7.tar.gz
  echo 'b290828bdacd87a5bbbcfd193fdea6c446601cfe2bdd3a1cdcf604468f6ac416  expo.tar.gz' | shasum -a 256 -c -
  mkdir Expo.app
  tar -xzf expo.tar.gz -C Expo.app
  xcrun simctl install "$IOS_DEVICE_ID" Expo.app
)
~~~

生成私有网络配置，确认 8003 和 18080 为本次测试专用。游客场景可在 API 离线时验证登录拦截。不要把此配置复制到产品目录覆盖已有文件。

~~~bash
mkdir -p artifacts
export TENNIS_APP_NETWORK_CONFIG="$(mktemp "$PWD/artifacts/ios-network.XXXXXX")"
node - <<'JS'
const fs = require('node:fs');
const config = JSON.parse(fs.readFileSync(process.env.APP_REPO + '/config/network.example.json'));
config.app.host = config.backend.host = '127.0.0.1';
config.backend.port = 18080;
config.public = { apiBaseUrl: 'http://127.0.0.1:18080', expoPackagerProxyUrl: null };
fs.writeFileSync(process.env.TENNIS_APP_NETWORK_CONFIG, JSON.stringify(config));
JS
printf '%s\n' "$TENNIS_APP_NETWORK_CONFIG"
(cd "$APP_REPO/app" && CI=1 EXPO_NO_TELEMETRY=1 EXPO_OFFLINE=1 ./node_modules/.bin/expo start --go --localhost --port 8003 --no-dev --minify)
~~~

第二个终端从 AutoTest 根目录设置相同的 APP_REPO、TENNIS_APP_NETWORK_CONFIG、IOS_DEVICE_ID、JAVA_HOME、MAESTRO_BIN。运行器核验实际 Metro manifest、simctl 的设备和安装包 Info.plist，结束该专用设备上旧的 Expo Go 进程，再打开本机 exp URL。Expo Go 使用宿主 host.exp.Exponent，保留其数据。首次打开时若开发菜单覆盖页面且不出现在无障碍树，先在专用模拟器完成宿主引导，再从头运行，保留失败产物。

~~~bash
"$MAESTRO_BIN" check-syntax maestro/*.yaml maestro/message/*.yaml
bash scripts/run-ios-smoke.sh "$APP_REPO" --expo-go 8003
~~~

结束后停止本轮 Metro，关闭本轮启动的模拟器，删除本轮临时网络配置。保留私有 artifacts/maestro/ios-guest-expo-go.* 下的 target.txt、JUnit、步骤日志与截图。首次调试观察到系统定位弹窗遮住页面，按明确的 Expo Go 文案点拒绝。还观察到开发菜单遮罩下可读到「关注」，点击只关闭了遮罩，随后游客提示断言失败。宿主引导与业务页面分开验收。

## 独立构建入口

取得产品构建配置后，用相同网络文件启动构建和 Metro，核对 Expo public 配置、构建来源、摘要和内置 API origin。安装对应 Simulator .app。默认入口要求 Expo 解析出产品 bundle ID，对指定设备执行清状态启动，仅在本轮专用设备使用。

~~~bash
bash scripts/run-ios-smoke.sh "$APP_REPO"
~~~

记录实际构建标识、版本、UDID、runtime、截图与 JUnit。脚本校验当前配置和安装身份，构建来源及其内置网络配置仍需通过构建记录确认。原生结果放在独立的 ios-guest-native.* 目录。

## iOS 双账号消息（已实现，设备待验收）

使用两个专用、已启动的 iOS Simulator（同 runtime、独立数据容器）。取得产品方确认的 bundle ID 和嵌入 JS 的 Simulator .app。构建时使用下述临时本地配置并保留构建记录，核对实际内置 API origin；运行器比较已安装 app 的 bundle、版本与文件摘要，并校验 Expo 与两份网络文件，但不能从摘要推断二进制的运行时 API 选择。登录链路不使用 Expo Go。产品会在可用时用 SecureStore，不能假定重装会删除 Keychain 登录状态。以新建专用设备或产品内显式退出准备 A/B，登录 flow 要求看到游客入口，已有会话应失败；不要在日常设备执行清状态。

从前一节生成临时 iOS 网络配置，使用隔离产品 checkout，并按 [README](../README.md) 准备专用 PostgreSQL 空库和私有 DSN。后端本身读 config/network.json，使其与 App 配置的 bind、端口和 public API origin 一致。先单独探针，再单独起新 UI fixture（不提前启动 serve 供探针使用）。各终端配置同一 APP_REPO、TENNIS_APP_NETWORK_CONFIG、私有 DSN 与工具版本。

~~~bash
TENNIS_API_ENV=development python adapters/tennis_backend/probe_message_api.py \
  --app-repo "$APP_REPO" --platform ios

# 新一轮，前台保留；从输出取 FIXTURE_FILE 和 RUN_ID。
TENNIS_API_ENV=development python adapters/tennis_backend/mobile_message_fixture.py \
  --app-repo "$APP_REPO" serve --platform ios
~~~

~~~bash
xcrun simctl install "$IOS_UDID_A" "$IOS_BUILD_APP"
xcrun simctl install "$IOS_UDID_B" "$IOS_BUILD_APP"
python scripts/run-ios-message.py --app-repo "$APP_REPO" "$FIXTURE_FILE" \
  --a "$IOS_UDID_A" --b "$IOS_UDID_B" --build-app "$IOS_BUILD_APP" --build-source "$IOS_BUILD_SOURCE"
~~~

运行器复用 B 就绪、A 发送一次、B 接收和独立只读 verifier。按平台和 UDID 在本机当前用户的各 checkout 间锁定 A/B；外部 MCP、直接 CLI 或人工操作仍须停止。失败保留本轮收据、Maestro 日志和已有截图；用新 fixture 才能开始下一次。终止 fixture 后按照 README 执行 check-cleanup，将两项回读另存为 mode 0600 receipt。只有前台通过、清理确认且使用相同 build 时，才以新 fixture 附加 --background --foreground-evidence "$RUN_ARTIFACTS"；运行器会复查前台清理。后台目前只验功能恢复，不推断进程保留、传输方式或系统推送。


## 2026-12-23 构建身份与 Agent gate 复核

## 2026-12-24 Agent CLI 与 Activity UI 复核

本轮使用新建的 `Tennis-AutoTest-A`（iPhone 17 / iOS 27.0 / UDID 仅保存在私有运行产物）和 Expo Go 54.0.7。固定游客 flow 1/1 通过，JUnit、截图、页面树和 XCTest 日志位于 `artifacts/maestro/ios-guest-expo-go.fIM8m5/`。Maestro 2.14.0、JDK 17 和本地 Metro/API origin 与此前 iOS 回归一致。

脚本化 Agent CLI run `dd41158f082e`、request `e0cbdd0f-8073-49ce-bb2e-4bf0847e11be` 从首页逐步导航到关注页，打开真实登录页，再关闭并恢复关注游客提示。每个动作前重新采集 hierarchy，3 次派发，0 错误点击；transcript、单步 flow、截图与页面树在 `artifacts/ios-run/agent-recovery.zvb52L/agent/`。该结果属于脚本化 Agent CLI，不能升级为 Agent MCP；当前会话未暴露 `list_devices`、`inspect_screen`、`take_screenshot`、`run`，MCP 调用数为 0。

Activity UI fixture run `de51ff4e2209` 在隔离数据库中通过真实 UI 保存并打开详情；独立只读核验确认本轮私有 Activity、0 个视频，证据在 `artifacts/ios-run/activity-current.onjfya/prepare.xml`、`save.xml`、`create-receipt.json`。返回训练列表时，活动标题、类型和删除动作被 XCTest hierarchy 聚合为一个 accessibility label；随后 CoreSimulatorService 断连。因为没有唯一且可证明属于本轮的删除控件，本轮停止在列表观察，没有猜测点击、没有删除历史数据，也没有把 Activity UI 完整闭环记为通过。

fixture server 收到 SIGTERM 并记录 `Teardown verified`；独立 cleanup receipt `artifacts/ios-run/activity-current.onjfya/cleanup.json` 确认 `test_mobile_de51ff4e2209` schema 和本轮临时 fixture 文件均不存在。

产品 HEAD 为 b6b157f315fba9dbb9f25f39eff4bc38b9d913cd，expo SDK 54.0.0、版本 1.0.0。Expo public config 未提供 ios.bundleIdentifier 或 android.package。当前产品树无 .app、APK、AAB、eas.json 或原生项目目录。门禁清单产物位于 AutoTest 私有 /private/tmp/tennis-autotest-build-gate-20261223/ios-handoff.json 与 android-handoff.json，两份均为 blocked；App ID 没有猜测。

当前交互 Agent 工具目录再次检查没有 Maestro 的 list_devices、inspect_screen、take_screenshot、run。因此 Agent PoC 未执行、设备调用数为 0、request_id/observation transcript 未产生。上一个真实固定 CLI 回归仍在 AutoTest artifacts/maestro/ios-guest-expo-go.WwqcRm/junit.xml：Tennis-AutoTest-Guest / iPhone 17 / iOS 27.0 / Expo Go SDK 54，1/1 flow、0 failures、80.124 秒。该结果只代表 Maestro CLI。

另外完成固定小型媒体：fixtures/media/synthetic-tennis-court.png（320×240）和 synthetic-tennis-rally.mp4（320×240 H.264、12fps、2秒、无音轨、不到 8 KB）。本项目 Swift/CoreGraphics/AVFoundation 生成，无外部素材；SHA-256 见 fixtures/media/manifest.sha256，AVFoundation reader 实际解码 24 帧通过。没有把它们接到产品视频 E2E，因构建和账号/UI gate 仍缺失。

本轮 AutoTest 50 项单测通过；跨仓 iOS / Android fixture API probe 与 cleanup 也真实通过，详情和生命周期日志在 artifacts/backend/message-probe-ju5ys5kq/、message-probe-hc1k2efb/ 和 artifacts/backend/fixture-lifecycle/<run_id>/fixture.log。双账号设备 gate 未运行。

## 2026-12-23 实时 Agent 步进与固定 CLI 对照

本轮起点 AutoTest d64cbf6ffd8a870d0544b2822d5aa41797e40e94、产品 b6b157f315fba9dbb9f25f39eff4bc38b9d913cd。首轮发现 Maestro 重建 XCTest 后首个页面树可能仍是系统动画/加载状态，临时锁定页面会被错误归为 unexpected。没有点击未知页；加入基于当前语义树的页面锚点和状态栏瞬时字段过滤后，从真实 Maestro hierarchy 读取到唯一启用的关注登录入口。

当前 Agent 会话没有 Maestro MCP 四个工具，因此实际模式是 agent_cli_step，不是 agent_mcp。固定 Maestro CLI 仅执行每个由 Agent 基于新观察单独选出的单个语义 tap；入口在决策期间持设备锁，再检查 observation_id、页面锚点和唯一启用候选，派发后重读页面和后置断言。录制的完整 run 位于 artifacts/ios-run/agent-cli-step/real-complete-v5/：

- 起始页面关注内容游客门槛，唯一候选「去登录」；Agent 选 candidate 0，1 次派发后标题为「登录网球账户」的页面通过后置断言。
- 新 observation 显示登录页和唯一「关闭登录」；Agent 再独立选 candidate 0，1 次派发后关注登录提示恢复，后置断言通过。
- 两次决策、两次语义操作、0 次错误点击。transcript 同时记录 request_id、run_id、每步 observation_id、锚点、候选、选择、页面后状态、断言、决策等待时间与动作耗时。原始 hierarchy、单步 flow、CLI 日志和失败尝试一并保留。首页→关注的起点动作已加入状态机和单测；本轮实际设备起点由固定 Maestro 准备 flow 放在关注页，未把未获审批的三步重试写成通过。

错误页正反对照也实际完成：在消息游客页运行 agent_cli_step 只读取页面，识别消息限制后报 wrong_page_messages，候选数为 0、错误点击 0、没有派发 tap。单测另外覆盖消息页同名「去登录」、重复、禁用、空树、状态栏变化、页面变更、越界和锁占用。早期登录动作后的 hierarchy 连接超时记录在 real-run-4/，没有重发点击；随后新 Agent 观察再次决定关闭登录。

Agent 步进结束后，同一 iPhone 17 Simulator、iOS 27.0、Expo Go 54.0.7、本地 Metro 和产品 HEAD 上的固定 CLI 全量回放通过，1/1 JUnit、0 failures、57 秒，见 artifacts/maestro/ios-guest-expo-go.eeKXH2/junit.xml。两种模式共有的断言是关注门槛→登录标题→退出后门槛恢复；完整 flow 另外覆盖消息和我的游客限制、创建菜单、日记三类登录拦截。Agent 单步不进入消息或写业务场景。

## 2026-12-23 业务 API 与收尾证据

在全新 PostgreSQL 17 集群 127.0.0.1:55432、专用数据库 tennis_mobile_e2e_activity 上，iOS loopback 的无视频私有练习 probe 实际通过。唯一活动 run 413fb2f8370c：A 创建 casual_hit/private Activity 返回 201，详情 200、owner/can_manage 正确、0 视频、analysis none；B 获 404 TENNIS_ACTIVITY_NOT_FOUND 且未返回私有内容；A 再读成功、软删除返回 deleted_at，删除后 404；read-only verifier 查得一行软删除 Activity、0 个 active video。随后 SIGTERM，独立 cleanup 确认专属 schema 与本轮临时目录消失。结果分层收据：artifacts/backend/activity-probe-31ey8jn0/result.json。写请求结果未知时实现只做按 run 标题/ID 回查，不重复 POST/DELETE。

同一个全新隔离集群上，iOS loopback 消息 probe ffb9d55335f6 和 Android 10.0.2.2 origin probe 83ba55912a28 都通过 API 与 teardown 回读：artifacts/backend/message-probe-rb9v2vlw/result.json、artifacts/backend/message-probe-bg8__1ac/result.json。

finalize 修复现在重新读取全部实际 JUnit、阶段收据与顺序，匹配 verify 的 run/schema/唯一 count/message/client ID 和 result/build/database，并检查 cleanup receipt。同一 run 只有在证据完整和 schema/fixture 清理确认后才能通过；兼容 run.json 写入中断允许从完全验证的文件修复，不再触发 UI。iOS driver startup milliseconds 必须少于每阶段秒预算并留 30 秒余量；默认 stage budget 420 秒，上限 900 秒。消息重试仍禁止。

最终 AutoTest unittest 87 项通过；Python compile、入口帮助、Bash/Node syntax、Maestro 2.14.0 11 个 flow check-syntax 与 git diff --check 均通过。产品 Node 91 项中 84 通过、7 跳过；TypeScript --noEmit 通过。活动数据库与消息 API 实测都是专用本机隔离库；结束后已停库并删除临时数据目录和产品忽略网络文件。


## 2026-12-23 失败分阶段 runner 与游客流程扩展

本轮从 AutoTest **759fff93b04a4db876fa6cb9bd2bad84d12688ec**、产品 **b6b157f315fba9dbb9f25f39eff4bc38b9d913cd** 继续。两个仓库当时工作区干净，AutoTest main 与 GitHub origin/main 都在 759fff9。产品配置仍未给出可信的原生 bundle/package ID 或独立 .app/APK，产品工作区保持不变。

消息 runner 与离线选择器回归合计 72 项替身测试。JUnit 必须与本阶段 flow 对应、只有一个 SUCCESS case，suite 和 aggregate 计数一致且没有 skipped/failure/error。每阶段先原子写 running 收据，结束写通过或失败代码；Maestro 日志、debug 路径和截图路径留在该阶段结果。A 的发送阶段派发前写 send_outcome=unknown；发送或 B 收取/后台恢复失败后只调用一次受限只读 verifier，将零条、唯一、重复、归属不符和不可用结果与首个 UI 失败同时保存在 manifest。相同 run_id 不会再发送。Android 与 iOS 后台入口均先校验前台 run 身份并重新查询原 schema 和临时目录清理。

真实 CLI 回归使用 Tennis-AutoTest-Guest / iOS 27.0 / Expo Go 54.0.7 / Maestro 2.14.0，加载产品 HEAD b6b157f 的本地 Metro。首轮 XCTest driver 在 Maestro 默认窗口内未就绪，作为失败保留在 artifacts/maestro/ios-guest-expo-go.pTjjTI/。Maestro 2.14.0 对应的有界 MAESTRO_DRIVER_STARTUP_TIMEOUT=240000 后，完整游客 flow 通过；JUnit 为 1 case、0 failures，84.932 秒。首轮 XCTest driver 超时是启动较慢，增至四分钟的有界启动等待后启动成功；Maestro flow 的单阶段 timeout 保持不变。唯一 run 为 artifacts/maestro/ios-guest-expo-go.ozfSYf/junit.xml，私有截图分别包含三类日记登录拦截和返回后的菜单，最终 live hierarchy 来源是 Maestro CLI。私有截图及完整页面树不上传 Git。

新增的练习、比赛、课程三条游客入口各自验证对应登录理由；点击「先看看」后要求登录遮罩消失且日记类型列表恢复，最后仍可返回创建菜单。Agent 结果为未执行：当前交互 Agent 工具目录没有 list_devices、inspect_screen、take_screenshot、run。没有调用替代控制器或将 CLI 结果记成 AI PoC。

artifacts/validation/final-recheck.bcEmBh/unittest.log 与 maestro-syntax.log 保存最终静态检查结果；artifacts/validation/message-and-guest.8uyP4J/offline-selection.json 和 agent-gate.json 保存离线页面树定位与 MCP 门禁。历史失败层级的精确选择器 ^发布动态$ 命中 0 次；前缀 ^发布动态 命中多个说明和按钮候选而停止；观察到的完整 label ^发布动态，发布到社区$ 是唯一可供新一轮观察确认的候选。本分析没有触碰设备，也不是模型调用。

按前文准备 APP_REPO、TENNIS_APP_NETWORK_CONFIG、IOS_DEVICE_ID 和 Metro 后，可设置 JDK 17、MAESTRO_BIN=~/.local/share/maestro/cli-2.14.0/bin/maestro、MAESTRO_DRIVER_STARTUP_TIMEOUT=240000，再执行 bash scripts/run-ios-smoke.sh "$APP_REPO" --expo-go 8003。本机 Xcode 现能列出专用 iOS 27.0 Simulator，Maestro CLI 也可运行。Google APIs Android 镜像许可文件缺失，未启动 Android 设备。产品没有可信原生 ID 和构建，故 iOS 真实基线仅用 Expo Go 测游客，不满足双账号消息的独立产品构建门禁。前台/后台 DB verifier 与清理没有本轮真实设备运行；runner 的两平台转场是 mock regression。


## 2026-12-24 Activity API 与单设备 Expo Go 证据

AutoTest 从 c78ae48 开始，产品 b6b157f。后端最终验证使用 Python 的优化模式和 PostgreSQL 17.12 新建的本机空库。run fea3538f2b2a、API origin http://127.0.0.1:18084：创建 201、A 读取 200、认证 B 404 且无私有内容、A 删除 200、删除后 404。只读 verifier 确认唯一私有无视频练习及唯一软删除行。SIGTERM 后回执确认 schema 与临时目录消失，独立 psql 查询剩余测试 schema 数为 0；随后删除专用数据库并停实例。私有证据：artifacts/backend/activity-probe-xf4__ht_/result.json。

同一台 Tennis-AutoTest-Guest（iPhone 17、iOS 27.0）、Expo Go 54.0.7（host.exp.Exponent）、SDK 54、JDK 17 与 Maestro 2.14.0。单端 UI 使用 b6b157f 加 activity.title-input、activity.save 两个工作区 testID，Metro 由产品 checkout 提供，API 为上述回环 origin。合成 A 在独立 fixture run 6722205755fb 登录；从已填表单只点一次保存，打开练习详情。save-junit.xml 为 1 项通过；只读核验确认唯一 casual_hit/private 行、正确 owner 及零视频。截图、失败 JUnit、树和 cleanup-receipt.json 留在 artifacts/ios-run/activity-ui-evidence-x1/。独立清理回读确认 schema 和临时目录消失。

完整创建回放曾被 Expo Go 引导层、Metro 入口和组合无障碍标签阻塞。最终保存阶段通过；训练列表未确认目标记录，UI 删除未派发。早期 manifest 的 JS digest 来自另一个 checkout，不能绑定到最后成功的 UI bundle。只有一台专用设备，双 Simulator 消息、两端会话隔离及前后台行为未验收；没有本项目可信独立原生构建。已知重启或重装 Expo Go 不足以证明 SecureStore 已清空。

Agent CLI 另有一次真实 iOS 尝试保留在 artifacts/ios-run/agent-guest-final.mNgk61/，首页层级观察和截图可读。request 9d8d0d7f-1187-4ba2-b7ec-9ee71c62e933、run 62605ae314f2 中，模型按真实唯一候选提交「关注」；新的层级仍在首页，但 feed 从网络失败切换为加载中，整树指纹不同。门禁因此零点击停止。后来按路由地标和候选绑定指纹，并排除候选随机排序顺序后，完整替身测试通过。模拟器锁测试最初复用了同一真实 UDID，已换成合成 UDID；此后重跑 CLI 有一次卡在首页 hierarchy，run cbcecb423b34、request 568407a1-f222-4f12-8acf-ddd91991c0f7，截图位于 artifacts/ios-run/agent-guest-final.M898El/，0 taps、无 CLI replay。工具目录仍未提供 Maestro MCP，真实 Agent CLI 到设备动作/闭环尚未通过。

## 2026-12-25 下一阶段执行记录

本轮先核对 AutoTest `main` 当前 HEAD `3ef3af7464129054e716a2c6d24832c3c55592f6`、产品 checkout HEAD `b6b157f315fba9dbb9f25f39eff4bc38b9d913cd` 和产品未提交 diff。产品保留 `activity.title-input`、`activity.save` 以及仅作用于 ProfileActivityRow 删除控件的 `profile.activity.delete`；没有提交或清理产品工作区。

宿主能力检查实际调用 Maestro MCP `list_devices` 和 `inspect_screen`，读到 Tennis-AutoTest-A（iOS 27.0）当前训练页 hierarchy；没有调用 `run` 或 `take_screenshot`，Agent MCP 写动作数为 0。沙盒内 `simctl` 曾报告 CoreSimulatorService connection refused；在设备锁内以只读 `simctl list devices --json` 复核成功并确认设备 Booted。Maestro CLI 默认 Java 11，不满足 2.14.0 的 JDK 17 门禁，未在错误环境启动写设备 flow。

Activity 列表 flow 已纠正为 `我的` 页的 ProfileActivityRow 路径。产品底部 `训练` tab 当前从 `data/mockData` 渲染，不能作为后端 Activity 回看证据。新的串行入口为 `activity-prepare` → `activity-save-detail` → `activity-open-profile` → `activity-open-training` → `activity-delete`；删除 flow 先核对精确 run 标题和 `profile.activity.delete`，再处理 `删除日记`、`取消`、`删除` 语义节点。UI 结果仍必须单独运行 `scripts/verify_activity_state.py --expect activity_soft_deleted`，并保存 HTTP、DB 和 cleanup 收据。

本轮隔离环境使用临时产品 worktree、API 18089、Metro 8011、专用 PostgreSQL 17（55439）和 fixture `f2b372d4f27d`。Metro manifest 已确认 SDK 54、临时项目根和 API origin；bundle 请求最初因 `node_modules` 软链解析到原 checkout 而返回 404。切换为临时依赖副本后，bundle 以 HTTP 200 返回（6,641,482 bytes，SHA-256 `a270c59cb3f9e88e7eb77959b1e1bc220d2e413b36f99ddef0f275c31d38e839`）。

修复后新建的 Activity prepare run `f2b372d4f27d` 在 37 秒后因首页锚点 `打开创建菜单|先选择这次记录的类型` 不可见而失败；没有创建、保存或删除请求。fixture 进程随后异常退出，独立记录保留旧 schema 残留并新启 fixture run `6eee589683bd`；这两个 schema 必须在收尾时分别回读清理。Maestro MCP 的两次实时 `inspect_screen` 在失败后均报告设备不可达；设备锁内只读 `simctl list devices --json` 后显示 UDID 仍为 Booted，但按门禁没有继续写操作。Activity UI 创建、Profile 回看和删除本轮均未运行，不能写成通过。

## 2026-12-29 任务 E 游客收据正式消费

真实归档为 artifacts/ios-run/task-e-47eaa92a433f-retry/，run 47eaa92a433f，设备 78EBB2B3-9145-4FF8-9AA5-1EFDC73AF143，Expo Go 54.0.7，SDK 54.0.0，Metro bundle SHA-256 9bcf2f82392dc46d541115747c0e501e57fa014f0306bf4f11b74b806bf5691f。正式准备命令必须显式携带 --guest-receipt，后续保存、回看和删除阶段不复用该参数。

复核命令如下，均为只读收尾操作。

~~~bash
PYTHONPATH=. "$PY" scripts/run_single_experiment.py finalize \
  --manifest "$RUN_ARTIFACTS/manifest.json"
PYTHONPATH=. "$PY" scripts/activity_recovery_adapter.py inspect "$RUN_ARTIFACTS" \
  --lookup-receipt verified-by-id.json --cleanup-observation cleanup.json
~~~

本轮创建到达 1 次、删除到达 1 次，响应各自配对。首次 artifact 权限失败保留在 artifacts/ios-run/task-e-47eaa92a433f/，没有业务写入。Task E 未执行真实删除后进程中断、消息实验、Agent CLI 或 Agent MCP。

## 2026-12-26 新建 Activity 列表回看与安全删除

本轮现场基线为 AutoTest 9e2536bf1580deba031bdd84bc7b9c43ba2a84e6，产品 b6b157f315fba9dbb9f25f39eff4bc38b9d913cd。AutoTest 起始工作区干净且 origin/main 同 SHA；产品保留 app/app/(tabs)/profile.tsx 与 app/app/create-activity.tsx 两处用户改动。此前 run 72a55e49f70b 的 fixture 和本地收据检查确认没有已有 Activity，因此本轮用隔离 fixture 建立新对象，没有重放旧 run 写操作。

Activity run 72a55e49f70b，请求 dd38cb95-a7c1-4937-9302-8947f5c3f90b，对象 ID 9c463c74-f6c5-42cb-8e0b-4409df5bb9cf，标题 AutoTest private practice 72a55e49f70b，owner e1bbfc7f-4051-4bbb-895d-0e62b61aff7b，schema test_mobile_72a55e49f70b。设备 Tennis-AutoTest-A，UDID C5EBAF30-0E57-4B25-9002-8E504B8EF86B，iOS 27.0，Expo Go 54.0.7，SDK 54.0.0，Maestro 2.14.0，Metro bundle SHA-256 d04704d1e601d444732663f2ed89132af9ceb2b6ef855b667e9b0966bafd044f。

固定 Maestro CLI 的准备、保存详情、我的、我的→训练和确认删除 JUnit 均为 1/1 通过。训练 hierarchy 与截图在 artifacts/next-phase/after-6a00baa/activity-72a55e49f70b/72a55e49f70b-activity-open-training.0amng_r9/training.json 和 debug/Open the authenticated profile training list for this run/takeScreenshot/training-with-run-activity.png。确认前新 hierarchy 证明标题唯一匹配，删除 testID 唯一且在同一行，弹窗包含目标标题及不可恢复提示，唯一启用的确认控件符合删除语义。确认后 API 同 ID 从 200 变 404，profile 列表匹配从 1 变 0；独立只读数据库 verifier 以同一 ID 核验原记录已软删除。finalize.json 的 UI、API、database、cleanup 均 passed，manifest passed。cleanup.json 证明 schema 与 fixture 临时文件已清理，最终 message POST 数为 0。全套私有收据、JUnit、层级和截图位于上述 Activity 目录。

同一 Simulator 上脚本化 Agent CLI 真实决策评测完成练习、比赛、课程三项登录拦截与取消恢复，证据目录为 artifacts/next-phase/after-6a00baa/guest-fixture/{practice,match,lesson}/。三项均在当前观察选择正确候选，验证登录门槛及取消后候选恢复，错误点击为 0。该证据属于脚本化 Agent CLI，固定 Maestro CLI 配对回放未执行；Maestro MCP 仅用于设备枚举和只读屏幕观察，没有执行业务动作。API probe、独立数据库 verifier 与 cleanup 是分开判定的证据。

本轮没有进行消息写入实验。收尾时发现数据目录位于本轮 artifacts 下的 PostgreSQL 17 实例仍在监听 55486，已用对应 pg_ctl 正常停止并回查为 no server running。Metro 8003 的启动来源无法证明属于本轮，故保留运行。Simulator 保持启动，未清除应用数据。设备锁和本轮 fixture 已回查释放/清理。
