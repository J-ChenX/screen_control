"""只为当前租约把指定 PipeWire 视频节点送入 GStreamer WebRTC。"""
import json
import os
import re
import sys

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstSdp", "1.0")
gi.require_version("GstWebRTC", "1.0")
from gi.repository import GLib, Gst, GstSdp, GstWebRTC

if "__file__" in globals():  # Rust prepends the shared filter for python -c.
    from linux_video import desktop_video_rtp, immediate_playout, set_video_quality

Gst.init(None)
request = json.loads(sys.stdin.readline())
offer = request["sdp"] if isinstance(request, dict) else request
payload = re.search(r"^a=rtpmap:(\d+) VP8/90000\s*$", offer, re.M | re.I)
if not payload or not 96 <= int(payload[1]) <= 127:
    sys.exit("浏览器缺少 VP8")
pt = int(payload[1])
node = int(sys.argv[1])
listen = os.environ.get("SCREEN_CONTROL_NEXT_LISTEN")
# Fix square desktop pixels before the scaler widens the supported aspect
# ratios. Otherwise PipeWire can choose 1/INT_MAX and overflow negotiation.
source_caps = "video/x-raw,pixel-aspect-ratio=1/1"
# Only a virtual monitor gets its initial display mode from negotiation.
if len(sys.argv) == 4:
    width, height = map(int, sys.argv[2:])
    source_caps += f",width={width},height={height}"
normal_bitrate = 3_500_000 if listen else 1_200_000
# Only opt in on a physical Mutter monitor with monotonic capture timestamps.
low_delay = len(sys.argv) == 2 and os.environ.get("SCREEN_CONTROL_NEXT_LOW_DELAY") == "1"
playout = immediate_playout(offer, pt) if low_delay else None
# A static Wayland desktop may have no further damage after a lost first frame.
pipeline = Gst.parse_launch(
    f"pipewiresrc name=capture path={node} do-timestamp=true keepalive-time=250 ! queue leaky=downstream max-size-buffers=1 "
    f"! {source_caps} ! {desktop_video_rtp(Gst, pt, normal_bitrate, playout=playout)} "
    "! webrtcbin name=peer bundle-policy=max-bundle"
)
if isinstance(request, dict) and request.get("defaultVideoMbps"):
    set_video_quality(pipeline.get_by_name("encoder"), normal_bitrate,
                      {"smooth": False, "mbps": request["defaultVideoMbps"]})
if low_delay:
    # Mutter already paces the stream. A second GstBaseSrc clock wait would
    # carry the age of the first PipeWire frame into every subsequent frame.
    capture = pipeline.get_by_name("capture")
    capture.set_property("stream-properties", Gst.Structure.new_from_string(
        "props,stream.is-live=(string)false"))
    pipeline.use_clock(Gst.SystemClock.obtain())
if playout:
    pipeline.get_by_name("video_pay").emit("add-extension", playout)
peer = pipeline.get_by_name("peer")
# Leave room for SRTP/UDP/IP on the 1280-byte tunnel and negotiate RTX before answering.
peer.emit("get-transceiver", 0).set_property("do-nack", True)
if listen:
    ice = peer.get_property("ice-agent")
    if not ice.emit("add-local-ip-address", listen.split(":")[0]):
        sys.exit("无法绑定 Tailscale 媒体地址")
loop = GLib.MainLoop()
answered = False


def send_answer(*_):
    global answered
    if not answered and peer.props.ice_gathering_state == GstWebRTC.WebRTCICEGatheringState.COMPLETE:
        answered = True
        description = peer.props.local_description
        print(json.dumps(description.sdp.as_text()), flush=True)
    return False


def on_error(_, message):
    error, _ = message.parse_error()
    print(f"媒体管线失败：{error.message}", file=sys.stderr)
    loop.quit()


peer.connect("notify::ice-gathering-state", lambda *_: GLib.idle_add(send_answer))
bus = pipeline.get_bus()
bus.add_signal_watch()
bus.connect("message::error", on_error)
# Rust 控制进程退出时关闭媒体进程，避免留下媒体发送者。
def read_control(_, condition):
    if condition & (GLib.IO_HUP | GLib.IO_ERR):
        loop.quit()
        return False
    try:
        event = json.loads(sys.stdin.readline())
        if event["type"] != "quality":
            raise ValueError("未知媒体命令")
        set_video_quality(pipeline.get_by_name("encoder"), normal_bitrate, event)
    except Exception as exc:
        print(exc, file=sys.stderr)
        print("false", flush=True)
        return True
    print("true", flush=True)
    return True


GLib.io_add_watch(0, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, read_control)
_, message = GstSdp.SDPMessage.new()
if GstSdp.sdp_message_parse_buffer(offer.encode(), message) != GstSdp.SDPResult.OK:
    sys.exit("无效的 SDP")
try:
    # Negotiate before starting capture in low-delay mode.
    pipeline.set_state(Gst.State.READY if low_delay else Gst.State.PLAYING)
    remote = GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.OFFER, message)
    promise = Gst.Promise.new()
    peer.emit("set-remote-description", remote, promise)
    promise.wait()
    promise = Gst.Promise.new()
    peer.emit("create-answer", None, promise)
    promise.wait()
    reply = promise.get_reply()
    answer = reply.get_value("answer")
    promise = Gst.Promise.new()
    peer.emit("set-local-description", answer, promise)
    promise.wait()
    if low_delay:
        # PipeWire PTS and the keepalive clock are absolute monotonic times.
        # Make running time use that same origin throughout the RTP pipeline.
        pipeline.set_start_time(Gst.CLOCK_TIME_NONE)
        pipeline.set_base_time(0)
        pipeline.set_state(Gst.State.PLAYING)
    GLib.idle_add(send_answer)
    loop.run()
finally:
    pipeline.set_state(Gst.State.NULL)
