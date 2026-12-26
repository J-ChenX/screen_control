# 配置与构建

只看交互时直接打开 [离线原型](../web/prototype/index.html)。以下开发步骤不需要设备私钥、真实剪贴板或管理员配置。配置设备前请先阅读[安全边界](../SECURITY.md)。

## 开发环境

Linux 构建使用 Git、Bash、GNU Make、GNU patch、tar、Python 3.10 以上版本、C 编译器和 rustup。Rust 版本由 [rust-toolchain.toml](../rust-toolchain.toml) 固定。Go 1.26.8、Node.js 24.20.0 也列在 [.mise.toml](../.mise.toml) 中。桥接客户端和离线原型分别声明 pnpm 11.25.0 和 10.32.1。可用 Corepack 从各项目的 `packageManager` 选择版本。

```bash
corepack enable
make setup
make test
(cd bridge/web && pnpm exec playwright install --with-deps chromium)
make verify
```

系统依赖已安装时可去掉 `--with-deps`。执行 `make setup` 会安装固定工具链组件，下载锁定依赖。构建必须保留统一差异补丁的上下文空白，检出时避免自动转换换行。

## 生成产物

```bash
cargo build --release --locked
out=$(mktemp -d)
bash deploy/build-next.sh "$out/next"
```

`deploy/build-next.sh` 要求输出目录尚不存在。它从仓库内的 `bridge/` 和 `bridge/web/` 构建，在临时目录应用补丁，不读取用户已安装的文件客户端，也不更改任何服务。只需要静态工作台时可附加 `--web-only`。Linux 或 Windows 上各自的原生代理由 Cargo 在对应平台生成。

| 产物 | 作用 |
| --- | --- |
| `target/release/screen-control-next` 或 `.exe` | 目标设备的原生桌面服务 |
| `$out/next/screen-control-next-fleet-wayland` | 启用 Next 桌面、剪贴板、传输和网络检测的 Linux 门户 |
| `$out/next/VERSION` 和 `SHA256SUMS` | 本次组装的版本、源码提交和文件摘要。原生程序另用 [版本命令](VERSIONING.md) 核对 |
| `$out/next/fleet/` | 与门户配套的工作台和文件页 |
| `$out/next/direct/{linux,windows}/` | x86-64 设备间复制进程 |
| `$out/next/probes/{linux,windows}/` | x86-64 一次性网络探针 |

`bridge/` 是构建基线。单独在该目录执行 `go build` 或 `pnpm build` 没有叠加 Next 功能。若已有匹配现场版本的外部桥接源码，[Go 组装入口](../deploy/wayland-portal/build.sh)和[文件页构建入口](../deploy/direct-files/build-client.sh)仍接受原参数，补丁或接线不匹配时应停止并检查版本。不要使用模糊套补丁或跳过身份验证来完成构建。

## 独立原生桌面

Linux 用户服务读取 `~/.config/screen-control-next/service.env`。用 [service.env.example](../deploy/service.env.example) 作为字段清单。所有 `100.64.0.x` 均为示例值，必须换成自己的登记地址。

- `SCREEN_CONTROL_NEXT_LISTEN` 必须是本机的 Tailscale IPv4 与非零端口。`SCREEN_CONTROL_NEXT_BACKEND` 按实际已登录的桌面选择 `wayland`、`wayland-auto`、`wayland-virtual-1440p` 或 `x11`。
- `SCREEN_CONTROL_NEXT_ADMIN_FILE` 指向独立随机凭据文件。Linux 模板使用 `~/.config/screen-control-next/operator`，仅当前用户可读，去掉首尾空白后至少 32 字节。每台设备使用不同凭据，不写入环境示例、命令历史或浏览器资源。
- `SCREEN_CONTROL_NEXT_TTL` 范围为 2 到 300 秒，默认 300。`SCREEN_CONTROL_NEXT_FLEET` 可选，格式为门户的 `IPv4:端口`。省略后首页保留本机概览并隐藏门户文件入口。
- Windows 使用 [安装脚本](../deploy/windows/install.ps1) 与交互桌面。请按[平台说明](../deploy/native-platforms.md)核实媒体运行时、图形会话、端口和锁屏影响。`SCREEN_CONTROL_NEXT_LAB=1` 仅用于隔离实验。

### 默认视频码率

每台被控端单独配置。可选值为 `10`、`15` 或 `20`，单位为 Mbps。未配置时使用常规档。修改后待租约空闲再重启该台原生服务。查看 `/status` 的 `defaultVideoMbps` 可确认配置，实际接收码率以动态画面下的浏览器统计为准。

- Linux 在原生服务的环境文件或用户服务覆盖配置中设置 `SCREEN_CONTROL_NEXT_DEFAULT_MBPS=20`。撤销时删除这一项。
- Windows 的启动器读取 `%LOCALAPPDATA%\ScreenControlNext\default-mbps` 文本文件，其中只写一个整数，例如 `20`。撤销时删除该文件。登录时若指定的 Tailscale 地址尚不可绑定，启动器最多等待 120 秒，期间不会改绑其他地址。

