# 网球 App 自动化测试 · AutoTest

AutoTest 用 Maestro 操作网球 App，通过产品 HTTP API 和独立的 PostgreSQL 只读查询核对业务结果。当前 iOS 实验覆盖 Expo Go 游客准备、私有练习创建与删除、前台消息接收。运行器记录写入意图与服务端实际请求，中断后按原业务身份回查。

## 已验证的能力

以下结果来自 iOS Simulator 上的 Expo Go。任务 D 验证了项目启动与游客回查。任务 C 在更早的执行版本 `29257f0` 完成了 Activity 正常场和中断场。任务 E 已将一张游客收据正式消费到 Activity 私有练习的保存、列表回看和删除闭环。

| 用户路径 | 正常运行 | 故障注入与独立回查 |
| --- | --- | --- |
| 启动项目 → 游客“我的” → 首页 | `d79b786` 的 `guest-ready-13` 通过，核验两次游客个人页、首页和创建入口 | 回查时重新导航并取树，保留正式使用机会。已归档两次起点判断失败。[任务 D 验收](docs/ACTIVITY_RECOVERY_ACCEPTANCE.md) |
| 私有无视频练习，创建 → 详情 → 我的 → 内部训练 → 删除 | `9440cb45e5ba` 通过，创建与删除各一次，列表从 1 条变成 0 条，原行软删除 | `b9081acdc725` 最终确认后 worker 被终止，恢复新增写入 0 次。原始删除后 verifier 缺失，保留 `evidence_incomplete`。[Activity 验收](docs/ACTIVITY_RECOVERY_ACCEPTANCE.md) |
| A 经 API 发送，B 在已打开的会话接收 | `82f8622bdab6` 通过，消息 POST 一次、数据库一条 | `796c5672cbf7` 接收后中断，按原客户端 ID 找到同一条消息，原始 verifier 未完成。[消息验收](docs/RECOVERY_MESSAGE_ACCEPTANCE.md) |
| 游客导航与登录拦截 | 固定 CLI 完成游客回放，脚本化 Agent CLI 已验证导航与练习、比赛、课程选择 | 旧观察、错页面、遮罩与不唯一候选触发停止。MCP 业务操作、独立原生构建、Android UI 和双设备收发待验收。[iOS 记录](docs/IOS_VALIDATION.md) |
| 游客收据 → Activity 生命周期 | Task E `47eaa92a433f` 通过，receipt `3a40018d-d16c-41c0-833f-7701c6a48cd1` 只登记、派发和确认一次，Activity `58c968f7-8483-48e2-9230-79f02766b65a` 创建 1 次、删除 1 次 | 固定 Maestro、API、只读数据库、归档 finalize 和独立 cleanup 全部通过。Agent CLI、Agent MCP 和消息实验未执行 |

**如何读结果**　任务 C 每场有 7 份成功的 JUnit，含游客返回首页 1 份、业务流程 6 份。中断场的原始删除阶段仍为 `started`，UI 汇总为 `unknown`。API、数据库和清理核验通过，故障实验达到预期。正常回归要求完整的 `passed`。

## 从哪里开始

- 了解设备、服务和证据怎样关联，阅读 [架构图谱](PROJECT_ARCHITECTURE.md) 和 [夹具契约](docs/FIXTURE_CONTRACTS.md)。
- 选择验证范围，查看 [测试策略](AUTOMATION_TEST_STRATEGY.md)、[P0 业务覆盖](docs/P0_BUSINESS_CLOSURES.md) 和 [定位审查](docs/ACCESSIBILITY_AUDIT.md)。
- 准备运行环境，查看 [iOS](docs/IOS_VALIDATION.md)、[Android](docs/ANDROID_VALIDATION.md)、[产品构建交接](docs/PRODUCT_BUILD_HANDOFF.md) 和 [合成媒体](fixtures/media/README.md)。
- 使用 Agent，查看 [执行方案](docs/AI_TESTING_APPROACH.md) 与 [MCP 操作规范](docs/AI_MCP_RUNBOOK.md)。下一步见 [任务 E 执行提示语](NEXT_PHASE_EXECUTION_PROMPT.md)。

测试资产由本仓库维护。`maestro/` 存放流程，`scripts/` 负责设备锁、执行、归集与恢复，`adapters/tennis_backend/` 导入产品的后端与数据库测试工具，`tests/` 存放回归测试。产品通过 `--app-repo` 或入口指定的 `APP_REPO` 接入。私有运行证据存放在被 Git 忽略的 `artifacts/`，复检历史 run 需要原执行机上的归档。

