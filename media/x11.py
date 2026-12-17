"""Stream the active local GNOME/Xorg session and apply its lease's input using XTest."""

import ctypes
import ipaddress
import json
import os
import re
import sys

import gi
from Xlib import X, XK, display
from Xlib.ext import xtest

gi.require_version("Gst", "1.0")
gi.require_version("GstSdp", "1.0")
gi.require_version("GstWebRTC", "1.0")
from gi.repository import Gio, GLib, Gst, GstSdp, GstWebRTC


LOGIN = "org.freedesktop.login1"
SAVER = "org.gnome.ScreenSaver"
PROPERTIES = "org.freedesktop.DBus.Properties"


def call(bus, name, path, interface, method, args=None):
    reply = bus.call_sync(name, path, interface, method, args, None,
                          Gio.DBusCallFlags.NO_AUTO_START, 500, None)
    return reply.unpack()[0]


class DesktopGuard:
    """Use both logind's foreground session and GNOME's live screen shield."""

    def __init__(self):
        self.share_lock_screen = os.environ.get("SCREEN_CONTROL_NEXT_SHARE_LOCK_SCREEN") == "1"
        self.system = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.session = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        user = call(self.system, LOGIN, "/org/freedesktop/login1", LOGIN + ".Manager",
                    "GetUser", GLib.Variant("(u)", (os.getuid(),)))
        _, self.path = call(self.system, LOGIN, user, PROPERTIES, "Get",
                            GLib.Variant("(ss)", (LOGIN + ".User", "Display")))
        self.require_shareable()

    def require_shareable(self):
        props = call(self.system, LOGIN, self.path, PROPERTIES, "GetAll",
                     GLib.Variant("(s)", (LOGIN + ".Session",)))
        if (not props["Active"] or props["Remote"] or props["Class"] != "user"
                or props["Type"] != "x11" or props["User"][0] != os.getuid()):
            raise RuntimeError("X11 桌面不是当前用户的本机前台会话")
        if not self.share_lock_screen and (props["LockedHint"] or
                call(self.session, SAVER, "/org/gnome/ScreenSaver", SAVER, "GetActive")):
            raise RuntimeError("X11 桌面已锁定，请在目标设备解锁")


# DOM physical key codes on the Linux Xorg evdev keyboard (evdev code + 8).
KEYS = {
    "Escape": 1, "Minus": 12, "Equal": 13, "Backspace": 14, "Tab": 15,
    "BracketLeft": 26, "BracketRight": 27, "Enter": 28, "ControlLeft": 29,
    "Semicolon": 39, "Quote": 40, "Backquote": 41, "ShiftLeft": 42,
    "Backslash": 43, "Comma": 51, "Period": 52, "Slash": 53, "ShiftRight": 54,
    "AltLeft": 56, "Space": 57, "CapsLock": 58, "F11": 87, "F12": 88,
    "ControlRight": 97, "AltRight": 100, "Home": 102, "ArrowUp": 103,
    "PageUp": 104, "ArrowLeft": 105, "ArrowRight": 106, "End": 107,
    "ArrowDown": 108, "PageDown": 109, "Insert": 110, "Delete": 111,
    "MetaLeft": 125, "MetaRight": 126,
    "Numpad0": 82, "Numpad1": 79, "Numpad2": 80, "Numpad3": 81, "Numpad4": 75, "Numpad5": 76,
    "Numpad6": 77, "Numpad7": 71, "Numpad8": 72, "Numpad9": 73, "NumpadMultiply": 55,
    "NumpadSubtract": 74, "NumpadAdd": 78, "NumpadDecimal": 83, "NumpadEnter": 96,
    "NumpadDivide": 98, "NumpadEqual": 117, "NumpadComma": 121, "NumLock": 69, "ScrollLock": 70,
    "IntlBackslash": 86, "ContextMenu": 127, "PrintScreen": 99, "Pause": 119,
}
for row, first in (("QWERTYUIOP", 16), ("ASDFGHJKL", 30), ("ZXCVBNM", 44)):
    KEYS.update({"Key" + ch: first + i for i, ch in enumerate(row)})
