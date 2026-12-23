# 下一轮执行提示语 · 消息失败核验与 iOS 游客 AI 对照

在 AutoTest 的 main 上继续开发。先读 AGENTS.md、README、[研究与场景矩阵](docs/RESEARCH_AND_NEXT_PHASE.md)、[AI 操作规范](docs/AI_MCP_RUNBOOK.md)、[iOS 验收](docs/IOS_VALIDATION.md)及[Android 验收](docs/ANDROID_VALIDATION.md)。显式指定 APP_REPO，检查两个 checkout 的 HEAD、工作区及 AutoTest 远端 main，保留已有改动。调研时产品基线为 b6b157f，实际以现场为准。沿用 Maestro 2.14.0、Python runner 和现有 adapter。目标是验证用户能否完成操作和看到正确结果。

已有 iOS Expo Go 游客导航、创建菜单、日记选项、取消和发布拦截回放。平台网络适配、两个消息入口和两平台 API probe 均已存在。先读代码，避免重复实现。历史探针 iOS e936dd73d80a、Android 37d2af1758bd 只覆盖本机后端。

## 工作一 · 先让双端消息失败可判定

即使没有设备、安装包、MCP 或数据库也能完成以下开发。先用 tests/test_android_message_runner.py 和 tests/test_ios_message_runner.py 的替身复现，再修改 scripts/mobile_message_runner.py。保留现有命令行和成功收据的兼容性。

1. 在 run_flow 校验单阶段 JUnit。按 2.14.0 的实际 XML 确认进程成功、对应当前 flow、恰好一个成功用例且计数一致。覆盖正常、缺失、损坏、零例、错误 flow、跳过、失败、非零退出码。真实 JUnit 含设备标识，构造脱敏样例。验证失败须保留原始材料。
2. 复用 run.json 作为本轮身份，在独立的阶段记录中保存执行顺序、耗时、UI、数据库、清理和故障分类。每个已认领的 run 在可处理的异常下也有可读结果。进程突然退出时保留未完成状态。继续只为 UI 和业务均通过的运行生成兼容的成功 result.json。用临时文件和原子替换防止半份 JSON，同一 run_id 禁止再次发消息。
3. B 就绪失败时禁止启动 A。a-send 包含登录、输入和点击，进入该阶段后如无法判断点击是否发生，记录发送结果未知。A 超时或 B 接收失败后，fixture 仍可用时调用已有只读 verify 做限时诊断。记录零条、唯一匹配、重复、归属异常、核验不可用，保留首次 UI 故障和非零退出码。可沿用已有 verifier 错误契约，调整时同步检查 probe 和空会话预检。仅有唯一记录也不能把 UI 失败改成通过。禁止自动重发或用 API 补发。
4. 把后台入口的前台清理复查扩展到 Android，沿用 iOS 的 check-cleanup。两端核对前次 result.json 与 run.json 的 run_id、平台、App、构建、数据库和原始临时目录，确认前次 schema、临时目录均已消失。核对新旧 run_id 不同。前次材料缺失、身份不符或清理未确认时，在任何 UI 操作前退出。保留原始收据，另记本次复查。外部启动的 fixture 由启动者停止，清理未回读时标 pending。
5. 交付替身回归，至少覆盖 B 未就绪、A 超时但已入库、B 超时且零条、重复记录、只读核验本身超时、旧 run 被复用、清理残留、两平台正常前台转后台。逐例断言发送阶段调用次数、verifier 次数、首个故障、退出状态及材料。重复旧 run 的用例应零次发送。

## 工作二 · iOS 游客 AI 探索与固定回放

先在历史失败页面树或脱敏样例上检查目标选择。原断言「发布动态」未命中，树里同时存在说明「发布动态，或记录一次网球活动」和按钮「发布动态，发布到社区」。加入同名双候选、禁用、遮罩、过期、空树、待发送消息等反例，要求停止并说明原因。离线结果记为选择器分析。

具备专用 Simulator、匹配的 Expo Go、同 checkout 的本地 Metro、回环 API 配置后，按 iOS 指南复跑游客基线。确认当前交互 Agent 可调用 Maestro 的 list_devices、inspect_screen、take_screenshot、run 并已完成正常审批。交接前确认上一个执行器已释放设备。

> 以游客身份从推荐进入关注，打开登录再关闭。确认登录标题消失，关注提示和去登录按钮恢复。检查消息和我的游客限制。从首页打开创建菜单，进入网球日记，检查练习、比赛、课程三个选项，返回并关闭，确认菜单消失且推荐恢复。每步观察当前页面，再选唯一可操作目标，只做一次导航，重新观察并核对结果。遇遮罩、歧义或目标缺失时停止。全程不提交登录、不输入或发布内容。

Agent 结束后确认 MCP 会话释放，才在相同项目、宿主、设备和起始状态用 CLI 独立回放。按共同步骤比较，单列 CLI 额外覆盖的发布拦截。分别报告工具实调、完成步骤、错误点击、主动停止、首个失败、耗时、JUnit、截图和页面树。缺少 MCP 时继续离线分析和可执行的 CLI 工作。新场景优先补「记录练习 → 需要登录 → 先看看 → 日记选项仍可用 → 取消」，按实机树确定断言。固定 happy path 保持零模型调用。

## 验证与交付

从 AutoTest 根目录执行，先按平台指南准备 JDK 17 和 MAESTRO_BIN。

~~~bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m py_compile scripts/*.py adapters/tennis_backend/*.py
.venv/bin/python scripts/run-ios-message.py --help
.venv/bin/python scripts/run-android-message.py --help
.venv/bin/python adapters/tennis_backend/probe_message_api.py --help
.venv/bin/python adapters/tennis_backend/mobile_message_fixture.py --help
bash -n scripts/run-ios-smoke.sh
bash -n scripts/run-android-smoke.sh
node --check scripts/ios-target.cjs
"$MAESTRO_BIN" check-syntax maestro/*.yaml maestro/message/*.yaml
git diff --check
~~~

若触及 fixture 或后端契约，在本机专用空 PostgreSQL 和开发配置上分别复跑受影响平台的 probe，核对清理。产品消息静态脚本的 async-storage 断言为既有基线，涉及该路径时复核。

有可信原生构建、两台专用设备和隔离 fixture 时，按对应平台指南使用 run-ios-message.py 或 run-android-message.py。iOS 额外传 --build-app，要求内嵌 main.jsbundle。先跑前台，停止 fixture 并核对清理，换新 fixture 跑 --background --foreground-evidence。只对实际页面恢复下结论，进程延续、传输方式和推送需要各自证据。Expo Go 只用于游客路径。

更新验收文档，写清真实执行、替身验证、历史证据和阻塞原因。原始产物留在本机私有 artifacts，公开摘要只用别名与脱敏结果。按 AGENTS.md 在 AutoTest main 小步追加提交，用 05T1925 <188855832+05T1925@users.noreply.github.com> 作为作者和提交者，正常推送，核对 GitHub SHA 和两个 checkout 的状态。交付命令、通过数、首个失败及下一步。
