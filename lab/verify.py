"""从 Chromium 和 GTK 两端交叉核对帧、输入以及主动撤销和到期。"""
import itertools
import json
import os
import platform
import re
import socket
import subprocess
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import websocket

BASE = "http://127.0.0.1:8080"
admin = Path(os.environ["SCREEN_CONTROL_NEXT_ADMIN_FILE"]).read_text().strip()
events = Path("/tmp/fixture.events")


def wait_for(check, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.1)
    raise RuntimeError(f"未达到条件：{check.__name__}")


def tab_socket():
    try:
        tabs = json.load(urlopen("http://127.0.0.1:9222/json/list", timeout=1))
        return next((t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page"), None)
    except OSError:
        return None


ws = websocket.create_connection(wait_for(tab_socket), suppress_origin=True, timeout=10)
ids = itertools.count(1)


def cdp(method, params=None):
    seq = next(ids)
    ws.send(json.dumps({"id": seq, "method": method, "params": params or {}}))
    while True:
        response = json.loads(ws.recv())
        if response.get("id") == seq:
            if "error" in response:
                raise RuntimeError(method + " 失败")
            return response["result"]


def js(expression):
    result = cdp("Runtime.evaluate", {"expression": expression, "awaitPromise": True, "returnByValue": True})
    if "exceptionDetails" in result:
        raise RuntimeError(result["exceptionDetails"]["text"])
    return result["result"].get("value")


def request(method, path, token, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = Request(BASE + path, method=method, data=data, headers={
        "Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=5) as response:
            return response.status
    except HTTPError as error:
        return error.code


def frames():
    return js("""(async () => {
        for (const s of (await peer.getStats()).values())
            if(s.type === 'inbound-rtp' && s.kind === 'video') return s.framesDecoded || 0;
        return 0;
    })()""")


def verify_vp8_repair():
    # A connected peer can still show a single frozen frame when the answer lacks RTX.
    sdp = js("peer.remoteDescription.sdp").lower()
    codecs = dict(re.findall(r"^a=rtpmap:(\d+) (\w+)/90000\s*$", sdp, re.M))
    vp8 = next(pt for pt, codec in codecs.items() if codec == "vp8")
    assert f"a=rtcp-fb:{vp8} nack" in sdp.splitlines(), "未协商 VP8 丢包反馈"
    assert any(codec == "rtx" and re.search(rf"^a=fmtp:{pt} apt={vp8}(?:;|\s*$)", sdp, re.M)
               for pt, codec in codecs.items()), "未协商 VP8 重传"


def connect():
    cdp("Page.navigate", {"url": BASE + "/"})
    wait_for(lambda: js("document.readyState==='complete' && !!document.querySelector('#start')"))
    js("credential.value=" + json.dumps(admin) + "; start.click()")
    started = time.monotonic()

    def first_frame():
        status = js("statusText.textContent")
        if status.startswith("请求失败") or "超时" in status:
            raise RuntimeError(status)
        return status == "已连接" and js("!stopButton.disabled")

    wait_for(first_frame, 20)
    latency = round((time.monotonic() - started) * 1000)
    verify_vp8_repair()
    return js("session"), latency


def verify_stopped():
    # 保持浏览器接收端打开，给已在途的帧留出排空时间。
    time.sleep(0.8)
    heartbeat = Path("/tmp/fixture.heartbeat")
    stamp = heartbeat.stat().st_mtime_ns
    before = frames()
    time.sleep(1.5)
    assert before > 0 and frames() == before, "撤销后仍在解码新帧"
    assert heartbeat.stat().st_mtime_ns > stamp, "测试图案停止更新"
    return before


def sample_color():
    return js("""(() => {
        const c=document.createElement('canvas'); c.width=1; c.height=1;
        const ctx=c.getContext('2d'); ctx.drawImage(video,100,100,1,1,0,0,1,1);
        return Array.from(ctx.getImageData(0,0,1,1).data).slice(0,3);
    })()""")


wait_for(lambda: events.exists() and "GdkWaylandDisplay" in events.read_text())
assert request("POST", "/session", "invalid") == 403
lease, latency = connect()
path = "/session/" + lease["id"]
cap = lease["capability"]
assert request("POST", "/session", admin) == 409
assert request("POST", path+"/input", "invalid", {"type": "key", "key": "z"}) == 403
first = frames()
wait_for(lambda: frames() >= first + 6)
green = wait_for(lambda: (rgb if (rgb := sample_color())[1] > rgb[0]+75 else None))
purple = wait_for(lambda: (rgb if (rgb := sample_color())[0] > rgb[1]+75 else None))
assert js("video.videoWidth===800 && video.videoHeight===600 && video.srcObject.getAudioTracks().length===0")
pair = js("""(async () => {
    const stats=await peer.getStats();
    for(const t of stats.values()) if(t.type==='transport' && t.selectedCandidatePairId) {
        const remote=stats.get(stats.get(t.selectedCandidatePairId).remoteCandidateId);
        return {type:remote.candidateType, protocol:remote.protocol, address:remote.address};
    }
})()""")
assert pair and pair["type"] == "host" and pair["protocol"] == "udp"
assert pair.pop("address") == socket.gethostbyname(socket.gethostname()), "媒体对端未匹配实验容器"
rect = js("(() => {const r=video.getBoundingClientRect();return {x:r.x+r.width*0.3,y:r.y+r.height*0.4};})()")
cdp("Input.dispatchMouseEvent", {"type":"mouseMoved", **rect})
def move_arrived():
    for line in events.read_text().splitlines():
        fields = line.split()
        if fields[0] == "move" and all(abs(int(v)-240)<=3 for v in fields[1:]):
            return line
    return None
move = wait_for(move_arrived, 4)
for event in ["mousePressed", "mouseReleased"]:
    cdp("Input.dispatchMouseEvent", {"type": event, "button": "left", "clickCount": 1, **rect})
wait_for(lambda: any(line.startswith("click ") for line in events.read_text().splitlines()))
click = next(line for line in events.read_text().splitlines() if line.startswith("click "))
_, cx, cy = click.split()
assert abs(int(cx)-240) <= 3 and abs(int(cy)-240) <= 3, click
for event in ["keyDown", "keyUp"]:
    cdp("Input.dispatchKeyEvent", {"type": event, "key": "k", "code": "KeyK", "windowsVirtualKeyCode": 75})
wait_for(lambda: "key k" in events.read_text().splitlines())
def press_key(event, key, code, vk, modifiers=0):
    cdp("Input.dispatchKeyEvent", {"type": event, "key": key, "code": code,
                                   "windowsVirtualKeyCode": vk, "modifiers": modifiers})

press_key("keyDown", "Shift", "ShiftLeft", 16, 8)
press_key("keyDown", "K", "KeyK", 75, 8)
press_key("keyUp", "K", "KeyK", 75, 8)
press_key("keyUp", "Shift", "ShiftLeft", 16)
wait_for(lambda: "key K" in events.read_text().splitlines())
def tap_key(code, key, vk):
    for event in ("keyDown", "keyUp"):
        press_key(event, key, code, vk)

def keypad_zero(local_key, target_symbol):
    start = len(events.read_text())
    tap_key("Numpad0", local_key, 96)
    return wait_for(lambda: next((line for line in events.read_text()[start:].splitlines()
                                  if line == "key " + target_symbol), None))

assert js("!document.querySelector('[data-shortcut=NumLock]')")
assert js("statusText.previousElementSibling.classList.contains('viewer-host')")
initial_zero = keypad_zero("0", "KP_0")
other_zero = keypad_zero("Insert", "KP_Insert")
keypad_events = []
for code, key, vk, symbol in [
    *((f"Numpad{i}", str(i), 96 + i, f"KP_{i}") for i in range(10)),
    ("NumpadDecimal", ".", 110, "KP_Decimal"), ("NumpadAdd", "+", 107, "KP_Add"),
    ("NumpadSubtract", "-", 109, "KP_Subtract"), ("NumpadMultiply", "*", 106, "KP_Multiply"),
    ("NumpadDivide", "/", 111, "KP_Divide"), ("NumpadEnter", "Enter", 13, "KP_Enter"),
]:
    start = len(events.read_text())
    tap_key(code, key, vk)
    wait_for(lambda: "key " + symbol in events.read_text()[start:].splitlines())
    keypad_events.append(symbol)

for event in ("mousePressed", "mouseReleased"):
    cdp("Input.dispatchMouseEvent", {"type": event, "button": "right", "clickCount": 1, **rect})
wait_for(lambda: "button3 " in events.read_text())
for button, number in (("middle", 2), ("back", 8), ("forward", 9)):
    for event in ("mousePressed", "mouseReleased"):
        cdp("Input.dispatchMouseEvent", {"type": event, "button": button, "clickCount": 1, **rect})
    wait_for(lambda: f"button{number} " in events.read_text())
cdp("Input.dispatchMouseEvent", {"type": "mouseWheel", "deltaX": 0, "deltaY": 120, **rect})
wait_for(lambda: "scroll " in events.read_text())
assert js("switchMonitor.offsetWidth > 0 && byId('tool-toggle').offsetWidth === 0")
secondary = js("switchMonitor.value")

def switch_monitor(width, height):
    js("switchMonitor.click(); switchMonitor.click()")
    wait_for(lambda: js(f"inputReady() && video.videoWidth === {width} && video.videoHeight === {height}"))
    assert js("session.id") == lease["id"]

cdp("Emulation.setDeviceMetricsOverride", {"width":360,"height":740,"deviceScaleFactor":2,"mobile":True})
assert js("byId('tool-toggle').offsetWidth === 0")
cdp("Emulation.setTouchEmulationEnabled", {"enabled":True})
assert js("byId('tool-toggle').offsetWidth > 0 && byId('tools').hidden")
js("immersive(true); byId('tool-toggle').click()")
assert js("byId('tools').offsetWidth > 0 && byId('tool-toggle').offsetWidth > 0")
assert js("!byId('tools').querySelector('select') && fitBtn.offsetWidth > 0")
js("fitBtn.click()")
assert js("zoomMode === 'native' && fitBtn.textContent === '适应'")
js("fitBtn.click(); immersive(false)")
assert js("zoomMode === 'fit' && fitBtn.textContent === '原始'")
assert js("switchMonitor.offsetWidth > 0 && switchMonitor.getBoundingClientRect().right <= innerWidth")
switch_monitor(640, 480)
verify_vp8_repair()
# The secondary fixture never changes colour. A lost initial frame must not
# force the viewer to wait until a user moves the mouse.
static_start = frames()
wait_for(lambda: frames() >= static_start + 3, 4)
primary = js("switchMonitor.value")
assert primary != secondary
assert request("POST", path+"/input", cap, {"type":"click","x":0,"y":0}) == 409
secondary_stream = js("session.stream")
point = js("(() => { const r=video.getBoundingClientRect(); return {x:r.x+r.width/2, y:r.y+r.height/2}; })()")
rgb = sample_color()
assert rgb[2] > rgb[0] + 120, rgb
cdp("Input.dispatchMouseEvent", {"type":"mouseMoved", **point})
for event in ("mousePressed", "mouseReleased"):
    cdp("Input.dispatchMouseEvent", {"type":event, "button":"left", "clickCount":1, **point})
secondary_click = wait_for(lambda: next((line for line in events.read_text().splitlines()
                                        if line.startswith("secondary ")), None))
_, sx, sy = secondary_click.split()
assert abs(int(sx) - 320) <= 3 and abs(int(sy) - 240) <= 3, secondary_click
cdp("Emulation.clearDeviceMetricsOverride")
cdp("Emulation.setTouchEmulationEnabled", {"enabled":False})
switch_monitor(800, 600)
assert js("switchMonitor.value") == secondary
assert request("POST", path+"/input", cap, {"stream":secondary_stream,"event":{"type":"releaseall"}}) == 409
wait_for(lambda: frames() >= 3)
expected = events.read_text()
assert request("DELETE", path, cap) == 403
assert request("DELETE", path, admin) == 204
assert request("DELETE", path, admin) == 204
stopped = verify_stopped()
assert request("POST", path+"/input", cap, {"type": "key", "key": "z"}) == 403
assert request("POST", path+"/offer", cap, {"sdp": "old"}) == 403
assert events.read_text() == expected
second, _ = connect()
second_started = time.monotonic()
assert second["id"] != lease["id"] and second["capability"] != cap
assert request("DELETE", path, admin) == 204
assert request("POST", "/session/"+second["id"]+"/input", cap, {"type":"key","key":"z"}) == 403
wait_for(lambda: frames() >= 6)
second_path = "/session/" + second["id"]
idle_limit = second["leaseSeconds"]
time.sleep(idle_limit / 2)
cdp("Input.dispatchMouseEvent", {"type":"mouseMoved", "x":rect["x"] + 10, "y":rect["y"] + 8})
wait_for(lambda: events.read_text() != expected)
expected = events.read_text()
# Simulate a suspended browser timer to test independent agent cleanup.
js("clearTimeout(idleTimer)")
time.sleep(max(0, second_started + idle_limit + 1 - time.monotonic()))
assert request("POST", second_path+"/input", second["capability"], {"type":"releaseall"}) == 204
# 用无效坐标检查租约状态，避免在等待到期时改变桌面。
def expired():
    return request("POST", second_path+"/input", second["capability"], {"type":"click","x":900,"y":0}) == 403
wait_for(expired, int(os.environ["SCREEN_CONTROL_NEXT_TTL"])+3)
assert time.monotonic() - second_started < 2 * idle_limit, "释放按键误续期"
expired_frames = verify_stopped()
assert request("POST", second_path+"/input", second["capability"], {"type":"key","key":"z"}) == 403
assert events.read_text() == expected
# Exercise the actual browser timer, including a local toolbar interaction.
cdp("Emulation.setDeviceMetricsOverride", {"width":1600,"height":900,"deviceScaleFactor":1,"mobile":False})
third, _ = connect()
third_started = time.monotonic()
cdp("Emulation.setDeviceMetricsOverride", {"width":360,"height":740,"deviceScaleFactor":2,"mobile":False})
assert js("""[statusText, fitBtn, smoothBtn, stopButton].every(el => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.left >= 0 && r.right <= innerWidth;
})""")
# Page dimensions are CSS pixels. Native size matches decoded device pixels at fractional DPR.
cdp("Emulation.setDeviceMetricsOverride", {"width":1600,"height":900,"deviceScaleFactor":1.25,"mobile":False})
js("fitBtn.click()")
wait_for(lambda: js("video.getBoundingClientRect().width === 640 && video.getBoundingClientRect().height === 480 && zoomValue.textContent === '100%'"))
cdp("Emulation.setDeviceMetricsOverride", {"width":1600,"height":900,"deviceScaleFactor":2,"mobile":False})
wait_for(lambda: js("video.getBoundingClientRect().width === 400 && zoomValue.textContent === '100%'"))
js("fitBtn.click()")
wait_for(lambda: js("Number(zoomSlider.value) === Math.round(video.getBoundingClientRect().width * devicePixelRatio / video.videoWidth * 100) && zoomValue.textContent === zoomSlider.value + '%'"))
js("smoothBtn.click()")
wait_for(lambda: js("video.videoWidth === 800 && video.videoHeight === 600 && smoothBtn.getAttribute('aria-pressed') === 'true'"))
smooth_frames = frames()
wait_for(lambda: frames() >= smooth_frames + 5)
js("fitBtn.click()")
wait_for(lambda: js("video.getBoundingClientRect().width === 400 && zoomValue.textContent === '100%'"))
js("smoothBtn.click()")
wait_for(lambda: js("video.videoWidth === 800 && video.videoHeight === 600 && smoothBtn.getAttribute('aria-pressed') === 'false'"))
assert js("video.getBoundingClientRect().width === 400 && fitBtn.textContent === '适应'")
assert js("!document.querySelector('#remaining')")
time.sleep(idle_limit / 2)
tool = js("(() => {const r=byId('zoom-in').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()")
for event in ("mousePressed", "mouseReleased"):
    cdp("Input.dispatchMouseEvent", {"type":event, "button":"left", "clickCount":1, **tool})
wait_for(lambda: js("zoomMode === 'manual'"))
time.sleep(max(0, third_started + idle_limit + 1 - time.monotonic()))
assert js("!!session && !!video.videoWidth")
wait_for(lambda: js("!session && byId('notice').textContent.includes('未操作')"), idle_limit)
assert request("POST", "/session/"+third["id"]+"/input", third["capability"], {"type":"releaseall"}) == 403
print(json.dumps({
    "environment": {"os": platform.freedesktop_os_release()["PRETTY_NAME"],
                    "shell": subprocess.check_output(["gnome-shell","--version"],text=True).strip(),
                    "gstreamer": subprocess.check_output(["gst-launch-1.0","--version"],text=True).splitlines()[0],
                    "browser": cdp("Browser.getVersion")["product"]},
    "monitorSwitch": [primary, secondary, primary], "secondaryClick": secondary_click,
    "display": "GdkWaylandDisplay", "pixels": [800,600], "audioTracks": 0,
    "vp8Rtx": True, "staticRefresh": True,
    "firstFrameObservedMs": latency, "sampleColors": [green,purple], "remoteCandidate": pair,
    "keypadEvents": keypad_events, "keypadModes": [initial_zero, other_zero],
    "targetEvents": [move,click,"key k","key K"] + [
        line for line in expected.splitlines() if line.startswith(("button", "scroll "))],
    "decodedAfterRevokeDrain": stopped,
    "decodedAfterExpiryDrain": expired_frames, "newFramesDuringEach1500msWindow": 0,
    "oldInputAndOffer": 403, "newLeaseReceivedVideo": True, "peerMatchedContainer": True, "leaseSeconds": int(os.environ["SCREEN_CONTROL_NEXT_TTL"])
}, ensure_ascii=False))
