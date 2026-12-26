"use strict";
const byId = id => document.getElementById(id);
const video = document.querySelector("video");
const viewer = byId("viewer"), stage = byId("stage");
const start = byId("start"), stopButton = byId("stop"), credential = byId("admin");
const statusText = viewer.querySelector(".viewer-status");
const target = document.documentElement.dataset.portalTarget;
const portal = ["nix", "echova", "lerrem", "jiang-chenx"].includes(target);
const apiBase = portal ? "/api/v1/wayland/" + target : "";
const pending = [];
let peer, session, idleTimer, draining = false, working = false;
let checking = false, occupied = false, closing = false;
let generation = 0;

function badge(id, text, tone) {
    const element = byId(id);
    element.textContent = text;
    if (tone) element.dataset.tone = tone;
    else delete element.dataset.tone;
}

function setNotice(text, tone = "") {
    const notice = byId("notice");
    notice.textContent = text;
    if (tone) notice.dataset.tone = tone;
    else delete notice.dataset.tone;
}

async function refreshStatus() {
    if (checking) return;
    checking = true;
    const refreshBtn = byId("refresh");
    const syncFooter = byId("sync-footer");
    if (refreshBtn) refreshBtn.dataset.spinning = "true";
    try {
        const response = await fetch("/status", {cache:"no-store", signal:AbortSignal.timeout(5000)});
        if (!response.ok) throw Error();
        const state = await response.json();
        occupied = state.occupied;
        badge("health", "服务已连接", "good");
        badge("availability", occupied ? "控屏占用中" : "可连接", occupied ? "warn" : "good");
        const time = new Date().toLocaleTimeString("zh-CN", {hour12:false});
        byId("sync").textContent = "上次同步 " + time;
        if (syncFooter) delete syncFooter.dataset.state;
    } catch {
        badge("health", "服务不可达", "warn");
        badge("availability", "状态未知", "warn");
        byId("sync").textContent = "同步失败，请检查连接";
        if (syncFooter) syncFooter.dataset.state = "error";
        occupied = false;
    } finally {
        checking = false;
        if (refreshBtn) delete refreshBtn.dataset.spinning;
        start.disabled = working || occupied;
    }
}
if (!portal) {
    byId("refresh").onclick = refreshStatus;
    refreshStatus();
    setInterval(() => { if (!document.hidden && viewer.hidden) refreshStatus(); }, 5000);

    byId("show-key").onclick = event => {
        const reveal = credential.type === "password";
        credential.type = reveal ? "text" : "password";
        event.currentTarget.textContent = reveal ? "隐藏" : "显示";
        event.currentTarget.setAttribute("aria-label", reveal ? "隐藏操作凭据" : "显示操作凭据");
        event.currentTarget.setAttribute("aria-pressed", String(reveal));
    };
}

async function api(path, method, token, body) {
    const response = await fetch(apiBase + path, {method, headers:{
        ...(token ? {Authorization:"Bearer "+token} : {}), ...(body ? {"Content-Type":"application/json"} : {})
    }, body:body ? JSON.stringify(body) : undefined, cache:"no-store", signal:AbortSignal.timeout(20000)});
    if (portal && method === "DELETE" && response.status === 410) return null;
    if (!response.ok) {
        if (response.status === 403 && path === "/session") throw Error(portal ? `当前设备没有连接 ${target} 的权限。` : "操作凭据无效，请核对后重试。");
        if (response.status === 409 && path === "/session") throw Error("上一段控屏会话尚未释放，或设备正被使用。请稍后重新连接。");
        if (portal && (response.status === 502 || response.status === 504)) {
            if (target === "echova" && path === "/session") {
                throw Error("未能连接 echova 的控屏服务。若主屏停在登录界面，请登录 GNOME 后重试；若已登录并解锁，请检查网络和控屏服务。");
            }
            throw Error(`无法连接 ${target} 桌面，请确认设备在线且已登录桌面。`);
        }
        throw Error("请求失败（"+response.status+"）");
    }
    return response.status === 204 ? null : response.json();
}

