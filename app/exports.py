"""Exporting transcripts (#9, #150): the transcripts chosen in the Export dialog, in one format, as a zip or as files
for a folder, or as one combined file with them all in the order chosen; and the name of every export file.

Every file is named after its transcript's title and then the model in brackets (stem), so that two transcripts of
one recording made with two models have two names: "Lecture 1 (Cohere Transcribe Arabic).srt". A version picked in
History has its number after the title: "Lecture 1 v2 (Cohere Transcribe Arabic).srt". A name keeps its spaces and
loses only what Windows, macOS or Linux refuse (clean). A course's lectures go in a folder named after the course,
numbered in playlist order; a name used twice gets -2, -3, and a name Windows reserves (CON, NUL, AUX…) gets _, as
course folders do (app/courses.py). The exception is a folder course written Into a folder (beside=True): each file
has its recording's own name, "Lecture 1.srt" for Lecture 1.mp4, with no subfolder and no number, so that a video
player shows it with the recording. When that name is taken, in the folder or by another file of the export (a
transcript of the same recording by another model), the file is named like its recording with the model, "Lecture 1
(Cohere Transcribe Arabic).srt" (AgDR 25: VLC prefers the exact name, and mpv loads only that one). Into a folder
never writes over a file that is there (write). The text of each file is what the transcript's own Export gives: its
current version, with the details. The page names a file in the same way (app.js exportStem).
"""
import io
import os
import re
import zipfile
from pathlib import Path

from . import report
from . import transcript as T

COMBINED = ("txt", "md", "json")  # subtitles have one timeline for each file, so they aren't put in one
RULE = "\n" + "-" * 60 + "\n\n"  # between the transcripts of a combined text file
FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')  # what Windows refuses in a file name (and / everywhere)
SPACES = re.compile(r"[\s﻿]+")  # (the page's \s has ﻿ and not \x85: both are spaces here and there)
MAX_NAME = 150   # bytes (UTF-8) of a title, a recording's name or a course's in a file's name: with the model, the
MAX_MODEL = 50   # version and -2, a name stays under the 255 bytes that file systems allow
MAX_EXACT = 250  # bytes of a recording's exact name: a subtitle file's whole name, ".json" too, stays under 255
CAPTIONS = "YouTube captions"  # the model of a transcript made from YouTube's captions (app/youtube.py CAPTIONS_TITLE)
# The names Windows reserves for devices, alone or before a dot ("NUL.txt" and "Con. Law" are the devices too); only
# ASCII and superscript digits, as Windows has, and as the page's pattern matches (app.js fileSafe)
RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?$", re.I)


def chosen(store, ids):
    """[(job, transcript)] of the transcriptions with these ids that have a transcript, in the order given, each once.
    KeyError with the id of one that doesn't exist."""
    out = []
    for jid in dict.fromkeys(ids):
        job = store.get(jid)
        if job is None:
            raise KeyError(jid)
        data = store.transcript(jid)
        if data and isinstance(data.get("lines"), list):
            out.append((job, data))
    return out


def rendered(job, data, fmt):
    lines, edited = data["lines"], bool(data.get("edited"))
    return T.EXPORTS[fmt][0](job, lines, report.details(job, lines, edited))


def clean(text, limit=MAX_NAME):
    """A name as it is, but valid on Windows, macOS and Linux: the characters they refuse become spaces, with one space
    between words, no space or dot at either end (Windows drops them at the end, and a dot at the start hides a file),
    at most limit bytes in UTF-8, cut between two characters."""
    name = SPACES.sub(" ", FORBIDDEN.sub(" ", str(text or ""))).strip(" .")
    return name.encode("utf-8")[:limit].decode("utf-8", "ignore").rstrip(" .")


def safe(name):
    """A name Windows reserves, with _ after the reserved part, so that it is no longer a device's: "CON_",
    "Con_. Law 101"."""
    if not RESERVED.match(name):
        return name
    head, dot, rest = name.partition(".")
    return f"{head}_{dot}{rest}"


def model_of(job):
    """The model's title as a file's name has it: the job's model_title, else the model's id; "YouTube captions" for
    a transcript made from YouTube's captions; "" when the job says none."""
    if job.get("kind") == "captions":
        return CAPTIONS
    return clean(job.get("model_title") or job.get("model"), MAX_MODEL)


def stem(job, title=None, tag=""):
    """An export's name without its extension: the title (the job's, unless another is given), the tag of a version
    picked in History ("v2"), and the model in brackets."""
    name = safe(clean(job.get("title") if title is None else title) or "transcript")
    model = model_of(job)
    return name + (f" {tag}" if tag else "") + (f" ({model})" if model else "")