KEYS.update({"Digit" + ch: 2 + i for i, ch in enumerate("1234567890")})
KEYS.update({"F" + str(i): 58 + i for i in range(1, 11)})
KEYS.update({"F" + str(i): 183 + i - 13 for i in range(13, 25)})


class XSeat:
    def __init__(self, requested):
        self.display = display.Display()
        if not self.display.has_extension("XTEST"):
            raise RuntimeError("X server has no XTEST")
        self.root = self.display.screen().root
        regions = self.regions()
        self.selected = next(iter(regions)) if requested is None else requested
        if self.selected not in regions:
            raise RuntimeError("所选显示器已断开")
        self.region = regions[self.selected]
        self.monitors = [{"id": name, "label": name} for name in regions]
        self.held = set()
        lock_key = self.display.keysym_to_keycode(XK.string_to_keysym("Num_Lock"))
        self.num_lock_mask = next((1 << i for i, keys in enumerate(self.display.get_modifier_mapping())
                                   if lock_key in keys), 0)

    def regions(self):
        regions = {}
        if self.display.has_extension("RANDR"):
            resources = self.root.xrandr_get_screen_resources_current()
            primary = self.root.xrandr_get_output_primary().output
            outputs = sorted(resources.outputs, key=lambda output: output != primary)
            for output in outputs:
                info = self.display.xrandr_get_output_info(output, resources.config_timestamp)
                if info.crtc:
                    crtc = self.display.xrandr_get_crtc_info(info.crtc, resources.config_timestamp)
                    if crtc.width and crtc.height:
                        name = info.name.decode() if isinstance(info.name, bytes) else info.name
                        regions[name] = crtc.x, crtc.y, crtc.width, crtc.height
        if regions:
            return regions
        geometry = self.root.get_geometry()
        return {"默认屏幕": (0, 0, geometry.width, geometry.height)}

    def change(self, family, code, down):
        item = (family, code)
        if down == (item in self.held):
            return
        press, release = ((X.ButtonPress, X.ButtonRelease) if family == "button"
                          else (X.KeyPress, X.KeyRelease))
        xtest.fake_input(self.display, press if down else release, code)
        if down:
            self.held.add(item)
        else:
            self.held.remove(item)

    def tap(self, family, code):
        if (family, code) not in self.held:
            self.change(family, code, True)
            self.change(family, code, False)

    def release_all(self):
        for family, code in list(self.held):
            self.change(family, code, False)
        self.display.sync()

    def send(self, event):
        kind = event["type"]
        if kind in ("move", "click", "button"):
            if self.regions().get(self.selected) != self.region:
                raise RuntimeError("显示器尺寸已变化，请重新连接")
            left, top, width, height = self.region
            x = left + round(event["x"] * (width - 1) / 799)
            y = top + round(event["y"] * (height - 1) / 599)
            xtest.fake_input(self.display, X.MotionNotify, root=self.root, x=x, y=y)
        if kind == "button":
            self.change("button", (1, 2, 3, 8, 9)[event["button"]], event["down"])
        elif kind == "click":
            self.tap("button", 1)
        elif kind == "keyevent":
            if "numLock" in event and self.num_lock_mask:
                locked = bool(self.root.query_pointer().mask & self.num_lock_mask)
                if locked != event["numLock"]:
                    self.tap("key", 8 + KEYS["NumLock"])
            self.change("key", 8 + KEYS[event["code"]], event["down"])
        elif kind == "key":
            char = event["key"]
            code = ("Digit" if char.isdigit() else "Key") + char.upper()
            self.tap("key", 8 + KEYS[code])
        elif kind == "scroll":
            for delta, neg, pos in ((event["dx"], 6, 7), (event["dy"], 4, 5)):
                for _ in range(abs(delta)):
                    self.tap("button", neg if delta < 0 else pos)
        elif kind == "releaseall":
            self.release_all()
        elif kind != "move":
            raise ValueError("unknown input type")
        self.display.sync()


