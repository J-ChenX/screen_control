# 测试入口

在独立的 Linux 检出中从根目录执行。环境和依赖见[配置说明](../docs/CONFIGURATION.md#开发环境)。

| 命令 | 检查范围 |
| --- | --- |
| `make test` | 文档、Git 暂存文件、脚本、Rust 和隔离调度决策 |
| `make test-native` | 固定工具链、格式、锁定依赖测试、Clippy |
| `make test-go` | 模块校验、Go 测试与 vet、Next 叠加构建及 Linux/Windows 文件端和探针 |
| `make test-browser` | 在临时目录构建真实文件页并运行 TypeScript 检查、Vitest 和组装后的 Playwright 用例 |
| `make test-prototype` | 离线原型的类型检查和独立 HTML 构建 |
| `make verify` | 上述项目的完整本地回归，不含实际设备与额外的 Docker 桌面实验 |
| `make test-schedule` | [隔离运行器](isolated_schedule.py)使用内存替身验证中继、丢包和 [Windows 隧道故障](test_windows_recovery.py) 的调度决策，不接触受管设备 |
| `make test-installed-guard` | 在装有匹配守护模块的 Linux 环境中运行原测试，用真实模块验证契约，模拟工作器和网络 |
| `/usr/bin/python3 -B -m unittest discover -s tests -p 'test_linux_video.py'` | 在装有 PyGObject、GStreamer、GstRtp 绑定和 VP8 插件的 Linux 上用合成帧核对尺寸、重协商、画面边缘、首包 SSRC、播放延迟协商和 RTP 扩展字节，无需真实桌面 |
| `bash lab/run.sh` | [Docker 内的 GNOME Wayland 实验](../docs/USAGE.md#运行第一个-rust-原型) |

在 Windows 检出根目录用 `powershell.exe -NoProfile -NonInteractive -File .\tests\windows-recovery.tests.ps1` 运行 [Windows 工作器测试](windows-recovery.tests.ps1)。用临时登记表、合成探测和模拟服务验证最后复核、互斥、冷却、回执与仅启动救援。无需管理员权限，不调用真实重启。

Windows 视频测试另在 Windows 检出根目录执行。使用安装脚本创建的媒体运行环境，在 PowerShell 运行 `& "$env:LOCALAPPDATA\ScreenControlNext\runtime\Scripts\python.exe" -B -m unittest discover -s tests -p 'test_windows_video.py'`。测试用合成 BGRA 帧和模拟显示器检查尺寸上限、静帧复用、物理坐标及布局变更保护，不采集桌面或注入鼠标事件。

隔离调度测试中的冷却、状态与保留规则是测试输入。它们不能证明管理员安装的模块、服务或回滚路径可用。缺少 `/usr/local/lib/screen-control-network-guard/recovery.py` 时，已安装模块测试会在导入阶段失败。不得改用真实协调者替代测试。

`make check` 对暂存对象检查私人路径、密钥头、非示例节点地址和 Python 语法。它检查工作区的 Markdown 链接与脚本语法。提交前先核对 `git status` 和 `git diff --cached`，另用密钥扫描器复核。扫描通过仍需人工检查日志、凭据、设备登记、壁纸及第三方许可。

版本校验包含锁文件、变更记录、递增规则和标签检查。组装后的 `tests/versions.cjs` 验证混合版本、旧端、查询失败、身份失效和窄屏。

浏览器测试模拟设备与 API。`tests/video-rate.cjs` 在组装后的主屏页与 Windows 桌面页检查码率切换、流畅模式、切屏恢复、弱网回退和旧端兼容。Windows 媒体测试另覆盖 VP8/RTX 协商、接收报告丢失和码率恢复。Linux 测试在播放状态检查 CBR、VBR 和缓冲参数的往返切换。

实机验收须另获授权，按平台和传输方向记录结果，使用临时窗口和合成文件。比较码率时固定输入图案、屏幕尺寸、帧率和编解码器。逐秒采样同一条入站视频轨，按时间戳差计算载荷码率，分别列出重传、丢包、冻结、解码帧数和 RTT。启动阶段和稳定阶段分开汇报。测到达显示合成器的时间时，按 RTP 时间戳匹配两端样本，并记录时钟偏差估计及误差。完整记录保留在仓库外。
