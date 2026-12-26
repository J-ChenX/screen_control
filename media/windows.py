"""One interactive user's selected DXGI display and input seat, owned by one Rust lease."""
import asyncio
import ctypes as ct
from ctypes import wintypes as wt
from fractions import Fraction
import ipaddress
import json
import msvcrt
import os
import sys
import time

# Some optional drivers print startup notices. stdout belongs exclusively to the controller.
protocol = sys.stdout
sys.stdout = sys.stderr

import aioice.ice
import av
import numpy as np
from av.video.reformatter import VideoReformatter
from aiortc import rtcrtpsender
from aiortc.codecs import vpx
from aiortc.codecs.vpx import Vp8Encoder
from aiortc import MediaStreamTrack, RTCConfiguration, RTCPeerConnection, RTCRtpSender, RTCSessionDescription

user32 = ct.WinDLL("user32", use_last_error=True)
user32.SetProcessDpiAwarenessContext.argtypes = [ct.c_void_p]
user32.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
user32.OpenInputDesktop.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
user32.OpenInputDesktop.restype = wt.HANDLE
user32.CloseDesktop.argtypes = [wt.HANDLE]
user32.GetUserObjectInformationW.argtypes = [wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD, ct.POINTER(wt.DWORD)]
TAILNET = ipaddress.IPv4Network("100.64.0.0/10")


def on_user_desktop():
    # Read its name only. Never switch desktops or interact with a privileged/locked desktop.
    handle = user32.OpenInputDesktop(0, False, 1)
    if not handle:
        return False
    try:
        name = ct.create_unicode_buffer(256)
        used = wt.DWORD()
        return bool(user32.GetUserObjectInformationW(handle, 2, name, ct.sizeof(name), ct.byref(used))
                    and name.value.casefold() == "default")
    finally:
        user32.CloseDesktop(handle)


class MouseInput(ct.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("data", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("extra", ct.c_size_t)]


class KeyboardInput(ct.Structure):
    _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD), ("time", wt.DWORD),
                ("extra", ct.c_size_t)]


class InputData(ct.Union):
    _fields_ = [("mouse", MouseInput), ("key", KeyboardInput)]


class WinInput(ct.Structure):
    _fields_ = [("type", wt.DWORD), ("data", InputData)]


user32.SendInput.argtypes = [wt.UINT, ct.POINTER(WinInput), ct.c_int]
user32.SendInput.restype = wt.UINT

# DOM physical codes to Set-1 scan codes. Bit 8 means an extended (E0) key.
scan = {
    "Escape": 1, "Minus": 12, "Equal": 13, "Backspace": 14, "Tab": 15,
    "BracketLeft": 26, "BracketRight": 27, "Enter": 28, "ControlLeft": 29,
    "Semicolon": 39, "Quote": 40, "Backquote": 41, "ShiftLeft": 42, "Backslash": 43,
    "Comma": 51, "Period": 52, "Slash": 53, "ShiftRight": 54, "AltLeft": 56,
    "Space": 57, "CapsLock": 58, "F11": 87, "F12": 88, "ControlRight": 0x11D,
    "AltRight": 0x138, "Home": 0x147, "ArrowUp": 0x148, "PageUp": 0x149,
    "ArrowLeft": 0x14B, "ArrowRight": 0x14D, "End": 0x14F, "ArrowDown": 0x150,
    "PageDown": 0x151, "Insert": 0x152, "Delete": 0x153, "MetaLeft": 0x15B, "MetaRight": 0x15C,
    "Numpad0": 0x52, "Numpad1": 0x4f, "Numpad2": 0x50, "Numpad3": 0x51, "Numpad4": 0x4b,
    "Numpad5": 0x4c, "Numpad6": 0x4d, "Numpad7": 0x47, "Numpad8": 0x48, "Numpad9": 0x49,
    "NumpadMultiply": 0x37, "NumpadSubtract": 0x4a, "NumpadAdd": 0x4e, "NumpadDecimal": 0x53,
    "NumpadEnter": 0x11c, "NumpadDivide": 0x135, "NumpadEqual": 0x59, "NumpadComma": 0x7e,
    "ScrollLock": 0x46, "IntlBackslash": 0x56, "ContextMenu": 0x15d,
    "PrintScreen": 0x137,
}
for first, letters in [(16, "QWERTYUIOP"), (30, "ASDFGHJKL"), (44, "ZXCVBNM")]:
    scan.update({"Key" + c: first + i for i, c in enumerate(letters)})
