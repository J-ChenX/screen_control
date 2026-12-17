"use strict";
const $ = (id) => document.getElementById(id);
const machines = [
  { name: "echova", os: "Ubuntu", status: "在线", type: "online" },
  { name: "nix", os: "Ubuntu", status: "占用", type: "busy" },
  { name: "Jiang_ChenX", os: "Windows", status: "离线", type: "offline" },
  { name: "lerrem", os: "Ubuntu", status: "本机", type: "local" },
];
const descriptions = {
  online: "可连接桌面，也可传文件",
  busy: "桌面正被占用，可传文件",
  offline: "设备离线，桌面和文件均不可用",
  local: "控制来源，可收发文件",
};
const matchesFilter = {
  all: () => true,
  ready: (machine) => machine.type === "online",
  attention: (machine) => ["offline", "busy"].includes(machine.type),
};
let filter = "all";
const viewer = $("viewer");
const phoneLayout = matchMedia(
  "(pointer: coarse) and (max-width: 720px), (pointer: coarse) and (max-height: 500px)",
);
const portrait = matchMedia("(orientation: portrait)");
let immersiveRevision = 0;
let orientationRequested = false;
function updateLandscapeLayout() {
  viewer.classList.toggle(
    "sideways",
    viewer.classList.contains("expanded") &&
      phoneLayout.matches &&
      portrait.matches,
  );
}
phoneLayout.addEventListener("change", updateLandscapeLayout);
portrait.addEventListener("change", updateLandscapeLayout);
function releaseLandscape() {
  if (!orientationRequested) return;
  orientationRequested = false;
  try {
    screen.orientation.unlock();
  } catch {
    // The document may have already left fullscreen.
  }
}
function setTools(open) {
  viewer.classList.toggle("tools-open", open);
  $("tools-toggle").textContent = open ? "收起工具" : "工具";
  $("tools-toggle").setAttribute("aria-expanded", String(open));
  if (!open) showKeyboard(false);
}
function setImmersive(on) {
  immersiveRevision++;
  if (!on) releaseLandscape();
  viewer.classList.toggle("expanded", on);
  updateLandscapeLayout();
  $("tools-toggle").hidden = !on;
  $("expand").setAttribute("aria-pressed", String(on));
  $("expand").textContent = on ? "退出沉浸视图" : "进入全屏";
  setTools(false);
}
async function enterFullscreen() {
  setImmersive(true);
  const revision = immersiveRevision;
  // The caller runs in the click handler, while browser activation is still available.
  try {
    if (document.fullscreenElement !== viewer && viewer.requestFullscreen) {
      await viewer.requestFullscreen({ navigationUI: "hide" });
    }
  } catch {
    // The viewport-sized viewer also works in browsers that decline native fullscreen.
  }
  if (
    revision !== immersiveRevision ||
    !phoneLayout.matches ||
    !screen.orientation?.lock
  )
    return;
  orientationRequested = true;
  try {
    await screen.orientation.lock("landscape");
  } catch {
    if (revision === immersiveRevision) orientationRequested = false;
    // A portrait viewport already uses the rotated layout when locking is unavailable.
  }
}
function leaveFullscreen() {
  setImmersive(false);
  if (document.fullscreenElement === viewer) {
    document.exitFullscreen().catch(() => {
      if (document.fullscreenElement === viewer) {
        setImmersive(true);
        setTools(true);
        $("expand").textContent = "退出全屏";
      }
    });
  }
}
document.addEventListener("fullscreenchange", () => {
  if (document.fullscreenElement === viewer) {
    if (!viewer.classList.contains("expanded") || currentPage !== "desktop")
      leaveFullscreen();
    else $("expand").textContent = "退出全屏";
  } else if (viewer.classList.contains("expanded")) {
    setImmersive(false);
  }
});
$("expand").onclick = () =>
  viewer.classList.contains("expanded") ? leaveFullscreen() : enterFullscreen();
$("tools-toggle").onclick = () =>
  setTools(!viewer.classList.contains("tools-open"));
