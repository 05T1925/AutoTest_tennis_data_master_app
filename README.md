# 网球 App AI 自动化测试

本仓库是测试开发和迭代入口，维护 Maestro flow、设备编排、测试夹具适配器、调研与执行提示语。通过显式 --app-repo 路径连接产品 checkout。

## 结构与当前状态

| 路径 | 用途 |
| --- | --- |
| maestro/ | Android 与 iOS 游客入口、共享双账号消息阶段 |
| scripts/ | 游客 smoke 和双设备消息运行器 |
| adapters/tennis_backend/ | 开发模式夹具、只读核验与跨仓 API 探针，导入产品 API 和 PostgreSQL helper |
| tests/ | 使用合成输入与 subprocess 替身的运行器回归检查 |
| docs/AI_TESTING_APPROACH.md | AI 操作、回归和核验方案及来源 |
| docs/AI_MCP_RUNBOOK.md | AI MCP 设备操作的门禁、证据和交接规范 |
| docs/PRODUCT_BUILD_HANDOFF.md | 产品原生身份、构建摘要和交接清单 |
| docs/FIXTURE_CONTRACTS.md | 账号、业务对象、媒体、verifier 和 cleanup 接口设计 |
| docs/P0_BUSINESS_CLOSURES.md | 首批 P0 用户业务闭环和正反例准入顺序 |
| docs/ACCESSIBILITY_AUDIT.md | 产品稳定 accessibilityLabel/testID 缺口审查 |
| fixtures/media/ | 固定合成 PNG/MP4、生成器、解码校验器和 SHA-256 清单 |
| docs/IOS_VALIDATION.md | iOS Simulator 实测、Expo Go 复跑和独立构建入口 |
| docs/ANDROID_VALIDATION.md | Android 准备命令与设备 PoC 接续步骤 |
| artifacts/ | 被 Git 忽略的私有日志、JUnit、截图和结果 |
| NEXT_PHASE_EXECUTION_PROMPT.md | 当前阶段执行任务 |
| PROJECT_ARCHITECTURE.md | 产品架构与两仓库集成边界 |

本轮迁入的测试资产来自产品分支 codex/app-android-message-flows 的 b6b157f，迁入后以 AutoTest 为维护来源。产品旧副本暂留作迁移基线。当前支持的产品版本包含两处定位约定，分别是验证码输入 login-verification-code 和消息 tab 的 player-messages-tab。

iOS Simulator 已在 Expo Go SDK 54 上验证游客导航、私有练习的个人页回看与软删除，以及 A 通过 API 发送、B 前台接收的单端实验。独立 iOS 构建、交互式 Agent MCP 业务、Android UI 和双设备收发待实测。见 [iOS 验收与双账号准备](docs/IOS_VALIDATION.md)。

## 准备环境

共用 Node 22/24、JDK 17 和 Maestro CLI 2.14.0。iOS 游客入口需要 Xcode 和专用 Simulator，按 [iOS 运行指南](docs/IOS_VALIDATION.md) 准备 Expo Go、临时网络配置和 Metro。Android 需要 SDK/Emulator，App 使用 Expo 54 / RN 0.81.5，对应 API 36、Build Tools 36.0.0、NDK 27.1.12297006。测试编排使用 Python 3.11+，后端探针和双账号另需专用 PostgreSQL。

从本仓库设置外部产品路径并安装依赖，后端依赖范围继续由产品维护。

~~~bash
export APP_REPO='/absolute/path/to/tennis_data_master_app'
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r "$APP_REPO/backend/requirements.txt"
npm ci --prefix "$APP_REPO/app"
~~~

Maestro 从官方 2.14.0 release 下载并核对 checksums_sha256.txt，将 bin 加入 PATH。按 Android 官方文档安装 SDK/Emulator，创建两台专用 AVD，建议命名 tennis-maestro-a 和 tennis-maestro-b。Apple Silicon 使用 arm64-v8a 镜像，Intel 使用 x86_64。启动后记录 adb devices -l 中各自的 serial。

现阶段 App 原生 package 尚未确认。设备构建需取得已确认的 Android applicationId 和可信 debug build 配置。可以独立准备工具。Expo 构建出现包名输入提示时先取消并确认身份。

