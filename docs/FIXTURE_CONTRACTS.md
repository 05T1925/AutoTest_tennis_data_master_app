# 测试夹具接口设计

这份文档定义 AutoTest 后续业务场景的夹具边界。夹具只在本机专用数据库和临时媒体目录运行；每次写入都属于一个新的 run_id，不会使用生产、共享测试服务器或开发人员个人账户。

## 共同接口

每个场景适配器提供四个动作：

    serve --platform <ios|android> --scenario <name>
    verify <fixture.json>
    check-cleanup <run_id> --tmp-root <fixture-tmp-root>
    describe <scenario>

serve 只创建本轮 fixture，绑定本机 loopback，并输出 mode 0600 的 fixture.json。fixture 文件只通过私有环境变量和本地命令传递，不能写入 flow、仓库文档、模型提示或日志。安全 lifecycle fixture.log 只含 run_id、平台、schema、API origin、状态阶段和时间，留在 AutoTest 私有 artifacts。verify 只读查询本轮 schema，返回 sender、members、object IDs、正文或状态及唯一性结果；不能通过 SQL 直接修改共享数据。check-cleanup 用独立数据库连接回读本轮 schema 不存在，并检查本轮临时目录不存在。清理结果不从 UI passed 字段推断。

每次 fixture 的最小描述包含：

    {
      "run_id": "012345abcdef",
      "scenario": "message.foreground",
      "platform": "ios",
      "database": "tennis_mobile_e2e_local",
      "schema": "test_mobile_012345abcdef",
      "api_origin": "http://127.0.0.1:18080",
      "accounts": {},
      "objects": {},
      "media": []
    }

账号、正文、文件名和客户端幂等键都必须包含本轮 run_id。发送或提交结果不明时，runner 先停止并核验，不自动重试写操作。

## 场景接口

| 场景 | serve 创建 | verify 只读核验 | 清理范围 |
| --- | --- | --- | --- |
| account.session | 两个合成账号、验证码、登录前状态 | user ID、会话归属、账号之间没有串用 | 本轮账号、会话和 schema |
| social.post | A 的可见性、正文、可选来源 Activity | Post 唯一 ID、作者、正文、Feed 出现和个人页回看 | Post、关联引用和本轮媒体 |
| activity.record | 无视频 Activity，或带受控视频记录 | Activity 作者、类型、状态、详情可读性和删除结果 | Activity、关联文件和分析任务 |
| media.video | 固定小型 MP4、上传意图和本轮 Activity | 文件摘要、归属、上传/处理状态、失败重试次数和播放权限 | 本轮媒体目录、上传记录和任务 |
| message.foreground | A/B 合成账号、双向关系、空会话 | sender、conversation、members、唯一正文和一条消息 | 消息 schema、fixture 文件和临时媒体 |
| message.background | 新 run 的同构账号和空会话 | UI 恢复结果与新 run 的唯一消息记录 | 只清理本轮新 schema 和目录 |
| privacy.cross_account | A 的私有 Activity/Video，B 的非成员身份 | A 可见、B 返回未授权/不存在且不泄露元数据 | 私有对象、媒体和本轮权限关系 |
| coach.lesson | 教练、学员、课程、教学笔记和关系 ID | 成员关系、笔记作者、课程归属、跨账号访问限制 | 课程、关系、笔记及媒体 |

activity.private-practice 使用开发环境隔离 PostgreSQL 与 A/B 合成账号；只读 verifier 核对 A/B API 权限、Activity 字段、0 个视频、deleted_at 和唯一 run_id。API 写结果未知时按标题或 ID 回查，禁止自动重发。

场景适配器不新增绕过认证、万能 token、隐藏管理接口或发布构建后门。需要产品支持的新关系或权限时，先记录最小 API/fixture 需求并取得产品侧实现，再把只读 verifier 加入 AutoTest。

## 证据要求

每个 runner 使用统一 run manifest，至少记录 request_id、run_id、平台、任务/flow revision、设备 owner、产品 commit、AutoTest commit、app ID、API origin、构建摘要、fixture 描述、JUnit、截图/页面树、verify 和 cleanup 路径。状态按 claimed、running、verified、passed、failed 或 inconclusive 记录。verified 表示 UI 与只读业务 verifier 完成；只有消费同一 run_id/schema 的独立 cleanup 回读后才能 finalize 为 passed。UI、业务 verifier、证据保存和 cleanup 分开判定；任一缺失都不能生成完整通过结论。

固定 PNG/MP4 资产应放在被审阅的 fixtures/media/，附 SHA-256、来源和许可说明。当前合成 PNG/MP4 完全由 AutoTest 的 Swift/AVFoundation 生成器绘制，没有使用外部素材；由项目创建的流程图样本在本仓库供内部测试使用。MP4 为无音轨 H.264，320×240、12 fps、2 秒，另用 AVFoundation/avconvert 检查可读性。未取得许可或无法固定摘要的本地相册素材不进入设备测试。

当前已实现：

- message.foreground / message.background 的本机 PostgreSQL fixture、只读 verifier 和清理回读。
- Android 10.0.2.2 与 iOS 127.0.0.1 的显式网络适配。
- iOS/Android 消息 runner 的构建一致性和设备独占门禁。
- scripts/build_manifest.py 的产品身份和构建摘要门禁。
- scripts/run_manifest.py 的统一 run manifest。

其余场景先保留接口设计，待真实产品 API、构建和 selector 具备后逐一实现，不使用 mocked UI 冒充业务 E2E。
