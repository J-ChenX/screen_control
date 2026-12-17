# 桥接构建基线

此目录保留[升级前提交](https://github.com/J-ChenX/screen_control/tree/37026c5c377acd2162fddc65584986e19d242f38)中的 Go 门户、普通用户文件进程、网络探针及 React 客户端。为适配 Next，基线补齐了加密通道验证、直接 SSH 约束与文件页返回逻辑。依赖由本目录的 Go 和 pnpm 锁文件管理。

从仓库根目录运行 `bash deploy/build-next.sh <新的输出目录>`。该脚本在独立目录编译文件页、组装静态资源，并使用 Go overlay 连接原生桌面、剪贴板、直传和网络检测。单独构建基线不会启用这些扩展。

- 修改 Go 基线后执行 `make test-go`，同时验证[叠加构建](../deploy/wayland-portal/build.sh)和[网络补丁](../deploy/network/probe.patch)。
- 修改 React 客户端后执行 `make test-browser`，确认[文件补丁](../deploy/direct-files/web.patch)可精确应用。
- 平台媒体服务由根目录 Rust 工程负责。旧版完整源码、网关部署方式和历史测试范围见[升级说明](../docs/UPGRADE.md)。