在任何设备控制前生成身份门禁收据。命令在缺少原生 ID 或 artifact 时返回非零，并写出产品交接清单；它不会猜测包名或创建构建。iOS 和 Android 使用不同临时网络文件：

~~~bash
export IOS_NETWORK_CONFIG=/absolute/path/to/private/ios-network.json
export ANDROID_NETWORK_CONFIG=/absolute/path/to/private/android-network.json
python scripts/build_manifest.py check --app-repo "$APP_REPO" --platform ios \
  --network-config "$IOS_NETWORK_CONFIG" \
  --output artifacts/builds/ios-handoff.json
python scripts/build_manifest.py check --app-repo "$APP_REPO" --platform android \
  --network-config "$ANDROID_NETWORK_CONFIG" \
  --output artifacts/builds/android-handoff.json
~~~

取得可信 .app 或 APK 后，使用 scripts/build_manifest.py create 记录产品 commit、bundle/package、版本、构建号、API origin、runtime 和 SHA-256。双设备 runner 的 manifest.json 记录同一个构建摘要，不能只比较显示版本。iOS 用 iOS loopback 配置，Android 用 Android emulator origin 配置；两份不可共用一个 API origin。消息 runner 的 build-source 必须是安全 provenance 标签，例如 ci:tennis-app/job-123 或 local:product-build@b6b157f，不传带 token、query、密码或空格的私有 URL/命令行。

## Android 网络与本地构建

App/Metro 接收 TENNIS_APP_NETWORK_CONFIG，当前产品后端仍从产品 checkout 的 config/network.json 读取配置。这是当前集成限制。

在 AutoTest 根目录生成临时 App 配置。

~~~bash
export TENNIS_APP_NETWORK_CONFIG="$(mktemp /tmp/tennis-autotest-network.XXXXXX)"
node - <<'JS'
const fs = require('node:fs');
const path = require('node:path');
const cfg = JSON.parse(fs.readFileSync(path.join(process.env.APP_REPO, 'config/network.example.json'), 'utf8'));
cfg.backend = { ...cfg.backend, host: '127.0.0.1', port: 18080 };
cfg.app.host = '127.0.0.1';
cfg.public = { apiBaseUrl: 'http://10.0.2.2:18080', expoPackagerProxyUrl: null };
fs.writeFileSync(process.env.TENNIS_APP_NETWORK_CONFIG, JSON.stringify(cfg));
JS
printf '%s\n' "$TENNIS_APP_NETWORK_CONFIG"
~~~

双账号 fixture 要求产品 config/network.json 有相同的 backend host/port 和 public.apiBaseUrl。优先在隔离 checkout 中运行。目标文件原来不存在时可用下述命令，已有配置先核对并保留原文件。

~~~bash
cp -n "$TENNIS_APP_NETWORK_CONFIG" "$APP_REPO/config/network.json"
~~~

确认应用 ID 后，在一个终端构建并保持 Metro 运行。

~~~bash
(cd "$APP_REPO/app" && npx --no-install expo run:android --device tennis-maestro-a --port 8003)
~~~

另一个终端重新设置 APP_REPO、JDK/PATH、TENNIS_APP_NETWORK_CONFIG 的实际完整路径并激活相同 Python 环境。终端之间不会自动共享 export。确认 B 的真实 serial 后，将同一 debug APK 安装到 B。

~~~bash
adb -s "$ANDROID_SERIAL_B" install -r "$APP_REPO/app/android/app/build/outputs/apk/debug/app-debug.apk"
~~~

## AI host 中启用 Maestro MCP

