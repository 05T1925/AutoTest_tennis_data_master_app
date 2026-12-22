# iOS 跨仓验收与设备接续

本文件记录 Expo App 的 iOS Simulator 自动化入口。产品兼容基线仍为 [b6b157f](https://github.com/annanliannan/tennis_data_master_app/commit/b6b157f315fba9dbb9f25f39eff4bc38b9d913cd)，AutoTest 当前基线由 GitHub main 提交记录确定。

## 当前门禁

| 验收层 | 当前结果 |
| --- | --- |
| AutoTest iOS 资产 | 已新增 iOS 游客 smoke flow、Simulator runner 和静态编排测试 |
| 产品 Expo 身份 | 未通过。app.json 没有 ios.bundleIdentifier，app.config.ts 也没有补充，没有可信 EAS project 或可核验来源的 iOS build |
| iOS Simulator | 未执行。当前没有已确认的 Simulator UDID、已启动设备或已安装产品 build |
| iOS AI MCP | 未执行。当前 Agent 工具目录没有 Maestro，不能把 CLI 协议检查算作 Agent 操作 |
| iOS UI | 未执行。没有截图、JUnit、页面树或真实设备断言 |

Android SDK、Android license 和 Android APK 门禁记录在 ANDROID_VALIDATION.md，不转化为 iOS 通过。

## iOS 入口设计

- iOS 游客 flow 只覆盖冷启动、首页推荐、关注登录提示、登录页进入和关闭返回。不输入账号、不发写请求。
- Simulator runner 要求显式 IOS_DEVICE_ID、已启动 Simulator、已解析的 ios.bundleIdentifier、安装在该 Simulator 上的 build、Maestro 2.14.0 和本地 API origin。
- iOS Simulator 使用 http://127.0.0.1:<port> 或 http://localhost:<port>。Android 的 10.0.2.2 不允许出现在 iOS runner 的解析结果中。
- 运行产物写入 AutoTest 私有 artifacts/maestro/ios-guest.*，包括 JUnit、截图、debug 输出和命令日志。

## 执行顺序

1. 产品方确认正式 ios.bundleIdentifier、EAS/build 配置或来源可信的 iOS Simulator build。用 expo config --type public 核对 bundle ID 和 API origin。
2. 创建或启动专用 iOS Simulator，记录 xcrun simctl list devices 中的 UDID、iOS 版本和设备别名。
3. 用同一临时网络配置启动 Metro/API，安装同一 build，并记录 App build 来源和摘要。
4. 从 AutoTest 根目录运行 maestro check-syntax maestro/ios-guest-smoke.yaml。
5. 设置 IOS_DEVICE_ID 后运行 bash scripts/run-ios-smoke.sh "$APP_REPO"。
6. 只有游客 flow 通过并确认 MCP 工具在交互式 Agent 会话中可用，才执行 Agent + Maestro MCP PoC。Agent 仍只做游客导航。

## 后续消息回归

首个 iOS 游客 smoke 通过后，可以复用现有 maestro/message/ flow 和双设备 runner，但要先为 iOS 设备增加显式 serial/UDID 参数、iOS build hash 检查和 xcrun simctl 健康检查。A/B 消息回归仍使用 AutoTest fixture、唯一 run_id、UI 截图/JUnit、只读 API verifier 和独立 teardown。不要把 Android runner 的 adb 检查直接当作 iOS 设备准备。

## 证据边界

公司 iOS 主站 checkout 中可见 XCTest、KIF 和组件级测试目录，并链接内部自动化测试接入资料。它们证明原生 iOS 测试分层存在，不能证明 Expo App 的 bundle ID、测试账号、设备矩阵或内部平台可直接复用。Mobile Mirror 的 Appium 设备 owner、fixture verifier 和清理原则已在研究记录中对照，当前 iOS runner 继续使用 Maestro，不引入第二套设备控制栈。
