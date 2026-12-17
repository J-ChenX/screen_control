"use strict";

const devices = new Map();
const refresh = document.querySelector("#refresh");
const checked = document.querySelector("#checked");
const problem = document.querySelector("#problem");
const names = {lerrem: "lerrem", echova: "echova", nix: "nix", "jiang-chenx": "Jiang_ChenX"};

for (const [id, name] of Object.entries(names)) {
    const row = document.querySelector("#device").content.firstElementChild.cloneNode(true);
    row.querySelector("strong").textContent = name;
    document.querySelector("#clients").append(row);
    devices.set(id, row);
}

function endpoint(id, name, state) {
    const label = document.getElementById(id);
    const [text, tone] = ({
        challenge: ["有响应", "good"],
        unexpected: ["响应异常", "warn"],
        unreachable: ["无响应", "error"]
    })[state] || ["待确认", ""];
    label.textContent = name + text;
    label.dataset.tone = tone;
}

function direction(settings) {
    if (!settings) return "未知";
    if (!settings.enabled || !(settings.push || settings.pull)) return "已关闭";
    if (settings.push && settings.pull) return "双向";
    return settings.push ? "仅发送" : "仅接收";
}

function connection(client) {
    if (!client) return ["未取得状态", "warn"];
    if (client.instances === 0) return ["未运行", "error"];
    if (client.instances > 1) return ["多个实例", "warn"];
    if (!client.settings) return ["配置未知", "warn"];
    if (!client.settings.server) return ["服务不匹配", "error"];
    if (direction(client.settings) === "已关闭") return ["同步已停", "warn"];
    if (client.direct) return ["已连接", "good"];
    if (client.proxy) return ["已连代理", "good"];
    return ["未见连接", "warn"];
}

function render(snapshot, source, pending = false) {
    endpoint("local", "服务端", snapshot?.local);
    endpoint("gateway", "私网入口", snapshot?.gateway);
    for (const [id, row] of devices) {
        const client = snapshot?.clients[id];
        const settings = client?.settings;
        const [state, tone] = pending ? ["检查中…", ""] : connection(client);
        const name = row.querySelector("strong");
        name.textContent = names[id];
        if (id === source) {
            const local = document.createElement("span");
            local.textContent = "（本机）";
            name.append(local);
        }
        row.dataset.tone = tone;
        const badge = row.querySelector(".status-indicator");
        badge.dataset.tone = tone;
        badge.textContent = state;
        row.querySelector(".direction").textContent = direction(settings);
        row.querySelector(".history").textContent = settings ? (settings.history ? "开启" : "关闭") : "未知";
    }
}

let timer;
let loading = false;
async function check() {
    if (document.hidden || loading) return;
    clearTimeout(timer);
    loading = true;
    refresh.disabled = true;
    checked.textContent = "正在检查…";
    problem.hidden = true;
    try {
        const response = await fetch("/api/v1/clipboard/status", {
            method: "POST", headers: {"Content-Type": "application/json"}, body: "{}",
            cache: "no-store", signal: AbortSignal.timeout(10000)
        });
        if (response.status === 403) throw Error("请从已登记的设备打开四机门户。");
        if (response.status === 404 || response.status === 405) throw Error("门户尚未安装剪贴板检查接口。");
        const {data} = await response.json();
        if (!response.ok || !data?.snapshot?.clients) throw Error("服务未返回设备状态。");
        render(data.snapshot, data.source);
        checked.textContent = "上次检查 " + new Date(data.snapshot.checked).toLocaleTimeString("zh-CN", {hour12:false});
    } catch (err) {
        render(null);
        checked.textContent = "检查失败";
        problem.textContent = err.constructor === Error ? err.message : "未能取得最新状态，请检查门户连接后重试。";
        problem.hidden = false;
    } finally {
        loading = false;
        refresh.disabled = false;
        if (!document.hidden) timer = setTimeout(check, 30000);
    }
}

render(null, null, true);
refresh.addEventListener("click", check);
document.addEventListener("visibilitychange", () => {
    if (document.hidden) clearTimeout(timer);
    else check();
});
window.addEventListener("pageshow", check);