async function gather(pc) {
    if (pc.iceGatheringState === "complete") return;
    await new Promise((resolve,reject) => {
        const finish = () => {
            if (pc.iceGatheringState !== "complete") return;
            clearTimeout(timer); pc.removeEventListener("icegatheringstatechange",finish); resolve();
        };
        const timer = setTimeout(() => {
            pc.removeEventListener("icegatheringstatechange",finish); reject(Error("本地网络协商超时"));
        },5000);
        pc.addEventListener("icegatheringstatechange",finish); finish();
    });
}

const zoomSlider = byId("zoom-slider");
const zoomValue = byId("zoom-value");
const zoomOutBtn = byId("zoom-out");
const zoomInBtn = byId("zoom-in");
const fitBtn = byId("fit-btn");
const viewerBack = byId("viewer-back");
const toolbarToggle = byId("toolbar-toggle");
let zoomMode = "fit";
let manualZoom = 100;
let renderedDpr = 0;
const smoothBtn = byId("smooth-mode");
const switchMonitor = byId("switch-monitor");
const rateToggle = byId("rate-toggle");
const ratePanel = byId("rate-panel");
const rateOptions = byId("rate-options");
let smooth = false;
let selectedRate = 0, appliedRate = 0, rates = [0];
let badSamples = 0, goodSamples = 0, lastVideoStats;

if (portal) {
    // Keep the connection prompt below wrapped controls and inside the fullscreen element.
    stage.append(byId("portal-overlay"));
    viewer.hidden = false;
    viewer.dataset.state = "idle";
}
if (viewerBack && !portal && document.documentElement.dataset.hasFleet === "false") {
    viewerBack.addEventListener("click", event => {
        event.preventDefault();
        if (session) void end("会话已撤销");
    });
}

// Manual zoom is expressed in screen pixels per decoded pixel, before pinch zoom.
function pinchScale() {
    return window.visualViewport?.scale || 1;
}

function sizeVideo() {
    if (!video.videoWidth || !video.videoHeight || !stage.clientWidth || !stage.clientHeight) return;
    const dpr = window.devicePixelRatio || 1;
    renderedDpr = dpr;
    const screenScale = dpr * pinchScale();
    const {videoWidth: width, videoHeight: height} = video;
    const fitRatio = Math.min(stage.clientWidth / width, stage.clientHeight / height);
    const fit = zoomMode === "fit";
    const manualRatio = zoomMode === "native" ? 1 / screenScale : manualZoom / (100 * dpr);
    const cssRatio = fit ? fitRatio : manualRatio;
    video.classList.toggle("native", !fit);
    video.style.width = width * cssRatio + "px";
    video.style.height = height * cssRatio + "px";

    const percent = Math.round(video.getBoundingClientRect().width * screenScale / width * 100);
    const fitPercent = Math.round(fitRatio * screenScale * 100);
    zoomSlider.min = Math.max(1, Math.min(50, fitPercent, percent));
    zoomSlider.max = Math.max(200, fitPercent, percent);
    zoomSlider.value = percent;
    zoomSlider.setAttribute("aria-valuetext", percent + "%");
    zoomValue.textContent = percent + "%";
}

function setZoom(mode, percent = 100) {
    zoomMode = mode;
    manualZoom = percent / pinchScale();
    const fit = mode === "fit";
    fitBtn.textContent = fit ? "原始" : "适应";
    fitBtn.title = fit ? "切换到原始尺寸（100%）" : "适应窗口，完整显示桌面";
    sizeVideo();
}

new ResizeObserver(sizeVideo).observe(stage);
video.addEventListener("resize", sizeVideo);
window.visualViewport?.addEventListener("resize", sizeVideo);
zoomSlider.oninput = () => setZoom("manual", Number(zoomSlider.value));
zoomOutBtn.onclick = () => setZoom("manual", Math.max(Number(zoomSlider.min), Number(zoomSlider.value) - 10));
zoomInBtn.onclick = () => setZoom("manual", Math.min(Number(zoomSlider.max), Number(zoomSlider.value) + 10));
fitBtn.onclick = () => {
    setZoom(zoomMode === "fit" ? "native" : "fit");
    video.focus({preventScroll:true});
};
function postInput(lease, event) {
    return api("/session/"+lease.id+"/input", "POST", lease.capability,
               lease.stream ? {stream:lease.stream, event} : event);
}