def promise_call(peer, method, *args):
    promise = Gst.Promise.new()
    peer.emit(method, *args, promise)
    if promise.wait() != Gst.PromiseResult.REPLIED:
        raise RuntimeError(method + " failed")
    reply = promise.get_reply()
    if reply is not None and reply.has_field("error"):
        raise RuntimeError(str(reply.get_value("error")))
    return reply


def tailnet_candidates(offer, remote_ip):
    """For Jammy libnice, resolve browser-only mDNS ports on the direct signaling peer."""
    try:
        peer_ip = ipaddress.IPv4Address(remote_ip)
    except ipaddress.AddressValueError:
        return offer, []
    if peer_ip not in ipaddress.IPv4Network("100.64.0.0/10"):
        return offer, []

    lines, candidates = [], []
    media_index, video = -1, False
    for line in offer.splitlines(keepends=True):
        if line.startswith("m="):
            media_index += 1
            video = line.startswith("m=video ")
        if video and line.startswith("a=candidate:"):
            fields = line.rstrip().split()
            if (len(fields) >= 8 and fields[1] == "1" and fields[2].lower() == "udp"
                    and fields[4].lower().endswith(".local") and fields[6:8] == ["typ", "host"]
                    and len(fields[5]) <= 5 and fields[5].isascii() and fields[5].isdigit()
                    and 0 < int(fields[5]) <= 65535):
                fields[4] = str(peer_ip)
                candidate = (media_index, " ".join(fields)[2:])
                if candidate not in candidates:
                    candidates.append(candidate)
                continue
        lines.append(line)
    return "".join(lines), candidates


