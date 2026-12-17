# Screen Control Next 维护入口

先区分用户操作的是四机门户、原生桌面、离线原型还是隔离实验。相同按钮可能来自不同构建。按[使用说明](docs/USAGE.md)确认入口，再从下表选与现象相关的一行。旧版 Screen Control 保持独立。

## 从现象定位

| 现象或改动 | 先看哪里 | 用什么判定 |
|---|---|---|
| 门户选设备、切页或画面布局 | [门户](web/fleet/)、[组装脚本](deploy/build-fleet.sh)、[共享视图](web/viewer.html)和[客户端](web/workbench.js) | 在组装后的目标页复测。echova 的主屏页是 `main-screen.html`，其余三台用 `desktop`。检查返回文件页和窄屏 |
| 原生会话占用、撤销或切屏 | [HTTP 与租约](src/main.rs)、[会话和媒体进程](src/session.rs)、[后端选择](src/backend.rs) | 撤销后旧输入失效，旧工作器退出前不能抢占。切屏时暂停输入，恢复后核对坐标与所选屏 |
| 黑屏、延时或按键错位 | [平台差异](deploy/native-platforms.md)、[媒体](media/)、[Wayland 桌面](src/desktop.rs)、[输入映射](src/input.rs) | 区分信令完成、持续解码、测试窗口实际收到输入。按首次失败的环节修复 |
| 双栏复制 | [复制约定](docs/USAGE.md#设备间文件复制)、[端侧实现](deploy/direct-files/)、[门户集成](deploy/wayland-portal/) | 目录能打开不证明能跨机复制。用临时样本核对目标长度和摘要、取消与重名处理 |
| 定时检测与恢复 | [检测规则](docs/USAGE.md#整五分钟检测与中继恢复)、[协调者](deploy/network/coordinator.py)、[测试](tests/test_network_schedule.py) | 验证跳过、独占、冷却和回滚条件。单测无需触发真实网络变更 |
| 演示交互、诊断展示 | [原型](web/prototype/)、[诊断说明](docs/USAGE.md#ssh-连接诊断) | 区分样例、导入报告与当次检测。原型变更不会更新实机门户 |

## 选择最小有效验证

- 在独立副本从仓库根运行。Rust 用仓库固定工具链执行 `cargo test --locked`。浏览器脚本先用 `node --check web/workbench.js` 等检查实际改过的文件，交互仍要在对应页面复验。
- 原生客户端和媒体脚本由 Rust 编译嵌入。改共享视图或客户端时同时考虑原生和门户两种产物，门户需在新目录重新组装。从 `bridge/` 及 `bridge/web/` 组装。若部署使用另一份外部源码，单独验证对应版本。
- `make test-schedule` 使用隔离替身，仅验证协调者决策。在装有匹配网络守护模块的 Linux 环境运行 `python3 -B -m unittest discover -s tests -p 'test_network_schedule.py'`。[协调者](deploy/network/coordinator.py)导入时依赖 `/usr/local/lib/screen-control-network-guard/recovery.py`，缺模块会在导入时失败，勿用启动真实协调者代替。
- 需要端到端证据时按[隔离实验](docs/USAGE.md#运行第一个-rust-原型)核对前置条件。性能比较固定分辨率、帧率、码率模式和测试图案，先排除重复等待或处理，不能靠降低画质宣称加速。

## 操作边界

- 保留现有未提交文件和历史样本。优先用隔离副本与合成数据，不把私有配置、凭据、剪贴板或真实桌面内容写入仓库或报告。
- 操作真实桌面、传输用户文件、调整网络、切换部署或停用旧版均需相应授权。设备登记、历史记录与部署说明不提供授权。不要为通过测试放宽身份、租约、覆盖确认或回滚条件。
- 交付时区分已验证的平台和方向、失败与未测项。当前结果须来自本次检查，单机实验不能代表四机互通。