scan.update({"Digit" + c: 2 + i for i, c in enumerate("1234567890")})
scan.update({"F" + str(n): 58 + n for n in range(1, 11)})
scan.update({"F" + str(n): 0x64 + n - 13 for n in range(13, 24)})
scan["F24"] = 0x76
# (press flag, release flag, mouseData). XBUTTON1 and XBUTTON2 share flags.
buttons = [(0x02, 0x04, 0), (0x20, 0x40, 0), (0x08, 0x10, 0),
           (0x80, 0x100, 1), (0x80, 0x100, 2)]


def inject(event):
    if user32.SendInput(1, ct.byref(event), ct.sizeof(WinInput)) != 1:
        raise OSError("Windows 拒绝向当前用户桌面发送输入")


def mouse(flags, x=0, y=0, data=0):
    inject(WinInput(0, InputData(mouse=MouseInput(x, y, data & 0xFFFFFFFF, flags, 0, 0))))


class Seat:
    def __init__(self):
        self.keys = {}
        self.buttons = set()

    def key(self, code, down):
        if down == (code in self.keys):
            return
        flags = 0 if down else 0x02
        if code == "Pause":
            # Pause uses an E1 sequence, which KEYEVENTF_EXTENDEDKEY cannot encode.
            event = KeyboardInput(0x13, 0, flags, 0, 0)
        elif code == "NumLock":
            # Explicit VK_NUMLOCK distinguishes it from Pause across Windows layouts.
            event = KeyboardInput(0x90, 0x45, flags | 0x01, 0, 0)
        else:
            key = scan[code]
            event = KeyboardInput(0, key & 255, flags | 0x08 | (key >> 8), 0, 0)
        inject(WinInput(1, InputData(key=event)))
        if down:
            self.keys[code] = None
        else:
            del self.keys[code]

    def button(self, button, down):
        if button not in range(len(buttons)):
            raise ValueError("不支持此按钮")
        if down == (button in self.buttons):
            return
        press, release, data = buttons[button]
        mouse(press if down else release, data=data)
        if down:
            self.buttons.add(button)
        else:
            self.buttons.remove(button)

    def release(self):
        for code in reversed(tuple(self.keys)):
            self.key(code, False)
        for button in tuple(self.buttons):
            self.button(button, False)

    def apply(self, event, display):
        kind = event["type"]
        if not on_user_desktop():
            raise OSError("登录桌面已锁定或切换")
        if kind in ("move", "click", "button"):
            x, y = event["x"], event["y"]
            if not (0 <= x < 800 and 0 <= y < 600):
                raise ValueError("指针坐标无效")
            left, top, width, height = display.checked_region()
            vx, vy, vw, vh = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
            px = left - vx + round(x * (width - 1) / 799)
            py = top - vy + round(y * (height - 1) / 599)
            if not (0 <= px < vw and 0 <= py < vh):
                raise OSError("桌面布局已改变，请重新连接")
            # MOUSEEVENTF_VIRTUALDESK maps absolute coordinates across all monitors.
            mouse(0xC001, int((px + 0.5) * 65536 / vw), int((py + 0.5) * 65536 / vh))
            if kind == "click" and 0 not in self.buttons:
                self.button(0, True)
                self.button(0, False)
            elif kind == "button":
                self.button(event["button"], event["down"])
        elif kind == "scroll":
            if event["dy"]:
                mouse(0x0800, data=-event["dy"] * 120)
            if event["dx"]:
                mouse(0x1000, data=event["dx"] * 120)
        elif kind == "keyevent":
            if "numLock" in event:
                message = wt.MSG()
                user32.PeekMessageW(ct.byref(message), None, 0, 0, 0)
                if bool(user32.GetKeyState(0x90) & 1) != event["numLock"]:
                    self.key("NumLock", True)
                    self.key("NumLock", False)
            self.key(event["code"], event["down"])
        elif kind == "key":
            key = event["key"]
            code = ("Key" + key.upper()) if key.isalpha() else ("Digit" + key)
            if code not in self.keys:
                self.key(code, True)
                self.key(code, False)
        elif kind == "releaseall":
            self.release()
        else:
            raise ValueError("未知输入类型")


DEFAULT_CEILING = vpx.MAX_BITRATE


def configure_video():
    # aiortc 1.17 reads both limits from its vpx module. Each lease owns a
    # separate Python process with exactly one video track.
    vpx.MAX_BITRATE = 20_000_000
    # Leave room for RTP extensions, RTX, SRTP and UDP/IP on a 1280-byte tunnel.
    vpx.PACKET_MAX = 1170
    # At 20 Mbps 128 packets cover only about 60 ms. Retain just over 200 ms
    # for NACKs arriving after a burst or a short path interruption.
    rtcrtpsender.RTP_HISTORY_SIZE = max(rtcrtpsender.RTP_HISTORY_SIZE, 512)