def stream(guard, seat, offer, listen, remote_ip=None):
    offer, candidates = tailnet_candidates(offer, remote_ip)
    payload = re.search(r"^a=rtpmap:(\d+) VP8/90000\s*$", offer, re.M | re.I)
    if not payload or not 96 <= int(payload[1]) <= 127:
        raise ValueError("浏览器缺少 VP8")
    pt = int(payload[1])
    left, top, width, height = seat.region
    normal_bitrate = 3_500_000
    # The browser already shows the local cursor. An embedded X11 pointer trails it.
    pipeline = Gst.parse_launch(
        f"ximagesrc name=desktop startx={left} starty={top} endx={left + width - 1} endy={top + height - 1} "
        "use-damage=false show-pointer=false ! video/x-raw,framerate=20/1 "
        "! queue leaky=downstream max-size-buffers=1 ! videoconvert ! video/x-raw,format=I420 "
        f"! vp8enc name=encoder deadline=1 cpu-used=8 threads=4 keyframe-max-dist=30 target-bitrate={normal_bitrate} "
        f"! rtpvp8pay mtu=1200 pt={pt} picture-id-mode=15-bit "
        f"! application/x-rtp,media=video,encoding-name=VP8,payload={pt},clock-rate=90000 "
        "! webrtcbin name=peer bundle-policy=max-bundle"
    )
    peer = pipeline.get_by_name("peer")
    # Leave room for SRTP/UDP/IP on the 1280-byte tunnel and negotiate RTX before answering.
    peer.emit("get-transceiver", 0).set_property("do-nack", True)
    ice = peer.get_property("ice-agent")
    # Jammy webrtcbin keeps a floating ICE reference. PyGObject sinks it on
    # first access, so keep the bin's reference until its dispose handler runs.
    if Gst.Registry.get().find_plugin("webrtc").get_version() == "1.20.3" and ice.__grefcount__ == 1:
        ice._ref()
    if not ice.emit("add-local-ip-address", listen.split(":")[0]):
        raise RuntimeError("无法绑定 Tailscale 媒体地址")

    loop = GLib.MainLoop()
    answered = False
    stopped = False

    def stop(reason=None):
        nonlocal stopped
        if not stopped:
            stopped = True
            if reason:
                print(reason, file=sys.stderr, flush=True)
            GLib.idle_add(loop.quit)
        return False

    def check_frame(*_):
        if not stopped:
            try:
                guard.require_shareable()
                return Gst.PadProbeReturn.OK
            except Exception as exc:
                stop(exc)
        return Gst.PadProbeReturn.DROP

    def answer_ready(*_):
        nonlocal answered
        if not answered and not stopped and (
                peer.props.ice_gathering_state == GstWebRTC.WebRTCICEGatheringState.COMPLETE):
            answered = True
            print(json.dumps({"sdp": peer.props.local_description.sdp.as_text(),
                              "monitors": seat.monitors, "selected": seat.selected}), flush=True)
        return False

    def read_input(_, condition):
        if condition & (GLib.IO_HUP | GLib.IO_ERR):
            return stop()
        line = sys.stdin.readline()
        if not line:
            return stop()
        try:
            guard.require_shareable()
            event = json.loads(line)
            if event["type"] == "quality":
                encoder = pipeline.get_by_name("encoder")
                encoder.props.end_usage = "cbr" if event["smooth"] else "vbr"
                encoder.props.target_bitrate = normal_bitrate // 2 if event["smooth"] else normal_bitrate
            else:
                seat.send(event)
        except Exception as exc:
            print("false", flush=True)
            return stop(exc)
        print("true", flush=True)
        return True

    pipeline.get_by_name("desktop").get_static_pad("src").add_probe(
        Gst.PadProbeType.BUFFER, check_frame)
    if candidates:
        # Wait until the browser actually checks our advertised tailnet candidate.
        # Starting our checks before the answer arrives can select an anonymous
        # peer-reflexive candidate on the browser even when the direct path works.
        def add_candidates():
            for media_index, candidate in candidates:
                peer.emit("add-ice-candidate", media_index, candidate)
            candidates.clear()
            return False

        ice.props.agent.connect("initial-binding-request-received",
                                lambda *_: GLib.idle_add(add_candidates))

    peer.connect("notify::ice-gathering-state", lambda *_: GLib.idle_add(answer_ready))
    bus = pipeline.get_bus()
    bus.add_signal_watch()
    bus.connect("message::error", lambda _, msg: stop(msg.parse_error()[0].message))
    GLib.io_add_watch(0, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, read_input)
    _, description = GstSdp.SDPMessage.new()
    if GstSdp.sdp_message_parse_buffer(offer.encode(), description) != GstSdp.SDPResult.OK:
        raise ValueError("无效的 SDP")
    try:
        guard.require_shareable()
        if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError("无法启动 X11 采集")
        remote = GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.OFFER, description)
        promise_call(peer, "set-remote-description", remote)
        reply = promise_call(peer, "create-answer", None)
        answer = reply.get_value("answer")
        promise_call(peer, "set-local-description", answer)
        GLib.idle_add(answer_ready)
        loop.run()
    finally:
        pipeline.set_state(Gst.State.NULL)
        bus.remove_signal_watch()


def main():
    request = json.loads(sys.stdin.readline())
    guard = DesktopGuard()
    if not ctypes.CDLL("libX11.so.6").XInitThreads():
        raise RuntimeError("XInitThreads failed")
    Gst.init(None)
    seat = XSeat(request["monitor"])
    try:
        stream(guard, seat, request["sdp"], os.environ["SCREEN_CONTROL_NEXT_LISTEN"],
               sys.argv[1] if len(sys.argv) > 1 else None)
    finally:
        seat.release_all()
        seat.display.close()


if __name__ == "__main__":
    main()