function showRates(open) {
    ratePanel.hidden = !open;
    rateToggle.setAttribute("aria-expanded", String(open));
}
rateToggle.onclick = () => showRates(ratePanel.hidden);

function renderQuality() {
    smoothBtn.setAttribute("aria-pressed", String(smooth));
    for (const button of rateOptions.children) {
        button.disabled = smoothBtn.disabled;
        button.setAttribute("aria-pressed", String(!smooth && Number(button.value) === selectedRate));
    }
    const limited = appliedRate !== selectedRate;
    const label = appliedRate ? appliedRate + " Mbps" : "常规";
    byId("rate-state").textContent = smooth ? "流畅模式" :
        limited ? "网络波动，暂用" + label : selectedRate ? "网络不稳时自动降档" : "";
    rateToggle.textContent = smooth || !selectedRate ? "码率" : (limited ? "↓ " : "") + label;
}

function resetQuality() {
    smooth = false;
    selectedRate = appliedRate = badSamples = goodSamples = 0;
    rates = [0];
    lastVideoStats = undefined;
    smoothBtn.disabled = true;
    rateToggle.hidden = true;
    rateOptions.replaceChildren();
    byId("rate-stats").textContent = "";
    showRates(false);
    renderQuality();
}

function offerRates(offered) {
    if (!Array.isArray(offered)) return;
    rates = [0, ...[10, 15, 20].filter(rate => offered.includes(rate))];
    if (rates.length === 1) return;
    for (const rate of rates) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "viewer-btn";
        button.textContent = rate ? rate + " Mbps" : "常规";
        button.value = String(rate);
        button.onclick = () => setQuality(false, rate);
        rateOptions.append(button);
    }
    rateToggle.hidden = false;
    renderQuality();
}

async function setQuality(enabled, rate, automatic = false) {
    if (!inputReady() || smoothBtn.disabled || !rates.includes(rate)) return;
    const lease = session, pc = peer;
    smoothBtn.disabled = true;
    renderQuality();
    try {
        const event = {type:"quality", smooth:enabled};
        if (!enabled && rate) event.mbps = rate;
        if (automatic) event.automatic = true;
        await postInput(lease, event);
        if (pc !== peer || closing) return;
        smooth = enabled;
        appliedRate = rate;
        if (!automatic) {
            selectedRate = rate;
            byId("viewer-message").textContent = "";
            resetIdleTimer(lease);
        }
    } catch (err) {
        if (pc === peer) byId("viewer-message").textContent = "画质切换失败：" + err.message;
    } finally {
        if (pc === peer && !closing) {
            badSamples = goodSamples = 0;
            smoothBtn.disabled = false;
            renderQuality();
        }
    }
}
smoothBtn.onclick = async () => {
    await setQuality(!smooth, selectedRate);
    if (inputReady()) video.focus({preventScroll:true});
};
function showTools(show) {
    byId("tools").hidden = !show;
    byId("tool-toggle").setAttribute("aria-expanded",String(show));
    if (!show) {
        byId("mobile-keys").hidden = true;
        byId("type-button").setAttribute("aria-expanded","false");
    }
}
byId("tool-toggle").onclick = () => showTools(byId("tools").hidden);
function collapseToolbar(collapsed) {
    viewer.classList.toggle("toolbar-collapsed", collapsed);
    toolbarToggle.setAttribute("aria-expanded", String(!collapsed));
    toolbarToggle.querySelector("span").textContent = collapsed ? "展开顶栏" : "收起顶栏";
    showRates(false);
    showTools(false);
}
toolbarToggle.onclick = () => collapseToolbar(!viewer.classList.contains("toolbar-collapsed"));
function immersive(on) {
    // A delayed fullscreenchange must not undo an expansion during entry.
    if (on && viewer.classList.contains("immersive")) return;
    viewer.classList.toggle("immersive", on);
    toolbarToggle.hidden = !on;
    collapseToolbar(on);
    const label = byId("fullscreen").querySelector(".btn-label");
    if (label) label.textContent = on ? "退出全屏" : "进入全屏";
    else byId("fullscreen").textContent = on ? "退出全屏" : "进入全屏";
}
document.addEventListener("fullscreenchange", () => immersive(document.fullscreenElement === viewer));
byId("fullscreen").onclick = async () => {
    if (document.fullscreenElement === viewer) return document.exitFullscreen().catch(()=>{});
    if (viewer.classList.contains("immersive")) return immersive(false);
    immersive(true);
    try { await viewer.requestFullscreen(); } catch { /* The viewer fills the page on mobile as well. */ }
};
document.addEventListener("keydown", e => {
    if (e.key === "Escape") showRates(false);
    if (e.key === "Escape" && !document.fullscreenElement && viewer.classList.contains("immersive")) immersive(false);
});
byId("type-button").onclick = () => {
    const field = byId("mobile-keys");
    field.hidden = !field.hidden;
    byId("type-button").setAttribute("aria-expanded",String(!field.hidden));
    if (!field.hidden) byId("letters").focus();
};
// WebRTC counters are cumulative. Compare only adjacent samples of the same track.
function videoDelta(now, prev) {
    if (!now || !prev || now.id !== prev.id || now.ssrc !== prev.ssrc) return null;
    const ms = now.timestamp - prev.timestamp;
    if (!(ms >= 250 && ms <= 3000)) return null;
    const delta = name => now[name] - prev[name];
    const bytes = delta("bytesReceived"), packets = delta("packetsReceived");
    if (!(bytes >= 0 && packets >= 0)) return null;
    const repairs = Math.max(0, delta("retransmittedBytesReceived") || 0);
    const fec = Math.max(0, delta("fecBytesReceived") || 0);
    const lost = Math.max(0, delta("packetsLost")); // Late packets can reduce this counter.
    const decoded = delta("framesDecoded");
    return {
        mbps: Math.max(0, bytes - repairs - fec) * 8 / (ms * 1000),
        loss: lost * 100 / (packets + lost),
        retry: repairs * 100 / bytes,
        decode: decoded > 0 ? 1000 * delta("totalDecodeTime") / decoded : NaN,
        packets, ms
    };
}