默认值由发送端在生成第一帧前应用。旧版门户即使没有码率按钮，连接已配置的新版被控端时也会使用它的默认值。手动选档只影响当前会话。

### Wayland 实体屏低延迟模式

在使用 Mutter 实体屏的发送端，可在原生服务的用户级配置中单独设置 `SCREEN_CONTROL_NEXT_LOW_DELAY=1`。默认关闭。待本机租约空闲，重新加载用户服务配置并重启 `screen-control-next.service`。移除该项并按相同步骤重启可恢复默认行为。调整只影响这台发送端新建的实体屏会话，虚拟屏、X11 和 Windows 采集沿用原流程。

该模式依赖 PipeWire 提供的单调时钟时间戳。已在 GNOME 46、PipeWire 1.0.5、GStreamer 1.24.2 的组合上测试。启用后按[低延迟验证步骤](../deploy/native-platforms.md#wayland-低延迟验证)复核浏览器播放、静止后恢复、实际码率和卡顿。目标帧率、传输尺寸和编码码率由原有策略控制。

## 私有四机门户

门户仍使用四个固定 ID。名称是代码和协议里的登记键，不能仅替换显示名称来接入任意设备。参考拓扑中 `lerrem` 同时承载门户和 SyncClipboard 网关。

| 登记键 | 原生后端 | 目标端口 | 门户页面 |
| --- | --- | --- | --- |
| `nix` | GNOME Wayland | 8445 | `/devices/nix/desktop` |
| `echova` | GNOME Wayland，自动选屏 | 18445 | `/devices/echova/main-screen.html` |
| `lerrem` | X11 | 18445 | `/devices/lerrem/desktop` |
| `jiang-chenx` | Windows DXGI | 18445 | `/devices/jiang-chenx/desktop` |

1. 以 [fleet.env.example](../deploy/fleet.env.example) 准备 `~/.config/screen-control-next/fleet.env`，权限设为 `0600`。四个地址必须唯一且属于 `100.64.0.0/10`。逐一核实地址与登记节点身份，地址格式检查无法发现两台设备地址互换。`SCREEN_CONTROL_ALLOWED_ORIGINS` 是以逗号分隔的完整来源，须与实际协议、主机及端口一致。
2. 按[服务单元](../deploy/screen-control-next-fleet.service)准备已有的 `~/.config/screen-control/` 配置。`screen-control.env` 提供 `SCREEN_CONTROL_MESH_URL`、两个 MeshCentral 账号及 `SCREEN_CONTROL_MESH_PASSWORD_FILE` 和 `SCREEN_CONTROL_MESH_FILE_PASSWORD_FILE`。`tailscale.env` 使用 `SCREEN_CONTROL_DEVICE_NODES` 登记逗号分隔的 `设备ID=稳定节点ID`。`files.env` 使用 `SCREEN_CONTROL_FILE_SSH_TARGETS` 提供 `设备ID=普通用户@SSH别名`。保留现场的 `storage.env` 与收藏目录。
3. 门户通过 systemd `LoadCredential` 读取四台设备的独立凭据。`~/.config/screen-control-next/` 下分别为 `nix-operator`、`echova-operator`、`operator` 和 `jiang-chenx-operator`。受限凭据目录由 systemd 提供。轮换凭据须同步对应目标和门户。
4. 文件浏览依赖已部署的普通用户文件进程和严格的 SSH 主机密钥验证。跨机传输还需要直传进程、rclone、私有 `peers.conf` 及目标 SFTP 权限。剪贴板管理需要独立 SyncClipboard 服务和匹配账号，回环服务为 `127.0.0.1:5033`，网关使用门户的私网地址和 5055 端口。详见[使用指南](USAGE.md)。
5. 可选的 `network.env` 中用 `SCREEN_CONTROL_NETWORK_SSH_TARGETS` 指定直接 SSH 目标。`SCREEN_CONTROL_NETWORK_PROBE_VIA` 留空。自动恢复使用另一份私有登记、管理员安装的 `recovery.py`、独立救援通道和本机回滚。构建过程不会安装或启用定时器。
6. 仅在已配置独立维护跳板、安装 Windows 工作器并获准自动重启服务后，按 [Windows 隧道恢复部署说明](../deploy/network/windows-recovery.md) 在协调者的 `network.env` 配置 `SCREEN_CONTROL_NEXT_WINDOWS_RECOVERY`。默认关闭，可先用 `observe` 验证，再设为 `restart`。

此部署模板只开放私有入口。常规浏览器回归使用模拟接口，不能据此推断真实设备在线或传输成功。发布和回退见[升级指南](UPGRADE.md)。
