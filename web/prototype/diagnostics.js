"use strict";

// The data below are the two recorded rounds in the legacy workspace's 2026-11-20
// desktop-direct-runtime-manifest.json. Only directional path observations are included.
const recordedPathRounds = [
  {
    completedAt: "2026-11-19T19:45:48Z",
    results: [
      {
        source: "echova",
        target: "jiang-chenx",
        path: "internet",
        ipVersion: 6,
        rttMs: 7.7,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "echova",
        target: "lerrem",
        path: "lan",
        ipVersion: 4,
        rttMs: 0.3,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "echova",
        target: "nix",
        path: "internet",
        ipVersion: 6,
        rttMs: 10.6,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "jiang-chenx",
        target: "echova",
        path: "internet",
        ipVersion: 6,
        rttMs: 7.8,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "jiang-chenx",
        target: "lerrem",
        path: "internet",
        ipVersion: 6,
        rttMs: 8.9,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "jiang-chenx",
        target: "nix",
        path: "lan",
        ipVersion: 4,
        rttMs: 3.1,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "lerrem",
        target: "echova",
        path: "lan",
        ipVersion: 4,
        rttMs: 0.5,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "lerrem",
        target: "jiang-chenx",
        path: "internet",
        ipVersion: 6,
        rttMs: 8.8,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "lerrem",
        target: "nix",
        path: "internet",
        ipVersion: 6,
        rttMs: 10.5,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "nix",
        target: "echova",
        path: "internet",
        ipVersion: 6,
        rttMs: 10,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "nix",
        target: "jiang-chenx",
        path: "internet",
        ipVersion: 6,
        rttMs: 2.1,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "nix",
        target: "lerrem",
        path: "internet",
        ipVersion: 6,
        rttMs: 10.2,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
    ],
  },
  {
    completedAt: "2026-11-19T19:46:07Z",
    results: [
      {
        source: "echova",
        target: "jiang-chenx",
        path: "internet",
        ipVersion: 6,
        rttMs: 7.6,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "echova",
        target: "lerrem",
        path: "lan",
        ipVersion: 4,
        rttMs: 0.3,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "echova",
        target: "nix",
        path: "internet",
        ipVersion: 6,
        rttMs: 10.1,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "jiang-chenx",
        target: "echova",
        path: "internet",
        ipVersion: 6,
        rttMs: 9.5,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "jiang-chenx",
        target: "lerrem",
        path: "internet",
        ipVersion: 6,
        rttMs: 9.2,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "jiang-chenx",
        target: "nix",
        path: "lan",
        ipVersion: 4,
        rttMs: 6.2,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "lerrem",
        target: "echova",
        path: "lan",
        ipVersion: 4,
        rttMs: 0.4,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "lerrem",
        target: "jiang-chenx",
        path: "internet",
        ipVersion: 6,
        rttMs: 9.7,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "lerrem",
        target: "nix",
        path: "internet",
        ipVersion: 6,
        rttMs: 9.6,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "nix",
        target: "echova",
        path: "internet",
        ipVersion: 6,
        rttMs: 10.7,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "nix",
        target: "jiang-chenx",
        path: "internet",
        ipVersion: 6,
        rttMs: 2.2,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
      {
        source: "nix",
        target: "lerrem",
        path: "internet",
        ipVersion: 6,
        rttMs: 10,
        attempts: 5,
        responses: 5,
        initialRelay: false,
      },
    ],
  },
];
function initDiagnostics(machines, onReport) {
  const byId = (id) => document.getElementById(id);
  const target = byId("diag-target"),
    scenario = byId("diag-case"),
    run = byId("diag-run");
  const history = byId("diag-history"),
    input = byId("diag-import");
  const devices = new Map(
    machines.map((device) => [device.name.toLowerCase(), device.name]),
  );
  const stageNames = ["目标配置", "TCP 连接", "SSH 主机身份", "公钥认证"];
  const passText = [
    "已匹配登记设备的文件 SSH 目标。",
    "已建立到目标 SSH 端口的连接。",
    "严格主机密钥检查通过。",
    "目标接受了当前账号的公钥。",
  ];
  const outcomes = {
    ok: [
      "SSH 登录通过",
      "认证已通过。文件传输还需要目标文件进程返回就绪回执，并具备相应目录权限。",
    ],
    unconfigured: [
      "目标未配置",
      "为该登记设备核对普通用户的文件 SSH 映射，然后重新检测。",
    ],
    config_error: [
      "目标配置无效",
      "检查文件 SSH 映射是否重复，或账号与目标格式是否有效。",
    ],
    resolve_error: [
      "目标名称解析失败",
      "核对 SSH 别名及它指向的主机名，再从同一来源电脑复测。",
    ],
    refused: [
      "目标拒绝连接",
      "目标端口拒绝了连接。核对登记端口及目标 SSH 服务的监听状态。",
    ],
    timeout: [
      "检测超时",
      "连接未在期限内完成。从同一来源核对目标在线状态、网络路径及服务响应。",
    ],
    key_untrusted: [
      "主机密钥未获信任",
      "通过可信渠道核对主机指纹，确认后更新来源电脑上的信任记录。",
    ],
    key_changed: [
      "主机密钥发生变化",
      "暂停使用该连接，与设备管理员独立核对新指纹及主机变更记录。",
    ],
    auth_denied: [
      "公钥认证被拒绝",
      "核对普通用户账号、所选文件专用密钥，以及目标允许的公钥和来源限制。",
    ],
    client_error: [
      "SSH 客户端无法启动",
      "检查来源电脑是否已安装可执行的 OpenSSH 客户端。",
    ],
    unconfirmed: [
      "未取得完整回执",
      "检查来源端的 OpenSSH 诊断信息和目标服务记录，然后复测。",
    ],
  };
  const examples = {
    ok: 4,
    auth_denied: 3,
    key_changed: 2,
    key_untrusted: 2,
    timeout: 1,
    refused: 1,
    unconfigured: 0,
  };
  const suggested = {
    echova: "ok",
    nix: "auth_denied",
    "jiang-chenx": "timeout",
    lerrem: "ok",
  };
  const reports = new Map([...devices.keys()].map((key) => [key, []]));
  const timestamp = (value) =>
    new Date(value).toLocaleString("zh-CN", { hour12: false });
  let running = false;
  let pendingTarget;
  const endpoint = document.querySelector('meta[name="sc-ssh-check"]')?.content;
  const isLive =
    endpoint === "/api/ssh-check" && location.hostname === "127.0.0.1";
  if (isLive) scenario.add(new Option("本机实测 · 已登记 SSH 目标", "live"));
  byId("diag-mode-note").textContent = isLive
    ? "实测将从本机连接所选设备，使用已配置的文件 SSH 身份。"
    : "静态预览支持示例与报告导入。要在页面中实测，请运行 python3 tools/diagnostics_preview.py。";
  for (const [id, name] of devices) target.add(new Option(name, id));
  for (const result of Object.keys(examples))
    scenario.add(new Option("演示 · " + outcomes[result][0], result));
  function paint(report, progress = null) {
    const source =
      report?.source ?? (scenario.value === "live" ? "本机" : "lerrem");
    byId("diag-route").textContent = source + " → " + devices.get(target.value);
    byId("diag-origin").textContent =
      report?.kind ?? (scenario.value === "live" ? "本机实测" : "演示预览");
    byId("diag-error").hidden = true;
    byId("download-report").hidden = !report || report.kind === "模拟报告";
    byId("diag-impact").hidden = !report || report.result === "ok";
    byId("diag-impact").textContent = "此次检查未确认文件 SSH 通道可用。";
    const summary = byId("diag-summary");
    const confirmed = report?.confirmed ?? 0;
    if (progress !== null)
      summary.textContent = "示例检测中 · " + stageNames[progress];
    else if (report)
      summary.textContent =
        outcomes[report.result][0] +
        " · " +
        timestamp(report.checkedAt) +
        " · 总耗时 " +
        report.durationMs +
        " ms";
    else
      summary.textContent = isLive
        ? "尚无检测记录。点击检测以核对当前连接。"
        : "尚无检测记录。可运行示例或导入实测报告。";
    const rows = stageNames.map((title, index) => {
      const passed = progress !== null ? index < progress : index < confirmed;
      const stopped = report && report.result !== "ok" && index === confirmed;
      const state = passed
        ? "已通过"
        : progress === index
          ? "检测中"
          : stopped
            ? "未通过确认"
            : "未检测";
      const row = document.createElement("li");
      const label = document.createElement("strong"),
        status = document.createElement("span"),
        detail = document.createElement("small");
      label.textContent = title;
      status.textContent = state;
      detail.textContent = passed
        ? passText[index]
        : stopped
          ? outcomes[report.result][0]
          : "";
      row.dataset.state = passed
        ? "pass"
        : progress === index
          ? "run"
          : stopped
            ? "stop"
            : "wait";
      row.append(label, status, detail);
      return row;
    });
    byId("diag-stages").replaceChildren(...rows);
    byId("diag-advice").textContent = report
      ? outcomes[report.result][1]
      : "本项检查文件通道使用的 SSH 身份。桌面画面和剪贴板各有独立连接。";
  }
  function showHistory(index = 0) {
    const entries = reports.get(target.value);
    history.replaceChildren(
      ...entries.map(
        (entry, i) =>
          new Option(
            entry.kind +
              " · " +
              timestamp(entry.checkedAt) +
              " · " +
              outcomes[entry.result][0],
            i,
          ),
      ),
    );
    history.closest("label").hidden = !entries.length;
    if (entries.length) history.value = String(index);
    paint(entries[index]);
  }
  function store(report) {
    const entries = reports.get(report.target);
    entries.unshift(report);
    entries.splice(10);
    target.value = report.target;
    showHistory();
    onReport();
  }
  function chooseTarget(name) {
    if (running) {
      pendingTarget = name;
      return;
    }
    const key = name.toLowerCase();
    if (!devices.has(key)) return;
    target.value = key;
    scenario.value = isLive ? "live" : suggested[key];
    byId("diag-command").textContent =
      "python3 tools/ssh_check.py " + key + " > ssh-report.json";
    byId("import-status").textContent = "";
    showHistory();
    setBusy(false);
  }
  function setBusy(busy) {
    running = busy;
    if (!busy && pendingTarget) {
      const next = pendingTarget;
      pendingTarget = undefined;
      chooseTarget(next);
      return;
    }
    for (const el of [target, scenario, run, input, history])
      el.disabled = busy;
    run.textContent = busy
      ? "处理中…"
      : scenario.value === "live"
        ? "检测 SSH 连接"
        : "运行示例检测";
  }
  target.onchange = () => chooseTarget(target.value);
  history.onchange = () =>
    paint(reports.get(target.value)[Number(history.value)]);
  scenario.onchange = () => {
    setBusy(false);
    showHistory();
  };
  run.onclick = async () => {
    if (running) return;
    const result = scenario.value,
      confirmed = examples[result];
    const key = target.value,
      start = performance.now();
    byId("import-status").textContent = "";
    setBusy(true);
    try {
      if (result === "live") {
        paint(null);
        byId("diag-origin").textContent = "本机实测";
        byId("diag-summary").textContent =
          "正在从预览服务所在电脑检查 SSH 连接…";
        const response = await fetch(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ target: key }),
        });
        if (!response.ok)
          throw Error(
            response.status === 409
              ? "另一项 SSH 检测正在进行，请稍后重试。"
              : "检测服务未返回报告，请检查本地预览服务。",
          );
        const report = await response.json();
        validateReport(report);
        if (report.target !== key)
          throw Error("收到的目标设备与本次请求不符。");
        store({ ...report, kind: "本机实测" });
        return;
      }
      for (let i = 0; i < Math.min(confirmed + 1, stageNames.length); i++) {
        paint(null, i);
        await new Promise((resolve) => setTimeout(resolve, 180));
      }
      store({
        kind: "模拟报告",
        source: "lerrem",
        target: key,
        checkedAt: new Date().toISOString(),
        confirmed,
        result,
        durationMs: Math.round(performance.now() - start),
      });
    } catch (error) {
      showHistory();
      byId("diag-error").hidden = false;
      byId("diag-error").textContent =
        error.message || "本次检测未确认，已有记录已保留。";
    } finally {
      setBusy(false);
    }
  };
  function validateReport(value) {
    const ranges = {
      ok: [4, 4],
      unconfigured: [0, 0],
      config_error: [0, 0],
      client_error: [1, 1],
      resolve_error: [1, 1],
      refused: [1, 1],
      key_untrusted: [2, 2],
      key_changed: [2, 2],
      auth_denied: [3, 3],
      timeout: [1, 3],
      unconfirmed: [1, 3],
    };
    const range =
      value &&
      typeof value.result === "string" &&
      Object.hasOwn(ranges, value.result) &&
      ranges[value.result];
    if (
      !range ||
      value.schema !== "screen-control.ssh-check.v1" ||
      !devices.has(value.target) ||
      typeof value.source !== "string" ||
      !/^[\p{L}\p{N}_.-]{1,253}$/u.test(value.source) ||
      typeof value.checkedAt !== "string" ||
      !/^\d{4}-\d{2}-\d{2}T.*(Z|[+-]\d\d:\d\d)$/.test(value.checkedAt) ||
      !Number.isFinite(Date.parse(value.checkedAt)) ||
      !Number.isSafeInteger(value.durationMs) ||
      value.durationMs < 0 ||
      !Number.isInteger(value.confirmed) ||
      value.confirmed < range[0] ||
      value.confirmed > range[1]
    )
      throw Error("报告字段或阶段结果无效。");
  }
  input.onchange = async () => {
    const file = input.files[0];
    if (!file || running) return;
    setBusy(true);
    try {
      if (file.size > 16384)
        throw Error("报告超过 16 KiB。请选择检查工具输出的 JSON。");
      const value = JSON.parse(await file.text());
      validateReport(value);
      chooseAfterImport(value);
      byId("import-status").textContent =
        "已载入 " + devices.get(value.target) + " 的报告。";
    } catch (error) {
      byId("import-status").textContent =
        error instanceof SyntaxError
          ? "JSON 无法解析。已有记录已保留。"
          : error.message;
    } finally {
      input.value = "";
      setBusy(false);
    }
  };
  function chooseAfterImport(value) {
    scenario.value = isLive ? "live" : suggested[value.target];
    byId("diag-command").textContent =
      "python3 tools/ssh_check.py " + value.target + " > ssh-report.json";
    store({ ...value, kind: "导入实测" });
  }
  byId("download-report").onclick = () => {
    const report = reports.get(target.value)[Number(history.value)];
    if (!report || report.kind === "模拟报告") return;
    const {
      schema,
      source,
      target: device,
      checkedAt,
      durationMs,
      confirmed,
      result,
    } = report;
    const json = JSON.stringify(
      {
        schema,
        source,
        target: device,
        checkedAt,
        durationMs,
        confirmed,
        result,
      },
      null,
      2,
    );
    const url = URL.createObjectURL(
      new Blob([json + "\n"], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "ssh-" + device + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const roundSelect = byId("path-round");
  for (const [i, round] of recordedPathRounds.entries())
    roundSelect.add(
      new Option("第 " + (i + 1) + " 轮 · " + timestamp(round.completedAt), i),
    );
  roundSelect.value = String(recordedPathRounds.length - 1);
  function renderPaths() {
    const round = recordedPathRounds[Number(roundSelect.value)];
    const pairs = new Map();
    for (const observation of round.results) {
      const key = [observation.source, observation.target].sort().join("|");
      if (!pairs.has(key)) pairs.set(key, []);
      pairs.get(key).push(observation);
    }
    const pathName = (entry) =>
      (entry.path === "lan" ? "局域网" : "公网") +
      " IPv" +
      entry.ipVersion +
      " 直连";
    byId("path-pairs").replaceChildren(
      ...[...pairs].map(([key, observations]) => {
        const details = document.createElement("details"),
          summary = document.createElement("summary");
        summary.textContent =
          key
            .split("|")
            .map((id) => devices.get(id))
            .join(" ↔ ") +
          "　" +
          [...new Set(observations.map(pathName))].join(" / ");
        details.append(summary);
        for (const entry of observations) {
          const line = document.createElement("p");
          line.textContent =
            devices.get(entry.source) +
            " → " +
            devices.get(entry.target) +
            "　" +
            pathName(entry) +
            " · RTT " +
            entry.rttMs +
            " ms · 响应 " +
            entry.responses +
            "/" +
            entry.attempts +
            (entry.initialRelay ? " · 曾经中继" : "");
          details.append(line);
        }
        return details;
      }),
    );
  }
  roundSelect.onchange = renderPaths;
  renderPaths();
  chooseTarget("echova");
  return {
    latestStatus(name) {
      const entry = reports.get(name.toLowerCase())?.[0];
      return entry ? entry.kind + " · " + outcomes[entry.result][0] : "未检测";
    },
    selectTarget(name) {
      chooseTarget(name);
    },
  };
}