document.addEventListener("keydown", (event) => {
  if (
    event.key === "Escape" &&
    !$("confirm").open &&
    viewer.classList.contains("expanded")
  ) {
    leaveFullscreen();
    $("expand").focus();
  }
});
let currentPage;
let awayNotice = "";
let selected = machines[0],
  phase = "idle",
  deadline = 0,
  firstFrame,
  ticker,
  attempt = 0;
const signal = $("signal");
const live = () => phase === "active";
const screenSize = { width: 1280, height: 800 };
function fitScreen() {
  const stage = $("stage");
  if (!stage.clientWidth || !stage.clientHeight) return;
  const horizontal = stage.clientWidth / screenSize.width;
  const vertical = stage.clientHeight / screenSize.height;
  const mode = $("scale").value;
  const scale =
    mode === "native"
      ? 1
      : mode === "fit"
        ? Math.min(horizontal, vertical)
        : Math.max(horizontal, vertical);
  signal.style.width = Math.floor(screenSize.width * scale) + "px";
  signal.style.height = Math.floor(screenSize.height * scale) + "px";
}
function placeScreen() {
  const stage = $("stage");
  fitScreen();
  // Start a cropped view at the editor, leaving a little desktop visible around it.
  stage.scrollLeft = Math.max(0, signal.offsetWidth * 0.085 - 14);
  stage.scrollTop = Math.max(0, signal.offsetHeight * 0.19 - 38);
}
new ResizeObserver(fitScreen).observe($("stage"));
$("scale").onchange = () => {
  placeScreen();
};
function showKeyboard(open) {
  $("touch-keys").hidden = !open;
  $("keyboard").setAttribute("aria-expanded", String(open));
  if (open) $("key-input").focus();
}
$("keyboard").onclick = () => showKeyboard($("touch-keys").hidden);
function countdown() {
  if (!live()) return;
  const remaining = Math.ceil((deadline - Date.now()) / 1000);
  if (remaining <= 0) {
    finish("租约已到期，输入已释放。");
    return;
  }
  $("lease").textContent = remaining + " 秒";
  $("ongoing-label").textContent =
    selected.name + " 控屏中 · 剩余 " + remaining + " 秒";
}
function renderDevice() {
  $("target").textContent = selected.name;
  $("preview-state").textContent = live()
    ? "模拟会话已连接"
    : phase === "starting"
      ? "正在连接"
      : "未连接 · 预览样片";
  $("ongoing").hidden =
    currentPage === "desktop" || (phase === "idle" && !awayNotice);
  $("ongoing").querySelector("a").hidden = phase === "idle";
  $("work-session-action").textContent =
    phase === "idle" ? "关闭提示" : "结束会话";
  if (awayNotice && phase === "idle")
    $("ongoing-label").textContent = awayNotice;
  if (phase === "starting")
    $("ongoing-label").textContent = "正在连接 " + selected.name;
  $("screen-time").textContent = new Intl.DateTimeFormat("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date());
  $("viewer").dataset.phase = phase;
  signal.tabIndex = live() ? 0 : -1;
  $("connect").textContent = live()
    ? "结束会话"
    : phase === "starting"
      ? "取消连接"
      : "连接桌面";

  $("lock").hidden = !live();
  $("keyboard").disabled = !live();
  if (!live() || currentPage !== "desktop") showKeyboard(false);
  if (!live()) $("pointer").hidden = true;
  $("key-input").value = "";

  $("lease").textContent = live() ? "18 秒" : "未持有";
  $("input-state").textContent = live()
    ? "已启用"
    : phase === "starting"
      ? "等待首帧"
      : "已释放";
  countdown();
}
function finish(message) {
  attempt++;
  clearTimeout(firstFrame);
  clearInterval(ticker);
  phase = "idle";
  deadline = 0;
  awayNotice = selected.name + " · " + message;
  if (currentPage === "desktop") {
    history.replaceState(null, "", "#devices");
    route();
  }
  renderDevice();
  $("feedback").textContent = message;
  renderDirectory();
}
function openDesktop(device) {
  if (device.type !== "online") return;
  if (phase !== "idle" && selected !== device) return;
  selected = device;
  location.hash = "desktop";
  if (currentPage !== "desktop") route();
  if (phase === "idle") startSession();
  enterFullscreen();
}
function renderDirectory() {
  const search = $("search").value.trim().toLowerCase();
  const rows = machines.filter(
    (device) =>
      matchesFilter[filter](device) &&
      (device.name + " " + device.os + " " + device.status)
        .toLowerCase()
        .includes(search),
  );
  $("device-list").replaceChildren();
  for (const device of rows) {
    const row = document.createElement("article");
    row.className = "device-row";
    row.dataset.type = device.type;

    row.setAttribute("aria-label", device.name);
    row.innerHTML =
      '<div class="device-identity"><span class="monitor" aria-hidden="true"></span><span><strong></strong><small></small></span></div><div class="device-state"><span class="status"></span><small class="capability"></small></div><button class="ssh-state" aria-controls="diagnostics"></button><div class="actions"><button class="primary">打开桌面</button><button class="secondary">传文件</button></div>';
    const pick = row.querySelector(".device-identity");
    const check = row.querySelector(".ssh-state");
    check.textContent = diagnostics.latestStatus(device.name);
    check.dataset.result = check.textContent.includes("通过")
      ? "ok"
      : check.textContent === "未检测"
        ? "none"
        : "issue";
    check.setAttribute(
      "aria-label",
      device.name + " 的 SSH 连接诊断，" + check.textContent,
    );
    check.onclick = () => {
      diagnostics.selectTarget(device.name);
      revealDetail("diagnostics");
    };
    pick
      .querySelector(".monitor")
      .classList.add(device.type === "online" ? "ready" : device.type);
    pick.querySelector("strong").textContent = device.name;
    pick.querySelector("small").textContent = device.os;
    const status = row.querySelector(".status");
    status.textContent = device.status;
    status.classList.add(device.type);
    row.querySelector(".capability").textContent = descriptions[device.type];
    const [desktop, files] = row.querySelectorAll(".actions button");
    desktop.disabled = device.type !== "online";
    if (phase !== "idle" && selected === device)
      desktop.textContent = "返回控屏";
    desktop.classList.toggle(
      "resume",
      phase !== "idle" && selected === device,
    );
    desktop.onclick = () => openDesktop(device);
    files.disabled = device.type === "offline";
    files.onclick = () => openFiles(device);
    $("device-list").append(row);
  }
  for (const button of document.querySelectorAll("[data-filter]")) {
    button.setAttribute(
      "aria-pressed",
      String(filter === button.dataset.filter),
    );
    button.querySelector("b").textContent = machines.filter(
      matchesFilter[button.dataset.filter],
    ).length;
  }
  $("empty").hidden = rows.length > 0;
  $("result-count").textContent =
    "显示 " + rows.length + " / " + machines.length + " 台";
}
for (const button of document.querySelectorAll("[data-filter]")) {
  button.onclick = () => {
    filter = button.dataset.filter;
    renderDirectory();
  };
}
$("search").oninput = renderDirectory;
$("reset-filter").onclick = () => {
  filter = "all";
  $("search").value = "";
  renderDirectory();
  $("search").focus();
};
function startSession() {
  $("scale").value = "fit";
  placeScreen();
  awayNotice = "";
  phase = "starting";
  const current = ++attempt;
  renderDevice();
  $("feedback").textContent = "正在等待模拟首帧…";
  firstFrame = setTimeout(() => {
    if (current !== attempt) return;
    phase = "active";
    deadline = Date.now() + 18000;
    renderDevice();
    $("feedback").textContent = "";
    if (currentPage === "desktop") signal.focus({ preventScroll: true });
    renderDirectory();
    ticker = setInterval(countdown, 200);
  }, 550);
}
$("connect").onclick = () => {
  if (phase === "idle") {
    startSession();
    enterFullscreen();
  } else finish(live() ? "会话已结束，桌面保持原状。" : "已取消连接。");
};
function inputEcho(text) {
  countdown();
  if (live() && currentPage === "desktop")
    $("feedback").textContent = "模拟输入回显 · " + text;
}
signal.onclick = (event) => {
  countdown();
  if (!live()) return;
  signal.focus({ preventScroll: true });
  const rect = signal.getBoundingClientRect();
  // A clockwise quarter turn maps local +x down the viewport and local +y left.
  const sideways = viewer.classList.contains("sideways");
  const u = (event.clientX - rect.left) / rect.width;
  const v = (event.clientY - rect.top) / rect.height;
  const x = Math.min(
    screenSize.width - 1,
    Math.max(0, Math.floor((sideways ? v : u) * screenSize.width)),
  );
  const y = Math.min(
    screenSize.height - 1,
    Math.max(0, Math.floor((sideways ? 1 - u : v) * screenSize.height)),
  );
  $("pointer").style.left = (100 * x) / screenSize.width + "%";
  $("pointer").style.top = (100 * y) / screenSize.height + "%";
  $("pointer").hidden = false;
  inputEcho("左键 (" + x + ", " + y + ")");
};
function typeInNote(value) {
  countdown();
  if (!live() || currentPage !== "desktop") return;
  const note = $("note-content");
  note.textContent = (note.textContent + value).slice(-512);
  note.parentElement.scrollTop = note.parentElement.scrollHeight;
  inputEcho("按键 " + value);
}
signal.onkeydown = (event) => {
  if (
    /^[a-z0-9]$/.test(event.key) &&
    !event.ctrlKey &&
    !event.metaKey &&
    !event.altKey
  )
    typeInNote(event.key);
};
$("key-input").oninput = (event) => {
  if (event.isComposing) return;
  const field = event.currentTarget;
  const value = field.value;
  field.value = "";
  if (!value || !live()) return;
  if (/^[a-z0-9]+$/.test(value)) typeInNote(value);
  else $("feedback").textContent = "请输入小写英文字母或数字。";
};
function ask(title, body, action) {
  $("dialog-title").textContent = title;
  $("dialog-copy").textContent = body;
  $("dialog-ok").textContent = action;
  const dialog = $("confirm");
  dialog.returnValue = "";
  dialog.showModal();
  return new Promise((resolve) =>
    dialog.addEventListener(
      "close",
      () => resolve(dialog.returnValue === "ok"),
      { once: true },
    ),
  );
}
$("lock").onclick = async () => {
  const current = attempt;
  const ok = await ask(
    "锁屏并结束会话？",
    "将模拟锁定 " + selected.name + " 的桌面并释放输入。",
    "模拟锁屏",
  );
  countdown();
  if (ok && current === attempt && live()) finish("模拟锁屏完成，会话已结束。");
};
renderDevice();
const folders = {
  lerrem: ["会话记录.txt", "显示配置.json"],
  echova: ["桌面清单.txt"],
  nix: ["诊断摘要.txt"],
};
for (const id of ["file-source", "file-dest"]) {
  for (const device of Object.keys(folders))
    $(id).add(new Option(device, device));
}
$("file-dest").value = "echova";
function selectedFiles() {
  return Array.from(
    $("file-list").querySelectorAll("input:checked"),
    (input) => input.value,
  );
}
function renderSelection() {
  const count = selectedFiles().length;
  const src = $("file-source").value,
    dest = $("file-dest").value;
  $("direction").textContent = src + " → " + dest;
  $("selection").textContent = "已选 " + count + " 个文件";
  $("copy-file").textContent = "发送到 " + dest;
  $("copy-file").disabled =
    count === 0 || src === dest || !folders[src] || !folders[dest];
}
function renderFiles() {
  const src = $("file-source").value,
    dest = $("file-dest").value;
  const legend = document.createElement("legend");
  legend.textContent = "选择文件";
  $("file-list").replaceChildren(legend);
  for (const name of folders[src] ?? []) {
    const label = document.createElement("label"),
      input = document.createElement("input");
    input.type = "checkbox";
    input.value = name;
    label.append(input, " " + name);
    $("file-list").append(label);
  }
  $("dest-list").replaceChildren(
    ...(folders[dest] ?? []).map((name) => {
      const li = document.createElement("li");
      li.textContent = name;
      return li;
    }),
  );
  $("file-status").textContent =
    !folders[src] || !folders[dest]
      ? "设备离线，目录暂不可用。"
      : src === dest
        ? "请选择不同的发送设备和接收设备。"
        : "";
  $("file-status").dataset.tone =
    !folders[src] || !folders[dest]
      ? "error"
      : src === dest
        ? "warn"
        : "";
  renderSelection();
}
$("file-list").onchange = renderSelection;
$("file-source").onchange = $("file-dest").onchange = renderFiles;
$("swap").onclick = () => {
  const previous = $("file-source").value;
  $("file-source").value = $("file-dest").value;
  $("file-dest").value = previous;
  renderFiles();
};
$("copy-file").onclick = async () => {
  const names = selectedFiles(),
    dest = $("file-dest").value;
  let received = 0;
  for (const name of names) {
    if (folders[dest].includes(name)) {
      const overwrite = await ask(
        "覆盖同名文件？",
        dest + " 已有「" + name + "」。取消会停止本次发送。",
        "确认覆盖",
      );
      if (!overwrite) break;
    } else {
      folders[dest].push(name);
    }
    received++;
  }
  renderFiles();
  $("file-status").textContent =
    (received === names.length ? "发送完成" : "已停止发送") +
    " · " +
    dest +
    " 已确认接收 " +
    received +
    " / " +
    names.length +
    " 个文件（模拟）。";
  $("file-status").dataset.tone =
    received === names.length ? "ok" : "warn";
};
function openFiles(device) {
  if ($("file-source").value !== device.name) {
    $("file-source").value = device.name;
    $("file-dest").value = device.type === "local" ? "echova" : "lerrem";
    renderFiles();
  }
  location.hash = "files";
}
$("open-files").onclick = () => openFiles(selected);
renderFiles();
const clips = [
  ["测试备注", "Wayland 测试桌面仅接受小写字母和数字。"],
  ["显示参数", "800 × 600\nVP8 · 无音轨"],
];
clips.forEach(([name, value], index) => {
  const button = document.createElement("button");
  button.className = "clip";
  button.textContent = name;
  button.onclick = () => {
    for (const item of $("clip-list").children)
      item.setAttribute("aria-pressed", String(item === button));
    $("clip-text").textContent = value;
  };
  $("clip-list").append(button);
  if (!index) button.click();
  else button.setAttribute("aria-pressed", "false");
});
const diagnostics = initDiagnostics(machines, renderDirectory);
$("file-source-diagnose").onclick = () =>
  diagnostics.selectTarget($("file-source").value);
$("file-diagnose").onclick = () =>
  diagnostics.selectTarget($("file-dest").value);
$("work-session-action").onclick = () => {
  if (phase !== "idle") finish("会话已结束，桌面保持原状。");
  else {
    awayNotice = "";
    renderDevice();
  }
};
function revealDetail(id) {
  const detail = $(id);
  detail.open = true;
  detail.scrollIntoView({ block: "nearest" });
  detail.querySelector("summary").focus({ preventScroll: true });
}
function route() {
  const id = location.hash.slice(1);
  const page =
    id === "desktop"
      ? "desktop"
      : ["files", "clipboard"].includes(id)
        ? "files"
        : "devices";
  const changed = page !== currentPage;
  if (changed && currentPage === "desktop") leaveFullscreen();
  if (page === "desktop") awayNotice = "";
  currentPage = page;
  document.body.classList.toggle("desktop-view", page === "desktop");
  for (const key of ["devices", "desktop", "files"])
    $(key).hidden = page !== key;
  for (const link of document.querySelectorAll(".section-links a")) {
    if (link.hash === "#" + page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (changed) {
    renderDevice();
    if (page === "desktop") requestAnimationFrame(placeScreen);
    else if (page === "devices") renderDirectory();
    window.scrollTo(0, 0);
  }
  document.title =
    $(page).querySelector("h1").textContent + " · Screen Control Next";
  if (["diagnostics", "clipboard", "comparison", "path-panel"].includes(id))
    revealDetail(id);
}
document.querySelector('.section-links a[href="#desktop"]').onclick = (
  event,
) => {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  openDesktop(selected);
};
$("ongoing")
  .querySelector("a")
  .addEventListener("click", (event) => {
    if (
      phase === "idle" ||
      event.ctrlKey ||
      event.metaKey ||
      event.shiftKey ||
      event.altKey
    )
      return;
    event.preventDefault();
    openDesktop(selected);
  });
window.addEventListener("hashchange", route);
route();
