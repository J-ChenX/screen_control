# 三平台视频轨

[配置与构建](../docs/CONFIGURATION.md) · [升级和回退](../docs/UPGRADE.md)

以下设备 ID 对应参考环境。新检出使用 `bridge/` 和 `deploy/build-next.sh`，旧部署里已有的 `bridge-source` 仅用于匹配相同版本的外部源码。不要把历史部署状态当成本次安装结果。

同一 Rust HTTP 服务负责操作员凭据、独占租约、到期撤销和输入校验。默认采集主屏。多屏设备每次点击控屏顶栏的「切换屏幕」可切到下一块显示器，目标端在同一租约中重新建立视频和输入映射。浏览器只接收 VP8 视频轨，使用目标端 Tailscale 地址进行协商。文件操作由四机门户原有文件服务处理。

各端在 VP8 编码前将画面限制在 2560 × 1440 以内。任一边超限时等比缩小，不裁剪、不放大，也不改变被控端显示设置。更新此策略时重编受影响平台的原生服务。验收时核对本机显示设置、浏览器视频元素宽高及 WebRTC 入站统计，切屏后分别复查。

Linux 的 Wayland 和 X11 工作者由 Rust 嵌入[共享视频管线](../media/linux_video.py)。GStreamer 根据实际采集帧协商输出尺寸，使用 Lanczos 缩放。支持 `videoconvertscale` 时合并缩放和颜色转换。旧版本依次使用 `videoscale` 和 `videoconvert`。Wayland 在缩放前协商方形像素，仅虚拟屏指定源尺寸。Mutter、EIS 和 X11 的坐标映射继续使用原桌面区域。

Windows 的 DXGI 采集、布局校验和指针映射使用所选显示器的物理坐标。每次选屏时，工作器重新计算视频尺寸。缩放结果取最近的偶数像素。PyAV 在转换为 YUV420P 时一并完成缩放。

## 码率控制

Rust 在 SDP 应答的 `videoRatesMbps` 中列出支持的高码率档。画质指令仍通过带租约和屏幕流标识的输入接口发送。省略 `mbps` 时沿用常规或流畅策略，指定值必须是 10、15 或 20，不能同时开启流畅模式。查看器以连续丢包或 RTT 升高作为回退依据，有持续数据且链路恢复后才逐档上调。`automatic` 标记的画质命令不延长租约。

Windows 使用独立的单视频轨 aiortc 1.17.0 进程，VP8 负载不超过 1170 字节，预留 512 个包用于重传。新版查看器在 offer 中声明 `adaptiveVideo`，发送端根据 RTCP 接收报告中的丢包、抖动和 RTT 调整目标。在此模式下不协商 REMB，避免两套估计器重复调整编码器。连续缺失新报告时回退，收到健康的活跃流报告后再逐步恢复。旧查看器沿用 REMB。升级 aiortc 时要复查编码器限额、RTP 历史缓冲和 VP8/RTX 协商。

Linux 常规档使用 VBR，实际桌面目标为 3.5 Mbps。流畅档保持原有减半策略。手选高码率时用 CBR 和 600 毫秒的 libvpx 码率控制窗口，退出高码率档恢复编码器原有缓冲参数。该窗口只影响编码器分配比特的方式。测量画面延迟应另看接收抖动缓存、解码和呈现时间。

