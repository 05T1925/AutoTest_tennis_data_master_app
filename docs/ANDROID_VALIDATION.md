# Android 跨仓验收与设备接续

产品兼容基线为 [b6b157f](https://github.com/annanliannan/tennis_data_master_app/commit/b6b157f315fba9dbb9f25f39eff4bc38b9d913cd)。本轮开始时 AutoTest 为 2723b0d，工作区干净且 main 与 origin/main 相同；产品 b6b157f 工作区干净。Android SDK Gate 0 收据与上一轮回归见 [b473858](https://github.com/05T1925/AutoTest_tennis_data_master_app/commit/b4738585cf965f55614efe5a8ad8af576f009cf5)。较早 API probe 原始证据见 [9dfc0de](https://github.com/05T1925/AutoTest_tennis_data_master_app/commit/9dfc0de395ed8c2f0c8fe5de09d6bf01ee3b0c01)，设备交接材料见 [976877d](https://github.com/05T1925/AutoTest_tennis_data_master_app/commit/976877d22123a7f55fc3a5056a7a20356d0ac431)。

公司 GitLab `kwai-mobile-mirror` 的 MCP 审批、Agent 登记测试、设备 owner、只读 verifier 和 fixture 清理设计调研见[研究记录](RESEARCH_AND_NEXT_PHASE.md)。用户提供的 KStack 文档当前重定向公司 SSO，无法读取正文，尚未纳入技术结论。

| 验收层 | 本次结果 |
| --- | --- |
| AutoTest 编排回归 | 本轮 13 项通过；三个 Python 入口 --help、Python 编译、Bash 语法、git diff --check 通过 |
| 产品 App 本地检查 | TypeScript 通过；机器网络配置 8 项通过；App Node 测试 76 项通过。消息静态脚本 21 项通过，1 项在未改动的产品基线上失败，断言要求出现 @react-native-async-storage/async-storage |
| Maestro 2.14.0 语法 | 官方用户态 2.14.0 对七个 flow 执行 check-syntax，0 错误。记录见 artifacts/validation/maestro-syntax.log |
| Android SDK 组件 | Platform 36 r02、Build Tools 36.0.0、Emulator 37.3.10、NDK 27.1.12297006、Google APIs arm64-v8a image revision 7 已安装 |
| API/PostgreSQL 跨仓探针 | 专用 PostgreSQL 17 空库；开发健康检查通过；空会话核验失败；匿名 401；A 发一次返回 201，B 认证读取返回 200；只读 verifier 确认消息归属、成员、正文及唯一记录 |
| Fixture 清理 | SIGTERM 后独立数据库连接确认本轮 schema 不存在，私有 fixture 与媒体目录已删除。与 API 判定分别记录 |
| Maestro MCP 协议 | initialize、tools/list 及四个工具 schema 检查通过；本轮未调用设备工具，设备数为 0 |
| Codex Agent MCP 发现 | 用户级 Maestro server 已注册。此前 codex exec Agent 发现 list_devices，但缺少交互审批 UI，调用被取消；本轮当前 Agent 工具目录没有 Maestro。Agent 没有取得设备列表，AI PoC 未运行 |
| Emulator 与 AVD | Hypervisor.Framework 检查通过。system image license 尚未由用户接受，故未创建 AVD；Expo App 正式 applicationId/APK 也缺失，按 Gate 0 停在设备操作前 |
| Android 游客、双端前台及后台 | 未执行。没有 Expo App 的可信 applicationId 或可验证来源 APK，也没有已启动 AVD |
| Android SDK 下载与安装 | 默认 dl.google.com 连接超时；Google 官方备用域名 dl-ssl.google.com 可访问。五个 SDK archive 均通过官方 metadata 的大小与 SHA-1 校验；安装后 source.properties 版本匹配 |
| 本轮复核 | 独立运行 40 项检查，39 项通过；唯一失败是既有 message_send_resilience_static async-storage 字符串断言。完整命令、退出码和日志在私有 artifacts/validation/20261222T094619Z-current-recheck-xwjhttk4/ |

API 探针证据在私有 artifacts/backend/message-probe-*/result.json；MCP、SDK 和 Gate 0 结果在 artifacts/validation/。本轮复核收据见 artifacts/validation/20261222T094619Z-current-recheck-xwjhttk4/result.json 和 current-gate-summary.json。此前 API run_id 为 6825403a598b，消息键使用 backend-probe 前缀，明确表示 API 探针生成。App 和后端隔离配置的 API origin 均验证为 http://10.0.2.2:18080，后端只监听 127.0.0.1:18080。没有设备 build、截图、JUnit 或模型设备操作量。API probe 已于 9dfc0de 推送；adapter 和产品兼容基线未变化，本轮没有重复。

已查看产品 HEAD、GitHub main 和竞赛发布分支、GitHub Releases 与 Actions artifacts。竞赛分支的原生配置属于独立 Capacitor App，不能复用给 Expo App。Expo 配置无 android.package、iOS bundle identifier 或 EAS project ID；当前没有 EAS 项目关联或云构建。请从产品方取得正式 Expo Android applicationId 和构建来源，或取得可验证来源的 APK 后再构建/安装。

平台适配后复测：Android 仍使用模拟器侧 http://10.0.2.2:18080，后端仍只绑定 127.0.0.1:18080。本轮新 API 探针 run 37d2af1758bd 通过且完成独立清理，iOS 使用各自的回环配置。上述早期七个 flow 校验是历史记录；本轮官方 CLI 检查 11 个 YAML，0 错误。Android 设备没有运行。

## 准备设备与 CLI

官方 [Maestro 2.14.0 发布页](https://github.com/mobile-dev-inc/Maestro/releases/tag/cli-2.14.0)同时提供 zip 和校验文件。本轮使用的 maestro.zip SHA-256 为 8ec4d45b57d8fe1cabac5063fba93fe8badd1b0768a01918be2c192b28b96500。macOS 示例，使用本机已安装的 JDK 17：

~~~bash
export JAVA_HOME="$(/usr/libexec/java_home -v 17)"
export PATH="$JAVA_HOME/bin:/absolute/path/to/verified/maestro/bin:$PATH"
export MAESTRO_CLI_NO_ANALYTICS=1
maestro --version
maestro check-syntax maestro/android-guest-smoke.yaml maestro/message/*.yaml
~~~

五个 SDK 组件仍已安装并核对版本/档案 SHA-1、SHA-256：Platform 36 r02、Build Tools 36.0.0、Emulator 37.3.10、NDK 27.1.12297006、Google APIs arm64-v8a image revision 7。source.properties 与校验记录见 artifacts/validation/20261222T073250Z-android-gate-r_u_u3ek/sdk-install-results.json。android-sdk-arm-dbt-license 文件不存在，且 AVD 列表为空。仅当用户在交互终端自行阅读条款并决定接受后，才运行 sdkmanager --licenses 并创建 AVD；本轮不自动回答该许可。

~~~bash
export ANDROID_HOME="$HOME/Library/Android/sdk"
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
for tdm_sdk_package in 'emulator' 'platforms;android-36' 'build-tools;36.0.0' \
  'ndk;27.1.12297006' 'system-images;android-36;google_apis;arm64-v8a'; do
  android sdk install --sdk="$ANDROID_HOME" "$tdm_sdk_package" || break
done
avdmanager create avd --name tennis-maestro-a --package 'system-images;android-36;google_apis;arm64-v8a'
avdmanager create avd --name tennis-maestro-b --package 'system-images;android-36;google_apis;arm64-v8a'
~~~

仅 Apple Silicon 使用 arm64-v8a；Intel 改用 x86_64。确认 AVD 名称和 emulator 端口未被占用，分别用 emulator -avd 启动两台专用设备。用 adb devices -l 确认各自 serial；后续任何设备操作用 adb -s 或 Maestro --device 明确指定。按 [README](../README.md) 准备同一套临时网络配置、Metro 和相同的 debug APK。

## 设备 PoC 与回归顺序

1. 运行游客 smoke，确认安装包和基础链路可用。只有真实设备上的 JUnit 与页面断言用于计入设备通过。
2. Maestro server 已注册到用户级 Codex CLI，使用已校验 CLI 绝对路径及 JDK/SDK 环境。本执行窗口当前工具目录没有 Maestro 项；之前 codex exec Agent 发现 list_devices，但宿主因无法显示交互审批而取消调用。stdio initialize、tools/list 和工具 schema 检查通过，设备工具未调用。当前 Agent 会话还未重载 MCP；后续需在提供 Maestro 工具且可逐次审批的交互 Agent 会话中运行。协议检查和工具发现不计作 AI PoC。
3. 让 Agent 操作专用游客设备：打开关注，进入登录，关闭后返回关注。先用显式 device_id 调用 inspect_screen，再从实际页面树选择控件，页面变更后重新观察。若找不到语义定位，再截图。run 使用短内联 YAML、单步动作与有界条件等待；以页面断言为结束条件，不输入凭据或发消息。私有记录包含工具名、设备别名、脱敏 selector、动作、断言和耗时；用量未暴露就记为不可得。
4. 关闭 MCP 会话，确认设备释放，再用 CLI 回放游客 YAML。为同一设备保留单一控制端，探测失败也保留原始结果。只有发现明确的视觉定位缺口才引入 Midscene 对照。
5. 启动新 fixture 执行 B 就绪、A 发一次、B 接收和数据库只读核验；结束后独立核对前台 run 的 schema 和临时文件清理，再以相同 APK、新 run_id 执行后台恢复。需要声明同一进程时，对比后台前后 B 的 PID 及进程状态。若被 OS 回收，记录为重启恢复。没有传输诊断时只报告功能恢复，APNs/FCM 不在验收范围。


## 2026-12-23 平台身份 gate

Android probe run add0194995ca 在本机专用空库验证 http://10.0.2.2:18080、401/201/200、只读唯一记录和 teardown；脱敏 fixture 日志保留于 AutoTest artifacts。当前产品 Expo 没有可信 android.package，没有 debug APK/AAB，Android system image license 未找到，adb devices 为空。因此未创建 AVD、未执行 Android UI 或双设备消息。门禁收据在开发机私有 /private/tmp/tennis-autotest-build-gate-20261223/android-handoff.json。