## 只读复检现有归档

在 AutoTest 根目录激活下文的 Python 环境，将 `RUN_ARTIFACTS` 指向包含 `manifest.json` 的 Activity 运行目录。消息恢复使用自己的 `run/` 子目录与专用入口。

~~~bash
python scripts/activity_recovery_adapter.py inspect "$RUN_ARTIFACTS"
python scripts/recovery_message_adapter.py "$MESSAGE_RUN_DIR"
~~~

以上两个命令均为只读，按场景任选一个。退出 0 表示归档通过。Activity 的 `recover` 会追加编号收据。中断实验的退出 1 还须对照故障点、缺失项、业务回查、请求计数与清理证据。详见 [恢复协议](docs/PROCESS_RECOVERY_AND_EVIDENCE.md)。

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

在独立原生构建的设备测试前生成身份门禁收据。Expo Go 入口另行核对宿主、项目与 Metro bundle。命令在缺少原生 ID 或 artifact 时返回非零，并写出产品交接清单；它不会猜测包名或创建构建。iOS 和 Android 使用不同临时网络文件：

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
PYTHONPATH=. python -B -m unittest discover -s tests -v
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
export IOS_DEVICE_ID='<dedicated-simulator-udid>'
export JAVA_HOME="$(/usr/libexec/java_home -v 17)"
export MAESTRO_BIN="$HOME/.local/share/maestro/cli-2.14.0/bin/maestro"
export MAESTRO_DRIVER_STARTUP_TIMEOUT=240000
mkdir -p artifacts/ios-run/agent-cli-step
python scripts/agent_cli_step.py --device "$IOS_DEVICE_ID" --task navigation \
  --artifacts "artifacts/ios-run/agent-cli-step/<request-id>"
~~~

命令会把每次 observation 以 JSON 行写到终端。按刚输出的值逐步提交一个 decision，至少包含同一行的 request_id、observation_id、device_id、page_fingerprint、candidate 和精确 label。日记任务还必须携带同一行的 `run_id`。过期、重放或错绑定输入立即停止。日记评测使用 `--task journal --goal practice|match|lesson`，三个当前可见候选都会交给决策方，选择会影响实际单次 tap。shell 预置 decision 序列只用于替身回归。外部 MCP 不受本机互斥锁保护，必须在 CLI 前确认外部 session 已释放。

私有无视频练习 API gate 使用隔离 PostgreSQL 和现有消息 fixture 的 A/B 合成账号：

~~~bash
export TENNIS_API_ENV=development
export TENNIS_MOBILE_TEST_DSN='postgresql://<local-user>:<local-password>@127.0.0.1:<port>/tennis_mobile_e2e_activity'
python adapters/tennis_backend/probe_activity_api.py --app-repo "$APP_REPO" --platform ios
~~~

它创建唯一 run_id 标题的 casual_hit、private Activity，不上传视频或课程；A 查询成功，B 得到 404 TENNIS_ACTIVITY_NOT_FOUND，A 删除后再查 404，并以独立只读连接核对唯一软删除记录和零关联视频。HTTP 写结果、只读 business 状态及 cleanup 是三个独立维度。写入结果不明时只做有界只读回查，不自动重放；业务状态确认不能把 HTTP unknown 改成成功。结果写入 artifacts/backend/activity-probe-*/result.json。

### Expo Go 单设备 fixture

按 [iOS 指南](docs/IOS_VALIDATION.md) 准备唯一 Booted 的专用设备、JDK 17、Maestro 2.14.0 和产品 checkout。导出 `APP_REPO`、`TENNIS_APP_NETWORK_CONFIG`、`MAESTRO_BIN`、`IOS_DEVICE_ID` 与 `IOS_METRO_PORT`。Metro 使用 `--no-dev`，核对实际监听地址、所属进程和项目根。每次设备操作由相应入口加锁，避免嵌套持锁。

**Expo Go 启动与 Activity 游客准备**　先在隔离产品副本启动独立 Metro。用 `lsof` 核对实际监听进程、地址和项目目录。任务 D 使用 `--host localhost`，实际观察为 `*:18093`。下列入口会向 Expo Go 传递 SDK 54 宿主引导参数，适用于本轮新建的专用模拟器。将 `GUEST_READY_DIR` 设为已有私有父目录下的全新子目录。

