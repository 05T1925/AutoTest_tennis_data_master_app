# 产品构建身份交接清单

独立原生 App 测试要求先核验构建。单端 Expo Go 实验另行核验宿主、Metro 项目、API origin 和实际 bundle，验收范围见 [iOS 记录](IOS_VALIDATION.md)。AutoTest 不从仓库名、竞赛分支、快手主站或 Expo Go 宿主推测产品 application ID。

## 当前收据

在 AutoTest 根目录执行：

    export APP_REPO=/absolute/path/to/tennis_data_master_app
    export IOS_NETWORK_CONFIG=/absolute/path/to/private/ios-network.json
    export ANDROID_NETWORK_CONFIG=/absolute/path/to/private/android-network.json

    python scripts/build_manifest.py check \
      --app-repo "$APP_REPO" --platform ios \
      --network-config "$IOS_NETWORK_CONFIG" \
      --output artifacts/builds/ios-handoff.json

    python scripts/build_manifest.py check \
      --app-repo "$APP_REPO" --platform android \
      --network-config "$ANDROID_NETWORK_CONFIG" \
      --output artifacts/builds/android-handoff.json

早期交接基于 `b6b157f`。任务 C 的产品版本为 `206b5e9609143fb49fcc2b9ab71b206c05ce1907`，SDK 为 54.0.0，版本为 1.0.0。当前配置没有可信 ios.bundleIdentifier 或 android.package，也没有产品 .app / debug APK，因此两个清单都应保持 status: blocked。输出只能放在 Git 忽略的私有 artifacts 目录。

## 产品方需要提供

### iOS

- 从产品现有配置或已签名的内部 debug 构建确认 ios.bundleIdentifier。
- 提供与该 ID 一致的 iOS Simulator .app；Info.plist 需要包含 CFBundleIdentifier、CFBundleShortVersionString、CFBundleVersion 和 CFBundleSupportedPlatforms: iPhoneSimulator。
- .app 必须包含 main.jsbundle，并注明构建来源、产品 commit、Xcode/SDK、Simulator runtime 和 API origin。
- 提供两个同 runtime 的专用 Simulator UDID，均为 Booted，设备数据彼此隔离。

### Android

- 从产品现有配置或已核验 debug APK 确认 android.package。
- 提供与该 ID 一致的 debug APK、签名/来源、versionName、versionCode 和 SHA-256。
- 用户在交互终端审阅并决定 Android system image license 后，创建两个专用 AVD，并提供两个真实 adb serial。
- 记录 API origin 为 Android 模拟器专用的 http://10.0.2.2:<port>，后端仍只监听 127.0.0.1。

## 生成可信 manifest

拿到真实 artifact 后，将 `BUILD_SOURCE` 设为可追溯至该构建的来源标签，按平台执行对应命令。

    python scripts/build_manifest.py create \
      --app-repo "$APP_REPO" --platform ios \
      --network-config "$IOS_NETWORK_CONFIG" \
      --artifact "$IOS_SIMULATOR_APP" \
      --runtime 'iOS 27.0' \
      --source "$BUILD_SOURCE" \
      --output artifacts/builds/ios-build-manifest.json

    python scripts/build_manifest.py create \
      --app-repo "$APP_REPO" --platform android \
      --network-config "$ANDROID_NETWORK_CONFIG" \
      --artifact "$ANDROID_DEBUG_APK" \
      --runtime 'Android API 36' \
      --source "$BUILD_SOURCE" \
      --output artifacts/builds/android-build-manifest.json

ready_for_device 必须为 true，并且两台设备的 runner manifest 必须引用同一个 artifact_sha256、产品 commit、app ID、版本、构建号、runtime 和 API origin。任何字段不一致都在设备控制前失败。
