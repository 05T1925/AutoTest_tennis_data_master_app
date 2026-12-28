# 任务 D · iOS Expo Go 启动与游客交接

请直接完成本任务的复核、开发、测试、一次专用 iOS Simulator 验收、清理、文档和分批提交推送。目标是让下一位执行者从已安装 Expo Go 的干净专用设备出发，用一个受控入口打开指定项目、确认游客状态，并证明业务准备入口拿到的仍是这台设备上的同一项目和游客首页。实测终点在 `activity-prepare` 的首个业务动作之前。交付后等我回传报告再安排下一项。

## 1. 接手现场

- 沿用 AutoTest 专项工作树和 `codex/activity-recovery-adapter`。核对 `AGENTS.md`、工作区、HEAD、远端分支与 `4094cd2` 的祖先关系。产品只读，任务 C 版本为 `206b5e9`。记录实际版本、已有改动和本机网络配置摘要。临时配置只写入隔离产品副本，依赖须与该版本匹配。保留其他工作树和已有服务。
- 阅读 [运行说明](README.md)、[架构](PROJECT_ARCHITECTURE.md)、[任务 C 现场记录](docs/ACTIVITY_RECOVERY_ACCEPTANCE.md) 与 [调研依据](docs/RESEARCH_AND_NEXT_PHASE.md)。先只读复核 `9440cb45e5ba` 和 `b9081acdc725`，可用 `python scripts/activity_recovery_adapter.py inspect "$RUN_ARTIFACTS"`。中断场预期退出 1，唯一缺口为 `original post-delete verifier`。若本机缺归档，标明缺失，继续可独立完成的工作。旧归档、旧 fixture 和旧业务动作一律不复用。
- 对照 `scripts/activity_guest.py`、`scripts/ios-target.cjs`、`scripts/run-ios-smoke.sh`、`scripts/device_lock.py`、`scripts/run_ios_expo_go_fixture_flow.py` 和 `scripts/single_plan.py`。先复现缺口，再扩展现有入口与公共检查。保留已有 CLI 和历史证据读取能力。沿用 simctl 管理模拟器和宿主启动，以固定 Maestro CLI 执行页面动作。

## 2. 开发范围

1. **设备和服务归属**　在跨工作树设备锁内核对唯一 Booted、目标 UDID、runtime、宿主版本和可用通道。复用既有锁和子进程继承机制，避免重复加锁。为本轮使用独立的 Metro，记录进程启动身份、实际监听 PID、地址族、地址、端口、工作目录和项目根。区分启动器与实际监听子进程，识别 PID 复用、端口换主和多个归属。已有服务归属不明时停止该路径，另选空闲端口。
2. **先核实项目再打开**　比较本轮产品路径、API origin、SDK、iOS、`dev=false`、实际 bundle 字节数与 SHA-256。明确区分 `--host localhost`、回环访问 URL 和实际监听。记录 IPv4/IPv6 回环与通配监听，通配须单列，写明现场判据。归属或项目不明时禁止 `openurl`。只定向打开通过核验的 `exp://127.0.0.1:<port>`。
3. **游客就绪**　固定 JDK 17、Maestro 2.14.0、Expo Go 54.0.7、SDK 54。仅在本轮新建且版本匹配的宿主上按需复用任务 C 的 `-EXHomeIsNuxFinishedDefaultsKey YES`。打开项目后有界等待前台树，语义进入“我的”，复用 `check_guest` 与 `require_page` 核对两次选中个人页及游客提示，执行现有返回首页 flow，再核对选中首页、“推荐”和唯一启用的创建入口。遇到历史账号、聚合菜单、系统弹窗或遮罩时保留首因与现场。禁止猜坐标、点击遮罩背景、退出未知账号、清空 Keychain 或重置已有设备。
4. **交给实际准备入口**　为本次准备生成唯一请求身份与不可覆盖的私有收据，关联两仓版本、设备和宿主、监听进程、项目、API、bundle、时间边界、源码与原始证据摘要。游客核验早于 fixture 创建，用独立准备 ID，后续消费时再关联真实 run。让 `activity-prepare` 能显式消费该证明，提供无需 fixture、到首个业务动作前即停的检查方式。真实消费与检查模式复用同一段锁内校验。重新比对身份并读取新鲜页面，判断依据包含当前游客身份和页面锚点。只看到首页“推荐”和创建入口时，需补充能排除已登录状态的观察。正式执行时，检查通过与后续派发之间保持同一设备锁。只读预检不占用正式消费机会，重复正式消费、证据缺失、收据过期、页面或服务变化必须拒绝。旧入口及历史 `guest.json` 保留原有用途，单独标识其验证范围。
5. **失败与收尾**　为启动、hierarchy、回首页和交接设置有界预算，联动 `MAESTRO_DRIVER_STARTUP_TIMEOUT` 的毫秒单位。各阶段记录首个失败、耗时、退出码、超时位置和未执行项。私有目录保存原始 JUnit、页面树、截图、监听快照和清理回读。只处理能证明归属的本轮资源，退出前再次核对进程身份。保留原设备数据和原始启动状态。

## 3. 验收与交付

| 层次 | 必须检查 |
| --- | --- |
| 离线回归 | 正常路径、重复消费或并发争用、锁冲突、多台 Booted、宿主错版、PID 复用、端口换主、通配监听、项目或 bundle 错配、旧账号、重复控件、遮罩、过期收据、两次加锁间页面变更、超时和清理失败。对拒绝路径断言实际调用次数，校验没有越过失败阶段。 |
| 仓库检查 | 专项和全量 unittest、Python 编译与相关入口帮助、Bash 和 Node 语法、固定 Maestro 全部 YAML 语法、`git diff --check`。核对 `single_plan.py plan --changed ...` 的命中与未映射项，保留 `execution=not_run` 的含义。 |
| 真实 Simulator | 先将测试通过的执行代码提交，在干净 HEAD 上跑一次新设备启动 → 游客个人页两次 → 首页 → 交接检查。记录实际源码版本、设备、监听、bundle、JUnit、页面与清理证据。止于交接，不输入凭据、不创建业务 fixture、不发送消息、不保存或删除 Activity。分别报告动作派发与实际可观察的请求数，缺少服务端观测时标为未观察。 |
| 失败处理 | 遇可恢复的环境故障时保留第一次失败，在全新证据目录重试。改动执行代码后从新的干净提交复验。若设备条件仍阻塞，列出实测停止位置与最小缺口，交付已完成的独立检查。 |

更新 README 的真实复跑命令、架构和验收记录。检查工作区、暂存范围、私有产物忽略状态、产品与网络配置摘要。只提交本任务的 AutoTest 改动，author 和 committer 使用 `05T1925 <188855832+05T1925@users.noreply.github.com>`。在同一专项分支分批正常推送并回读远端 SHA。最终报告给出执行代码 SHA、文档 SHA、GitHub 链接、首次失败、各阶段结果、私有证据路径、资源清理和剩余阻塞。
