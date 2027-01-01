"""Screen capture of the game window with d3dshot (DXGI desktop duplication)."""

import ctypes
import gc
import threading
import time
import warnings

import cv2
import d3dshot
import d3dshot.d3dshot as _d3dshot_module
import numpy as np
from d3dshot.capture_outputs.numpy_capture_output import NumpyCaptureOutput

# d3dshot warns whenever DXGI has no new frame yet (screen unchanged); that is expected
warnings.filterwarnings("ignore", message="Caught an Error in Display.capture")


class _YoungGenerationGC:
    """
    d3dshot's capture loop calls gc.collect() after every frame. A full collection takes
    tens of milliseconds in a large process, which capped capture near 19 fps instead
    of the requested 60. Collecting only the youngest generation still frees the
    per-frame garbage and lets d3dshot reach its target rate.
    """

    def __getattr__(self, name):
        return getattr(gc, name)

    @staticmethod
    def collect(*_args):
        return gc.collect(0)


_d3dshot_module.gc = _YoungGenerationGC()


class RegionInBGR(NumpyCaptureOutput):
    """Copies and converts only the captured region, where d3dshot does the whole screen."""

    def process(self, pointer, pitch, size, width, height, region, rotation):
        if rotation != 0:
            rgb = super().process(pointer, pitch, size, width, height, region, rotation)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

        left, top, right, bottom = region
        screen_bytes = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_ubyte))
        screen = np.ctypeslib.as_array(screen_bytes, (height, pitch // 4, 4))
        return cv2.cvtColor(screen[top:bottom, left:right], cv2.COLOR_BGRA2BGR)


class D3DGrabber:
    """
    Keeps a d3dshot capture running on one screen region and hands out the latest
    frame in BGR, the colour order OpenCV and the templates expect.
    """

    def __init__(self, target_fps=200, buffer_size=5):
        self.target_fps = target_fps
        self.d3d = d3dshot.create(capture_output="numpy", frame_buffer_size=buffer_size)
        self.d3d.capture_output = RegionInBGR()
        self.region = None
        self.lock = threading.Lock()
        self._last = None  # Last frame handed out, reused while restarting
        self._last_new = None  # Last frame that new_frame() handed out

    def _clamp(self, region):
        """Clamps REGION to the display, since d3dshot rejects regions past its edge."""

        width, height = self.d3d.display.resolution
        left, top, right, bottom = region
        left, top = max(0, min(left, width - 1)), max(0, min(top, height - 1))
        right, bottom = max(left + 1, min(right, width)), max(
            top + 1, min(bottom, height)
        )
        return left, top, right, bottom

    def set_region(self, region):
        """
        Starts (or restarts) capturing REGION = (left, top, right, bottom). Does nothing
        if the region did not change.
        """

        region = self._clamp(region)
        with self.lock:
            if region == self.region and self.d3d.is_capturing:
                return
            self.region = region
            self._restart()

    def set_fps(self, fps):
        """
        Changes the capture rate. d3dshot fixes its rate when capture starts, so this
        restarts the capture on the same region; latest() keeps returning the last
        frame during the short gap.
        """

        with self.lock:
            if fps == self.target_fps:
                return
            self.target_fps = fps
            if self.region is not None:
                self._restart()

    def _restart(self):
        if self.d3d.is_capturing:
            self.d3d.stop()
        self.d3d.capture(target_fps=self.target_fps, region=self.region)

    def latest(self):
        """
        Returns the most recent frame in BGR. While a restart is under way this is the
        last frame from before it; None only until the very first frame arrives.
        """

        frame = self.d3d.get_latest_frame()
        if frame is not None:
            self._last = frame
        return self._last

    def new_frame(self):
        """
        Returns the latest frame in BGR if d3dshot has captured one since the last call,
        otherwise None. d3dshot repeats its last array when the screen has not changed, so
        this skips processing the same frame again.
        """

        frame = self.d3d.get_latest_frame()
        if frame is None or frame is self._last_new:
            return None
        self._last = self._last_new = frame
        return frame

    def wait_frame(self, timeout=2.0):
        """Waits up to TIMEOUT seconds for a frame. Returns it in BGR, or None."""

        end = time.time() + timeout
        while time.time() < end:
            frame = self.latest()
            if frame is not None:
                return frame
            time.sleep(0.005)
        return None

    def stop(self):
        if self.d3d.is_capturing:
            self.d3d.stop()
