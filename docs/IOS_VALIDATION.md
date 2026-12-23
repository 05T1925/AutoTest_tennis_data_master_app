# iOS Simulator 游客验收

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

运行器复用 B 就绪、A 发送一次、B 接收和独立只读 verifier。在本 checkout 内锁定 A/B，外部 MCP、CLI 或人工操作仍须停止。失败保留本轮收据、Maestro 日志和已有截图；用新 fixture 才能开始下一次。终止 fixture 后按照 README 执行 check-cleanup，将两项回读另存为 mode 0600 receipt。只有前台通过、清理确认且使用相同 build 时，才以新 fixture 附加 --background --foreground-evidence "$RUN_ARTIFACTS"；运行器会复查前台清理。后台目前只验功能恢复，不推断进程保留、传输方式或系统推送。


## 2026-12-23 构建身份与 Agent gate 复核

产品 HEAD 为 b6b157f315fba9dbb9f25f39eff4bc38b9d913cd，expo SDK 54.0.0、版本 1.0.0。Expo public config 未提供 ios.bundleIdentifier 或 android.package。当前产品树无 .app、APK、AAB、eas.json 或原生项目目录。门禁清单产物位于 AutoTest 私有 /private/tmp/tennis-autotest-build-gate-20261223/ios-handoff.json 与 android-handoff.json，两份均为 blocked；App ID 没有猜测。

当前交互 Agent 工具目录再次检查没有 Maestro 的 list_devices、inspect_screen、take_screenshot、run。因此 Agent PoC 未执行、设备调用数为 0、request_id/observation transcript 未产生。上一个真实固定 CLI 回归仍在 AutoTest artifacts/maestro/ios-guest-expo-go.WwqcRm/junit.xml：Tennis-AutoTest-Guest / iPhone 17 / iOS 27.0 / Expo Go SDK 54，1/1 flow、0 failures、80.124 秒。该结果只代表 Maestro CLI。

另外完成固定小型媒体：fixtures/media/synthetic-tennis-court.png（320×240）和 synthetic-tennis-rally.mp4（320×240 H.264、12fps、2秒、无音轨、不到 8 KB）。本项目 Swift/CoreGraphics/AVFoundation 生成，无外部素材；SHA-256 见 fixtures/media/manifest.sha256，AVFoundation reader 实际解码 24 帧通过。没有把它们接到产品视频 E2E，因构建和账号/UI gate 仍缺失。

本轮 AutoTest 50 项单测通过；跨仓 iOS / Android fixture API probe 与 cleanup 也真实通过，详情和生命周期日志在 artifacts/backend/message-probe-ju5ys5kq/、message-probe-hc1k2efb/ 和 artifacts/backend/fixture-lifecycle/<run_id>/fixture.log。双账号设备 gate 未运行。