// Bound the selected profile on sustained congestion. A static desktop cannot
// demonstrate spare capacity. Don't raise the rate from an idle sample.
function adaptRate(sample, rtt) {
    if (!inputReady() || !selectedRate || smooth || smoothBtn.disabled || !sample ||
        !Number.isFinite(sample.loss)) {
        badSamples = goodSamples = 0;
        return;
    }
    const congested = sample.loss >= 2 || rtt >= 200;
    const healthy = sample.loss < 0.5 && rtt < 140 && sample.packets >= 30;
    badSamples = congested ? badSamples + sample.ms : 0;
    goodSamples = healthy ? goodSamples + sample.ms : 0;
    const index = rates.indexOf(appliedRate);
    if (badSamples >= 2500 && index > 0) {
        void setQuality(false, rates[index - 1], true);
    } else if (goodSamples >= 9500 && appliedRate < selectedRate) {
        void setQuality(false, rates[index + 1], true);
    }
}

let updatingStats = false;
async function updateStats() {
    if (!session || !peer || viewer.hidden) return;
    // A monitor change can update pixel density without a layout resize.
    if (video.videoWidth && renderedDpr !== window.devicePixelRatio) sizeVideo();
    if (updatingStats || !video.videoWidth) return;
    const pc = peer;
    updatingStats = true;
    try {
        const reports = await pc.getStats();
        const input = [...reports.values()].find(s => s.type === "inbound-rtp" && s.kind === "video");
        if (pc !== peer) return;
        const metrics = [video.videoWidth + "×" + video.videoHeight];
        if (Number.isFinite(input?.framesPerSecond)) metrics.push(input.framesPerSecond + " fps");
        byId("stream-info").textContent = " · " + metrics.join(" · ");
        const transport = [...reports.values()].find(s => s.type === "transport" && s.selectedCandidatePairId);
        const pair = reports.get(transport?.selectedCandidatePairId);
        const remote = reports.get(pair?.remoteCandidateId);
        const sample = videoDelta(input, lastVideoStats);
        lastVideoStats = input;
        const rtt = pair?.currentRoundTripTime * 1000;
        const network = [];
        if (remote?.protocol) network.push(remote.protocol.toUpperCase());
        if (sample) network.push(sample.mbps.toFixed(1) + " Mbps");
        if (Number.isFinite(rtt)) network.push("往返 " + Math.round(rtt) + " ms");
        byId("transport-info").textContent = network.join(" · ");
        const detail = [...network];
        if (Number.isFinite(sample?.loss)) detail.push("丢包 " + sample.loss.toFixed(2) + "%");
        if (Number.isFinite(sample?.retry) && input.retransmittedBytesReceived != null)
            detail.push("重传 " + sample.retry.toFixed(1) + "%");
        if (Number.isFinite(sample?.decode)) detail.push("解码 " + sample.decode.toFixed(1) + " ms");
        byId("rate-stats").textContent = detail.join(" · ");
        adaptRate(sample, rtt);
    } catch { /* The peer can close during the asynchronous stats call. */ }
    finally { updatingStats = false; }
}
setInterval(updateStats,1000);

