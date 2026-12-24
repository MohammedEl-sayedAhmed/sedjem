"""Small recordings made in code for the tests (PyAV): a few seconds of a moving picture and a tone, in
whatever container, codecs, size and frame rate a test needs. Nothing is downloaded or kept.

FFmpeg may have no H.264 encoder (app/video.py), so H264 writes the H.264 of the clips itself: every picture as it
is, uncompressed (macroblocks of type I_PCM, ITU-T H.264 7.3.5), which any decoder reads."""
import io
from fractions import Fraction

import numpy as np


class H264:
    """An uncompressed H.264 stream of a container: packets(frame) for each picture, in yuv420p."""

    def __init__(self, container, width, height, fps):
        import av
        self.size, self.mbs, self.n, self.base = (width, height), (-(-width // 16), -(-height // 16)), 0, Fraction(1, fps)
        right, bottom = self.mbs[0] * 16 - width, self.mbs[1] * 16 - height
        level = 31 if self.mbs[0] * self.mbs[1] <= 3600 else 51
        self.headers = b"".join((
            self.unit(0x67, f"{66:08b}{0b11000000:08b}{level:08b}", 0, 0, 2, 1, "0", self.mbs[0] - 1, self.mbs[1] - 1, "11",
                      *(["1", 0, right // 2, 0, bottom // 2] if right or bottom else ["0"]), "0"),
            self.unit(0x68, 0, 0, "00", 0, 0, 0, "000", 0, 0, 0, "100")))
        first = self.picture(np.full((height * 3 // 2, width), 128, np.uint8))
        with av.open(io.BytesIO(self.headers + first), format="h264", options={"framerate": str(fps)}) as c:
            self.stream = container.add_stream_from_template(c.streams.video[0])
        self.stream.time_base = self.base

    @staticmethod
    def bits(fields):
        """Fields as bits: a string as it is, a number as an Exp-Golomb code."""
        return "".join(f if isinstance(f, str) else "0" * ((f + 1).bit_length() - 1) + f"{f + 1:b}" for f in fields)

    @classmethod
    def unit(cls, head, *fields):
        b = cls.bits(fields) + "1"
        b += "0" * (-len(b) % 8)
        return b"\0\0\0\1" + bytes([head]) + int(b, 2).to_bytes(len(b) // 8, "big")

    def picture(self, yuv):
        """An IDR picture of one slice: its header, then each macroblock's type, padding to a byte, and its samples."""
        (w, h), (mw, mh) = self.size, self.mbs
        planes = yuv[:h], *yuv[h:].reshape(2, h // 2, w // 2)
        blocks = []
        for plane, n in zip(planes, (16, 8, 8)):
            plane = np.pad(plane, ((0, mh * n - plane.shape[0]), (0, mw * n - plane.shape[1])), "edge")
            blocks.append(plane.reshape(mh, n, mw, n).swapaxes(1, 2).reshape(mh * mw, n * n))
        samples = np.concatenate(blocks, axis=1).clip(16, 240)  # never 0, so no start code can appear among them
        start = self.bits([0, 7, 0, "0000", self.n % 2, "00", 0, 1, 25])
        start += "0" * (-len(start) % 8)
        body = np.concatenate([np.tile(np.array([0x0D, 0x00], np.uint8), (mw * mh, 1)), samples], axis=1).tobytes()[2:]
        return b"\0\0\0\1\x65" + int(start, 2).to_bytes(len(start) // 8, "big") + body + b"\x80"

    def packets(self, frame):
        import av
        packet = av.Packet(self.headers + self.picture(frame.to_ndarray(format="yuv420p")))
        packet.stream, packet.time_base, packet.is_keyframe = self.stream, self.base, True
        packet.pts = packet.dts = self.n
        packet.duration = 1
        self.n += 1
        return [packet]


def make_clip(path, width=320, height=180, seconds=2.0, fps=10, vcodec="h264", acodec="aac", rate=48000,
              rotate=0, audio=True, pix_fmt="yuv420p"):
    """Write a test video to path (the container follows its extension) and return path."""
    import av
    with av.open(str(path), "w") as c:
        raw = H264(c, width, height, fps) if vcodec == "h264" else None
        if raw:
            v = raw.stream
        else:
            v = c.add_stream(vcodec, rate=fps)
            v.width, v.height, v.pix_fmt = width, height, pix_fmt
        if rotate:
            v.set_display_rotation(rotate)
        a = None
        if audio:
            a = c.add_stream(acodec, rate=rate)
            a.layout = "stereo"
        yy, xx = np.mgrid[0:height, 0:width]
        for i in range(int(seconds * fps)):
            img = np.zeros((height, width, 3), np.uint8)
            img[..., 0] = (xx * 255 // width + i * 9) % 256
            img[..., 1] = yy * 255 // height
            img[..., 2] = (i * 25) % 256  # a different colour every frame, to tell them apart
            frame = av.VideoFrame.from_ndarray(img, format="rgb24")
            frame.pts, frame.time_base = i, Fraction(1, fps)
            c.mux(raw.packets(frame) if raw else v.encode(frame))
        if not raw:
            c.mux(v.encode(None))
        if a is not None:
            n = int(seconds * rate)
            tone = (0.2 * np.sin(2 * np.pi * 330 * np.arange(n) / rate)).astype(np.float32)
            step = 960
            for start in range(0, n, step):
                chunk = np.ascontiguousarray(np.stack([tone[start:start + step]] * 2))
                frame = av.AudioFrame.from_ndarray(chunk, format="fltp", layout="stereo")
                frame.sample_rate, frame.pts, frame.time_base = rate, start, Fraction(1, rate)
                c.mux(a.encode(frame))
            c.mux(a.encode(None))
    return path