~~~bash
umask 077
PYTHONPATH=. python -B -m scripts.expo_go_readiness \
  --app-repo "$APP_REPO" --device "$IOS_DEVICE_ID" --output "$GUEST_READY_DIR"
~~~

成功后检查 `$GUEST_READY_DIR/guest-readiness.json` 和 `evidence/`。收据有效期为签发后 900 秒，记录设备与安装容器、API、Metro 项目、bundle、监听快照、源码及部分证据摘要。核验过程会切换页面。单独的 `scripts.activity_guest` 生成旧格式 `guest.json`，正式交接只接受新格式。

**启动隔离服务**　任务 D 的真实设备验收止于游客回查。以下步骤用于新的业务实验。先准备上文的专用空库，设置 `FIXTURE_TMP_ROOT` 为本场新建的私有临时根，启动服务并保持该终端运行。

~~~bash
TMPDIR="$FIXTURE_TMP_ROOT" TENNIS_API_ENV=development python adapters/tennis_backend/mobile_message_fixture.py \
  --app-repo "$APP_REPO" serve --platform ios
~~~

在另一终端激活相同 Python 环境，导出 `TENNIS_API_ENV=development`，恢复相同的路径、端口和私有环境。从本场输出设置 `FIXTURE_FILE` 和 `RUN_ID`，核对 `fixture.log`、schema、设备及 bundle。为本场指定全新 `RUN_ARTIFACTS`。

~~~bash
fixture_flow() {
  python scripts/run_ios_expo_go_fixture_flow.py \
    --app-repo "$APP_REPO" --fixture "$FIXTURE_FILE" --device "$IOS_DEVICE_ID" \
    --artifacts "$RUN_ARTIFACTS" --stage "$@"
}
~~~

每个新 fixture 独占一个 `RUN_ARTIFACTS`，建议设为 `$PWD/artifacts/ios-run/single-$RUN_ID`。首次执行前写入 `manifest.json` 和生命周期目录的 `single-run.json`，每次尝试先写 `attempt-start.json`，结束后归集 `receipt.json`、JUnit、截图和页面树。新窗口先按 run_id 离线查看。存在同名 run 时用 `--manifest` 指定，外部证据目录须显式传入 `--root`。

~~~bash
python scripts/single_plan.py feature-map
python scripts/single_plan.py doctor --inventory "$INVENTORY" --device "$IOS_DEVICE_ID"
python scripts/single_plan.py plan --changed 'app/app/(tabs)/messages.tsx' 'app/app/chat/[id].tsx'
python scripts/single_plan.py resume "$RUN_ID"
python scripts/inspect_single_run.py --run-id "$RUN_ID"
~~~

`INVENTORY` 是先前保存的 `xcrun simctl list devices --json`。doctor 只读本机工具与快照。plan 按仓库相对路径给出命中原因、前置、判据、缺口和未映射文件。resume 可加 `--inventory`、`--device` 和 `--build-id` 比较现场，始终禁止重放。inspect 的 `passed` 要求 UI、API、数据库和清理均成立。旧材料缺失的历史摘要标作 `observed_only`。

**未读回归。** 使用新 iOS fixture，在对应 Metro 的游客首页执行一次 `fixture_flow message-unread`。入口持有设备锁，核对 B 的列表和空会话，A 通过 API 发送一次。列表刷新、首次进入、返回、重进分别产生 JUnit、截图和树。`read-{baseline,unread,read,returned,reentered}.json` 记录五次独立只读快照。数字仅在本轮目标行内有效，行内容聚合时查看 `observations` 中的 `unobserved` 与原始截图。失败后停止，先检查 intent、实际到达记录和业务 ID。

**Activity 准备**　仅此阶段传入 `--guest-receipt`。在任务 D 版本，省略该参数会走旧流程，其他阶段传入该参数会报 `guest_handoff_only_for_activity_prepare`。按以下命令从本轮游客首页开始。

~~~bash
fixture_flow activity-prepare --guest-receipt "$GUEST_READY_DIR/guest-readiness.json"
~~~

准备阶段重新持锁，核验设备、Metro、监听和新鲜游客页面，登记消费后再由固定 flow 登录合成 A。分别查看 `$RUN_ARTIFACTS/guest-handoff-recheck/`、收据旁的 `guest-readiness-consumed.json` 和当前工作树的 `artifacts/.guest-readiness-consumed/`。标记代表已占用该收据，阶段是否通过另查 JUnit 和阶段收据。发生中断或状态不明时，保留原件，停止派发并只读核对。[交接边界](PROJECT_ARCHITECTURE.md)

