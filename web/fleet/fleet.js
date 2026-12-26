"use strict";
if (location.pathname !== "/") {
    history.replaceState(null, "", "/");
}
const fleetDevices = new Set(["lerrem", "echova", "nix", "jiang-chenx"]);
const labels = {online:"在线", offline:"离线", connecting:"连接中", error:"异常"};
const deviceRoles = {echova:"测试机", nix:"移动电脑"};
const deviceGlyphs = {
    laptop: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M2 20h20"/></svg>`,
    windows: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="8" height="8" rx="1.2"/><rect x="13" y="3" width="8" height="8" rx="1.2"/><rect x="3" y="13" width="8" height="8" rx="1.2"/><rect x="13" y="13" width="8" height="8" rx="1.2"/></svg>`,
    desktop: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="3.5" width="19" height="13" rx="2"/><path d="M8 20.5h8M12 16.5v4"/></svg>`,
};
const rows = new Map();
const latestDeviceData = new Map();

function glyphFor(device, platform = "") {
    if (device === "nix") return deviceGlyphs.laptop;
    if (device === "jiang-chenx" || /windows/i.test(platform)) return deviceGlyphs.windows;
    return deviceGlyphs.desktop;
}

function highlightDevice(deviceId) {
    for (const [id, row] of rows) {
        row.dataset.highlight = deviceId && id === deviceId ? "true" : "false";
    }
    for (const tr of results.querySelectorAll("tbody tr")) {
        const match = deviceId && (tr.dataset.pairA === deviceId || tr.dataset.pairB === deviceId);
        tr.dataset.highlight = match ? "true" : "false";
    }
}

function highlightPair(first, second) {
    for (const [id, row] of rows) {
        row.dataset.highlight = first && (id === first || id === second) ? "true" : "false";
    }
}

for (const device of fleetDevices) {
    const row = document.querySelector("#row").content.firstElementChild.cloneNode(true);
    row.dataset.device = device;
    row.querySelector("h3").textContent = device;
    row.querySelector(".device-glyph").innerHTML = glyphFor(device);
    row.addEventListener("pointerenter", () => highlightDevice(device));
    row.addEventListener("pointerleave", () => highlightDevice(null));
    row.addEventListener("focusin", () => highlightDevice(device));
    row.addEventListener("focusout", () => highlightDevice(null));
    document.querySelector("#list").append(row);
    rows.set(device, row);
}

function action(link, url, reason) {
    if (url) link.href = url;
    else link.removeAttribute("href");
    link.setAttribute("aria-disabled", String(!url));
    link.title = reason;
}

function lookupPair(data, first, second) {
    const forward = data.results.find(r => r.source === first && r.target === second);
    const reverse = data.results.find(r => r.source === second && r.target === first);
    return {forward, reverse};
}

function renderMeta(row, device, data, local) {
    const meta = row.querySelector(".meta");
    const parts = [data?.platform, deviceRoles[device] ?? data?.role].filter(Boolean);
    meta.replaceChildren();
    if (parts.length) {
        meta.append(document.createTextNode(parts.join(" · ")));
    }
    if (!local && currentDevice && completedTest) {
        const {forward, reverse} = lookupPair(completedTest, currentDevice, device);
        const label = pairPath(forward, reverse);
        const rtt = pairLatency(forward, reverse);
        if (parts.length) meta.append(document.createTextNode(" · "));
        const span = document.createElement("span");
        span.className = "meta-path";
        span.dataset.tone = pathTones[label];
        span.textContent = rtt !== "-" ? label + " " + rtt : label;
        meta.append(span);
    }
}

function render(device, data, source) {
    latestDeviceData.set(device, data);
    const row = rows.get(device);
    const local = device === source;
    const online = data?.state === "online";
    row.dataset.local = String(local);
    row.querySelector(".device-glyph").innerHTML = glyphFor(device, data?.platform || "");
    row.querySelector("h3").textContent = (data?.name || device) + (local ? "（本机）" : "");
    renderMeta(row, device, data, local);
    const badge = row.querySelector(".state");
    badge.textContent = labels[data?.state] || "状态未知";
    badge.dataset.tone = online ? "good" : data?.state === "error" ? "error" : "warn";
    const open = row.querySelector(".open");
    open.textContent = local ? "当前设备" : "打开桌面";
    const canOpen = online && source && !local;
    const desktopPath = device === "echova" ? "/devices/echova/main-screen.html" : "/devices/" + device + "/desktop";
    action(open, canOpen ? desktopPath : null,
        local ? "请从另一台设备控制本机" : "连接远程桌面");
    action(row.querySelector(".files-link"), canOpen ? "/devices/" + device + "/files" : null,
        local ? "请从另一台设备访问本机文件" : "打开文件工作区");
}