function resetIdleTimer(lease) {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => {
        if (session === lease) void end("长时间未操作，控屏已结束。");
    }, lease.leaseSeconds * 1000);
}

async function revokeCurrentLease() {
    if (!session) return;
    await api("/session/"+session.id,"DELETE",portal ? session.capability : credential.value);
    session = null;
}

async function release() {
    clearTimeout(idleTimer);
    generation++;
    inputFault = true;
    clearLocalInput();
    pending.length = 0;
    const oldPeer = peer;
    peer = null;
    oldPeer?.close();
    video.srcObject = null;
    switchMonitor.disabled = true;
    switchMonitor.hidden = true;
    zoomValue.textContent = "—";
    resetQuality();
    byId("viewer-message").textContent = "";
    byId("stream-info").textContent = "";
    byId("transport-info").textContent = "";
    if (document.fullscreenElement === viewer) await document.exitFullscreen().catch(()=>{});
    immersive(false);
    if (portal) {
        viewer.dataset.state = "idle";
        viewer.hidden = false;
        if (start) start.textContent = "重新连接";
    } else {
        delete viewer.dataset.state;
        viewer.hidden = true;
    }
    const mainEl = document.querySelector("main");
    const chromeEl = document.querySelector("header.site-header, aside");
    if (mainEl) mainEl.inert = false;
    if (chromeEl) chromeEl.inert = false;
    working = false;
    if (credential) credential.disabled = false;
    stopButton.disabled = true;
    start.disabled = false;
    // Keep the lease until the target confirms release; a retry must finish it before opening another.
    await revokeCurrentLease();
    if (!portal) await refreshStatus();
}

async function end(message) {
    if (closing) return;
    closing = true; stopButton.disabled = true;
    try {
        await release();
        statusText.textContent = "已断开";
        setNotice(message, "info");
        start.focus();
    } catch (err) {
        statusText.textContent = "已断开";
        setNotice("连接已断开，尚未确认释放。点击重新连接会先释放上一段会话。", "error");
        stopButton.disabled = false;
    } finally { closing = false; }
}

