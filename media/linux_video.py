"""Shared video pipeline for the embedded Wayland and X11 workers."""
import re
import secrets

PLAYOUT_DELAY_URI = "http://www.webrtc.org/experiments/rtp-hdrext/playout-delay"


def offered_playout_id(offer, pt):
    """Only accept an unambiguous, receiver-supported one-byte video extension."""
    sections = re.split(r"(?m)^m=", offer)
    video = [s for s in sections[1:] if s.startswith("video ")]
    if len(video) != 1 or not re.search(rf"(?im)^a=rtpmap:{pt} VP8/90000[ \t]*\r?$", video[0]):
        return None
    mappings = [line.split() for block in (sections[0], video[0])
                for line in block.splitlines() if line.startswith("a=extmap:")]
    matches = [v[0] for v in mappings if len(v) == 2 and v[1] == PLAYOUT_DELAY_URI]
    if len(matches) != 1:
        return None
    key = re.fullmatch(r"a=extmap:([1-9]|1[0-4])(?:/recvonly|/sendrecv)?", matches[0])
    if key and sum(v[0].split("/")[0] == "a=extmap:" + key[1] for v in mappings) == 1:
        return int(key[1])
    return None


def immediate_playout(offer, pt):
    ext_id = offered_playout_id(offer, pt)
    if ext_id is None:
        return None
    try:
        import gi
        gi.require_version("GstRtp", "1.0")
        from gi.repository import GstRtp
    except (ImportError, ValueError):
        return None
    if not hasattr(getattr(GstRtp, "RTPHeaderExtension", None), "set_uri"):
        return None

    class ImmediatePlayout(GstRtp.RTPHeaderExtension):
        def do_get_supported_flags(self):
            return GstRtp.RTPHeaderExtensionFlags.ONE_BYTE

        def do_get_max_size(self, buffer):
            return 3

        def do_write(self, input_meta, flags, output, data, *size):
            # Both 12-bit delay fields are zero. PyGObject exposes the
            # zero-filled RTP extension area as immutable bytes. If it isn't
            # already correct, omit the hint instead of sending unknown data.
            return 3 if bytes(data[:3]) == b"\x00\x00\x00" else 0

    ImmediatePlayout.set_uri(PLAYOUT_DELAY_URI)
    ext = ImmediatePlayout()
    ext.set_id(ext_id)
    return ext



def set_video_quality(encoder, normal_bitrate, event):
    mbps = event.get("mbps")
    smooth = event["smooth"]
    encoder.props.end_usage = "cbr" if smooth or mbps else "vbr"
    # libvpx's rate-control window is in milliseconds, not a playback queue.
    # A short window tracks a new desktop target without seconds of undershoot.
    if mbps:
        encoder.props.buffer_initial_size = 400
        encoder.props.buffer_optimal_size = 500
        encoder.props.buffer_size = 600
        encoder.props.target_bitrate = mbps * 1_000_000
    else:
        for prop in ("buffer-size", "buffer-optimal-size", "buffer-initial-size"):
            encoder.set_property(prop, encoder.find_property(prop).default_value)
        encoder.props.target_bitrate = normal_bitrate // 2 if smooth else normal_bitrate


def desktop_video_filter(gst):
    # Let the scaler fixate from the actual captured pixels. Mutter's logical
    # size can differ from the PipeWire frame size under fractional scaling.
    limits = "width=(int)[1,2560],height=(int)[1,1440],pixel-aspect-ratio=1/1"
    options = "method=lanczos n-threads=4 add-borders=false"
    if gst.ElementFactory.find("videoconvertscale"):
        return f"videoconvertscale {options} ! video/x-raw,format=I420,{limits}"
    # GStreamer 1.20 needs separate elements. Scale first so a converter
    # cannot forward the output size restriction to the capture source.
    return (f"videoscale {options} ! video/x-raw,{limits} "
            "! videoconvert n-threads=4 ! video/x-raw,format=I420")


def desktop_video_rtp(gst, pt, bitrate, *, playout=None):
    # READY-state SDP negotiation needs the extension ID before the first packet.
    extmap = f",extmap-{playout.get_id()}=(string){PLAYOUT_DELAY_URI}" if playout else ""
    # With a slow first frame webrtcbin may answer before rtpvp8pay chooses
    # its SSRC. Advertise the same ID up front, excluding the random sentinel.
    ssrc = 1 + secrets.randbelow(0xFFFFFFFE)
    return (
        f"{desktop_video_filter(gst)} "
        f"! vp8enc name=encoder deadline=1 cpu-used=8 threads=4 keyframe-max-dist=30 target-bitrate={bitrate} "
        f"! rtpvp8pay name=video_pay ssrc={ssrc} mtu=1200 pt={pt} picture-id-mode=15-bit "
        f"! application/x-rtp,ssrc=(uint){ssrc},media=video,encoding-name=VP8,payload={pt},clock-rate=90000{extmap}"
    )