class DesktopEncoder(Vp8Encoder):
    def __init__(self, adaptive=False):
        super().__init__()
        self.adaptive = adaptive
        self.network_bitrate = self.target_bitrate
        self.ceiling = DEFAULT_CEILING
        self.smooth_limit = None

    @Vp8Encoder.target_bitrate.setter
    def target_bitrate(self, bitrate):
        # aiortc also forwards unsolicited REMB from some Chrome versions.
        # Never run two competing controllers on the same stream.
        if not self.adaptive:
            self.apply_estimate(bitrate)

    def apply_estimate(self, bitrate):
        self.network_bitrate = bitrate
        target = min(bitrate, self.smooth_limit or self.ceiling)
        Vp8Encoder.target_bitrate.fset(self, target)

    def set_quality(self, smooth, mbps=None):
        ceiling = mbps * 1_000_000 if mbps else DEFAULT_CEILING
        if smooth and self.smooth_limit is None:
            self.smooth_limit = min(self.target_bitrate, DEFAULT_CEILING) // 2
        if not smooth:
            self.smooth_limit = None
        # A new explicit high-rate request may probe above the previous cap.
        # Subsequent congestion feedback can still reduce the rate.
        probe = ceiling > self.ceiling
        self.ceiling = ceiling
        self.apply_estimate(ceiling if probe else self.network_bitrate)


