"""Exercise the real Linux video filter with synthetic frames and no display."""
import unittest

import gi

from media.linux_video import (
    PLAYOUT_DELAY_URI,
    desktop_video_filter,
    desktop_video_rtp,
    immediate_playout,
    offered_playout_id,
    set_video_quality,
)

gi.require_version("Gst", "1.0")
from gi.repository import Gst

Gst.init(None)


class LinuxVideoTests(unittest.TestCase):
    def test_playout_id_is_scoped_to_offered_video(self):
        video = "m=video 9 UDP/TLS/RTP/SAVPF 96\r\na=rtpmap:96 VP8/90000\r\n"
        hint = f"a=extmap:7 {PLAYOUT_DELAY_URI}\r\n"
        self.assertEqual(offered_playout_id(video + hint, 96), 7)
        self.assertEqual(offered_playout_id(hint + video, 96), 7)
        self.assertEqual(offered_playout_id(video + hint.replace(":7 ", ":14/recvonly "), 96), 14)
        for offer in (
            video,
            video + hint.replace(":7 ", ":7/sendonly "),
            video + hint.replace(":7 ", ":15 "),
            video + hint.replace(":7 ", ":0 "),
            video + hint.replace(PLAYOUT_DELAY_URI, PLAYOUT_DELAY_URI + "-other"),
            video + hint + "a=extmap:7 urn:other\r\n",
            video + hint + hint.replace(":7 ", ":5 "),
            video + "m=audio 9 UDP/TLS/RTP/SAVPF 111\r\n" + hint,
            video + hint + video,
        ):
            with self.subTest(offer=offer):
                self.assertIsNone(offered_playout_id(offer, 96))
        self.assertIsNone(offered_playout_id(video + hint, 97))

    def test_playout_is_negotiated_before_capture_and_sent_on_wire(self):
        offer = "m=video 9 RTP/SAVPF 96\r\na=rtpmap:96 VP8/90000\r\n"
        extension = immediate_playout(offer + f"a=extmap:12 {PLAYOUT_DELAY_URI}\r\n", 96)
        self.assertIsNotNone(extension)
        pipeline = Gst.parse_launch(
            "videotestsrc num-buffers=1 ! video/x-raw,width=320,height=180,framerate=30/1 ! "
            + desktop_video_rtp(Gst, 96, 20_000_000, playout=extension)
            + " ! appsink name=rtp sync=false"
        )
        self.addCleanup(pipeline.set_state, Gst.State.NULL)
        pipeline.get_by_name("video_pay").emit("add-extension", extension)
        sink = pipeline.get_by_name("rtp")
        caps = sink.get_static_pad("sink").peer_query_caps(None).get_structure(0)
        self.assertEqual(caps.get_string("extmap-12"), PLAYOUT_DELAY_URI)
        pipeline.set_state(Gst.State.PLAYING)
        sample = sink.emit("try-pull-sample", 3 * Gst.SECOND)
        self.assertIsNotNone(sample)
        packet = sample.get_buffer().extract_dup(0, 20)
        self.assertTrue(packet[0] & 0x10)
        self.assertEqual(packet[12:], bytes.fromhex("bede 0001 c2 000000"))

    def test_rate_switch_and_restore(self):
        normal = 3_500_000
        pipeline = Gst.parse_launch(
            "videotestsrc is-live=true ! video/x-raw,width=320,height=240,framerate=30/1 ! "
            + desktop_video_rtp(Gst, 96, normal)
            + " ! fakesink sync=false"
        )
        self.addCleanup(pipeline.set_state, Gst.State.NULL)
        encoder = pipeline.get_by_name("encoder")
        buffers = ("buffer-size", "buffer-optimal-size", "buffer-initial-size")
        original = [encoder.get_property(p) for p in buffers]
        pipeline.set_state(Gst.State.PLAYING)
        self.assertEqual(pipeline.get_state(3 * Gst.SECOND)[1], Gst.State.PLAYING)
        for rate in (10, 15, 20):
            set_video_quality(encoder, normal, {"smooth": False, "mbps": rate})
            self.assertEqual(encoder.props.end_usage.value_nick, "cbr")
            self.assertEqual(encoder.props.target_bitrate, rate * 1_000_000)
            self.assertEqual([encoder.get_property(p) for p in buffers], [600, 500, 400])
        for smooth, mode, expected in ((True, "cbr", normal // 2), (False, "vbr", normal)):
            set_video_quality(encoder, normal, {"smooth": smooth})
            self.assertEqual(encoder.props.end_usage.value_nick, mode)
            self.assertEqual(encoder.props.target_bitrate, expected)
            self.assertEqual([encoder.get_property(p) for p in buffers], original)

    def test_rtp_ssrc_is_known_before_first_frame(self):
        pipeline = Gst.parse_launch(
            "videotestsrc num-buffers=1 ! video/x-raw,width=2880,height=1800 ! "
            + desktop_video_rtp(Gst, 96, 3_500_000)
            + " ! appsink name=rtp sync=false"
        )
        self.addCleanup(pipeline.set_state, Gst.State.NULL)
        sink = pipeline.get_by_name("rtp")
        advertised = sink.get_static_pad("sink").peer_query_caps(None)
        ssrc = advertised.get_structure(0).get_value("ssrc")
        self.assertIsNotNone(ssrc)
        self.assertFalse(advertised.get_structure(0).has_field("extmap-12"))
        pipeline.set_state(Gst.State.PLAYING)
        sample = sink.emit("try-pull-sample", 3 * Gst.SECOND)
        self.assertIsNotNone(sample)
        header = sample.get_buffer().extract_dup(0, 12)
        self.assertEqual(int.from_bytes(header[8:12], "big"), ssrc)
        self.assertEqual(header[1] & 0x7F, 96)
        self.assertFalse(header[0] & 0x10)

    def test_screen_sizes_and_renegotiation(self):
        pipeline = Gst.parse_launch(
            "appsrc name=source format=time ! " + desktop_video_filter(Gst)
            + " ! appsink name=video sync=false"
        )
        self.addCleanup(pipeline.set_state, Gst.State.NULL)
        source = pipeline.get_by_name("source")
        sink = pipeline.get_by_name("video")
        pipeline.set_state(Gst.State.PLAYING)
        for native, expected in [
            ((3840, 2160), (2560, 1440)),
            ((2880, 1800), (2304, 1440)),
            ((2560, 1600), (2304, 1440)),
            ((3440, 1440), (2560, 1072)),
            ((2160, 3840), (810, 1440)),
            ((2560, 1440), (2560, 1440)),
            ((1920, 1080), (1920, 1080)),
            ((1365, 767), (1365, 767)),
            ((800, 600), (800, 600)),
        ]:
            with self.subTest(native=native):
                w, h = native
                source.props.caps = Gst.Caps.from_string(
                    f"video/x-raw,format=BGRx,width={w},height={h},framerate=30/1"
                )
                # White strips at opposite edges expose cropping or added black bars.
                frame = Gst.Buffer.new_allocate(None, w * h * 4, None)
                frame.memset(0, 0, frame.get_size())
                frame.memset(0, 255, w * 16 * 4)
                frame.memset(w * (h - 16) * 4, 255, w * 16 * 4)
                self.assertEqual(source.emit("push-buffer", frame), Gst.FlowReturn.OK)
                sample = sink.emit("try-pull-sample", 3 * Gst.SECOND)
                self.assertIsNotNone(sample)
                caps = sample.get_caps().get_structure(0)
                self.assertEqual(caps.get_value("format"), "I420")
                self.assertEqual((caps.get_value("width"), caps.get_value("height")), expected)
                width, height = expected
                stride = (width + 3) & ~3
                output = sample.get_buffer()
                self.assertGreater(output.extract_dup(0, 1)[0], 210)
                self.assertLess(output.extract_dup(stride * (height // 2), 1)[0], 30)
                self.assertGreater(output.extract_dup(stride * (height - 1) + width - 1, 1)[0], 210)
