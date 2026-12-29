# 测试夹具接口设计

每次实验在本机专用空库中建立独立 schema、合成账号和临时目录。运行与清理共同使用初始 `run_id`、数据库身份和原始 `TMPDIR`。环境变量和完整命令见 [README](../README.md)。

## 游客准备与业务身份

Expo Go 的 `guest-readiness.json` 在创建 fixture 前签发，`receipt_id` 标识一次游客准备。回查会重新导航，保留消费机会。正式运行时，只有 `activity-prepare` 接收 `--guest-receipt`。使用全新 fixture 的 `run_id` 核对消费标记、阶段收据与后端到达。任务 D 的标记早于业务 manifest 写入，出现标记时仍需核对业务是否派发。先保留所有原件，按 [执行架构](../PROJECT_ARCHITECTURE.md) 检查缺口。

## 已实现的入口

在仓库根运行 `python adapters/tennis_backend/mobile_message_fixture.py --app-repo "$APP_REPO"`，后接以下子命令之一。

| 子命令 | 职责 |
| --- | --- |
| `serve --platform ios` 或 `serve --platform android` | 校验数据库和网络，建立 A/B 及空会话，启动本机服务。私有 `fixture.json` 权限为 0600，包含 run、schema、database、platform、API origin、账号、合成验证码、会话 ID 和日志路径。 |
| `verify "$FIXTURE_FILE"` | 独立查询该 fixture 的消息记录。单端前台消息另有 `scripts/verify_foreground_fixture_message.py`。 |
| `check-cleanup "$RUN_ID" --tmp-root "$FIXTURE_TMP_ROOT" --output "$CLEANUP_FILE"` | 服务退出后，独立回读原 schema、临时目录及到达记录。指定全新输出路径。 |

Activity 复用 A/B 账号，由 App 或独立 API 探针创建私有练习。`scripts/verify_activity_state.py` 只读核对数据库身份、owner、标题、可见性和视频数。删除后以 `--activity-id` 绑定原行。B 的权限响应由 `probe_activity_api.py` 核验。

`artifacts/backend/fixture-lifecycle/<run_id>/` 中，`auth-arrivals.jsonl` 记录认证操作，`message-posts.jsonl` 记录消息 POST，`activity-arrivals.jsonl` 按 arrival ID 配对创建或删除的到达和响应。只统计对应的请求事件。任务 C 每场两次 phone-login、一次创建、一次删除。两次写入对应四条 Activity 事件。身份、业务写入和恢复期增量分别报告。写结果未知时只读回查。

## 场景设计范围

下表是业务所需数据与断言，包含尚待实现的场景。实际 CLI 使用上面的三个子命令。

| 场景 | 数据准备 | 只读核验 | 清理范围 |
| --- | --- | --- | --- |
| account.session | 两个合成账号、验证码、登录前状态 | user ID、会话归属、账号之间没有串用 | 本轮账号、会话和 schema |
| social.post | A 的可见性、正文、可选来源 Activity | Post 唯一 ID、作者、正文、Feed 出现和个人页回看 | Post、关联引用和本轮媒体 |
| activity.record | 无视频 Activity，或带受控视频记录 | Activity 作者、类型、状态、详情可读性和删除结果 | Activity、关联文件和分析任务 |
| media.video | 固定小型 MP4、上传意图和本轮 Activity | 文件摘要、归属、上传/处理状态、失败重试次数和播放权限 | 本轮媒体目录、上传记录和任务 |
| message.foreground | A/B 合成账号、双向关系、空会话 | sender、conversation、members、唯一正文和一条消息 | 消息 schema、fixture 文件和临时媒体 |
| message.background | 新 run 的同构账号和空会话 | UI 恢复结果与新 run 的唯一消息记录 | 只清理本轮新 schema 和目录 |
| privacy.cross_account | A 的私有 Activity/Video，B 的非成员身份 | A 可见、B 返回未授权/不存在且不泄露元数据 | 私有对象、媒体和本轮权限关系 |
| coach.lesson | 教练、学员、课程、教学笔记和关系 ID | 成员关系、笔记作者、课程归属、跨账号访问限制 | 课程、关系、笔记及媒体 |

场景适配器不新增绕过认证、万能 token、隐藏管理接口或发布构建后门。需要产品支持的新关系或权限时，先记录最小 API/fixture 需求并取得产品侧实现，再把只读 verifier 加入 AutoTest。

## 证据要求

按入口保留 run、request、设备、构建或 bundle、版本、原始阶段状态、JUnit、截图、页面树和独立清理结果。正常验收要求业务与证据完整。中断后另存恢复结果，保留原有 `unknown` 或 `evidence_incomplete`。单端前台消息采用七阶段日志与索引，Activity 使用保存绑定、删除意图、阶段目录及恢复收据。结构见 [执行架构](../PROJECT_ARCHITECTURE.md)。

固定 PNG/MP4 资产应放在被审阅的 fixtures/media/，附 SHA-256、来源和许可说明。当前合成 PNG/MP4 完全由 AutoTest 的 Swift/AVFoundation 生成器绘制，没有使用外部素材；由项目创建的流程图样本在本仓库供内部测试使用。MP4 为无音轨 H.264，320×240、12 fps、2 秒，另用 AVFoundation/avconvert 检查可读性。未取得许可或无法固定摘要的本地相册素材不进入设备测试。

当前已实现：

- Activity 私有练习的保存与删除、独立回查、删除确认后中断恢复。
- 单端前台消息的真实 runner、接收后中断恢复。
- message.foreground / message.background 的本机 PostgreSQL fixture、只读 verifier 和清理回读。
- Android 10.0.2.2 与 iOS 127.0.0.1 的显式网络适配。
- iOS/Android 消息 runner 的构建一致性和设备独占门禁。
- scripts/build_manifest.py 的产品身份和构建摘要门禁。
- scripts/run_manifest.py 的统一 run manifest。

其余场景先保留接口设计，待真实产品 API、构建和 selector 具备后逐一实现，不使用 mocked UI 冒充业务 E2E。
