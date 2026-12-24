---
id: AgDR-0031
timestamp: 2026-12-24T00:17:34Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# VP9 and Opus in the same MP4 file where no H.264 encoder works

> In the context of the small video that a job keeps beside its transcript, facing systems where no H.264 encoder works and Linux desktops that can't play H.264, I decided to try VP9 after the H.264 encoders and to put it with Opus sound into the same `video.mp4` to achieve a video on every system that plays in the app, accepting 1.2 to 1.8 times the processor time and a file that some older players may not open.

## Context

A recording that a browser can't play is converted for the job page (`app/video.py`). Until now only H.264 encoders
were tried, and without one the job went on without its video.

The window on Linux can be GTK WebKit, which plays what the system's GStreamer can decode. On Ubuntu 24.04 with only
the packages that WebKit requires, an H.264 file doesn't play: its decoder is in `gstreamer1.0-libav`, which is only
suggested. The same system has no AAC decoder. It has decoders for VP9 and Opus.

The video has one name in the whole app: `video.mp4` in the job's folder, served as `video/mp4`, shared by reruns and
saved as an MP4 file by the browser's "Save video as".

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| VP9 and Opus in MP4 | Plays and seeks in Chromium and in GTK WebKit without an H.264 decoder. The name and the address stay. Both encoders are in PyAV's FFmpeg. | More processor time than x264. Some older players may not open VP9 in an MP4 file. |
| VP9 and Opus in WebM | The usual container for the two formats. | A second name and content type in the job folder, the server and the reruns. In a test, a page in GTK WebKit got neither the length nor an error for the WebM file. |
| VP9 and AAC in MP4 | AAC sound could be copied as it is. | The plain Linux system can't play the sound. |
| OpenH264 | H.264, so older players open the file. | A system without an H.264 decoder can't play it. It needs a further library. At 2 Mb/s the camera clip below took 10.6 MB instead of the 4.0 MB of x264, both without sound, and the worst moment of the scrolling text had a VMAF of 75.5 instead of 91.0. |
| No video without an H.264 encoder, as before | Nothing to do. | The job page has no picture. |

Three clips of 60 seconds were converted from 1080p to 720p, in turns and three times each, on a Core i5-12450H that
had other work. The processor time is the median. VMAF compares the picture with the original, and 100 is the best.

| Clip | x264: time, size, VMAF | VP9 and Opus: time, size, VMAF |
|------|------------------------|--------------------------------|
| Slides | 26.4 s, 2.3 MB, 95.0 | 31.4 s, 2.5 MB, 96.8 |
| Camera | 30.2 s, 5.0 MB, 90.6 | 39.5 s, 3.0 MB, 90.6 |
| Text that scrolls | 39.1 s, 23.1 MB, 97.5 | 70.0 s, 22.3 MB, 98.2 |

## Decision

Chosen: VP9 and Opus in MP4, because it is the only option that plays on a Linux desktop without an H.264 decoder and
leaves the rest of the app as it is. H.264 stays first, so nothing changes where x264 or the system's encoder works.

## Consequences

- PyAV's own packages have x264, so their video is the same as before.
- The order is x264, OpenH264, the system's encoder on Windows and macOS, then VP9.
- VP9 uses the constant quality 33 and about 2.5 Mb/s. That is a target, not a ceiling: the scrolling text took
  3.0 Mb/s with its sound. Without the target it took 48.8 MB for a minute.
- The encoder chooses the key frames itself. If it kept those of the recording, a Motion JPEG file, where every picture
  is one, would give a video many times larger than needed. x264 still keeps them, so that its files stay the same as before.
- AAC sound becomes Opus beside VP9 and is no longer copied.
- A recording that already is H.264 is still copied, so a system without an H.264 decoder can't play that one.
- The self-test accepts VP9 on Linux only. Windows and macOS normally have an H.264 encoder of their own.
- The tests make their H.264 clips without an encoder, as uncompressed pictures, so they run with any FFmpeg.

## Artifacts

- Issue [#240](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/240)
- `app/video.py`, `app/selftest.py`, `tests/media.py`, `tests/test_video.py`, `tests/test_ui_video.py`
- [The app](../09-app.md), the part about the video
