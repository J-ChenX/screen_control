"""Shared video pipeline for the embedded Wayland and X11 workers."""
import secrets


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


def desktop_video_rtp(gst, pt, bitrate):
    # With a slow first frame webrtcbin may answer before rtpvp8pay chooses
    # its SSRC. Advertise the same ID up front, excluding the random sentinel.
    ssrc = 1 + secrets.randbelow(0xFFFFFFFE)
    return (
        f"{desktop_video_filter(gst)} "
        f"! vp8enc name=encoder deadline=1 cpu-used=8 threads=4 keyframe-max-dist=30 target-bitrate={bitrate} "
        f"! rtpvp8pay ssrc={ssrc} mtu=1200 pt={pt} picture-id-mode=15-bit "
        f"! application/x-rtp,ssrc=(uint){ssrc},media=video,encoding-name=VP8,payload={pt},clock-rate=90000"
    )