async function connectScreen(lease, attempt, monitor) {
    // Keep the previous ICE connection alive until the agent has accepted the switch.
    const previous = peer;
    const pc = peer = new RTCPeerConnection({iceServers:[]});
    const restoreSmooth = smooth, restoreRate = selectedRate;
    let supportsSmooth = false, firstFrame = false;
    viewer.dataset.state = "connecting";
    statusText.textContent = previous ? "正在切换屏幕" : "正在连接";
    video.srcObject = null;
    resetQuality();
    switchMonitor.disabled = true;
    pending.length = 0;
    clearLocalInput();
    byId("stream-info").textContent = "";
    byId("transport-info").textContent = "";
    byId("viewer-message").textContent = "";
    function ready() {
        if (pc !== peer || !firstFrame || pc.connectionState !== "connected" || viewer.dataset.state === "live") return;
        viewer.dataset.state = "live";
        statusText.textContent = "已连接";
        smoothBtn.disabled = !supportsSmooth;
        renderQuality();
        switchMonitor.disabled = switchMonitor.hidden;
        sizeVideo(); updateStats(); video.focus({preventScroll:true});
        if (previous && supportsSmooth && (restoreSmooth || restoreRate !== selectedRate)) {
            void setQuality(restoreSmooth, rates.includes(restoreRate) ? restoreRate : 0);
        }
    }
    pc.addTransceiver("video",{direction:"recvonly"});
    pc.onconnectionstatechange = () => {
        if (pc !== peer) return;
        if (pc.connectionState === "failed" || pc.connectionState === "disconnected") {
            inputFault = true;
            void end("媒体连接中断，请重新连接。");
        } else ready();
    };
    pc.ontrack = event => {
        if (pc !== peer) return;
        video.srcObject = new MediaStream([event.track]);
        video.requestVideoFrameCallback(() => { firstFrame = true; ready(); });
    };
    try {
        await pc.setLocalDescription(await pc.createOffer());
        await gather(pc);
        if (attempt !== generation) return;
        const answer = await api("/session/"+lease.id+"/offer","POST",lease.capability,
                                 {sdp:pc.localDescription.sdp, monitor, adaptiveVideo:typeof pc.getStats === "function"});
        if (attempt !== generation) return;
        if (monitor && (answer.selected !== monitor || !answer.stream)) throw Error("目标未能切换到所选屏幕。");
        lease.stream = answer.stream;
        supportsSmooth = answer.smoothMode === true;
        if (supportsSmooth) {
            offerRates(answer.videoRatesMbps);
            if (rates.includes(answer.defaultVideoMbps)) {
                selectedRate = appliedRate = answer.defaultVideoMbps;
                renderQuality();
            }
        }
        lease.followNumLock = answer.followNumLock === true;
        const monitors = answer.monitors || [];
        const current = monitors.findIndex(m => m.id === answer.selected);
        switchMonitor.hidden = monitors.length < 2 || current < 0;
        if (!switchMonitor.hidden) {
            const next = monitors[(current + 1) % monitors.length];
            switchMonitor.value = next.id;
            switchMonitor.textContent = `切换屏幕 ${current + 1}/${monitors.length}`;
            switchMonitor.title = `当前屏幕 ${monitors[current].label}，点击切换至 ${next.label}`;
        }
        await pc.setRemoteDescription(answer);
        if (attempt === generation) stopButton.disabled = false;
    } finally {
        previous?.close();
    }
}

switchMonitor.onclick = async () => {
    if (!inputReady() || switchMonitor.disabled || switchMonitor.hidden) return;
    const attempt = ++generation;
    resetIdleTimer(session);
    try {
        await connectScreen(session, attempt, switchMonitor.value);
    } catch (err) {
        if (attempt === generation) await end("屏幕切换失败，请重新连接。" + err.message);
    }
};

document.querySelector("form").onsubmit = async event => {
    event.preventDefault();
    if (portal && window.top !== window) {
        setNotice("请在独立标签页打开桌面。", "error");
        return;
    }
    if (working || closing) return;
    const attempt = ++generation;
    working = true; start.disabled = true;
    if (credential) {
        credential.disabled = true;
        credential.type = "password";
        byId("show-key").setAttribute("aria-pressed","false");
        byId("show-key").setAttribute("aria-label","显示操作凭据");
        byId("show-key").textContent = "显示";
    }
    setNotice(portal ? `正在连接 ${target} 桌面…` : "正在验证操作凭据…", "info");
    if (portal) {
        viewer.dataset.state = "connecting";
        statusText.textContent = "正在连接";
    }
    try {
        await revokeCurrentLease();
        session = await api("/session","POST",credential?.value);
        inputFault = false;
        const lease = session;
        resetIdleTimer(lease);
        setZoom("fit");
        const mainEl = document.querySelector("main");
        const chromeEl = document.querySelector("header.site-header, aside");
        if (mainEl) mainEl.inert = true;
        if (chromeEl) chromeEl.inert = true;
        viewer.hidden = false;
        await connectScreen(lease, attempt);
    } catch (err) {
        if (attempt !== generation) return;
        closing = true;
        try { await release(); } catch { stopButton.disabled = false; }
        finally { closing = false; }
        statusText.textContent = "连接失败";
        setNotice(err.message, "error");
        if (viewer.hidden || portal) (credential || start).focus();
    }
};
stopButton.onclick = () => end("会话已撤销");

