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