**Activity 保存**　确认准备成功、私有无视频表单及本场标题后，单次执行 `fixture_flow activity-save-detail`。将输出的阶段目录设为 `SAVE_DIR`，从原始 `create-receipt.json` 读取 `ACTIVITY_ID`，对照 `save-binding.json`、owner 和创建响应。若保存结果未知，停止该 run 的写操作，保留缺失的原始收据。可在当前 fixture 仍在线时单独查询，将输出存放在归档外的私有诊断目录。

~~~bash
python scripts/verify_activity_state.py --fixture "$FIXTURE_FILE" \
  --title "AutoTest private practice $RUN_ID" --expect activity_exists_private
~~~

**Activity 回看与删除**　从已保存详情或项目首页执行 `fixture_flow activity-open-profile`。若树证明停在游客个人页，用 `fixture_flow activity-profile-login` 恢复 A。核对本轮昵称后执行 `fixture_flow activity-open-training`，查看 `training.json`。核对本轮行内唯一启用的 `profile.activity.delete` 子节点后，选择一个删除入口。正常对照使用下方命令。`ACTIVITY_ID` 来自原创建收据。保存和删除 intent 位于 fixture 生命周期目录，更换输出目录不能重新派发。

~~~bash
fixture_flow activity-delete --save-dir "$SAVE_DIR" --activity-id "$ACTIVITY_ID"
~~~

确认与打开弹窗各有 JUnit。仅在曾因 `wrong_activity_dialog` 停在确认前、弹窗仍开且没有删除 intent 时，入口支持附加 `--open-prompt <原弹窗阶段目录>` 核对原始证据并继续。确认结果未知时只用 `scripts/verify_activity_state.py` 加 `--activity-id "$ACTIVITY_ID" --expect activity_soft_deleted` 和原 fixture、标题回查。禁止重放。

**Activity 中断实验**　用另一个全新 run 到达同样的列表。从列表直接启动 supervisor，由它独占删除步骤，随后回查并负责 fixture 清理。此场跳过普通删除和文末正常 finalize。详见 [配对复跑步骤](docs/ACTIVITY_RECOVERY_NEXT_PHASE.md)。

**单端消息。** 使用全新 fixture，`fixture_flow message-b-ready` 确认游客登录为 B 且与本轮 A 的空会话在前台。持设备锁核对新树、空会话和同一项目后，在同一个私有目录完成消息阶段。发送成功且 POST 与 by-client-id 的 ID 一致后，将该 ID 设为 `MESSAGE_ID`。

~~~bash
python scripts/send_foreground_fixture_message.py --fixture "$FIXTURE_FILE" \
  --intent "$RUN_ARTIFACTS/intent.json" --output "$RUN_ARTIFACTS/send.json"
~~~

成功后执行 `fixture_flow message-b-receive`，并独立验证持久化。发送器将唯一意图保存在 fixture 生命周期目录，`--intent` 是私有副本。服务端在 `message-posts.jsonl` 独立记录目标端点的请求数。换目录、工作区或窗口时，已有意图只允许认证后查询 by-client-id，另存 `recovery.json`，消息派发次数应为 0。旧协议只能凭已核实的原 intent 回查。原始 HTTP 未知时仍保留首次失败。

~~~bash
python scripts/verify_foreground_fixture_message.py --fixture "$FIXTURE_FILE" \
  --message-id "$MESSAGE_ID" --output "$RUN_ARTIFACTS/database.json"
~~~

**正常场归集与清理。** 单端消息、未读回归和正常 Activity 先归集收据，确认目标目录中尚无 `cleanup.json`。只停止本轮 fixture，等进程退出后再独立检查原始 TMPDIR 与 schema。finalize 仅归集新版 manifest 并复核。历史归档只使用 inspect 或 resume。

~~~bash
python scripts/run_single_experiment.py collect --manifest "$RUN_ARTIFACTS/manifest.json"
# 在 fixture 终端停止该进程并确认退出后继续
python adapters/tennis_backend/mobile_message_fixture.py --app-repo "$APP_REPO" \
  check-cleanup "$RUN_ID" --tmp-root "$FIXTURE_TMP_ROOT" --output "$RUN_ARTIFACTS/cleanup.json"
python scripts/run_single_experiment.py finalize --manifest "$RUN_ARTIFACTS/manifest.json"
~~~