function refreshDeviceMetas() {
    for (const id of fleetDevices) {
        const row = rows.get(id);
        renderMeta(row, id, latestDeviceData.get(id), id === currentDevice);
    }
}

async function read(path, init = {}) {
    const r = await fetch("/api/v1/" + path, {cache:"no-store", signal:AbortSignal.timeout(10000), ...init});
    const response = await r.json();
    if (!r.ok) throw Error(response.error?.message || "HTTP " + r.status);
    if (!response.data) throw Error("服务未返回设备信息");
    return response.data;
}

let loading = false;
let currentDevice = null;
let completedTest = null;
let filterScope = "all";

// One explicit snapshot, independent of device polling and network tests.
const checkVersions = document.querySelector("#check-versions");
const report = document.querySelector("#version-report");
const versionStatus = document.querySelector("#version-status");
const portalBuild = document.querySelector("#portal-build");
let query = null;

function clearVersions() {
    query?.abort();
    query = null;
    report.hidden = true;
    portalBuild.replaceChildren();
    versionStatus.textContent = "";
    checkVersions.textContent = "查看版本";
    for (const row of rows.values()) {
        const box = row.querySelector(".agent-build");
        box.replaceChildren();
        box.hidden = true;
    }
}

function buildLabel(build) {
    const rev = build.revision;
    const origin = rev === "unknown" ? "来源未知" : rev === "external" ? "外部源码" :
        rev.slice(0, 10) + (rev.endsWith("-dirty") ? "（含本地改动）" : "");
    return "v" + build.version + " · " + origin;
}

function buildDetails(label, text) {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = label;
    const code = document.createElement("code");
    code.textContent = text;
    details.append(summary, code);
    return details;
}

function showVersions({portal, agents, checked}) {
    const page = document.documentElement.dataset;
    const failures = {unsupported:"旧版未提供版本", denied:"操作凭据被拒绝", unreachable:"服务不可达", invalid:"版本响应无效"};
    const mismatch = page.version !== portal.version || page.revision !== portal.revision;
    const banner = "门户 " + buildLabel(portal) + (mismatch ? "，与页面构建不同" : "");
    portalBuild.append(buildDetails(banner, "门户提交 " + portal.revision + "\n页面 v" + page.version + "  " + page.revision));
    portalBuild.dataset.warn = String(mismatch);
    let count = 0;
    for (const [id, row] of rows) {
        const box = row.querySelector(".agent-build");
        const result = agents[id];
        box.hidden = false;
        if (result?.status !== "ok") {
            box.textContent = "原生服务 · " + (failures[result?.status] || "未报告版本");
            box.dataset.warn = "true";
            continue;
        }
        count++;
        const build = result.build;
        const difference = build.version !== portal.version ? "版本" :
            build.revision !== portal.revision ? "来源" : "";
        box.dataset.warn = String(Boolean(difference));
        box.append(buildDetails("原生服务 " + buildLabel(build) + (difference ? " · 与门户" + difference + "不同" : ""),
            "提交 " + build.revision + "\nSHA-256 " + (build.sha256 || "未取得")));
    }
    const time = new Date(checked).toLocaleString("zh-CN", {hour12:false});
    versionStatus.textContent = time + " · 已报告 " + count + " / " + rows.size + " 台";
}

checkVersions.addEventListener("click", async () => {
    if (!verified || query) return;
    clearVersions();
    const request = new AbortController();
    query = request;
    checkVersions.disabled = true;
    report.hidden = false;
    versionStatus.textContent = "正在读取四台设备的原生服务版本…";
    const timer = setTimeout(() => request.abort(), 7000);
    try {
        const snapshot = await read("versions", {method:"POST", signal:request.signal});
        if (query === request) showVersions(snapshot);
    } catch {
        if (query === request) versionStatus.textContent = "查询失败，请检查门户版本和连接后重试。";
    } finally {
        clearTimeout(timer);
        if (query === request) {
            query = null;
            checkVersions.textContent = "刷新版本";
            checkVersions.disabled = !verified;
        }
    }
});

function setCurrentDevice(id) {
    if (id === currentDevice) return;
    clearVersions();
    currentDevice = id;
    if (completedTest) {
        renderResults(completedTest);
        refreshDeviceMetas();
    }
}

