<p align="center">
  <img src="web/logo.svg" width="80" height="80" alt="Screen Control 标志" />
</p>

# Screen Control

[![CI](https://github.com/J-ChenX/screen_control/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/J-ChenX/screen_control/actions/workflows/ci.yml)
[![MIT](https://img.shields.io/badge/license-MIT-08705C.svg)](LICENSE)

在浏览器里连接自己的电脑，控制已登录的桌面、在设备间复制文件、查看剪贴板同步状态。

**Next 是 Screen Control 在同一仓库中的新一代实现。** 原生桌面由 Rust 管理独占租约和输入，画面通过 WebRTC 传输。Go 门户沿用登记设备身份，双栏文件页和兼容桌面复用原有桥接组件。旧版用户请先阅读[升级和回退说明](docs/UPGRADE.md)。

[使用指南](docs/USAGE.md) · [配置与构建](docs/CONFIGURATION.md) · [文档导航](docs/README.md) · [版本管理](docs/VERSIONING.md) · [变更记录](CHANGELOG.md) · [参与贡献](CONTRIBUTING.md) · [安全政策](SECURITY.md)

## 选择入口

| 想做的事 | 从这里开始 | 前置条件 |
| --- | --- | --- |
| 核对设备版本 | 工作台「登记设备」→「查看版本」，或在设备上用 `--version` 查看安装文件 | [版本、指纹与升级步骤](docs/VERSIONING.md) |
| 体验页面和交互 | 下载后打开 [web/prototype/index.html](web/prototype/index.html) | 浏览器，内置样例数据 |
| 验证代码 | 执行下方开发检查 | Linux、固定工具链、锁定依赖 |
| 在虚拟桌面验证视频和键鼠 | [隔离实验](docs/USAGE.md#运行第一个-rust-原型) | Docker 和 Chromium Headless Shell |
| 连接自己的电脑 | [原生桌面](deploy/native-platforms.md)与[四机工作台](docs/USAGE.md#四台实机工作台) | 已授权的私有网络、已登录桌面及私有配置 |

门户针对四个固定设备 ID。独立原生服务可以不配置门户。部署需要自行配置 Tailscale 身份、操作凭据和平台媒体运行时。请勿将原生服务或私有门户暴露到公网。

## 开发检查

克隆后在 Linux 仓库根目录执行。准备 Git、GNU Make、Bash、GNU patch、Python 3、C 编译器、rustup、Go 1.26.8、Node.js 24.20.0 与支持项目固定版本的 pnpm。版本和安装步骤见[开发环境](docs/CONFIGURATION.md#开发环境)。

```bash
git clone https://github.com/J-ChenX/screen_control.git
cd screen_control
make setup
make test
(cd bridge/web && pnpm exec playwright install --with-deps chromium)
make verify
```

`make test` 检查公开文件、文档、脚本、Rust 和隔离调度逻辑。`make verify` 还构建 Go 门户、Linux 和 Windows 文件端与探针，在组装后的页面运行浏览器测试。两者都不操作已登记设备。安装 Chromium 的 `--with-deps` 选项可能需要系统包安装权限。

## 实现和边界

- **桌面**支持 GNOME Wayland、Linux X11 和 Windows DXGI。各端发送的视频最大为 2560 × 1440，超出时等比缩小，较小画面保持原尺寸。本机显示设置不变。可[选择视频码率并查看丢包和延迟](docs/USAGE.md#视频码率与链路统计)。切屏期间暂停输入。结束或过期后，旧租约不能继续发送输入。
- **文件**由普通用户进程读写。设备间复制通过 SFTP 传输，目标端校验完成后才报告成功。同名文件须确认覆盖，同名目录拒绝合并。
- **剪贴板**复用独立的 SyncClipboard 服务。浏览器按需访问授权内容。请勿上传真实历史、剪贴板或屏幕数据。
- **网络**可展示双向探测结果。自动恢复另需管理员安装的守护模块和独立救援通道，默认开发检查不启动恢复任务。

| 路径 | 用途 |
| --- | --- |
| [src/](src/) · [media/](media/) | Rust 会话、输入和平台媒体进程 |
| [web/](web/) | 原生服务嵌入页面、工作台和离线原型 |
| [bridge/](bridge/) | 门户、文件服务、兼容桌面和文件客户端的构建基线 |
| [deploy/](deploy/) | Next 桥接扩展、组装工具和分平台部署模板 |
| [tests/](tests/) · [lab/](lab/) | 隔离回归、浏览器测试和虚拟桌面实验 |

## 历史与许可

[升级前源码和文档](https://github.com/J-ChenX/screen_control/tree/37026c5c377acd2162fddc65584986e19d242f38)保留在原有提交历史中。Next 采用 [0.x 开发期版本规则](docs/VERSIONING.md#版本号规则)，历史实测的适用日期与环境见[使用指南](docs/USAGE.md)。

代码沿用 [MIT 许可证](LICENSE)。离线原型壁纸按 [CC BY-SA 4.0 署名与许可](web/prototype/assets/CREDITS.txt)单独提供。
