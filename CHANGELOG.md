# 变更记录

从 Next 0.2.0 起按[版本规范](docs/VERSIONING.md)记录。版本标题是构建目标，正式发布以对应的 Git 标签为准。现场部署请在工作台查询。

## 未发布

## 0.2.0

- 增加常规、10、15、20 Mbps 视频档位和每台设备的默认值。链路拥塞时逐档降低码率，稳定后恢复。自动调整不延长空闲租约。
- 顶栏展示实时码率、丢包、重传、往返与解码耗时。全屏时可收起和展开顶栏，保留退出和多屏切换入口。
- Wayland 实体屏可选低延迟模式，Linux 支持动态切换码率策略。Windows 优化 VP8 重传与接收报告反馈，登录时等待指定地址可用，增加独立的 Chrome 直连入口。
- 在设备工作台查看四台原生服务、门户和页面的构建版本。加入命令行查询、版本递增和标签校验，旧端未报告版本时明确标注。

## Next 早期提交（未打标签）

- `cf0cf11` 将三类桌面视频限制在 2560 × 1440 以内，补充持续丢包、部分超时和 Windows 隧道恢复保护。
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