def recording(job):
    """The name of the recording of a lecture of a folder course, without its extension, as it is in the folder, up to
    MAX_EXACT bytes (a character that Windows refuses, such as ?, still becomes a space); "" for any other
    transcript, or when the job doesn't keep it."""
    course = job.get("course") if isinstance(job.get("course"), dict) else {}
    if course.get("local") != "folder":
        return ""
    return clean(os.path.splitext(os.path.basename(str(job.get("source_name") or "")))[0], MAX_EXACT)


def folder_of(jobs):
    """The folder of the recordings of these transcriptions, when they are all lectures of one folder course and the
    folder is still there, else None: where the desktop window's dialogs open."""
    courses = [job.get("course") if isinstance(job.get("course"), dict) else {} for job in jobs]
    if not courses or len({c.get("id") for c in courses}) != 1 or any(c.get("local") != "folder" for c in courses):
        return None
    path = courses[0].get("path")
    return path if isinstance(path, str) and os.path.isdir(path) else None


def files(jobs, fmt, beside=False):
    """[(path, text, other)]: one file for each transcript, its path relative to the zip or the folder, with / between
    folders. Lecture numbers have as many digits as the course's count, at least two, so they sort in order.
    beside: the files go Into a folder, where the lectures of a folder course are put flat, each with its recording's
    own name, when they are of one folder course (lectures of two keep the courses' subfolders and numbers); other is
    then the name to use when that one is taken in the folder (its recording's name with the model), else None. A
    name taken by another file of the export gets other at once, then -2, -3."""
    courses = [job.get("course") if isinstance(job.get("course"), dict) else {} for job, _ in jobs]
    flat = beside and len({c.get("id") for c in courses if c.get("local") == "folder"}) == 1
    out, used = [], set()
    for (job, data), course in zip(jobs, courses):
        other = None
        if flat and course.get("local") == "folder":
            own = recording(job)
            if own and f"{safe(own)}.{fmt}".lower() not in used:  # "Lecture 1", else "Lecture 1 (Cohere…)"
                base, other = safe(own), f"{stem(job, own)}.{fmt}"
            else:  # taken in the export, or a job that doesn't keep its recording's name: with the model
                base = stem(job, own or None)
        elif course.get("title") and course.get("index") is not None:
            width = max(2, len(str(course.get("count") or "")))
            folder = safe(clean(course["title"]) or "Course")
            base = f"{folder}/{str(course['index']).zfill(width)}-{stem(job)}"
        else:
            base = stem(job)
        path, n = f"{base}.{fmt}", 2
        while path.lower() in used:  # (names that differ only in case are one file on Windows and macOS)
            path, n = f"{base}-{n}.{fmt}", n + 1
        used.add(path.lower())
        out.append((path, rendered(job, data, fmt), other))
    return out


def combined(jobs, fmt):
    """One file with every transcript, in the order given: Markdown with a rule between them, JSON as a list, text
    with a line between them."""
    parts = [rendered(job, data, fmt) for job, data in jobs]
    if fmt == "json":
        return "[\n" + ",\n".join(parts) + "\n]\n"
    if fmt == "md":
        return "\n\n---\n\n".join(p.rstrip("\n") for p in parts) + "\n"
    return RULE.join(parts)


def zipped(found):
    """The files in a zip, deflated."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, text, _ in found:
            z.writestr(path, text.encode("utf-8"))
    return buf.getvalue()


def name(jobs):
    """The name of the zip or the combined file, without its extension: the course's, when every transcript is a
    lecture of the same course, else sedjem-transcripts (app.js expName)."""
    courses = {(job.get("course") or {}).get("id") for job, _ in jobs}
    title = (jobs[0][0].get("course") or {}).get("title") if len(courses) == 1 and None not in courses else None
    return (safe(clean(title)) if title else "") or "sedjem-transcripts"


def write(folder, found):
    """Write the files (files with beside=True) into folder, the desktop window's Into a folder, each inside it, and
    never over a file that is already there: a name in use gives way to the file's other name, if it has one, and then
    gets -2, -3, as a name used twice in one export does. Returns (how many files, how many of them have a name other
    than their first)."""
    folder = Path(folder).resolve()
    renamed = 0
    for path, text, other in found:
        dest = (folder / path).resolve()
        if folder not in dest.parents:
            raise ValueError(f"not inside the folder: {path}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        target = dest
        for target in names(dest, other):
            try:
                with open(target, "x", encoding="utf-8") as f:  # "x": fails if the name is taken, even by a file
                    f.write(text)                             # that differs only in case on Windows and macOS
                break
            except FileExistsError:
                continue
        renamed += target != dest
    return len(found), renamed


def names(dest, other=None):
    """The names to try for a file, in order: dest, its other name (a plain name, in the same folder), then the last
    of them with -2, -3 and so on."""
    yield dest
    last = dest.with_name(other) if other and other != dest.name else dest
    if last != dest:
        yield last
    n = 2
    while True:
        yield last.with_name(f"{last.stem}-{n}{last.suffix}")
        n += 1
