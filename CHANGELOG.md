# 变更记录

本文件从仓库可追溯提交整理面向使用者的变化。项目尚未建立稳定发布系列；以下按日期和提交记录，不虚构版本号，不代替实机部署记录或正式验收。第三方组件与各设备运行状态仍以对应工件清单为准。

## 未发布 · Next

- 桌面通道采用 Rust 独占租约、WebRTC VP8、平台采集与输入后端，支持原始分辨率、流畅模式和切屏暂停输入。
- 工作台复用已登记身份，加入剪贴板历史、双栏文件恢复、端侧 SFTP 复制和双向网络检测。
- 保留构建所需的 `bridge/` 源码。根目录 Rust 工程和 `deploy/build-next.sh` 取代旧版套件构建入口。[升级步骤和回退](docs/UPGRADE.md)说明了设备配置、服务与构建路径的变化。
- 移除内置设备地址，改用私有配置。历史实测文件、诊断输出、凭据和构建产物不进入版本库。
- 更新前端锁文件、CI 和依赖目录，加入公开内容检查、隔离调度与组装页面回归。

## 升级前的仓库维护

- CI 与 CodeQL 合并为单一入口，Linux runner 统一 Ubuntu 22.04；PR 按变更范围检查，文档只运行轻量检查，主分支保留完整回归与下一 Go 兼容版本。

- 整理项目首页，将完整使用步骤集中到 `docs/USAGE.md`，补齐文档导航和实现边界路线图。
- 增加贡献、安全、支持、行为准则及 Issue / PR 模板和代码所有者入口。
- 增加 Dependabot 更新提议，完善 CI 初始化、安全限制和跨平台测试适配。

## 2026-10-07

- 控屏支持沉浸式全屏、触屏缩放和平移，并保留工具栏展开、适应尺寸与退出入口。
- 追溯：[ae4b76c](https://github.com/J-ChenX/screen_control/commit/ae4b76c63623a4e126db34776fc111586c034f57)。

## 2026-09-29

- 优化 Rust 分片分配与消息结束后的缓冲回收，修复 Linux 采集暂停。
- 整理 Rust 独立候选、浏览器回归与测试入口，优化远控及文件传输内存，修复剪贴板同步。
- 追溯：`96c642d`、`e61fa53`；范围与限制见 [Rust 实机记录](https://github.com/J-ChenX/screen_control/tree/37026c5c377acd2162fddc65584986e19d242f38/docs/performance/RUST_RUNTIME_20260929.md)及 [Ubuntu 更新记录](https://github.com/J-ChenX/screen_control/tree/37026c5c377acd2162fddc65584986e19d242f38/docs/performance/UBUNTU_RUST_RUNTIME_20260929.md)。

更早变化见 [Git 历史](https://github.com/J-ChenX/screen_control/commits/main/) 与对应 [性能记录](https://github.com/J-ChenX/screen_control/tree/37026c5c377acd2162fddc65584986e19d242f38/docs/performance/)。