const heldKeys = new Set();
const heldButtons = new Set();
const physicalKey = /^(?:Key[A-Z]|Digit[0-9]|F(?:[1-9]|1[0-9]|2[0-4])|Numpad(?:[0-9]|Add|Subtract|Multiply|Divide|Decimal|Comma|Equal|Enter)|NumLock|ScrollLock|IntlBackslash|ContextMenu|PrintScreen|Pause|(?:Shift|Control|Alt|Meta)(?:Left|Right)|Arrow(?:Left|Right|Up|Down)|Escape|Backspace|Tab|Enter|Space|Minus|Equal|BracketLeft|BracketRight|Backslash|Semicolon|Quote|Backquote|Comma|Period|Slash|CapsLock|Insert|Delete|Home|End|PageUp|PageDown)$/;
let pointerId = null, inputFault = false;
let wheelX = 0, wheelY = 0;

function inputReady() {
    return viewer.dataset.state === "live" && !!session && !closing && !inputFault && !stopButton.disabled && peer?.connectionState === "connected";
}

function clearLocalInput() {
    heldKeys.clear();
    heldButtons.clear();
    wheelX = wheelY = 0;
    const captured = pointerId;
    pointerId = null;
    if (captured !== null && video.hasPointerCapture(captured)) video.releasePointerCapture(captured);
}

async function drainInput() {
    if (draining) return;
    draining = true;
    try {
        while (pending.length) {
            const {lease, event} = pending.shift();
            const attempt = generation;
            if (lease !== session) continue;
            try {
                await postInput(lease, event);
            } catch (err) {
                if (lease === session && attempt === generation) {
                    inputFault = true;
                    await end("输入确认失败，已结束控屏：" + err.message);
                }
            }
        }
    } finally { draining = false; }
}

function sendInput(event) {
    if (!inputReady()) return;
    if (event.type !== "releaseall") resetIdleTimer(session);
    const last = pending.at(-1);
    if ((event.type === "move" || event.type === "activity") && last?.event.type === event.type) {
        last.event = event;
        return;
    }
    if (pending.length >= 64) {
        if (event.type === "move" || event.type === "activity") return;
        // Never silently drop a key/button release after its press has reached the host.
        clearLocalInput();
        pending.length = 0;
        pending.push({lease:session, event:{type:"releaseall"}});
        byId("viewer-message").textContent = "输入积压，已释放按键和鼠标，请重新操作。";
    } else {
        pending.push({lease:session, event});
    }
    void drainInput();
}

// Local viewer controls also count as interaction. Background frame and stats events do not.
for (const type of ["click", "input", "keydown"]) {
    viewer.addEventListener(type, event => {
        if (event.isTrusted && event.target !== video && event.target.closest("button, input, select, a")) {
            sendInput({type:"activity"});
        }
    });
}

function releaseInputs() {
    clearLocalInput();
    pending.length = 0;
    sendInput({type:"releaseall"});
}

function position(event) {
    const rect = video.getBoundingClientRect();
    return {
        x:Math.min(799,Math.max(0,Math.floor((event.clientX-rect.left)*800/rect.width))),
        y:Math.min(599,Math.max(0,Math.floor((event.clientY-rect.top)*600/rect.height))),
    };
}

function pointerState(event) {
    const coords = position(event);
    // DOM button numbering is left/middle/right, but the buttons mask is left/right/middle.
    const masks = [1, 4, 2, 8, 16];
    let changed = false;
    for (const [button, mask] of masks.entries()) {
        const down = !!(event.buttons & mask);
        if (heldButtons.has(button) === down) continue;
        if (down) heldButtons.add(button);
        else heldButtons.delete(button);
        sendInput({type:"button", button, down, ...coords});
        changed = true;
    }
    if (!changed) sendInput({type:"move", ...coords});
}