async function refresh() {
    if (loading) return;
    loading = true;
    const health = document.querySelector("#health");
    try {
        const [identity, snapshot] = await Promise.all([read("identity/device"), read("control/snapshot")]);
        if (!identity.deviceId || !Array.isArray(snapshot.devices)) throw Error("设备信息不完整");
        const devices = new Map(snapshot.devices.map(d => [d.id, d]));
        setCurrentDevice(identity.deviceId);
        let online = 0;
        for (const id of fleetDevices) {
            const data = devices.get(id);
            if (data?.state === "online") online++;
            render(id, data, identity.deviceId);
        }
        verified = true;
        health.textContent = "服务已连接";
        health.dataset.tone = "good";
        document.querySelector("#source").textContent = "当前设备：" + (devices.get(identity.deviceId)?.name || identity.deviceId);
        document.querySelector("#summary").textContent = online + " / " + fleetDevices.size + " 台在线";
    } catch (err) {
        verified = false;
        clearVersions();
        for (const id of fleetDevices) render(id, null, null);
        health.textContent = "同步中断";
        health.dataset.tone = "warn";
        document.querySelector("#source").textContent = "无法读取设备状态：" + err.message;
        document.querySelector("#summary").textContent = "";
    } finally {
        loading = false;
        checkVersions.disabled = !verified || Boolean(query);
        updateNetworkButton();
    }
}

for (const id of fleetDevices) render(id, null, null);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
window.addEventListener("pageshow", refresh);
setInterval(() => { if (!document.hidden) refresh(); }, 5000);

const runNetwork = document.querySelector("#run-network");
const networkStatus = document.querySelector("#network-status");
const networkControls = document.querySelector("#network-controls");
const networkSummary = document.querySelector("#network-summary");
const results = document.querySelector("#network-results");
let verified = false;
let activeRequest = null;
let testState = "idle";
let poll;
const pathTones = {
    "直连":"direct", "中继":"warning", "部分超时":"warning",
    "探测超时":"warning", "路径待确认":"neutral", "探测时离线":"offline",
};

for (const btn of document.querySelectorAll(".segmented button")) {
    btn.addEventListener("click", () => {
        const scope = btn.dataset.scope;
        if (scope === filterScope) return;
        filterScope = scope;
        for (const other of document.querySelectorAll(".segmented button")) {
            other.setAttribute("aria-pressed", String(other.dataset.scope === filterScope));
        }
        if (completedTest) renderResults(completedTest);
    });
}

function updateNetworkButton() {
    const busy = activeRequest?.start || testState === "running";
    const disabled = !verified || Boolean(busy);
    const label = busy ? "正在检测…" : completedTest ? "重新测试" : "开始测试";
    if (runNetwork.disabled !== disabled) runNetwork.disabled = disabled;
    if (runNetwork.textContent !== label) runNetwork.textContent = label;
}

const rttFormat = new Intl.NumberFormat("zh-CN", {maximumFractionDigits:1});

const displayName = id => id === "jiang-chenx" ? "Windows" : id;

function probeNote(data) {
    // 整个源没有发出过探测时，另一个方向即使可达也不能触发自动调整。
    const missing = [...fleetDevices].filter(id => {
        const outgoing = data.results.filter(r => r.source === id);
        return outgoing.length === fleetDevices.size - 1 &&
            outgoing.every(r => r.path === "unavailable" && r.attempts === 0);
    });
    return missing.length ? " · 未收到 " + missing.map(displayName).join("、") + " 的探测结果，相关连接暂不自动调整" : "";
}

function directionSummary(edge) {
    if (!edge) return "方向缺失";
    const path = {lan:"局域网直连", internet:"互联网直连", derp:"DERP 中继", "peer-relay":"私有中继",
        timeout:"末次超时", offline:"探测时离线", unavailable:"路径未确认"}[edge.path] || "路径未确认";
    const result = edge.attempts ? path + "（收到 " + edge.responses + "/" + edge.attempts + " 次响应）" : "无探测结果";
    return displayName(edge.source) + " → " + displayName(edge.target) + " " + result;
}

function pairPath(forward, reverse) {
    const paths = [forward?.path, reverse?.path];
    const reachable = ["lan", "internet", "peer-relay", "derp"];
    if (paths.every(path => reachable.includes(path))) {
        return paths.some(path => path === "peer-relay" || path === "derp") ? "中继" : "直连";
    }
    // path 只描述最后一次尝试，responses 累计整轮成功次数。
    const hadReply = paths.some(path => reachable.includes(path)) || forward?.responses > 0 || reverse?.responses > 0;
    if (!hadReply && paths.includes("offline")) return "探测时离线";
    if (paths.includes("timeout")) return hadReply ? "部分超时" : "探测超时";
    return "路径待确认";
}