部署可以按设备指定[默认视频码率](../docs/CONFIGURATION.md#默认视频码率)。服务端在应答中返回 `defaultVideoMbps`，并将其传入工作器。已指定默认档的 Windows 服务也为旧查看器使用接收报告控制码率。关闭旧查看器的流畅模式时恢复服务端默认档。Windows 逐级恢复时会合并小于或等于 10% 的最后一步，避免 aiortc 因变化太小而保留旧编码码率。

## Wayland 低延迟验证

[低延迟模式](../docs/CONFIGURATION.md#wayland-实体屏低延迟模式)在 WebRTC 完成本地应答设置后才启动采集。Mutter 已按桌面更新驱动 PipeWire。采集管线直接使用单调时钟时间戳，避免把首帧的等待时间加到每一帧。静止画面仍每 250 ms 重发最近一帧。

查看器的 VP8 视频段支持 [WebRTC 播放延迟扩展](https://webrtc.googlesource.com/src/+/refs/heads/main/docs/native-code/rtp-hdrext/playout-delay/README.md) 时，发送端在应答中使用对方提供的编号，提示接收端尽快播放。扩展不可用或编号有歧义时，保留浏览器默认缓冲。减少缓冲可能让网络抖动更明显。

在获准操作的两端使用同一段持续滚动画面，固定分辨率、帧率策略和码率档位。至少重连一次，观察静止后恢复、每五秒视频载荷、实际解码帧率、丢包、重传和冻结。只保存时间与计数。逐帧分析时用 RTP 时间戳配对，区分程序绘制、系统采集、编码、收齐和预计显示。跨机结果需注明对时误差，浏览器的预计显示时间不包含实测面板扫描。

## 会话与媒体工作器

Linux Wayland 会话使用 Mutter、PipeWire 和 EIS。Linux X11 和 Windows 普通用户桌面由各自的媒体子进程采集并处理该租约的键鼠事件。新工作器以 UTF-8 换行 JSON 交换数据。X11 和 Windows 首行请求包含 SDP offer 和可选的显示器标识，首行响应包含 SDP answer、可用屏幕列表及当前屏幕。Wayland 的屏幕选择和列表由 Rust 处理。此后每个输入请求对应一个布尔成功回执。撤销或到期关闭输入管道，工作器释放按键和媒体；超时由父进程终止。Wayland 输入使用独立的 EIS 会话。

原生入口在 nix 使用 8445，在另三台目标使用 18445。lerrem 的四机门户继续占用 8445。每台主机使用独立操作凭据。发布验收以四个登记源各自的浏览器为依据：选择另三台设备，验证真实解码帧增长、媒体候选对的目标地址、授权输入及撤销结果。四个设备的桌面入口均使用原生控屏客户端。

Windows 浏览器可以用 mDNS 名称隐藏本机的 ICE 地址。Jammy 上的 X11 工作者从 Rust 获取本次已授权 offer 的 TCP 对端地址，在浏览器发出 STUN 检查后用这个地址尝试该浏览器公布的 UDP 端口。随后仍须完成 ICE 与 DTLS 协商。

## 已连接但首帧慢或画面停住

Linux 发送端在生成 SDP 应答前为本次媒体流选定 SSRC，写入 VP8 分包器和 RTP 媒体参数。高分辨率的第一帧可能晚于协商完成。若浏览器的解码帧数持续增加但视频元素宽高一直为零，检查入站视频的 SSRC 是否对应应答中公布的主视频轨。

Linux 的 X11 和 Wayland 发送端都把 VP8 RTP 包限制为 1200 字节，给 1280 字节隧道内的 IP、UDP、SRTP 和重传头留出余量。两端都在生成 SDP 应答前启用 NACK 和 RTX，让支持重传的浏览器能请求补包。Wayland 在桌面静止时通过 PipeWire 每 250 毫秒尝试重发最近的缓冲区，让编码器有机会响应关键帧请求。补帧不算用户操作，不延长租约。

排查时分别记录页面打开、WebRTC 连接成功、首帧显示的时间。查看浏览器视频入站统计，比较数秒内的收包、丢包、重传收包和解码帧增量。若收包持续增加、解码停住且多次请求重传，先检查应答里 VP8 的 NACK 反馈及对应的 RTX 负载类型。静止桌面的刷新率不能代表运动画面的帧率。修改媒体脚本后要重编并更新目标机的原生服务。

## nix 的一键门户入口

在四机工作台点击 nix 的「打开桌面」，浏览器在同一门户地址加载 Wayland 控屏页。门户沿用已有的来源检查和 Tailscale 登记身份验证，在服务端向 nix 申请独占租约，并校验后续请求的来源设备和临时会话凭据。浏览器通过门户交换信令和输入，VP8 媒体由 nix 直接送达浏览器。单独打开书签时点击「连接桌面」即可开始。

lerrem 的 8445 服务使用专用二进制。用与现网门户匹配的 Go 源码和工具链，运行 `deploy/wayland-portal/build.sh <门户源码目录> ~/.local/libexec/screen-control-next-fleet-wayland` 构建。当前匹配的源码在 lerrem 的 `~/.local/share/screen-control-next/bridge-source`，Go 版本为 1.26.8。服务单元通过 systemd 的 `LoadCredential` 从 `~/.config/screen-control-next/nix-operator` 加载 nix 操作凭据。lerrem 使用本机 operator，Windows 使用同目录的 jiang-chenx-operator。各文件限当前用户读取，轮换目标凭据时需同步更新并重启 8445 服务。前端继续用 `deploy/build-fleet.sh` 打包。

nix 和 echova 使用 GNOME Shell 扩展 [Allow Locked Remote Desktop](https://extensions.gnome.org/extension/4338/allow-locked-remote-desktop/)，并在用户服务中设置 `SCREEN_CONTROL_NEXT_SHARE_LOCK_SCREEN=1`。控屏租约共享目标设备当前显示的 GNOME 桌面，锁屏验证由该桌面的系统密码框处理。远程解锁会同时解锁实体屏。该功能适用于已登录的图形会话。首次从本地扩展包安装后，如果当前 GNOME Shell 尚未识别扩展，保存工作并注销、重新登录，再用 `gnome-extensions info allowlockedremotedesktop@kamens.us` 核对启用状态。

## 安装与更新

在 lerrem 的项目根运行 `cargo build --release --locked` 和 `cargo build --release --locked --target x86_64-pc-windows-gnu`。Windows 交叉构建使用 MinGW-w64。

按改动选择构建目标，先在独立目录验证产物。

- 原生桌面由 [main.rs](../src/main.rs) 嵌入首页、共享视图、样式、客户端脚本与标志，[session.rs](../src/session.rs) 嵌入平台媒体脚本。修改这些输入需重编受影响的目标二进制。
- 门户由 [build-fleet.sh](build-fleet.sh) 组装，读取共享视图、工作台样式与脚本及 [web/fleet](../web/fleet/)。修改共享资源时，两条构建路径分别验证。仅改 [离线原型](../web/prototype/) 不会更新这两类产物。
- 门户目录中的文件页面还取决于匹配的桥接客户端以及可选的文件客户端覆盖。验证双栏复制前确认实际装入的版本，构建成功不能证明端侧传输可用。

- **echova** 在已登录的 GNOME Wayland 会话中自动选屏。在目标用户的 `~/.config/screen-control-next/service.env` 设置 `SCREEN_CONTROL_NEXT_BACKEND=wayland-auto`。每次连接时优先采集已启用的实体主屏。如果主屏是虚拟屏，则选择已启用的实体屏。未连接实体屏时才创建 2560 × 1440 虚拟屏，结束会话时释放。
- **lerrem（X11）** 使用目标机的普通桌面用户安装。在 Ubuntu 22.04 x86_64 GNOME X11 上先执行 `bash deploy/x11/media-runtime.sh`，再执行 `bash deploy/x11/install-service.sh <Linux二进制> <本机Tailscale地址> <门户的Tailscale地址>:8445`。桌面的 DISPLAY、XAUTHORITY 和用户 D-Bus 来自图形会话。安装器首次生成目标机操作凭据。lerrem 用户服务通过 `SCREEN_CONTROL_NEXT_SHARE_LOCK_SCREEN=1` 共享本机前台 X11 会话的系统锁屏。已授权的操作者在该界面输入系统密码，解锁后继续使用原桌面。
- **nix** 使用同一 Linux 二进制，沿用已部署的 Wayland 媒体运行时和 service.env。更新前通过 `/status` 核实租约空闲，保留旧二进制，再原子替换用户的 `~/.local/libexec/screen-control-next`，更新用户服务单元并重启。Linux 上用 `systemctl --user status screen-control-next` 查看运行状态。
- **Windows** 使用目标用户的 PowerShell 执行 `.\deploy\windows\install.ps1 -Binary <exe路径> -TailnetIP <本机的Tailscale地址> -Fleet <门户的Tailscale地址>:8445`。需要 Python 3.12 和该用户已登录的交互桌面。任务计划程序以普通权限运行 `ScreenControlNext-Desktop`，凭据存于用户私有目录，运行日志为 `%LOCALAPPDATA%\ScreenControlNext\agent.log`。
- **门户** 在 lerrem 用 `deploy/build-fleet.sh <现有桥接门户目录> <新的发布目录>` 打包，核对新目录中四个设备的桌面和文件页面。记录 `~/.local/share/screen-control-next/fleet` 原来的链接目标，再原子切换链接。回退时将此链接切回上一版本。既有兼容客户端仍可在该门户的 `/devices/<设备ID>/desktop` 打开。
