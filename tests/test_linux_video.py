"""Exercise the real Linux video filter with synthetic frames and no display."""
import unittest

import gi

from media.linux_video import desktop_video_filter, desktop_video_rtp

gi.require_version("Gst", "1.0")
from gi.repository import Gst

Gst.init(None)


class LinuxVideoTests(unittest.TestCase):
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
        pipeline.set_state(Gst.State.PLAYING)
        sample = sink.emit("try-pull-sample", 3 * Gst.SECOND)
        self.assertIsNotNone(sample)
        header = sample.get_buffer().extract_dup(0, 12)
        self.assertEqual(int.from_bytes(header[8:12], "big"), ssrc)
        self.assertEqual(header[1] & 0x7F, 96)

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