video.onpointerdown = event => {
    if (!inputReady() || !event.isPrimary || event.button > 4) return;
    event.preventDefault();
    video.focus({preventScroll:true});
    pointerId = event.pointerId;
    video.setPointerCapture(pointerId);
    pointerState(event);
};
video.onpointermove = event => {
    if (!inputReady() || !event.isPrimary) return;
    if (pointerId === event.pointerId) pointerState(event);
    else if (pointerId === null && event.buttons === 0) sendInput({type:"move", ...position(event)});
};
video.onpointerup = event => {
    if (event.pointerId !== pointerId) return;
    pointerState(event);
    pointerId = null;
};
video.onpointercancel = video.onlostpointercapture = event => {
    if (event.pointerId === pointerId) releaseInputs();
};
video.oncontextmenu = video.onauxclick = event => event.preventDefault();
video.addEventListener("wheel", event => {
    if (!inputReady()) return;
    event.preventDefault();
    const unit = event.deltaMode === 0 ? 80 : event.deltaMode === 1 ? 3 : 0.25;
    wheelX += event.deltaX / unit;
    wheelY += event.deltaY / unit;
    const dx = Math.max(-8, Math.min(8, Math.trunc(wheelX)));
    const dy = Math.max(-8, Math.min(8, Math.trunc(wheelY)));
    if (!dx && !dy) return;
    wheelX %= 1;
    wheelY %= 1;
    sendInput({type:"move", ...position(event)});
    sendInput({type:"scroll", dx, dy});
}, {passive:false});

video.onkeydown = event => {
    if (!inputReady() || (event.code === "NumLock" && session.followNumLock) || !physicalKey.test(event.code)) return;
    if (event.code === "Escape" && viewer.classList.contains("immersive")) return;
    event.preventDefault();
    if (event.repeat || heldKeys.has(event.code)) return;
    heldKeys.add(event.code);
    const keyEvent = {type:"keyevent", code:event.code, down:true};
    if (session.followNumLock && /^Numpad(?:[0-9]|Decimal)$/.test(event.code)) {
        // Shift can temporarily invert keypad mode on the local OS.
        keyEvent.numLock = event.shiftKey || event.key === "Unidentified"
            ? event.getModifierState("NumLock") : event.key.length === 1;
    }
    sendInput(keyEvent);
};
video.onkeyup = event => {
    if (!heldKeys.delete(event.code)) return;
    event.preventDefault();
    sendInput({type:"keyevent", code:event.code, down:false});
};

video.addEventListener("blur", releaseInputs);
window.addEventListener("blur", releaseInputs);
document.addEventListener("visibilitychange", () => { if (document.hidden) releaseInputs(); });
window.addEventListener("pagehide", () => {
    if (!session) return;
    inputFault = true;
    clearLocalInput();
    pending.length = 0;
    void fetch(apiBase + "/session/" + session.id, {
        method:"DELETE", headers:{Authorization:"Bearer " + (portal ? session.capability : credential.value)}, keepalive:true
    }).catch(() => {});
});
window.addEventListener("pageshow", event => {
    if (event.persisted && session) void end("请重新连接桌面。");
});

byId("letters").oninput = event => {
    if (event.isComposing) return;
    const text = event.target.value;
    event.target.value = "";
    if (!/^[a-z0-9]{1,8}$/.test(text)) {
        byId("viewer-message").textContent = "每次可发送 1 至 8 个小写字母或数字";
        return;
    }
    for (const key of text) sendInput({type:"key",key});
};

for (const shortcutButton of document.querySelectorAll("[data-shortcut]")) {
    shortcutButton.onclick = () => {
        if (!inputReady()) return;
        const codes = shortcutButton.dataset.shortcut.split("+").filter(code => physicalKey.test(code));
        if (!codes.length) return;
        for (const code of codes) sendInput({type:"keyevent", code, down:true});
        for (const code of [...codes].reverse()) sendInput({type:"keyevent", code, down:false});
        video.focus({preventScroll:true});
    };
}
const releaseKeysButton = byId("release-keys");
if (releaseKeysButton) {
    releaseKeysButton.onclick = () => {
        if (!inputReady()) return;
        releaseInputs();
        video.focus({preventScroll:true});
    };
}


// Only a top-level navigation from this portal starts a lease automatically.
// Bookmarks and external links display the same connect button.
if (portal && window.top === window && document.referrer && new URL(document.referrer).origin === location.origin) {
    document.querySelector("form").requestSubmit();
}
