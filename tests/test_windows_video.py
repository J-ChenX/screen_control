"""Use the Windows media environment with a fake DXGI source and no real input."""
import asyncio
import contextlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

if sys.platform == "win32":
    import numpy as np

    with contextlib.redirect_stdout(sys.stdout):
        from media import windows


@unittest.skipUnless(sys.platform == "win32", "requires the Windows media runtime")
class WindowsVideoTests(unittest.IsolatedAsyncioTestCase):
    async def test_offer_only_negotiates_vp8_and_its_retransmission(self):
        config = windows.RTCConfiguration(iceServers=[])
        viewer = windows.RTCPeerConnection(config)
        sender = windows.RTCPeerConnection(config)
        self.addAsyncCleanup(viewer.close)
        self.addAsyncCleanup(sender.close)
        track = viewer.addTransceiver("video", direction="recvonly")
        codecs = windows.RTCRtpSender.getCapabilities("video").codecs
        track.setCodecPreferences(sorted(codecs, key=lambda c: c.mimeType.lower() != "video/h264"))
        offer = await viewer.createOffer()
        await windows.accept_video_offer(sender, offer.sdp)
        answer = (await sender.createAnswer()).sdp
        self.assertIn("VP8/90000", answer)
        self.assertIn("rtx/90000", answer)
        self.assertIn(" nack", answer)
        self.assertIn(" goog-remb", answer)
        self.assertNotIn("H264/90000", answer)

        adaptive = windows.RTCPeerConnection(config)
        self.addAsyncCleanup(adaptive.close)
        await windows.accept_video_offer(adaptive, offer.sdp, adaptive=True)
        adapted = (await adaptive.createAnswer()).sdp
        self.assertIn("VP8/90000", adapted)
        self.assertIn("rtx/90000", adapted)
        self.assertIn(" nack", adapted)
        self.assertNotIn(" goog-remb", adapted)

    def test_receiver_reports_require_fresh_delivery_to_probe(self):
        with patch.object(windows.vpx, "MAX_BITRATE", 20_000_000):
            encoder = windows.DesktopEncoder(adaptive=True)
            encoder.set_quality(False, 20)
            control = windows.ReceiverReports(0)

            def sample(t, loss=0, rtt=0.02, packets=None):
                return SimpleNamespace(timestamp=t, fractionLost=loss, jitter=0.008,
                                       roundTripTime=rtt, packetsReceived=packets or t * 1000)

            # Unnegotiated REMB must not override the independent RTCP controller.
            encoder.target_bitrate = 1_859_120
            self.assertEqual(encoder.target_bitrate, 20_000_000)
            control.update(encoder, sample(1, loss=0.11), 1)
            self.assertEqual(encoder.target_bitrate, 10_000_000)
            control.update(encoder, sample(2, rtt=0.22), 2)
            self.assertEqual(encoder.target_bitrate, 10_000_000)
            control.update(encoder, sample(3, rtt=0.22), 3)
            self.assertEqual(encoder.target_bitrate, 7_500_000)
            for t in range(4, 9):
                control.update(encoder, sample(t, packets=3000+t), t)
            self.assertEqual(encoder.target_bitrate, 7_500_000)
            for t in range(9, 27):
                control.update(encoder, sample(t), t)
            self.assertEqual(encoder.target_bitrate, 20_000_000)
            for t in range(27, 32):
                control.update(encoder, sample(26), t)
            self.assertEqual(encoder.target_bitrate, windows.DEFAULT_CEILING)
            control.update(encoder, None, 36)
            self.assertEqual(encoder.target_bitrate, 750_000)
            encoder.set_quality(False, 10)
            self.assertEqual(encoder.target_bitrate, 750_000)
            for t in range(37, 77):
                control.update(encoder, sample(t), t)
                self.assertLessEqual(encoder.target_bitrate, 10_000_000)
            self.assertEqual(encoder.target_bitrate, 10_000_000)

    def test_rate_profiles_respect_feedback_and_tunnel_mtu(self):
        vpx = windows.vpx
        with (
            patch.object(vpx, "MAX_BITRATE"),
            patch.object(vpx, "PACKET_MAX"),
            patch.object(windows.rtcrtpsender, "RTP_HISTORY_SIZE", 128),
        ):
            windows.configure_video()
            self.assertGreaterEqual(windows.rtcrtpsender.RTP_HISTORY_SIZE, 512)
            encoder = windows.DesktopEncoder()
            self.assertEqual(encoder.target_bitrate, vpx.DEFAULT_BITRATE)
            encoder.target_bitrate = 30_000_000
            self.assertEqual(encoder.target_bitrate, 1_500_000)
            for mbps in (10, 15, 20):
                encoder.set_quality(False, mbps)
                self.assertEqual(encoder.target_bitrate, mbps * 1_000_000)
                encoder.target_bitrate = 6_000_000
                self.assertEqual(encoder.target_bitrate, 6_000_000)
                encoder.target_bitrate = 40_000_000
                self.assertEqual(encoder.target_bitrate, mbps * 1_000_000)

            encoder.set_quality(True)
            encoder.target_bitrate = 40_000_000
            self.assertEqual(encoder.target_bitrate, 750_000)
            encoder.set_quality(False, 20)
            self.assertEqual(encoder.target_bitrate, 20_000_000)
            encoder.set_quality(False)
            self.assertEqual(encoder.target_bitrate, 1_500_000)
            packets = encoder._packetize(bytes(100_000), 1234)
            self.assertGreater(len(packets), 1)
            self.assertLessEqual(max(map(len, packets)) + 24 + 2 + 16 + 28, 1280)

    def test_encoder_recovers_the_actual_codec_rate_after_jitter(self):
        with patch.object(windows.vpx, "MAX_BITRATE", 20_000_000):
            encoder = windows.DesktopEncoder(adaptive=True)
            encoder.set_quality(False, 20)
            reports = windows.ReceiverReports(0)
            # Exercise the codec, not just the requested bitrate property.
            for t in range(1, 10):
                reports.update(encoder, SimpleNamespace(
                    timestamp=t, packetsReceived=1800*t, fractionLost=0,
                    roundTripTime=0.012, jitter=0.090 if t in (2, 3) else 0.009,
                ), t)
                frame = windows.av.VideoFrame(320, 240, "yuv420p")
                for plane in frame.planes:
                    plane.update(bytes([128]) * plane.buffer_size)
                frame.pts, frame.time_base = t * 3000, windows.Fraction(1, 90000)
                encoder.encode(frame)
                if t == 3:
                    self.assertEqual(encoder.codec.bit_rate, 15_000_000)
            self.assertEqual(encoder.target_bitrate, 20_000_000)
            self.assertEqual(encoder.codec.bit_rate, encoder.target_bitrate)

    def test_stream_size(self):
        for native, expected in [
            ((3840, 2160), (2560, 1440)),
            ((5120, 1440), (2560, 720)),
            ((3440, 1440), (2560, 1072)),
            ((2560, 1600), (2304, 1440)),
            ((2160, 3840), (810, 1440)),
            ((2560, 1440), (2560, 1440)),
            ((1920, 1080), (1920, 1080)),
            ((1365, 767), (1365, 767)),
        ]:
            with self.subTest(native=native):
                self.assertEqual(windows.stream_size(*native), expected)

    async def test_capture_keeps_physical_region_and_reuses_static_frame(self):
        rect = SimpleNamespace(left=-3840, top=0)
        output = SimpleNamespace(attached_to_desktop=True, devicename="test",
                                 resolution=(3840, 2160), update_desc=Mock(),
                                 desc=SimpleNamespace(DesktopCoordinates=rect))
        fake = Mock()
        fake.DXFactory.return_value = SimpleNamespace(outputs=[[output]], output_metadata={})
        image = np.zeros((2160, 3840, 4), dtype=np.uint8)
        image[:, -480:, :] = 255
        fake.create.return_value.grab.side_effect = [image, None, image[:1440, :2560]]
        closed = asyncio.Event()
        with patch.dict(sys.modules, dxcam=fake), patch.object(windows, "on_user_desktop", return_value=True):
            display = windows.Display(closed, None)
            self.addCleanup(display.stop)
            frame = await display.recv()
            self.assertEqual((frame.width, frame.height, frame.format.name), (2560, 1440, "yuv420p"))
            self.assertEqual(display.checked_region(), (-3840, 0, 3840, 2160))
            image.fill(0)
            self.assertIs(await display.recv(), frame)
            # The right edge survives resizing, and the cached YUV frame owns its data.
            luma = frame.to_ndarray()
            self.assertLess(luma[720, 100], 30)
            self.assertGreater(luma[720, -100], 220)

            with patch.object(windows, "user32") as api, patch.object(windows, "mouse") as mouse:
                api.GetSystemMetrics.side_effect = [-3840, 0, 5760, 2160]
                windows.Seat().apply({"type": "move", "x": 799, "y": 599}, display)
                mouse.assert_called_once_with(0xC001, int(3839.5 * 65536 / 5760), int(2159.5 * 65536 / 2160))

            # A real capture change must not be masked by an unchanged encoded size.
            with self.assertRaises(OSError):
                await display.recv()
            self.assertTrue(closed.is_set())