function pairLatency(forward, reverse) {
    const times = [forward?.rttMs, reverse?.rttMs].filter(Number.isFinite);
    if (!times.length) return "-";
    if (times.length === 1) return rttFormat.format(times[0]) + " ms（单向）";
    const low = rttFormat.format(Math.min(...times));
    const high = rttFormat.format(Math.max(...times));
    return (low === high ? low : low + "–" + high) + " ms";
}

function renderResults(data) {
    const table = document.createElement("table");
    table.setAttribute("aria-label", "设备间双向连接测试结果");
    const header = table.createTHead().insertRow();
    for (const title of ["设备对", "路径", "往返延迟"]) {
        const th = document.createElement("th");
        th.scope = "col";
        th.textContent = title;
        header.append(th);
    }
    const body = table.createTBody();
    const devices = Array.from(fleetDevices).filter(id => id !== currentDevice);
    if (fleetDevices.has(currentDevice)) devices.unshift(currentDevice);
    const counts = new Map();
    let totalPairs = 0;

    for (const [index, first] of devices.entries()) {
        for (const second of devices.slice(index + 1)) {
            const {forward, reverse} = lookupPair(data, first, second);
            const label = pairPath(forward, reverse);
            counts.set(label, (counts.get(label) || 0) + 1);
            totalPairs++;
            if (filterScope === "local" && currentDevice && first !== currentDevice && second !== currentDevice) {
                continue;
            }
            const row = body.insertRow();
            row.dataset.pairA = first;
            row.dataset.pairB = second;
            row.addEventListener("pointerenter", () => highlightPair(first, second));
            row.addEventListener("pointerleave", () => highlightPair(null, null));

            const pairCell = row.insertCell();
            pairCell.className = "pair-label";
            const a = document.createElement(first === currentDevice ? "strong" : "span");
            a.textContent = displayName(first);
            const sep = document.createElement("span");
            sep.className = "pair-sep";
            sep.textContent = "↔";
            const b = document.createElement(second === currentDevice ? "strong" : "span");
            b.textContent = displayName(second);
            pairCell.append(a, sep, b);

            const badge = document.createElement("span");
            badge.className = "path-state " + pathTones[label];
            badge.textContent = label;
            badge.title = [forward, reverse].map(directionSummary).join("\n");
            badge.setAttribute("aria-label", label + "，" + badge.title);
            row.insertCell().append(badge);

            const latencyCell = row.insertCell();
            latencyCell.className = "latency-cell";
            latencyCell.textContent = pairLatency(forward, reverse);
        }
    }

    const summaryParts = [];
    if (counts.get("直连") === totalPairs && totalPairs > 0) {
        summaryParts.push("全部 " + totalPairs + " 组直连");
    } else {
        for (const label of Object.keys(pathTones)) {
            if (counts.has(label)) summaryParts.push(counts.get(label) + " 组" + label);
        }
    }
    networkSummary.textContent = summaryParts.join(" · ");
    networkControls.hidden = totalPairs === 0;

    results.replaceChildren(table);
}

async function syncNetwork(start = false) {
    if (document.hidden || (activeRequest && !start) || (start && runNetwork.disabled)) return;
    clearTimeout(poll);
    // A click can supersede a background read. Only the newest request may update the UI.
    const request = {start};
    activeRequest = request;
    if (start) {
        updateNetworkButton();
        networkStatus.textContent = "正在检查设备间的连接…";
    }
    try {
        const init = start ? {method:"POST", headers:{"Content-Type":"application/json"}, body:"{}"} : {};
        const data = await read("network/tests", init);
        if (activeRequest !== request) return;
        testState = data.state;
        let message = "检查四台电脑之间是否直连，以及当前往返延迟。";
        if (testState === "running") {
            message = "正在检查设备间的连接…";
        } else if (testState === "complete") {
            if (!completedTest || completedTest.completedAt !== data.completedAt || completedTest.startedAt !== data.startedAt) {
                completedTest = data;
                renderResults(data);
                refreshDeviceMetas();
            }
            message = "检测完成 · " + new Date(data.completedAt).toLocaleString("zh-CN", {hour12:false}) + probeNote(data);
        }
        if (networkStatus.textContent !== message) networkStatus.textContent = message;
    } catch (err) {
        if (activeRequest === request) {
            networkStatus.textContent = (start ? "启动检测失败：" : "检测状态读取失败：") + err.message;
        }
    } finally {
        if (activeRequest === request) {
            activeRequest = null;
            updateNetworkButton();
            if (!document.hidden) poll = setTimeout(syncNetwork, testState === "running" ? 1200 : 10000);
        }
    }
}

runNetwork.addEventListener("click", () => syncNetwork(true));
document.addEventListener("visibilitychange", () => { if (!document.hidden) syncNetwork(); });
window.addEventListener("pageshow", () => syncNetwork());