class ReceiverReports:
    """Adjust the VP8 target from fresh RTCP reports, with a bounded recovery step."""

    def __init__(self, now):
        self.last = None
        self.last_update = now
        self.healthy = self.congested = 0

    def update(self, encoder, report, now):
        rate = encoder.target_bitrate
        last = self.last
        if report is None or (last and report.timestamp == last.timestamp):
            # Don't keep a high rate on a path that has stopped reporting.
            if now - self.last_update >= 5:
                self.healthy = self.congested = 0
                encoder.apply_estimate(min(DEFAULT_CEILING, rate // 2))
                self.last_update = now
            return

        self.last, self.last_update = report, now
        rtt, loss = report.roundTripTime, report.fractionLost
        # aiortc reports RTT and jitter in seconds, loss as a fraction.
        severe = loss >= 0.10 or (rtt is not None and rtt >= 0.4)
        busy = loss >= 0.02 or report.jitter >= 0.05 or (rtt is not None and rtt >= 0.2)
        active = last is not None and report.packetsReceived - last.packetsReceived >= 30
        clear = active and loss < 0.005 and report.jitter < 0.03 and rtt is not None and rtt < 0.14
        self.congested = self.congested + 1 if busy else 0
        self.healthy = self.healthy + 1 if clear else 0
        if severe or self.congested >= 2:
            encoder.apply_estimate(rate // 2 if severe else rate * 3 // 4)
            self.congested = 0
        elif self.healthy >= 3 and rate < (encoder.smooth_limit or encoder.ceiling):
            ceiling = encoder.smooth_limit or encoder.ceiling
            step = rate + max(250_000, rate // 4)
            # aiortc 1.17 does not reconfigure libvpx for a change of 10% or
            # less. Don't leave a final 18.75 -> 20 Mbps step that it will skip.
            encoder.apply_estimate(ceiling if 10 * ceiling <= 11 * step else step)
            self.healthy = 0


def stream_size(width, height):
    """Fit the full display into 2560 × 1440, preserving native sizes below the cap."""
    scale = min(2560 / width, 1440 / height)
    if scale >= 1:
        return width, height
    # Round the scaled dimension to the nearest even pixel for 4:2:0 chroma.
    return tuple(max(2, 2 * round(side * scale / 2)) for side in (width, height))


class Display(MediaStreamTrack):
    kind = "video"

    def __init__(self, closed, requested):
        super().__init__()
        if not on_user_desktop():
            raise OSError("请先解锁 Windows 用户桌面")
        import dxcam
        # dxcam 0.3.0's factory supplies the same adapter/output indices as create(),
        # plus DXGI device names and desktop rectangles omitted from output_info().
        factory = dxcam.DXFactory()
        outputs = [(device, index, output) for device, group in enumerate(factory.outputs)
                   for index, output in enumerate(group) if output.attached_to_desktop]
        outputs.sort(key=lambda item: not factory.output_metadata.get(item[2].devicename, (None, False))[1])
        if not outputs:
            raise OSError("未找到可用显示器")
        self.selected = outputs[0][2].devicename if requested is None else requested
        self.monitors = [{"id": out.devicename, "label": out.devicename.rsplit(chr(92), 1)[-1]}
                         for _, _, out in outputs]
        selected = next((item for item in outputs if item[2].devicename == self.selected), None)
        if selected is None:
            raise OSError("所选显示器已断开")
        device, index, self.output = selected
        rect = self.output.desc.DesktopCoordinates
        # DXGI layout checks and pointer mapping always use the physical region.
        self.region = (rect.left, rect.top, *self.output.resolution)
        self.video_size = stream_size(*self.region[2:])
        self.reformatter = VideoReformatter()
        self.camera = dxcam.create(device_idx=device, output_idx=index,
                                   output_color="BGRA", backend="dxgi", processor_backend="numpy")
        self.frame = None
        self.started = time.perf_counter()
        self.deadline = self.started
        self.closed = closed

    def checked_region(self):
        self.output.update_desc()
        rect = self.output.desc.DesktopCoordinates
        if (not self.output.attached_to_desktop or self.output.devicename != self.selected
                or self.region != (rect.left, rect.top, *self.output.resolution)):
            raise OSError("显示器布局已改变，请重新连接")
        return self.region

    async def recv(self):
        try:
            while True:
                # Python 3.12's Windows event-loop clock can tick in 15.6 ms steps.
                # Keep the 30 Hz schedule independent of timer overshoot. Don't
                # accumulate a backlog if capture or encoding missed an interval.
                delay = self.deadline - time.perf_counter()
                if delay > 0:
                    await asyncio.to_thread(time.sleep, delay)
                tick = time.perf_counter()
                if tick - self.deadline >= 1 / 30:
                    self.deadline = tick
                self.deadline += 1 / 30
                if not on_user_desktop():
                    raise OSError("Windows 用户桌面已切换")
                image = self.camera.grab()
                if image is not None:
                    h, w = image.shape[:2]
                    if (w, h) != self.region[2:]:
                        raise OSError("所选显示器分辨率已改变，请重新连接")
                    # Borrow the capture only for this conversion. Retain the independent
                    # YUV frame so a static desktop needs no further scaling.
                    source = av.VideoFrame.from_numpy_buffer(np.ascontiguousarray(image), format="bgra")
                    width, height = self.video_size
                    self.frame = self.reformatter.reformat(
                        source, width=width, height=height, format="yuv420p",
                        interpolation="LANCZOS" if self.video_size != (w, h) else "BILINEAR",
                        threads=4,
                    )
                if self.frame is not None:
                    break
                if time.perf_counter() - self.started > 8:
                    raise OSError("所选显示器未返回 DXGI 帧")
            self.frame.pts = round((time.perf_counter() - self.started) * 90000)
            self.frame.time_base = Fraction(1, 90000)
            return self.frame
        except Exception:
            self.closed.set()
            raise

    def stop(self):
        super().stop()
        if self.camera is not None:
            self.camera.release()
            self.camera = None


def allowed_ip(address):
    try:
        return ipaddress.ip_address(address) in TAILNET
    except ValueError:
        return False


def configure_ice(address):
    if not allowed_ip(address):
        raise ValueError("需要本机 Tailscale 地址")
    # aioice exposes no per-interface host-address option. This private worker
    # lives for one lease; binding the sockets prevents leaking other interfaces.
    aioice.ice.get_host_addresses = lambda use_ipv4, use_ipv6: [address] if use_ipv4 else []
    original = aioice.ice.StunProtocol.datagram_received

    def tailnet_datagram(protocol, packet, endpoint):
        if allowed_ip(endpoint[0]):
            original(protocol, packet, endpoint)

    aioice.ice.StunProtocol.datagram_received = tailnet_datagram


def filter_offer(sdp, adaptive=False):
    lines = []
    for line in sdp.splitlines():
        # Use only one estimator. With the adaptive viewer the sender controls
        # bitrate from RTCP receiver reports. Older viewers keep REMB.
        if adaptive and line.startswith("a=rtcp-fb:") and line.split()[1:] == ["goog-remb"]:
            continue
        if line.startswith("a=candidate:"):
            fields = line.split()
            if len(fields) < 8 or fields[2].lower() != "udp" or not allowed_ip(fields[4]):
                continue
        # A browser can hide its address using mDNS. Its authenticated inbound
        # ICE check to our tailnet socket will create a peer-reflexive candidate.
        if line != "a=end-of-candidates":
            lines.append(line)
    return "\r\n".join(lines) + "\r\n"


async def accept_video_offer(pc, offer, adaptive=False):
    # aiortc applies codec preferences while processing the remote offer.
    video = pc.addTransceiver("video", direction="sendonly")
    video.setCodecPreferences([
        c for c in RTCRtpSender.getCapabilities("video").codecs
        if c.mimeType.lower() in ("video/vp8", "video/rtx")
    ])
    await pc.setRemoteDescription(RTCSessionDescription(filter_offer(offer, adaptive), "offer"))
    if video.mid is None or len([t for t in pc.getTransceivers() if t.kind == "video"]) != 1:
        raise ValueError("只支持单个桌面视频轨")


async def main():
    configure_video()
    configure_ice(os.environ["SCREEN_CONTROL_NEXT_LISTEN"].rsplit(":", 1)[0])
    loop = asyncio.get_running_loop()
    lines = asyncio.Queue()
    closed = asyncio.Event()

    async def read_controller():
        # Anonymous stdin pipes on Windows do not support asyncio's overlapped
        # pipe transport. Peek before reading so desktop/encoder DLL loading
        # and peer callbacks never wait for the next input command.
        kernel = ct.WinDLL("kernel32", use_last_error=True)
        peek = kernel.PeekNamedPipe
        peek.argtypes = [wt.HANDLE, ct.c_void_p, wt.DWORD, ct.c_void_p, ct.POINTER(wt.DWORD), ct.c_void_p]
        handle = msvcrt.get_osfhandle(0)
        available, pending = wt.DWORD(), bytearray()
        try:
            while peek(handle, None, 0, None, ct.byref(available), None):
                if not available.value:
                    await asyncio.sleep(0.008)
                    continue
                chunk = os.read(0, min(8192, available.value))
                if not chunk:
                    break
                pending.extend(chunk)
                while (end := pending.find(b"\n")) >= 0:
                    lines.put_nowait(bytes(pending[:end]))
                    del pending[:end + 1]
        finally:
            lines.put_nowait(None)

    reader = asyncio.create_task(read_controller())
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    seat = Seat()
    display = None

    @pc.on("connectionstatechange")
    async def connection_changed():
        if pc.connectionState in ("failed", "closed"):
            closed.set()

    try:
        request = json.loads(await lines.get())
        offer = request["sdp"]
        if not isinstance(offer, str):
            raise ValueError("无效 SDP")
        default_mbps = request.get("defaultVideoMbps")
        adaptive = request.get("adaptiveVideo") is True or default_mbps is not None
        await accept_video_offer(pc, offer, adaptive)
        display = Display(closed, request["monitor"])
        sender = pc.addTrack(display)
        # aiortc 1.17 has no public sender bitrate setter. This worker negotiates one VP8 track.
        encoder = DesktopEncoder(adaptive=adaptive)
        if default_mbps is not None:
            encoder.set_quality(False, default_mbps)
        sender._RTCRtpSender__encoder = encoder
        await pc.setLocalDescription(await pc.createAnswer())
        print(json.dumps({"sdp": pc.localDescription.sdp, "monitors": display.monitors,
                          "selected": display.selected}), file=protocol, flush=True)
        closed_task = asyncio.create_task(closed.wait())
        line_task = asyncio.create_task(lines.get())
        feedback = ReceiverReports(time.perf_counter())
        next_check = time.perf_counter() + 1
        while not closed.is_set():
            timeout = max(0, next_check - time.perf_counter()) if adaptive else None
            done, _ = await asyncio.wait((line_task, closed_task), timeout=timeout,
                                         return_when=asyncio.FIRST_COMPLETED)
            if closed_task in done:
                line_task.cancel()
                break
            if adaptive and time.perf_counter() >= next_check:
                stats = await sender.getStats()
                report = next((s for s in stats.values() if s.type == "remote-inbound-rtp"), None)
                feedback.update(encoder, report, time.perf_counter())
                next_check = time.perf_counter() + 1
            if line_task not in done:
                continue
            raw = line_task.result()
            if raw is None:
                break
            if pc.connectionState != "connected":
                raise OSError("WebRTC 未连接")
            event = json.loads(raw)
            if event["type"] == "quality":
                encoder.set_quality(event["smooth"], event.get("mbps"))
            else:
                seat.apply(event, display)
            print("true", file=protocol, flush=True)
            line_task = asyncio.create_task(lines.get())
    finally:
        reader.cancel()
        try:
            if on_user_desktop():
                seat.release()
        finally:
            await pc.close()
            if display:
                display.stop()


if __name__ == "__main__":
    asyncio.run(main())
