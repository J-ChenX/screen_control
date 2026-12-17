# 贡献指南

从[项目首页](README.md)、[配置说明](docs/CONFIGURATION.md)和[行为准则](CODE_OF_CONDUCT.md)开始。请先确认问题来自原生服务、组装后的门户、离线原型还是隔离实验。

## 本地检查

1. 在独立检出中执行 `make setup`。安装锁定 Chromium 后执行 `make verify`，按[测试入口](tests/README.md)补充对应平台的验证。
2. 修改 `web/workbench.js`、`web/viewer.html` 或共享样式时重新构建 Rust 服务与门户。修改 `bridge/` 时同时验证原有测试和 `deploy/` 的叠加构建。补丁文件中的上下文空白要原样保留。
3. 检查 `git status --short`、`git diff --cached --stat` 和 `git diff --cached --check`，再执行 `python3 -B ops/ci/check_public.py`。密钥、真实地址、登记文件、诊断报告和构建产物只保留在仓库外。
4. 提交说明中区分本地构建、模拟请求、实际桌面和跨设备结果。涉及部署或协议时写明升级顺序、影响范围及回退步骤。

## 共享仓库

主线为 `main`。更新前同步最新历史，遇到分叉先检查双方提交，保留他人改动。禁止强推和删除主线。提交 PR 时使用[模板](.github/PULL_REQUEST_TEMPLATE.md)说明验证结果及未测范围。

[CI](.github/workflows/ci.yml) 在 PR 中按变更范围选取检查。推送 `main` 或手动运行时执行完整检查、Go 兼容性验证及 CodeQL。CI 不连接真实设备，不发布服务。[Dependabot 配置](.github/dependabot.yml) 暂停常规版本更新提案，安全更新由 GitHub 独立管理。手工更新依赖时同步清单与锁文件，并再次运行受影响的构建、测试和审计。

未经授权不操作真实桌面，不传输用户文件，不变更网络或部署。安全问题请走[私密报告渠道](SECURITY.md)。
