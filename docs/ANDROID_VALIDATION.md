# Android 跨仓验收与设备接续

产品兼容基线为 [b6b157f](https://github.com/annanliannan/tennis_data_master_app/commit/b6b157f315fba9dbb9f25f39eff4bc38b9d913cd)。API probe 的原始执行与证据提交为 [9dfc0de](https://github.com/05T1925/AutoTest_tennis_data_master_app/commit/9dfc0de395ed8c2f0c8fe5de09d6bf01ee3b0c01)，本轮 AutoTest 测试与交接文档提交为 [976877d](https://github.com/05T1925/AutoTest_tennis_data_master_app/commit/976877d22123a7f55fc3a5056a7a20356d0ac431)。产品 checkout 的两个定位 ID 已核对；没有改动产品代码或发布配置。

| 验收层 | 本次结果 |
| --- | --- |
| AutoTest 编排回归 | 9dfc0de 时 11 项通过；本轮加入 2 项 probe 防护测试后共 13 项通过，入口帮助、Python 编译、Bash 语法、diff 检查通过 |
| 产品 App 本地检查 | 本轮重新运行 app/tests/*.test.cjs，76 项通过。TypeScript 本轮未能重跑，因为 checkout 中未安装 tsc，且 npx 不允许拉取缺失包；网络配置 8 项、TypeScript 和消息静态检查的既有结果仍是 9dfc0de 前的记录 |
| Maestro 2.14.0 语法 | AutoTest 七个 flow 通过官方 check-syntax |
| API/PostgreSQL 跨仓探针 | 专用 PostgreSQL 17 空库；开发健康检查通过；空会话核验失败；匿名 401；A 发一次返回 201，B 认证读取返回 200；只读 verifier 确认消息归属、成员、正文及唯一记录 |
| Fixture 清理 | SIGTERM 后独立数据库连接确认本轮 schema 不存在，私有 fixture 与媒体目录已删除。与 API 判定分别记录 |
| Maestro MCP 协议 | 2.14.0 本地 stdio 完成 initialize、tools/list、list_devices；确认 inspect_screen、take_screenshot、run 都要求 device_id；Android 设备数为 0 |
| Android 游客、AI PoC、双端前台及后台 | 未执行。没有 Expo App 的可信 applicationId 或可安装 APK；本机只有 API 30，无 Emulator 和 API 36 系统镜像 |

探针证据在私有 artifacts/backend/message-probe-*/result.json，MCP 和语法证据在 artifacts/validation/。本轮 API run_id 为 6825403a598b；消息键使用 backend-probe 前缀，明确表示由 API 探针生成。App 和后端隔离配置的 API origin 都验证为 http://10.0.2.2:18080，后端只监听 127.0.0.1:18080。没有设备 build、截图、JUnit 或模型调用量可报告。此 probe 已于 9dfc0de 推送，除非 adapter 或产品兼容基线有变化，下一阶段不重复。

已查看产品 HEAD、GitHub main 和竞赛发布分支、GitHub Releases 与 Actions artifacts。竞赛分支的原生配置属于独立 Capacitor App，不能复用给 Expo App。Expo 解析配置无 android.package、iOS bundle identifier 或 EAS project ID；当前未使用 EAS 登录、项目关联或云构建。请从产品方获取 Expo App 的正式包名和对应构建配置，再在指定 checkout 构建。

## 准备设备与 CLI

官方 [Maestro 2.14.0 发布页](https://github.com/mobile-dev-inc/Maestro/releases/tag/cli-2.14.0)同时提供 zip 和校验文件。本轮使用的 maestro.zip SHA-256 为 8ec4d45b57d8fe1cabac5063fba93fe8badd1b0768a01918be2c192b28b96500。macOS 示例，使用本机已安装的 JDK 17：

~~~bash
export JAVA_HOME="$(/usr/libexec/java_home -v 17)"
export PATH="$JAVA_HOME/bin:/absolute/path/to/verified/maestro/bin:$PATH"
export MAESTRO_CLI_NO_ANALYTICS=1
maestro --version
maestro check-syntax maestro/android-guest-smoke.yaml maestro/message/*.yaml
~~~

本轮 sdkmanager 无法访问远端仓库，Google Android 仓库及官方重定向服务的 HTTPS 请求连接超时。网络恢复后，用[官方 Android CLI](https://developer.android.com/tools/agents/android-cli)安装以下组件。安装后记录本机各包的 source.properties 版本；不得换用未经核验的镜像。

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
2. 本轮 MCP preflight 仅证明 Maestro CLI 可通过 stdio 提供 initialize/tools/list/list_devices，并确认设备工具要求 device_id。Agent 没有调用设备工具，Android device count 为 0。下一步在 AI host 注册绝对路径命令 maestro mcp --no-viewer --working-dir /absolute/path/to/AutoTest，设置 JDK 17 与 Android SDK 环境并重载 host。确认 Agent 工具目录出现 Maestro 工具后才开始 PoC。没有专用设备时标记为无设备的 host preflight，不算 AI PoC。
3. 让 Agent 操作专用游客设备：打开关注，进入登录，关闭后返回关注。先用显式 device_id 调用 inspect_screen，再从实际页面树选择控件，页面变更后重新观察。若找不到语义定位，再截图。run 使用短内联 YAML、单步动作与有界条件等待；以页面断言为结束条件，不输入凭据或发消息。私有记录包含工具名、设备别名、脱敏 selector、动作、断言和耗时；用量未暴露就记为不可得。
4. 关闭 MCP 会话，确认设备释放，再用 CLI 回放游客 YAML。为同一设备保留单一控制端，探测失败也保留原始结果。只有发现明确的视觉定位缺口才引入 Midscene 对照。
5. 启动新 fixture 执行 B 就绪、A 发一次、B 接收和数据库只读核验；结束后独立核对前台 run 的 schema 和临时文件清理，再以相同 APK、新 run_id 执行后台恢复。需要声明同一进程时，对比后台前后 B 的 PID 及进程状态。若被 OS 回收，记录为重启恢复。没有传输诊断时只报告功能恢复，APNs/FCM 不在验收范围。
