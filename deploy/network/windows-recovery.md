# Windows 到门户的隧道恢复

只处理登记的 `jiang-chenx` 到 `lerrem` 的连接。判定条件和影响见[使用指南](../../docs/USAGE.md#windows-到门户的加密隧道中断)。[协调者](coordinator.py)在原来的整五分钟检测中调用 [Windows 恢复模块](windows_recovery.py)。验收沿用原一分钟定时器。Windows 不新增定时任务、常驻服务、端口或凭据。

## 安装前核对

1. 先确认允许短暂中断 Windows 的全部 Tailscale 连接。只在无活动维护事务时发布。保留协调脚本、配置和已有工作器的备份，保留维护状态文件中的历史、冷却和锁。
2. 在独立副本执行 `make check test-schedule`。在已安装匹配守护模块的 Linux 上执行 `make test-installed-guard`。Windows 下执行 `powershell.exe -NoProfile -NonInteractive -File .\tests\windows-recovery.tests.ps1`。测试用合成数据，不改服务。
3. 复用管理员部署的 `recovery.py` 和原有的私有登记表。协调者固定为 lerrem。`windowsVia` 必须明确登记为 nix 或 echova。必须能经该跳板使用登记的维护账号严格核对主机密钥、登录 Windows OpenSSH，且 Windows 观察到的 SSH 源地址确实是该跳板。普通门户探针依旧直连。不要为此放宽访问策略、开启代理转发或关闭主机密钥验证。
4. Windows 需要 64 位 Windows PowerShell 5.1、可用的本机 CIM、运行中的自动启动服务 `Tailscale`、标准安装目录中的 Tailscale CLI 和有权管理该服务的现有维护账号。门户在登记地址的 HTTP 8445 提供首页。原生桌面占用检查使用本机登记地址的 18445。若部署不同，先核对这些条件。

## Windows 端

在 Windows 用管理员权限建立 `C:\Program Files\ScreenControlNext\NetworkRecovery`。只给本机 Administrators 和 SYSTEM 写权限，建议只允许这两组访问。不得使用可由普通用户修改的父目录或重解析点。把已核对摘要的 [windows-recovery.ps1](windows-recovery.ps1) 和私有 `nodes.json` 放在该目录。脚本不接受来自网页的命令、节点地址或服务名。

`nodes.json` 的三个对象取自协调者私有登记表中相应节点的 `id` 和 `ip`。下例全部为虚构值。`via` 必须与 `windowsVia` 一致。不得把实机登记表或连接输出提交到仓库。

```json
{
  "version": 1,
  "windows": {"id": "exampleWin", "ip": "100.64.0.1"},
  "portal": {"id": "examplePortal", "ip": "100.64.0.2"},
  "via": {"id": "exampleJump", "ip": "100.64.0.3"}
}
```

通过登记的维护跳板执行下列两个检查。第一条只测量。第二条验证一次性工作器能独立读取状态并回执，只写校验请求和回执，不重启服务、不写冷却。校验时服务需已运行至少 10 分钟，门户及三台节点应在线。只核对第一条的 `result=healthy`、`route=true` 与登记身份及第二条的 `validated=true`，避免保存带有实际身份的响应。

```text
C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -NonInteractive -File "C:\Program Files\ScreenControlNext\NetworkRecovery\windows-recovery.ps1" -Action Probe
C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -NonInteractive -File "C:\Program Files\ScreenControlNext\NetworkRecovery\windows-recovery.ps1" -Action Validate
```

工作器借助 [Win32_Process.Create](https://learn.microsoft.com/windows/win32/cimwin32prov/create-method-in-class-win32-process) 在本机处理短期请求。只有独占锁内核对并消费 `request.json`、产生匹配的 `accepted.json` 才算接单。实际重启前另写 `restart.json` 预留冷却。收到进程号或 SSH 回执都不能代替事后通道和网页验收。没有自动修改设置可回滚，局部启动失败时只尝试拉起同名服务。

## 协调者端

1. 在已有维护锁下确认没有活动事务、待处理或阻断的 Linux 工作器。将 `windows_recovery.py` 放入 `~/.local/libexec/`，再将配套 `coordinator.py` 作为 `~/.local/libexec/screen-control-next-network.py` 原子发布。保留原权限，确保文件和目录不允许非维护用户写入。无需重启门户或改动既有定时器。
2. 在 `~/.config/screen-control-next/network.env` 中设置单个 `SCREEN_CONTROL_NEXT_WINDOWS_RECOVERY=observe`。保留其余参数和文件权限。核对实际整五分钟日志、维护入口和健康结果后，获准自动恢复的部署可将该值改为 `restart`。既有服务每次启动读取配置。未配置或 `off` 不启动新分支。观察模式不会发出 Windows 重启请求，原有 Linux 调整仍按原规则执行。
3. 使用 `journalctl --user -u screen-control-next-network@schedule.service` 核对 `windowsMode` 和 `windowsCheck`，用 `journalctl --user -u screen-control-next-network@verify.service` 核对验收。避免把完整日志导出到公开位置。

| 记录 | 含义 |
| --- | --- |
| `healthy`、`other` | 双向正常，或不符合本次专用故障条件 |
| `unbound`、`no-witness`、`identity-changed` | 登记、在线状态或独立见证不足 |
| `no-disco`、`tsmp-unconfirmed`、`web-reachable`、`unconfirmed` | 路径发现、[加密通道](https://tailscale.com/docs/reference/ping-types)或直连门户的信号不符合故障条件 |
| `probe-unavailable`、`busy`、`recent` | 维护探测不可用、检测到占用、最近启动或唤醒等，连续证据中断 |
| `first-confirmed`、`would-restart` | 首次独立确认，或观察模式下已连续两次确认 |
| `windows-restart-requested`、`windows-ack-unknown` | 已接单或回执未知。只验收，不重发 |
| `windows-verifying`、`windows-recovered` | 已通过第一次或连续两次验收 |
| `windows-unverified`、`disarmed`、`cooldown` | 验收超时、等待恢复健康、尚在冷却。不能靠删状态文件触发重试 |

## 停用和回退

将开关改为 `off`，等待已有事务结束。正在执行的工作不会因关闭新请求而被强制中止。Linux 的十分钟回滚和看门狗仍按原规则运行。核对维护锁与所有工作器无待办后再成套恢复原脚本和原配置。保留 Windows 端最近一次执行记录和协调者状态，以免丢失冷却。

如果 Windows 在验收后仍失联，先在本机确认服务与登录状态。通道完全断开或登记跳板无法访问 Windows 时，协调者不会越过身份校验尝试重启。检查 Windows 本机事件记录、独立救援路径及活动会话，不要盲目反复重启。
