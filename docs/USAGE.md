# Screen Control Next 使用指南

[项目首页](../README.md) · [配置说明](CONFIGURATION.md) · [从旧版升级](UPGRADE.md) · [四机工作台](#四台实机工作台) · [隔离实验](#运行第一个-rust-原型) · [离线原型](#前端交互原型与旧版对照)

> 以下使用四个固定设备 ID 说明参考部署。地址、凭据和原始观测文件均留在部署环境。文中有日期的实测只描述当时的环境，不代表当前提交已在四台设备上验收。

四台登记电脑通过浏览器控制另一台已登录的桌面。目标上的 Rust 服务验证操作凭据、分配独占租约；默认以显示源的原始分辨率传输。打开「流畅模式」会降低 VP8 目标码率，保留原始分辨率和采集帧率，关闭后恢复常规码率策略。「适应」完整显示桌面，「原始」切换到 100%，一个远端桌面像素对应一个本地屏幕像素。多屏设备连接后，点击顶栏的「切换屏幕」即可查看下一块显示器，最后一块会切回第一块。切换期间暂停键鼠输入，新画面就绪后即可继续操作。数字小键盘跟随本地的数字或导航状态。原生控屏的画面通过 WebRTC VP8 视频轨直传，键鼠事件由同一租约授权。

## 四台实机工作台

在已登记的 Tailscale 设备上打开配置好的四机工作台 `http://<门户地址>:8445/`，点击另一台在线电脑的「打开桌面」，门户会使用当前登记设备身份直接连接桌面。选择 nix 会连接笔记本当前已登录的 GNOME Wayland 桌面，通过 WebRTC 接收画面。也可使用下表的原生 WebRTC 入口，输入**目标机**的操作凭据；新版原生控屏连续五分钟无操作后自动结束，操作会重新计时，可随时点击「结束控屏」。每台机器的凭据独立保存，Linux 位于目标用户的 `~/.config/screen-control-next/operator`，Windows 位于目标用户的 `%LOCALAPPDATA%\ScreenControlNext\private\operator`。

| 目标设备 | 桌面后端 | 原生入口 |
| --- | --- | --- |
| echova | GNOME Wayland / 实体屏优先，无屏时使用 2560 × 1440 虚拟屏 | `http://<目标地址>:18445/desktop` |
| Jiang_ChenX | Windows / DXGI | `http://<目标地址>:18445/desktop` |
| lerrem | GNOME X11 / XTest | `http://<目标地址>:18445/desktop` |
| nix | GNOME Wayland / Mutter / EIS | `http://<目标地址>:8445/desktop` |

以下实测记录仅适用于标注日期、平台与测试条件。当前设备状态需另行核实。

2026-12-02 从四机工作台实测，Chromium 解码 nix 主屏为 2880 × 1800，Windows 主屏为 3840 × 2160。两条连接的视频元素宽高与 WebRTC 入站统计一致。

2026-12-01 从四台机器各自的 Chrome 打开工作台，全部 12 个方向均收到持续解码的 VP8 视频。每条连接都选中了目标机的 Tailscale IPv4 和 UDP host 候选。未带凭据开租约返回 401，已授权的释放按键请求返回 204。结束后，使用旧凭据发送输入返回 403。随后分别从四台机器运行 Tailscale ping，12 个方向均观测到直接端点响应。逐向地址和解码统计仅保留在本地。

当时另用临时测试窗口核对了实际输入。以下按测试时的桌面后端记录，设备现用后端见上表。nix 收到左键和 Shift+K，两台 X11 收到左右键、拖动、双轴滚轮和组合键，Windows 收到左键及物理 K 键的输入法事件。

工作台每五秒读取登记代理的在线状态。原生控屏页另行显示目标租约的占用状态，nix 和 echova 锁定时可连接设备自身的 GNOME 锁屏界面，按回车并解锁后继续使用原桌面。工作台的「文件」按钮和原有 `/devices/<设备ID>/desktop` 兼容地址继续可用。部署、服务检查和回退见 [三平台部署说明](../deploy/native-platforms.md)。

门户服务见 [screen-control-next-fleet.service](../deploy/screen-control-next-fleet.service)。按[配置说明](CONFIGURATION.md)提供私有参数。Next 保留 MeshCentral 的登记清单、在线状态、兼容入口与普通用户文件服务。门户不采集 CPU、内存或显卡指标。新旧服务相互独立，检出源码不会切换部署。

### 剪贴板管理

从工作台顶栏打开「剪贴板」页面（`/clipboard.html`）。同步历史表按最近使用时间排列，当前内容标在第一行。可以筛选文本、图片、文件和收藏，搜索表中的文本或文件名。点内容或缩略图可打开预览。

点击行内或预览中的「复制」，SyncClipboard 会重新发布该记录并更新最近使用时间。原记录移到顶部，重复复制不会增加条数。浏览器也会尝试直接复制完整文本。图片、文件和文件组由已开启接收的 SyncClipboard 客户端写入系统剪贴板。点击「删除」并确认会从共享历史移除该条记录，删除会同步到其他客户端，不会清空系统剪贴板。操作时会核对记录版本，若记录已变化，请核对后重新操作。

页面可见时每两秒检查当前内容，变化时更新历史，另每 30 秒重新核对历史。点击「隐藏内容」清空表格与预览并暂停读取，点「显示内容」恢复。切到后台也会清空内容，返回时自动恢复未隐藏的表格。重新打开页面时默认显示，分享屏幕前请注意隐私。关闭页面不影响 SyncClipboard 自身的同步。

仅四台登记电脑通过来源和身份校验后可查看内容。门户通过 lerrem 回环 5033 查询 SyncClipboard 的当前记录和有效历史。历史接口用表单逐页读取，跳过已删除记录，按类型和内容标识去重并核对有效总数。表内文本最多展示前 4096 个字符用于搜索，详情可读取关联文本或图片，关联数据上限 12 MiB。图片按需加载，支持 PNG、JPEG、GIF、WebP。文件仅展示名称。页面不提供任意文件和历史路径访问。

每 30 秒检查客户端进程、TCP 连接及同步配置，可点「重新检查」。八秒内共用检查结果。检查复用登记的普通用户网络探针 SSH 目标，lerrem 在本机运行，Linux 需 Python 3、pgrep 和 ss，Windows 使用 PowerShell。「已连代理」表示 Linux 客户端的连接与其配置的本地 HTTP 代理端口匹配。连接状态和服务端历史都不能证明每台系统剪贴板已经收到某条内容。保留独立启用的 syncclipboard.service、各桌面客户端和 Tailscale 5055 至回环 5033 的转发。

页面与接口需一起发布。使用 [完整构建脚本](../deploy/build-next.sh) 在新目录构建，运行 `make test-browser` 检查合成数据、隐藏、窄屏及返回导航。实机验收避免把响应正文、历史或私有配置写入报告。

### 设备间文件复制

双栏文件页会分别记住本次打开期间最后一次完整读出的目录。已连接的面板意外断开后，设备在线且两侧空闲时，页面会自动重连并重新读取该目录。第一次重试等待 1 秒，连续失败时逐步延长到 30 秒，也可点「立即重连」。切换设备或离开页面会取消旧面板的重试，路径不写入浏览器存储。

设备间复制进行时，页面等任务结束后再重连。若浏览器上传、下载、压缩或覆盖确认被中断，请手动重连并检查结果。自动重连只读取目录，不重复发送文件或执行写入操作。

在双栏文件页选中一个或多个项目，打开另一栏的接收目录，点击“发送到”。普通用户文件进程负责读取目录。跨设备复制时，源设备运行 rclone，通过 SFTP 写入接收端的私有暂存目录。源端边读边计算 SHA-256，目标端从磁盘重新计算，核对长度和摘要后发布文件。文件夹使用原文件进程的归档和还原规则。已有同名文件需要确认覆盖，同名文件夹需改名。页面可查看进度或取消任务，关闭标签页后已受理的复制仍由设备和门户后台完成。浏览器手动上传、下载及预览继续使用对应面板的文件会话。

门户通过登记的普通用户 SSH 账号下发任务，只接收路径、进度和校验回执。两端通过 Tailscale 地址建立 SFTP 连接，底层路径由 Tailscale 协商。两侧目录可打开只代表各自与门户的文件会话就绪，跨设备复制还需要源设备可以认证到目标设备的 SFTP 服务。验收时用临时文件对比两端长度和 SHA-256，并确认流量确实在端侧传输。

优先按[配置说明](CONFIGURATION.md)从 `bridge/` 组装文件页。已有外部桥接源码的部署可继续调用 `deploy/wayland-portal/build.sh` 和 `deploy/direct-files/build-client.sh`。后者在副本中完成类型检查、测试和发布构建。将构建出的 `dist/portal` 用作 `SCREEN_CONTROL_NEXT_FILE_CLIENT`，`deploy/build-fleet.sh` 会将新客户端接入原双栏页面和桌面文件弹窗。

在仓库根目录执行 `make test-browser`。测试使用模拟设备和文件通道，覆盖双栏恢复、分页中断、传输期间等待、上传中断、浏览器离线、权限拒绝和切换设备。

每台设备的普通登录用户在 `~/.local/lib/screen-control-direct/current/` 放置对应平台的 `screen-control-direct`、rclone 和私有 `peers.conf`。Windows 使用同路径下的两个 .exe 文件。每个 rclone SFTP remote 用目标设备 ID 命名，配置该设备的登记地址、普通用户及主机密钥校验。Linux 可使用启用严格主机密钥检查的 OpenSSH。Windows 发布配置使用 rclone 内置 SFTP、普通用户的 SSH 密钥和经现有受信通道核对的服务器主机公钥。门户沿用 `SCREEN_CONTROL_FILE_SSH_TARGETS`，本机专用密钥可用 `deploy/direct-files/local-file-command.sh` 限定可调用的文件进程。

### 整五分钟检测与中继恢复

lerrem 的用户定时器 `screen-control-next-network-schedule.timer` 按本地时钟在每小时的 00、05、10 分至 55 分启动。它通过 8445 的现有检测 API 采样四台电脑间的 12 个方向，与页面手动测试共用同一份结果。页面在前台每 10 秒读取状态，检测进行中每 1.2 秒读取一次。设备卡片的在线状态来自登记代理。路径栏按最近一轮双向探测显示结果。两个方向都取得路径时显示直连或中继。有方向最终超时，但本轮收到过响应时显示「部分超时」。只有探针明确报告离线且两个方向都没有成功响应时才显示「探测时离线」。

每个方向做 5 次尝试。单次同时发送路径发现（DISCO）和加密通道探测（TSMP），两项都收到有效回复才计为成功。每次最多 8 秒，单个源最多 44 秒。四个源并行运行，直连 SSH 连接时限为 15 秒，计入认证、返回结果等时间后，门户整轮最多 90 秒。协调者最多轮询 95 秒，检测提前完成就立即结束。探测前后均须核实 Tailscale 节点身份、在线状态和登记代理。手动与定时请求共用进行中的检测，不跨轮拼接结果。

如果某个源的三个方向均未拿到探测结果（0 次尝试），工作台会点明来源，相关连接暂不自动调整。悬停在路径标签上可看两个方向的末次路径和响应数。只收到一向的响应时不推断另一向直连或中继。

同一局域网内的两台电脑可以用全球单播 IPv6 地址直连。探针只对已收到路径发现和加密通道双重响应的实际端点检查局域网归属。对于这样的 IPv6 地址，还必须同时匹配已启用的本机网卡前缀（/64 至 /127）和该网卡的动态邻居记录，排除路由器和无效硬件地址。证据不足时仍归为互联网直连，不根据响应速度或 Tailscale 虚拟地址推断局域网。探针不向门户返回真实端点和硬件地址。

已完成的双向探测均有响应，且至少一向最终经 DERP 或私有中继时，协调者才请求既有 Linux 工作器执行一次端口变更。离线、超时、未确认或已经转为直连的设备对跳过。工作器维持原有身份核对、全局独占、救援 SSH、冷却、日限额和本机回滚。每次最多一台 Linux 执行变更，Windows 通过调整与其配对的 Linux 端恢复。换端口会重启目标的 Tailscale 服务，可能短暂断开连接。

`screen-control-next-network-verify.timer` 每分钟跟进待定事务。应用后至少等待 150 秒，再用两轮检测核验目标以及原有直连路径，核对独立救援通道后提交。未通过验收的变更由原工作器按十分钟租约回滚。原一分钟恢复协调定时器已停用，三台 Linux 的本机 watchdog 继续运行。两种协调者共用原维护锁、事务历史和备份。

部署文件在 [deploy/network](../deploy/network/)。协调者使用管理员已安装的 `/usr/local/lib/screen-control-network-guard/recovery.py` 和私有设备登记。lerrem 的 `~/.config/screen-control-next/network.env` 指定 `SCREEN_CONTROL_NEXT_NETWORK_ORIGIN`，另可指定 `SCREEN_CONTROL_NEXT_NIX_LAN` 与 `SCREEN_CONTROL_NEXT_COORDINATOR_LAN` 供同一局域网内的独立 SSH 核验。变更前可用 `python3 -m unittest discover -s tests -p test_network_schedule.py` 验证调度决策。查看下一轮时间用 `systemctl --user list-timers screen-control-next-network-schedule.timer`，查看判定用 `journalctl --user -u screen-control-next-network@schedule.service`。

调度日志的 `relays` 列出双向完成且可确认存在中继的设备对，`incomplete` 按方向记录末次状态、响应数和尝试数，`offline` 列出没有通过两次在线检查的设备。`no-change` 表示本轮没有新建事务，可能是全直连、已有事务或缺少有效证据。验收未通过时，验证日志会记录路径变化及不满足直连要求的方向。看门狗和协调者同时回滚时，只有工作器不再有待定事务、未阻断、同一事务已回滚且配置摘要与原备份相符，协调者才会把丢失的回执认作已回滚。

**更新 Next 直连探针**

在 lerrem 上使用匹配的 Go 1.26.8 和桥接源码构建。下列命令在新目录输出门户及两个平台的探针，不触碰当前发布。第三个参数留空可跳过文件客户端。

```bash
out=$(mktemp -d)
bash deploy/wayland-portal/build.sh bridge \
    "$out/portal" "" "$out/probes"
```

构建只在临时目录应用 [探针补丁](../deploy/network/probe.patch)，保留桥接源码与旧版探针。发布前将 `$out/probes/linux/screen-control-network-probe` 装到 echova、nix 登记用户的 `~/.local/lib/screen-control-next-network-probe/current/`，Windows 版位于 `$out/probes/windows/`，装到登记用户的 `%USERPROFILE%\.local\lib\screen-control-next-network-probe\current\`。lerrem 本地探针随门户内嵌。核对摘要、主机身份和独立救援通道，确认无活动事务和使用中的会话，再备份并同步发布门户、组装后的工作台和 `~/.local/libexec/screen-control-next-network.py`。重启 8445 后检查 12 个方向、定时器日志与事务结果。需要回退时等事务提交或回滚，成套恢复门户、工作台和协调者，旧门户仍使用原探针路径。

## nix 原生控屏

在另一台已接入 Tailscale 的设备上打开 `http://<nix 的 Tailscale 地址>:8445/desktop`。操作凭据保存在 nix 用户私有文件 `~/.config/screen-control-next/operator`，在设备工作台输入后点击「打开桌面」。首页每 5 秒更新占用状态。控屏页支持全屏、适应窗口、原始尺寸和触屏键盘，可在工具栏查看浏览器测得的媒体协议和往返延迟。默认连接 nix 已登录的 GNOME Wayland 主显示器。空闲 5 分钟自动结束，支持移动、左右键、拖动、滚轮、物理键位和组合键。「结束控屏」立即释放会话。文件入口连接四机门户的文件工作区。剪贴板仍使用原服务。

2026-11-30 从 lerrem 的 Chromium 连接 nix，浏览器收到视频，观察到首帧用时约 0.76 秒。WebRTC 选中 nix 的 Tailscale IPv4 和 UDP。nix 的临时 GTK 窗口收到了浏览器的鼠标点击和字母 k。撤销后使用旧会话发送输入得到 HTTP 403。采集与输入由 nix 上的 Rust 进程和 Mutter 提供，VP8 编码由 GStreamer 提供。

nix 使用用户级 `screen-control-next.service` 随图形会话启动，服务模板见 [deploy/screen-control-next.service](../deploy/screen-control-next.service)。程序安装在 `~/.local/libexec/screen-control-next`，监听地址与租约秒数从 `~/.config/screen-control-next/service.env` 读取。该机缺少的 GStreamer WebRTC 插件、libnice 和 GI 绑定安装在 `~/.local/share/screen-control-next/media-runtime/`，由同一个配置文件指定加载路径。检查服务用 `systemctl --user status screen-control-next`。停用实机入口用 `systemctl --user disable --now screen-control-next`。部署配置中的 `SCREEN_CONTROL_NEXT_FLEET` 指定四机工作台的地址，nix 根路径跳转到该工作台，`/desktop` 保留原生桌面入口。

## 前端交互原型与旧版对照

在浏览器打开 [设备工作台原型](../web/prototype/index.html)。页面使用本地示例数据，支持直接打开文件，无需启动 Rust 或登录。主导航包括「连接」「控屏」「文件」。首页以设备列表显示在线状态、可用操作和最近一次 SSH 检查结论，点击 SSH 状态可以在原处展开详细诊断。直连历史与版本对照也在首页按需展开。控屏独立全屏显示，结束后回到连接首页。文件页保留双栏传输和可展开的剪贴板；从文件页检查某端的 SSH 再返回，已勾选的文件仍保留。

原型设计采用 [OJO 官方 App UI/UX 设计技能](https://github.com/touchine-ojo/OJO-Design-Skills/tree/3ef911afdc605395a9d74b39eacd0298b70960f9/skills/app-ui-ux-best-practices)的工具型产品布局，以设备选择、目标画面和会话状态组成工作台。控屏页按比例显示 1280 × 800 的 GNOME 模拟桌面，点击打开时请求浏览器全屏，浏览器未开放全屏时使用整个页面。手机进入控屏时请求横屏。浏览器保持竖屏时，页面会将控屏区旋转为横屏布局。手机和电脑每次开始会话都默认完整显示桌面，按可用空间等比放大，无需左右滑动。点浮动的“工具”可切换适应窗口、铺满窗口或原始尺寸、使用键盘或退出全屏，键鼠回显也显示在桌面上。[壁纸署名与许可](../web/prototype/assets/CREDITS.txt)。实际媒体与键鼠仍通过下面的 Rust 实验验证。

如需重建 OJO 原型包，在项目根目录运行以下命令。生成的 `web/prototype/dist/index.html` 内嵌样式、交互脚本和壁纸，可以单独复制到另一台设备，用支持 JavaScript 的浏览器离线打开。

```bash
cd web/prototype
pnpm install --frozen-lockfile
pnpm build
```

下表仅比较早期原型与旧版，四机门户和设备间复制另见[实机工作台](#四台实机工作台)。

| 工作流 | 旧版工作区 | 早期原型与隔离实验范围 |
| --- | --- | --- |
| 选择目标 | 门户识别来源与登记电脑，控屏禁止连接自身 | Rust 实验绑定单个隔离桌面。多设备及在线、占用、离线状态在交互原型中模拟 |
| 桌面画面 | 2026-11-20 运行清单记录四机 12 个方向的 Mesh WebRTC 画面直传，手机与 HTTPS 网关沿用中继 | 2026-11-27 在 lerrem 的隔离网络中两次观测到 800 × 600 VP8 首帧，均为 504 毫秒，无音轨。两版未作同条件性能测量 |
| 输入与结束 | 桌面工具支持缩放、画质、手机输入，以及区分普通结束和锁屏 | 实验覆盖移动、左键、小写字母与数字；主动撤销和到期后旧输入均返回 403。锁屏与手机实机输入待验证 |
| 文件与剪贴板 | 普通用户文件浏览、双栏复制、同名覆盖确认，以及 SyncClipboard 同步与历史 | 新版保留产品范围，当前原型的文件与文本示例只存于页面内存 |

[旧版公开基线 37026c5](https://github.com/J-ChenX/screen_control/tree/37026c5c377acd2162fddc65584986e19d242f38)保留了当时的使用指南和完整源码。以上比较含后续部署记录，旧提交不能还原所有私有部署差异。

## SSH 连接诊断

本节对应 [web/prototype](../web/prototype/) 和本地预览工具。导入报告可离线演示；主动检测会联系登记目标，仅在已获授权的环境中使用。

设备工作台的「连接诊断」可查看 SSH 检查的首个阻断阶段、对文件通道的影响和下一步。「文件传输」的可从发送端或接收端直接展开首页对应设备的 SSH 诊断。静态页面提供故障演示和本地 JSON 报告导入。每台设备在本页保留最近十条记录，实测报告可保存为 JSON，页面内记录在刷新后清空。

要从网页发起实测，在来源电脑导出已配置的 `SCREEN_CONTROL_FILE_SSH_TARGETS` 后运行：

```bash
python3 tools/diagnostics_preview.py
```

打开终端显示的本机地址，选择登记设备，点击「检测 SSH 连接」。服务只监听回环地址，按单目标运行系统 OpenSSH，使用已配置的账号、密钥及严格主机密钥检查。它核对 TCP 建连、主机身份和公钥认证，认证成功即断开。单次等待上限十秒。总耗时包含建连与认证。文件进程启动、目标目录权限和桌面会话需要各自的回执。

也可以在配置好的来源电脑单独生成报告，然后在静态页面导入：

```bash
python3 tools/ssh_check.py echova > ssh-report.json
```

目标映射沿用旧项目的 `设备ID=普通用户@SSH别名` 格式，多个设备以逗号分隔。工具只输出来源机名、登记目标、时间、总耗时和阶段结论。未配置或认证失败也会生成报告，退出码为 1。导入展示文件中记录的结论，页面会区分它与当前服务直接运行的检测。

「直连记录」收录旧工作区 2026-11-20 两轮 Tailscale 路径实测，可展开六组设备的十二个方向，查看协议族、RTT 和响应数。SSH 登录状态由当前 SSH 检查单独给出。

## 运行第一个 Rust 原型

在满足下述前置条件的 Linux 仓库根目录运行。

```bash
./lab/run.sh
```

入口使用 Docker、rustup 和本机已有的 Chromium Headless Shell。默认读取 Playwright 的 `chromium_headless_shell-1234` 程序缓存；其他位置可用 `CHROME_HEADLESS_DIR` 指向含 `chrome-headless-shell` 的程序目录。Rust 版本固定在 `rust-toolchain.toml`，依赖使用 `Cargo.lock`。首次构建需要下载依赖。脚本退出时清理本次容器和内部网络，保留项目专用测试镜像与 Cargo 构建缓存。

这个实验在 Ubuntu 26.04 容器内运行 GNOME Shell 的无头 Wayland 合成器、800×600 虚拟显示器、原生 GTK 测试窗口和 Chromium。容器使用普通用户、独立 D-Bus 与 PipeWire，关闭 X11，只读挂载测试程序。宿主未映射端口，容器没有宿主显示套接字、输入设备、音频设备或 GPU 设备。操作员凭据随机生成，仅存于容器内。

```mermaid
flowchart LR
    Browser[实验 Chromium] -->|租约、SDP、键鼠| Rust[Rust 本地服务]
    Rust -->|会话及 EIS 虚拟键鼠| Mutter[GNOME Mutter]
    Mutter -->|PipeWire 视频节点| Media[GStreamer 媒体子进程]
    Rust -->|启动及终止| Media
    Media -->|WebRTC / VP8| Browser
```

Rust 持有唯一租约、操作员授权、输入能力、Mutter 会话及媒体子进程。鼠标和键盘通过 EIS 发送至测试桌面。隔离实验还从 GTK 窗口核对 Shift+K、右键与滚轮事件。媒体子进程使用 Python 绑定装配 GStreamer，只接收本次授权的视频节点。这样可以用真实的合成器验证会话撤销，同时把宿主的物理输入设备留给正在使用的桌面。Sunshine 与 Moonlight Web 的兼容性仍需单独测量。

`lab/run.sh` 会从浏览器发起控屏、读取解码统计与画面像素，并从 GTK 窗口核对实际收到的坐标和按键。它在浏览器保留连接时分别测试主动撤销与租约到期，核对动态测试图案仍在更新、浏览器解码计数停止以及旧凭据被拒绝。最后一行输出 JSON，运行失败时返回非零退出码。保留原始输出时请放在仓库外。

## 设计沿革

当前原生桌面使用 Rust 管理租约与媒体进程，具体平台的采集、输入和更新方式见[三平台视频轨](../deploy/native-platforms.md)。

<a id="立项边界"></a>
<a id="rust-放在哪里"></a>
<a id="一次控屏如何建立"></a>
<a id="在-lerrem-上做的第一个实验"></a>
<a id="从原型到可替换版本"></a>

2026-11-27 的[立项边界](首版规划.md#立项边界)、[Rust 分工](首版规划.md#rust-放在哪里)、[候选链路](首版规划.md#一次控屏如何建立)、[实验计划](首版规划.md#在-lerrem-上做的第一个实验)与[替换条件](首版规划.md#从原型到可替换版本)保留在首版规划中。
