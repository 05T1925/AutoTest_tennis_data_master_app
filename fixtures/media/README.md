# 合成移动端测试媒体

| 文件 | 属性 | 来源 | SHA-256 |
| --- | --- | --- | --- |
| synthetic-tennis-court.png | 320×240 PNG | 由 generate_sample.swift 用 CoreGraphics 绘制，无外部图片/商标/人物 | fb4c362bd18f6da169d30cb6224598e5bb694835398ab25c5c2cf3300e1abe99 |
| synthetic-tennis-rally.mp4 | 320×240、H.264、12 fps、2 秒、无音轨，7485 bytes | 由同一 Swift 程序通过 AVFoundation 逐帧编码，无外部视频/音频 | 3e5ac924ab99097e3c95c253064e528e0abbd468c9929e8049d74e5c966b73c2 |

资产由项目生成，可供本项目内部软件测试使用；没有从图库、真实用户、公司产品或第三方素材库复制内容。文件 SHA-256 在 manifest.sha256。verify_sample.swift 用 AVAssetReader 逐帧解码，要求恰好读出 24 帧；PNG 用 sips 回读尺寸。文件很小，播放器和上传 flow 可直接复用。运行器不自动复制到用户相册、不授予相册权限，也不从本地个人媒体目录选择资产。

在 macOS 上可重新生成尚不存在的文件：

    xcrun swiftc fixtures/media/generate_sample.swift -o /private/tmp/tennis-media-generator
    /private/tmp/tennis-media-generator fixtures/media
    xcrun swiftc fixtures/media/verify_sample.swift -o /private/tmp/tennis-media-verifier
    /private/tmp/tennis-media-verifier fixtures/media/synthetic-tennis-rally.mp4
    cd fixtures/media && shasum -a 256 -c manifest.sha256

MP4 encoder 可能写入平台相关容器元数据；若 SHA-256 不同，先比较解码规格并经评审更新 manifest.sha256，不能静默覆盖固定 fixture。