CLI 握手预检不会自动注册工具到 Codex 或其他 AI host。按 Maestro 2.14.0 官方 [MCP setup](https://docs.maestro.dev/get-started/maestro-mcp) 在本机 host 设置中注册 stdio server。command 指向已校验安装目录中的 maestro 绝对路径，args 使用 mcp、--no-viewer 和 --working-dir 加 AutoTest 绝对路径。env 提供 JAVA_HOME、ANDROID_HOME 及 platform-tools/emulator PATH。重载 host 后确认 Agent 工具目录出现 list_devices、inspect_screen、take_screenshot 和 run。用户 home 下的 MCP 配置不要提交到仓库。

若 Agent 工具目录没有这些工具，先检查用户级 server 注册与 host 重载。真机控制使用能显示交互审批的 Agent 会话，非交互 `codex exec` 不会完成设备写动作审批。

## 从 AutoTest 执行

公司 GitLab、KStack 可访问性及开源工具调研、下一阶段分阶段 gate 见[研究记录](docs/RESEARCH_AND_NEXT_PHASE.md)。

在 [iOS 指南](docs/IOS_VALIDATION.md) 指定的环境下运行。默认入口验证原生产品身份。显式 --expo-go 使用本地 Metro，启动前会结束指定模拟器上的 Expo Go 进程。

~~~bash
bash scripts/run-ios-smoke.sh "$APP_REPO" --expo-go 8003
~~~

以下命令在 AutoTest 根目录执行。游客 smoke 使用 ANDROID_SERIAL 指定专用设备并清除该 App 本地状态。

~~~bash
maestro check-syntax maestro/*.yaml maestro/message/*.yaml
bash scripts/run-android-smoke.sh "$APP_REPO"
~~~

消息 fixture 需要专用本机空库 tennis_mobile_e2e_*。通过私有环境设置 TENNIS_MOBILE_TEST_DSN，显式包含 127.0.0.1、端口、用户和库名，shell 中需移除 PG* 环境变量。保持 API 端口空闲。

在拉起设备前，可以独立验证两仓库接入。先按上文准备两份网络配置和专用空库，勿提前启动 serve：

~~~bash
TENNIS_API_ENV=development python adapters/tennis_backend/probe_message_api.py --app-repo "$APP_REPO" --platform android
~~~

探针从本仓库启动一个新 fixture，检查空会话、匿名 401、A 发一次和 B 认证读取，再执行只读 verifier。结束时向自己启动的 fixture 发 SIGTERM，并另开只读连接查询 schema 是否已删除。私有 artifacts/backend/ 下的 result.json 分别记录 api_passed 和 cleanup_passed。探针凭据及媒体临时目录随 fixture 删除。探针只验证 API；设备测试要启动新的 fixture。

~~~bash
TENNIS_API_ENV=development python adapters/tennis_backend/mobile_message_fixture.py --app-repo "$APP_REPO" serve --platform android
~~~

夹具创建本轮 test_mobile_* schema、合成 A/B、消息关系和空会话，仅绑定 127.0.0.1。确认 health 为 development/database=ok，把输出的 fixture.json 路径设为 FIXTURE_FILE。凭据 JSON 只在临时目录内；脱敏的 lifecycle fixture.log 在 AutoTest/artifacts/backend/fixture-lifecycle/<run_id>/ 中保留并由 runner 快照到本轮消息 artifacts，请勿复制或打印凭据内容。

另一个终端运行双设备测试，产物保存在 AutoTest 的 artifacts/maestro/。

~~~bash
python scripts/run-android-message.py --app-repo "$APP_REPO" "$FIXTURE_FILE" \
  --a "$ANDROID_SERIAL_A" --b "$ANDROID_SERIAL_B" --build-apk "$ANDROID_DEBUG_APK" \
  --build-source "$ANDROID_BUILD_SOURCE"
~~~

运行器校验提供的 APK 身份和 SHA-256，并要求两端已安装 base.apk 与该可信 APK 完全一致；再检查 API 配置和环境健康，依次执行 B 就绪、A 发送、B 接收，然后只读核验数据库。失败保留私有产物，同一 run_id 禁止自动重发。独立核验命令如下，需同一 fixture 与私有 DSN。

~~~bash
python adapters/tennis_backend/mobile_message_fixture.py --app-repo "$APP_REPO" verify "$FIXTURE_FILE"
~~~

前台 gate 成功并确认 fixture teardown 后，启动新 fixture。将 FOREGROUND_EVIDENCE 设为前台运行的产物目录，更新 FIXTURE_FILE 为新夹具路径。后台验证复用相同 App build，使用不同 run_id。

~~~bash
python scripts/run-android-message.py --app-repo "$APP_REPO" "$FIXTURE_FILE" \
  --a "$ANDROID_SERIAL_A" --b "$ANDROID_SERIAL_B" --build-apk "$ANDROID_DEBUG_APK" \
  --build-source "$ANDROID_BUILD_SOURCE" --background \
  --foreground-evidence "$FOREGROUND_EVIDENCE"
~~~

result.json 表示 UI 与数据库检查结果。用 Ctrl+C 或 SIGTERM 结束本轮服务，等待退出后独立核对 schema 和临时目录。请保留 fixture 创建时的 TMPDIR 父目录；没有设置 TMPDIR 时，以 serve 输出的 fixture 路径向上两层为准。

~~~bash
python adapters/tennis_backend/mobile_message_fixture.py --app-repo "$APP_REPO" \
  check-cleanup "$RUN_ID" --tmp-root "$FIXTURE_TMP_ROOT" --output "$RUN_ARTIFACTS/cleanup.json"
~~~

runner 的 manifest.json 和兼容文件 run.json 在发送前先保存 request_id、设备、构建和 fixture 身份。UI 与只读 verifier 完成后状态为 verified；只有 cleanup receipt 同时确认本轮 schema 和 fixture 目录不存在，才能写成 passed：

    python scripts/finalize_run.py "$RUN_ARTIFACTS/manifest.json" "$RUN_ARTIFACTS/cleanup.json"

清理失败、证据缺失或 UI 结果未知时保留 failed/inconclusive 和原始材料，不生成 passed。

Android 的默认平台保持兼容；iOS 必须显式选择 ios。两端都要求专用数据库、后端 bind 127.0.0.1、同平台的产品及 App 配置。Android 模拟器的 API origin 使用 10.0.2.2，iOS 模拟器使用 127.0.0.1。强制退出时仅处理本轮登记的 schema 与目录。

原始日志、截图和页面树可能包含合成账号信息，默认只在私有本机目录留存，公开分享前脱敏。客户端消息键前缀是辅助约定检查，需同时审阅 UI 与数据库证据。

## 检查与协作

~~~bash
python -m unittest discover -s tests -v
python -m py_compile scripts/*.py adapters/tennis_backend/*.py
bash -n scripts/run-android-smoke.sh
bash -n scripts/run-ios-smoke.sh
node --check scripts/ios-target.cjs
git diff --check
~~~

小步开发沿用当前 main 追加 commit 并正常 push。独立功能、并行开发或需要隔离评审时建分支，同一工作项的多个 commit 沿用同一分支。产品侧的 testID 或构建改动成熟后按工作项统一集成，集成时记录双方 commit。

## 实时单步 Agent CLI 与 Activity API probe

当前交互宿主未暴露 Maestro MCP 时，可用 agent_cli_step.py 在一台专用 iOS Simulator 上做受控逐步实验。机器级设备锁按平台和 UDID 跨 checkout 共用，覆盖等待决策和证据落盘；父进程退出后，仍在运行且继承描述符的设备命令继续持锁；最后一个持有者退出后内核释放锁，文件保留作稳定互斥键。外部 MCP session 不受本机锁保护，必须单独确认 owner 与交接。

每个 hierarchy 采集都有 UUID observation_id；page_fingerprint 只用于确认当前画面是否变化。Agent 决策输入须绑定 request_id、observation_id、设备和 fingerprint，旧、重放或错身份决策零点击拒绝。日记选择运行用 `--task journal --goal practice|match|lesson`，当前页会同时提供练习、比赛和课程三个可见候选；候选顺序按 run/observation 改变。选中项实际决定 tap，独立检查对应登录拦截和取消恢复。错误选择保留失败，不会自动再选。导航运行从首页开始，逐步检查关注、登录和关闭返回。

~~~bash
export APP_REPO=/absolute/path/to/tennis_data_master_app
export IOS_DEVICE_ID=<dedicated-simulator-udid>
export JAVA_HOME="$(/usr/libexec/java_home -v 17)"
export MAESTRO_BIN="$HOME/.local/share/maestro/cli-2.14.0/bin/maestro"
export MAESTRO_DRIVER_STARTUP_TIMEOUT=240000
mkdir -p artifacts/ios-run/agent-cli-step
python scripts/agent_cli_step.py --device "$IOS_DEVICE_ID" --task navigation \
  --artifacts "artifacts/ios-run/agent-cli-step/<request-id>"
~~~

命令会把每次 observation 以 JSON 行写到终端。按刚输出的值逐步提交一个 decision，至少包含同一行的 request_id、observation_id、device_id、page_fingerprint、candidate 和精确 label；过期、重放或错绑定输入立即停止。日记评测使用 `--task journal --goal practice|match|lesson`，三个当前可见候选都会交给决策方，选择会影响实际单次 tap。shell 预置 decision 序列只用于替身回归。外部 MCP 不受本机互斥锁保护，必须在 CLI 前确认外部 session 已释放。

私有无视频练习 API gate 使用隔离 PostgreSQL 和现有消息 fixture 的 A/B 合成账号：

~~~bash
export TENNIS_API_ENV=development
export TENNIS_MOBILE_TEST_DSN='postgresql://<local-user>:<local-password>@127.0.0.1:<port>/tennis_mobile_e2e_activity'
python adapters/tennis_backend/probe_activity_api.py --app-repo "$APP_REPO" --platform ios
~~~

它创建唯一 run_id 标题的 casual_hit、private Activity，不上传视频或课程；A 查询成功，B 得到 404 TENNIS_ACTIVITY_NOT_FOUND，A 删除后再查 404，并以独立只读连接核对唯一软删除记录和零关联视频。HTTP 写结果、只读 business 状态及 cleanup 是三个独立维度。写入结果不明时只做有界只读回查，不自动重放；业务状态确认不能把 HTTP unknown 改成成功。结果写入 artifacts/backend/activity-probe-*/result.json。

### Expo Go 单设备 fixture

按 [iOS 指南](docs/IOS_VALIDATION.md) 准备唯一 Booted 的专用设备、JDK 17、`MAESTRO_BIN`、同一项目的回环 Metro、专用数据库和 mode 0600 的合成 fixture。先对照 `fixture.log`、已有收据和 schema。每个阶段由下列入口持设备锁，`RUN_ARTIFACTS` 使用该 run 的私有目录。UI 失败先核对新树和业务状态，每次调用保留独立 JUnit。

~~~bash
fixture_flow() {
  .venv/bin/python scripts/run_ios_expo_go_fixture_flow.py \
    --app-repo "$APP_REPO" --fixture "$FIXTURE_FILE" --device "$IOS_DEVICE_ID" \
    --artifacts "$RUN_ARTIFACTS" --stage "$@"
}
~~~

每个新 fixture 独占一个 `RUN_ARTIFACTS`，建议设为 `$PWD/artifacts/ios-run/single-$RUN_ID`。首次执行前写入 `manifest.json` 和生命周期目录的 `single-run.json`，每次尝试先写 `attempt-start.json`，结束后归集 `receipt.json`、JUnit、截图和页面树。新窗口先按 run_id 离线查看。存在同名 run 时用 `--manifest` 指定，外部证据目录须显式传入 `--root`。

~~~bash
.venv/bin/python scripts/single_plan.py feature-map
.venv/bin/python scripts/single_plan.py doctor --inventory "$INVENTORY" --device "$IOS_DEVICE_ID"
.venv/bin/python scripts/single_plan.py plan --changed 'app/app/(tabs)/messages.tsx' 'app/app/chat/[id].tsx'
.venv/bin/python scripts/single_plan.py resume "$RUN_ID"
.venv/bin/python scripts/inspect_single_run.py --run-id "$RUN_ID"
~~~

`INVENTORY` 是先前保存的 `xcrun simctl list devices --json`。doctor 只读本机工具与快照。plan 按仓库相对路径给出命中原因、前置、判据、缺口和未映射文件。resume 可加 `--inventory`、`--device` 和 `--build-id` 比较现场，始终禁止重放。inspect 的 `passed` 要求 UI、API、数据库和清理均成立。旧材料缺失的历史摘要标作 `observed_only`。

**未读回归。** 使用新 iOS fixture，在对应 Metro 的游客首页执行一次 `fixture_flow message-unread`。入口持有设备锁，核对 B 的列表和空会话，A 通过 API 发送一次。列表刷新、首次进入、返回、重进分别产生 JUnit、截图和树。`read-{baseline,unread,read,returned,reentered}.json` 记录五次独立只读快照。数字仅在本轮目标行内有效，行内容聚合时查看 `observations` 中的 `unobserved` 与原始截图。失败后停止，先检查 intent、实际到达记录和业务 ID。

**Activity。** 已有保存收据时直接使用原 `SAVE_DIR` 和 `ACTIVITY_ID`。全新 run 才从游客页执行 `fixture_flow activity-prepare`，确认私有对打表单后单次执行 `fixture_flow activity-save-detail`。将后者输出的阶段目录设为 `SAVE_DIR`。入口会自动生成 `create-receipt.json`。若保存异常退出且缺少该文件，先检查原始意图，再只读核验。

~~~bash
(
  umask 077
  set -C
  .venv/bin/python scripts/verify_activity_state.py --fixture "$FIXTURE_FILE" \
    --title "AutoTest private practice $RUN_ID" --expect activity_exists_private \
    > "$SAVE_DIR/create-receipt.json"
)
~~~

从已保存详情或项目首页执行 `fixture_flow activity-open-profile`。若树证明停在游客个人页，用 `fixture_flow activity-profile-login` 恢复 A。核对本轮昵称后执行 `fixture_flow activity-open-training`，查看 `training.json`。只有本轮行拥有唯一启用的 `profile.activity.delete` 子节点，才可执行以下阶段。`ACTIVITY_ID` 来自原创建收据。保存和删除 intent 位于 fixture 生命周期目录，更换输出目录不能重新派发。

~~~bash
fixture_flow activity-delete --save-dir "$SAVE_DIR" --activity-id "$ACTIVITY_ID"
~~~

确认与打开弹窗各有 JUnit。仅在曾因 `wrong_activity_dialog` 停在确认前、弹窗仍开且没有删除 intent 时，入口支持附加 `--open-prompt <原弹窗阶段目录>` 核对原始证据并继续。确认结果未知时只用 `scripts/verify_activity_state.py` 加 `--activity-id "$ACTIVITY_ID" --expect activity_soft_deleted` 和原 fixture、标题回查。禁止重放。

**单端消息。** 使用全新 fixture，`fixture_flow message-b-ready` 确认游客登录为 B 且与本轮 A 的空会话在前台。持设备锁核对新树、空会话和同一项目后，在同一个私有目录完成消息阶段。发送成功且 POST 与 by-client-id 的 ID 一致后，将该 ID 设为 `MESSAGE_ID`。

~~~bash
.venv/bin/python scripts/send_foreground_fixture_message.py --fixture "$FIXTURE_FILE" \
  --intent "$RUN_ARTIFACTS/intent.json" --output "$RUN_ARTIFACTS/send.json"
~~~

成功后执行 `fixture_flow message-b-receive`，并独立验证持久化。发送器将唯一意图保存在 fixture 生命周期目录，`--intent` 是私有副本。服务端在 `message-posts.jsonl` 独立记录目标端点的请求数。换目录、工作区或窗口时，已有意图只允许认证后查询 by-client-id，另存 `recovery.json`，消息派发次数应为 0。旧协议只能凭已核实的原 intent 回查。原始 HTTP 未知时仍保留首次失败。

~~~bash
.venv/bin/python scripts/verify_foreground_fixture_message.py --fixture "$FIXTURE_FILE" \
  --message-id "$MESSAGE_ID" --output "$RUN_ARTIFACTS/database.json"
~~~

**归集与清理。** 三种场景先归集收据。只停止本轮 fixture，等进程退出后再独立检查原始 TMPDIR 与 schema。finalize 仅归集新版 manifest 并复核。历史归档只使用 inspect 或 resume。

~~~bash
.venv/bin/python scripts/run_single_experiment.py collect --manifest "$RUN_ARTIFACTS/manifest.json"
# 在 fixture 终端停止该进程并确认退出后继续
.venv/bin/python adapters/tennis_backend/mobile_message_fixture.py --app-repo "$APP_REPO" \
  check-cleanup "$RUN_ID" --tmp-root "$FIXTURE_TMP_ROOT" --output "$RUN_ARTIFACTS/cleanup.json"
.venv/bin/python scripts/run_single_experiment.py finalize --manifest "$RUN_ARTIFACTS/manifest.json"
~~~
