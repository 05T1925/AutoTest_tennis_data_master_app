# P0 业务闭环规划

闭环准入条件：已确认原生 app ID 与可复核 build manifest；Maestro 固定 flow；只用本轮 run_id 的本地 fixture；读 API 的 verifier；独立 cleanup receipt；权限正反断言；JUnit、必要截图/页面树及失败归因。当前账号和消息 fixture 已具备本机 API gate。原生身份未提供，所有产品构建 UI 闭环仍被身份 gate 阻断。

| 顺序 | 场景 | 关键正向断言 | 关键反向断言 | 当前准备/阻塞 |
| --- | --- | --- | --- | --- |
| P0.1 | 登录、会话恢复 | 合成 A 登录，重新启动后身份稳定 | B 不读到 A 的私有会话；失效 token 回到登录门槛 | 两个 fixture 账号已有；原生 build 缺失。Expo Go SecureStore 与应用数据隔离需设备确认 |
| P0.2 | Post 创建、Feed、个人页回看、删除 | A 创建唯一 Post，Feed 与自己的个人页均能回看同一 ID | 未授权 B 不得修改 A 的 Post；删除后 Feed/个人页和 API 均无记录 | 需要 Post fixture、Feed 只读 API verifier、显式删除 cleanup；不能用正文 UI 代替 ID 核验 |
| P0.3 | 无视频 Activity | 创建 Activity，详情字段与作者一致，删除后消失 | B 读取 A 私有 Activity 返回未授权/不存在且无元数据泄露 | Activity API 和删除 verifier 需按产品契约实现 |
| P0.4 | 视频选择、上传、处理与播放 | 固定 MP4 上传、状态转移和播放 | 权限拒绝、失败可控重试、越权读不可见 | 当前已用 Swift/AVFoundation 生成受控 2 秒 MP4，并由 AVAssetReader 解码 24 帧、SHA-256 校验通过；产品媒体 UI 仍待可信原生 build 和 fixture |
| P0.5 | 私有资源跨账号 | A 可查看自己的私有 Activity/Video | B 在 API 与 UI 均不可访问，错误不透露对象元数据 | 需两账号关系和只读 403/404 verifier |
| P0.6 | 消息关系与成员操作 | 搜索、已读、未读、撤回、置顶、静音、隐藏按成员状态更新 | 非成员不能搜索/读取/撤回；B 的操作不改变 A 的成员偏好 | 账号、关系、会话基础已有；每个状态还需独立 verifier 和反向用例 |
| P0.7 | 课程和教学笔记 | 教练/学员关系下创建和回看课程、笔记 | 其他教练/无关用户不能读取或修改 | 需要教练与课程 fixture、关系 ID 只读 verifier；没有可安全写入的本地隔离 UI run |

顺序按依赖推进：先有稳定登录与同设备账号隔离，再以无媒体对象验证授权/删除，随后引入 MP4 上传和处理，最后覆盖多成员消息偏好及教练关系。每一项一个场景 runner，不给 AI MCP 任意后端写权限。

## 实施拆分

1. fixture contract 与唯一 run_id 命名空间（见夹具接口文档）。
2. API verifier 以独立只读连接读取 schema；错误结果包括期望/实际状态，但不输出 token 或 DSN。
3. UI 固定 YAML 只做用户实际动作。发送/删除提交失败后保存尝试与 request ID，不自动重放。
4. cleanup 只清本轮登记 ID，执行后独立查 schema、对象计数、临时文件和媒体目录。
5. manifest.json 记录 product/autotest commit、build hash、平台、runtime、API origin、设备 owner、JUnit、截图树、verifier 与 cleanup。verified 与 passed 分离。
6. 先对已完成的 API/权限 gate 做正例和反例单测，再进入真实 Simulator/AVD。
