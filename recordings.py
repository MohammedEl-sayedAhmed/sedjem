"""Opening a recording. Every place that reads an audio or video file uses open_recording() or decode_audio().

PyAV (the FFmpeg libraries) finds out what a file is from its content and its name, and FFmpeg also knows many formats
that hold no recording: playlists, numbered pictures, subtitles, screens and microphones. open_recording gives FFmpeg
the list of the formats that carry one (FORMATS), and says clearly when a file is something else.

tests/test_recordings.py checks the list, and that no other code opens a recording by itself.
"""
import itertools
from pathlib import Path

# FFmpeg's own names (python -m av --formats lists them; a format with several names needs one of them here). Each was
# looked up in the source of FFmpeg 8.1.3.
#
# Left out, because they hold no recording: playlists and other lists (hls, dash, concat, imf, sdp, rtsp, rtp, sap),
# pictures (image2 and others), devices and lavfi, subtitles and other text (vobsub, tty, webvtt, srt and so on), and
# video that never has sound (h264, hevc, ivf and so on). Left out too, because nobody keeps a recording in them: mlv
# (Magic Lantern's camera files), the formats of games and ringtones, rare compressors, and samples without a header.
FORMATS = (
    # phones, computers and the web: MP4, M4A, MOV and 3GP are mov, MKV and WebM matroska, WMA and WMV asf, Opus ogg
    "mov", "mp3", "matroska", "ogg", "flac", "wav", "w64", "aac", "loas", "amr", "amrnb", "amrwb", "asf", "asf_o", "aiff",
    "caf", "au", "avi", "flv", "live_flv", "kux", "mpeg", "mpegts", "rm", "ivr", "nsv", "vivo", "swf", "nut",
    # voice recorders and telephones
    "dss", "act", "qcp", "voc", "gsm", "sln", "g722", "g723_1", "g728", "g729", "bit", "ilbc", "alaw", "mulaw", "sbc",
    # cameras, television and security cameras
    "dv", "mxf", "gxf", "lxf", "r3d", "wtv", "ty", "pva", "nuv", "dhav", "hxvs", "ifv", "luodat", "lvf", "mxg",
    # discs, music players, audiobooks, and sound editors and speech collections
    "ac3", "eac3", "dts", "dtshd", "truehd", "mlp", "spdif", "iamf", "wv", "ape", "tta", "tak", "shn", "mpc", "mpc8", "oma",
    "aea", "vqf", "dsf", "wsd", "iff", "aa", "sox", "nistsphere", "nsp", "ircam", "avr", "epaf", "pvf",
)
# It takes files, in one of FORMATS
ONLY = {"format_whitelist": ",".join(FORMATS), "protocol_whitelist": "file", "enable_drefs": "0", "use_absolute_path": "0"}

# The endings of playlists and of other lists of files
PLAYLISTS = frozenset({"m3u", "m3u8", "mpd", "pls", "xspf", "asx", "wax", "wvx", "wpl", "zpl", "ram", "smil", "cue",
                       "ffconcat", "sdp"})

IS_LIST = "this file is a playlist or another list of files, not a recording. Add the recordings themselves."
NOT_ONE = "this file isn't a recording that Sedjem can read"


class NotARecording(ValueError):
    """The file isn't in one of FORMATS. The message is for the user."""


def open_recording(path, container_options=None, **more):
    """av.open for reading a recording: a file in one of FORMATS, whatever its name. more: av.open's other arguments
    (format=, options= ...). Raises NotARecording for a playlist and for a file in another format, and PyAV's own errors
    for the rest (a missing or a damaged file). The name only chooses between the two messages."""
    import av
    try:  # metadata_errors: a title in an older encoding, such as Windows' Arabic one, is no reason to refuse a file
        return av.open(str(path), "r", container_options={**(container_options or {}), **ONLY}, metadata_errors="ignore", **more)
    except (av.error.ArgumentError, av.error.InvalidDataError, av.error.EOFError) as e:
        if Path(path).suffix[1:].lower() in PLAYLISTS:
            raise NotARecording(IS_LIST) from e
        if isinstance(e, av.error.ArgumentError):  # what FFmpeg answers for a format that isn't on the list
            raise NotARecording(NOT_ONE) from e
        raise


def packets(container, stream):
    """The frames of a sound stream, a list for each packet. A damaged packet gives an empty list, and the rest is read.
    PyAV's error is raised where nothing more of the file can be read, so that no sound is lost without a word, and when
    no packet at all can be decoded."""
    import av
    first_error, some = None, False
    for packet in container.demux(stream):  # (the last one flushes the decoder)
        try:
            frames = packet.decode()
        except av.error.FFmpegError as e:
            frames, first_error = [], first_error or e
        some = some or bool(frames)
        yield frames
    if first_error and not some:
        raise first_error


def form(frame):
    """What an AudioResampler takes only one of. It changes on the way in a file joined from two."""
    return frame.format.name, frame.layout.name, frame.layout.nb_channels, frame.sample_rate


def decode_audio(path, sampling_rate=16000):
    """The sound of a recording as mono float32 samples, as faster-whisper's function of the same name gives it. That
    one opens files in any format, and stops at a damaged packet and where the rate or the channels change."""
    import av
    import numpy as np
    parts = [np.zeros(0, np.int16)]
    with open_recording(path) as container:
        if not container.streams.audio:
            raise NotARecording("the file has no audio track")
        frames = itertools.chain.from_iterable(packets(container, container.streams.audio[0]))
        for _, alike in itertools.groupby(frames, form):
            resampler, waiting = av.AudioResampler(format="s16", layout="mono", rate=sampling_rate), av.AudioFifo()

            def resample(frame, resampler=resampler):
                parts.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(frame))
            for frame in alike:
                frame.pts = None  # only the samples count
                waiting.write(frame)
                if waiting.samples >= 500_000:  # many frames at a time: faster than each on its own
                    resample(waiting.read())
            if waiting.samples:
                resample(waiting.read())
            resample(None)
    return np.concatenate(parts).astype(np.float32) / 32768.0
