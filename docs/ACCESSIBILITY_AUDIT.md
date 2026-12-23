# 产品关键页面可访问性定位审查

只读审查产品 checkout b6b157f。当前只维护 AutoTest 侧的交接清单；需要改产品代码的 testID 不在 AutoTest checkout 中虚构，也不因测试便利重构整页。Maestro 现有游客创建流程使用实际观察到的 accessibilityLabel，可直接验证。

| 用途 | 当前证据 | 建议稳定 ID | 决策 |
| --- | --- | --- | --- |
| 登录手机号 | 登录页只有可见 label/placeholder「请输入手机号」 | auth.phone-input | 缺失；产品下一次有构建身份后可加 |
| 登录验证码 | 已有 testID=login-verification-code | auth.verification-code-input | 现有 ID 被 AutoTest 引用；后续可迁移统一命名，但需先更新兼容说明 |
| 登录提交 | 文案「登录 / 注册」，只有 role | auth.submit | 缺失；加入稳定用途 ID |
| 登录关闭 | 已有 accessibilityLabel「关闭登录」 | auth.close | 语义稳定；暂无必要重复加 testID |
| 创建入口 | 已有 accessibilityLabel「打开创建菜单」 | create.open | 语义稳定，可继续用 label |
| 发布 Post | 已有 accessibilityLabel「发布动态，发布到社区」 | create.post | 语义稳定，可继续用 label |
| 创建 Activity | 已有 accessibilityLabel「创建网球日记」 | create.activity | 语义稳定，可继续用 label |
| 取消创建菜单 | 已有 backdrop label「关闭创建菜单」及 header「关闭」 | create.cancel | 两个语义不同；Flow 应选唯一的关闭创建菜单，不加会造成重复匹配的相同 ID |
| 消息输入 | Chat placeholder「输入消息」，没有 ID | message.compose-input | 缺失；产品接入后加 |
| 消息发送 | 已有 label「发送消息」 | message.send | 语义稳定，可继续用 label |
| 消息重试 | 文案「重试」，没有稳定 label/testID | message.retry | 缺失；建议 ID，避免依赖动态正文行 |
| Activity 保存/取消 | action button 只有 role 与文案，没有用途 ID | activity.save / activity.cancel | 缺失；保存文本会随 busy 状态变化，应加稳定用途 ID |
| Activity 视频选择 | 按钮文案「选择视频」，只有 role | activity.video-picker | 缺失；需权限正反例时加 ID |
| Activity 上传重试 | 失败状态先显示错误；需核对有无显式 retry action | activity.upload-retry | 只在确有重试控件时加，不把重新选择伪作重试 |
| Post 发布/取消 | action button 只有 role 与「发布/取消草稿」文案 | post.submit / post.cancel | 缺失；产品确认取消动作语义后再加 |
| 个人中心登出 | settings 显示「退出登录」，未见稳定 ID | profile.logout | 缺失；产品下次有原生构建改动时补 |

所有建议 ID 只描述控件用途，不包含昵称、正文、数据库 ID 或临时文案。优先保留已有语义标签；新增 ID 只在对应页面有不稳定或不唯一定位缺口时纳入产品最小 diff。当前独立原生构建 ID 缺失，产品 testID 更新也无法用目标原生 App 做真实设备复核。
