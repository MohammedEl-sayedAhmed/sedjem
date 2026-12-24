"""THIRD-PARTY-NOTICES: the licences of everything a desktop build bundles that isn't Sedjem's own.

desktop/build.py writes it into every build, beside Sedjem's LICENSE. The list comes from the build itself: the
records PyInstaller keeps in build/Sedjem/ name each bundled file and where it was copied from. Each file then
belongs to a Python package (by the package's own file list), to Python, or to a package of the Linux system the
build ran on, and that owner's licence files go in, word for word.

A new package that brings its licence needs no work here. What packages don't say themselves is in
licences/bundled.toml, with the texts beside it: which other projects' code is inside a wheel, and the licences
some wheels leave out or state wrongly. The build stops, with a list, when something it bundles has no entry: a package
without a licence text, a native library nobody has named, a file nobody owns, or a new version of a package whose
libraries were checked at another. It also stops for anything that is under the GPL alone (gpl_only, below): the author
offers Sedjem under commercial licences too, and a copy under one can't contain that. And it stops for anything under the
LGPL without the address of its source, which that licence asks for. tests/test_notices.py asks the same of the installed
packages, before any build.
"""
import ast
import os
import platform
import re
import subprocess
import sys
import sysconfig
import tomllib
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from importlib import metadata
from pathlib import Path

LICENCES = Path(__file__).resolve().parent / "licences"
NAME = "THIRD-PARTY-NOTICES"
RECORDS = ("COLLECT-00.toc", "PYZ-00.toc", "PKG-00.toc")  # the copied files, the modules and the start-up scripts
# a package's own licence files: whatever is in its licenses folder, or is called like one
LICENCE_FILE = re.compile(r"(^|/)licen[cs](es|ing)/|(^|/)[^/]*(licen[cs]e|copying|copyright|notice)[^/]*$", re.I)
NOT_TEXT = re.compile(r"\.(py|pyc|pyi|pyd|so|dll|js|json|toml)$", re.I)
# a native library, but not a package's extension module, which is the package's own code
LIBRARY = re.compile(r"(?<!\.abi3)\.so(\.\d+)*$|\.dll$|\.dylib$", re.I)
EXTENSION = re.compile(r"\.(cpython-|cp\d+-|abi3)[^/]*$", re.I)
GPL = re.compile(r"(?<!L)GPL|(?<!Lesser )(?<!Library )General Public Licen[cs]e", re.I)
LGPL = re.compile(r"LGPL|(?:Lesser|Library) General Public Licen[cs]e", re.I)
# "or" before another licence to choose, and not before another version of the same one
OR = re.compile(r"\sor\s(?!\(?(?:at your (?:option|choice)|(?:any |a )?(?:later|newer|higher|greater|above)|v?\d))", re.I)
RULE = "=" * 100


@dataclass
class Entry:
    """One project in the notices. texts are (file name, text) pairs."""
    name: str
    version: str
    licence: str
    where: str = ""
    note: str = ""
    texts: list = field(default_factory=list)
    source: str = ""


def table():
    """licences/bundled.toml: what the packages don't say themselves."""
    return tomllib.loads((LICENCES / "bundled.toml").read_text(encoding="utf-8"))


def plain(name):
    """A package's name as in the table: Proxy_Tools is proxy-tools."""
    return re.sub(r"[-_.]+", "-", name).lower()


def same(path):
    """A path in the one form that two spellings of it share."""
    return os.path.normcase(os.path.abspath(path))


def read(path):
    data = Path(path).read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    return text.replace("\r\n", "\n").strip("\n")


def matches(name, patterns):
    return any(fnmatchcase(name.lower(), p) for p in patterns)


def is_library(name):
    return bool(LIBRARY.search(name)) and not EXTENSION.search(name)


def records(work):
    """Every (name in the build, source, kind) in PyInstaller's records, which are Python literals."""
    def walk(value):
        if isinstance(value, (list, tuple)):
            if len(value) == 3 and all(isinstance(part, str) for part in value):
                yield tuple(value)
            else:
                for part in value:
                    yield from walk(part)
    for name in RECORDS:
        yield from walk(ast.literal_eval((Path(work) / name).read_text(encoding="utf-8")))


def licence_name(meta):
    """The licence a package's metadata states, in a few words. The classifiers count only when it states none: they
    are broader, and don't say "or later" or name an exception. For a statement too long to show here, see the text,
    or give the package a licence in the table."""
    stated = (meta.get("License-Expression") or meta.get("License") or "").strip()
    if stated and stated.upper() != "UNKNOWN":
        return stated if "\n" not in stated and len(stated) <= 80 else "see the text"
    classes = [c.split(" :: ")[-1] for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    return ", ".join(c for c in classes if c != "OSI Approved") or "see the text"


def gpl_only(licence):
    """Whether a licence, as a name or in a few words, is the GPL (or the AGPL) for all or a part of a project, with
    no other licence to choose and no exception for programs that contain it. The LGPL isn't meant."""
    for part in re.split(r",|;|\band\b", " ".join(licence.split()), flags=re.I):
        if all(GPL.search(c) and not re.search(r"\bWITH\s+\S*exception", c, re.I) for c in OR.split(part)):
            return True
    return False


def statements(meta, texts):
    """All that a package says of its licence, for gpl_only: a long statement too, the classifiers, and, when they name
    neither the GPL nor the LGPL ("see COPYING"), a text that opens with the GPL. Empty when its metadata names none."""
    stated = (meta.get("License-Expression") or meta.get("License") or "").strip()
    classes = [c for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    said = "; ".join(s for s in (stated, *classes) if s and s.upper() != "UNKNOWN")
    if said and not GPL.search(said) and not LGPL.search(said):
        said = "; ".join([said, *(top for _, text in texts if GPL.search(top := " ".join(text[:200].split())))])
    return said


def no_source(title, licence, source):
    """The problem, in a list, of something under the LGPL without the address of its source."""
    if LGPL.search(licence) and not source.startswith("https://"):
        return [f"{title}: under the LGPL, but licences/bundled.toml has no address for its source"]
    return []


def from_table(names):
    return [(name, read(LICENCES / name)) for name in names]


def with_libraries(entry, files, known, problems):
    """entry, then one Entry for each other project in it. files are the owner's bundled files; a native library
    among them that known, the owner's part of the table, doesn't name is a problem."""
    entries, named = [entry], list(known.get("own", []))
    for lib in known.get("libraries", []):
        found = sorted({Path(f).name for f in files if matches(Path(f).name, lib.get("files", []))})
        named += lib.get("files", [])
        if "files" in lib and not found:
            continue  # the other system's
        where = f"in {entry.name}: " + (", ".join(found) or "compiled into its libraries")
        texts = from_table(lib.get("texts", []))
        note = lib.get("note", "")
        if not texts:
            note = f"{note} The text is with {entry.name}, above.".strip()
        source = lib.get("source", known.get("source", "") if LGPL.search(lib["licence"]) else "")
        entries.append(Entry(lib["name"], lib.get("version", ""), lib["licence"], where, note, texts, source))
        problems += no_source(f"{lib['name']}, in {entry.name} {entry.version}", lib["licence"], source)
        if gpl_only(lib["licence"]):
            problems.append(f"{lib['name']}, in {entry.name} {entry.version}: under the GPL ({lib['licence']})")
    for name in sorted({Path(f).name for f in files}):
        if is_library(name) and not matches(name, named):
            problems.append(f"{entry.name} {entry.version}: whose library is {name}? licences/bundled.toml doesn't say")
    return entries


def package(dist, files, known, problems):
    """The entries of one installed package, for the files of it that are bundled."""
    name, version = dist.metadata["Name"], dist.version
    known = known.get(plain(name), {})
    if known.get("version", version) != version:
        problems.append(f"{name} {version}: licences/bundled.toml was checked at {known['version']}. Look at the new "
                        "version's libraries and licences, then change it there")
    texts = [(str(f), read(f.locate())) for f in dist.files or []
             if LICENCE_FILE.search(f.as_posix()) and not NOT_TEXT.search(f.name) and Path(f.locate()).is_file()]
    texts = [(n, t) for n, t in texts if t] + from_table(known.get("texts", []))
    if not texts:
        problems.append(f"{name} {version}: no licence text, in the package or in licences/bundled.toml")
    licence, said = known.get("licence") or licence_name(dist.metadata), known.get("licence") or statements(dist.metadata, texts)
    if not said:
        problems.append(f"{name} {version}: its metadata names no licence. Read its text, and name the licence in "
                        "licences/bundled.toml")
    if gpl_only(said) and "only" not in known:
        problems.append(f"{name} {version}: under the GPL ({licence}). Leave it out of the build, or name the parts "
                        "that can be in one in licences/bundled.toml")
    source = known.get("source", "")
    problems += no_source(f"{name} {version}", said, source)
    return with_libraries(Entry(name, version, licence, texts=texts, source=source), files, known, problems)


def python(files, known, problems):
    """Python's own entries. Its licence file is beside its library, or on Windows beside python.exe."""
    places = [Path(sysconfig.get_path("stdlib")), Path(sys.base_prefix)]
    texts = [("LICENSE.txt", read(p / "LICENSE.txt")) for p in places if (p / "LICENSE.txt").is_file()][:1]
    if not texts:
        problems.append(f"Python: no LICENSE.txt in {' or '.join(map(str, places))}")
    entry = Entry("Python", sys.version.split()[0], "PSF-2.0", texts=texts)
    return with_libraries(entry, files, known.get("python", {}), problems)


def system_owners(paths):
    """{path: its package, version and source package} for files of a Debian or Ubuntu system; the rest are left out."""
    def ask(*args):
        try:
            return subprocess.run(["dpkg-query", *args], capture_output=True, text=True, timeout=60,
                                  env={**os.environ, "LC_ALL": "C"}).stdout
        except (OSError, subprocess.SubprocessError):
            return ""  # another system
    # dpkg knows a file by the path it was installed at: /lib/… for what is also /usr/lib/…. The file that a link points
    # to comes first, because that is the file in the build. The order is fixed: the same build, the same answer.
    spellings = {}  # {path: what dpkg may call it}
    for path in paths:
        spellings[path] = [s for p in dict.fromkeys((os.path.realpath(path), path))
                           for s in (p, p.removeprefix("/usr") if p.startswith("/usr/") else "/usr" + p)]
    question = dict.fromkeys(s for each in spellings.values() for s in each)
    known = {}  # {a spelling: its package}
    for line in ask("-S", *question).splitlines() if question else []:
        # "a:amd64, b: /path" names packages. "diversion by a from: /path" and "local diversion to: /path" don't: they
        # tell of a file that was moved out of the way. A package's name has no space.
        names, _, path = line.partition(": ")
        packages = sorted(names.split(", "))  # dpkg promises no order for them
        if not any(" " in name for name in packages):
            known[path] = packages[0]
    owners = {path: next((known[s] for s in each if s in known), "") for path, each in spellings.items()}
    asked = sorted(set(owners.values()) - {""})
    if not asked:
        return {}
    facts = dict(line.split("\t", 1) for line in ask(
        "-W", "-f", "${binary:Package}\t${source:Package} ${source:Version}\n", *asked).splitlines())
    facts.update({name.split(":")[0]: value for name, value in facts.items()})
    return {path: (name.split(":")[0], *facts[name].split(" ", 1)) for path, name in owners.items() if name in facts}


def system_source(name, version):
    """The page of a source package at a version, where Debian or Ubuntu keeps every version it had."""
    try:
        debian = platform.freedesktop_os_release().get("ID") == "debian"
    except OSError:
        debian = False
    return (f"https://snapshot.debian.org/package/{name}/{version}/" if debian else
            f"https://launchpad.net/ubuntu/+source/{name}/{version}")


def system(name, version, packages, files, problems, known, root=Path("/usr/share")):
    """The entry of a system's source package: the licences of its libraries by known, the table's list of them, its
    copyright file, and the common licences that file refers to. The file also has the licences of the package's
    programs, tests and other libraries, so it can't tell a library's: one that known doesn't have is a problem."""
    texts, licences = [], []
    for path in sorted(files):
        licence = next((lic for pattern, lic in known.items() if matches(Path(path).name, [pattern])), "")
        licences += [licence] if licence not in licences else []
        if not licence or gpl_only(licence):
            problems.append(f"{path}, from {name} {version} of the Linux system: " + (f"under the GPL ({licence})"
                            if licence else "its licence isn't in licences/bundled.toml, [system]"))
    for pkg in sorted(packages):
        path = root / "doc" / pkg / "copyright"
        if not path.is_file():
            problems.append(f"{name} {version}: no {path}")
        elif all(read(path) != text for _, text in texts):
            texts.append((f"{pkg}/copyright", read(path)))
    common = {m for _, text in texts for m in re.findall(r"/usr/share/common-licenses/([\w.+-]*\w)", text)}
    texts += [(c, read(root / "common-licenses" / c)) for c in sorted(common)
              if (root / "common-licenses" / c).is_file()]
    where = "from the Linux system the build ran on: " + ", ".join(sorted({Path(f).name for f in files}))
    return Entry(name, version, ", ".join(licences), where, texts=texts, source=system_source(name, version))


def installed_files():
    """{each installed file: its package}"""
    installed = {}
    for dist in metadata.distributions():
        for f in dist.files or []:
            installed.setdefault(same(f.locate()), dist)
    return installed


def bundled(work):
    """The names of the installed packages with a file in the build whose records are in the folder work."""
    installed = installed_files()
    sources = {same(source) for _, source, kind in records(work)
               if kind not in ("SYMLINK", "OPTION") and source not in ("", "-")}
    return {plain(installed[path].metadata["Name"]) for path in sources if path in installed}


def collect(work, root):
    """(entries, problems) for the build whose records are in the folder work, of the source tree root."""
    known, problems, entries = table(), [], []
    installed = installed_files()
    sites = tuple({same(sysconfig.get_path(p)) + os.sep for p in ("purelib", "platlib")})
    pythons = tuple({same(sysconfig.get_path(p)) + os.sep for p in ("stdlib", "platstdlib")})
    base, own = same(sys.base_prefix) + os.sep, same(root) + os.sep
    packages, of_python, anywhere, left = {}, [], {}, []
    builder = metadata.distribution("pyinstaller")  # its start-up program is in every build
    packages[plain(builder.metadata["Name"])] = (builder, [])
    for _, source, kind in records(work):
        if kind in ("SYMLINK", "OPTION") or source in ("", "-"):
            continue
        path, name = same(source), Path(source).name
        shared = next((lib["name"] for lib in known["libraries"] if matches(name, lib["files"])), None)
        if shared:
            anywhere.setdefault(shared, []).append(name)
        elif path in installed:
            dist = installed[path]
            packages.setdefault(plain(dist.metadata["Name"]), (dist, []))[1].append(path)
        elif path.startswith(sites):
            problems.append(f"{source}: in no installed package's file list")
        elif path.startswith(own):
            continue  # Sedjem's own, and what PyInstaller made for this build
        elif path.startswith(pythons):
            of_python.append(path)
        else:
            left.append(source)
    owners = system_owners(left) if sys.platform == "linux" else {}
    sources = {}
    for path in left:
        if path in owners:
            pkg, source, version = owners[path]
            group = sources.setdefault((source, version), (set(), []))
            group[0].add(pkg)
            group[1].append(path)
        elif same(path).startswith(base):
            of_python.append(path)
        else:
            problems.append(f"{path}: from no package that this build knows")
    entries += python(of_python, known["packages"], problems)
    for name, (dist, files) in sorted(packages.items()):
        only = known["packages"].get(name, {}).get("only", ["*"])
        problems += [f"{name} {dist.version}: {f} is under the GPL. Leave it out of the build" for f in sorted(files)
                     if not matches(Path(f).as_posix(), only)]
        entries += package(dist, files, known["packages"], problems)
    for lib in known["libraries"]:
        if lib["name"] in anywhere:
            source = lib.get("source", "")
            entries.append(Entry(lib["name"], lib.get("version", ""), lib["licence"],
                                 ", ".join(sorted(set(anywhere[lib["name"]]))), lib.get("note", ""),
                                 from_table(lib["texts"]), source))
            problems += no_source(lib["name"], lib["licence"], source)
    for (name, version), (pkgs, files) in sorted(sources.items()):
        entries.append(system(name, version, pkgs, files, problems, known.get("system", {})))
    return entries, problems


def unrecorded(work, internal):
    """The files of a finished build that PyInstaller's records don't have, so that nothing gets in another way."""
    recorded = {same(Path(internal) / dest) for dest, _, _ in records(work)}
    return [f"{path}: in the build, but not in PyInstaller's records" for path in sorted(Path(internal).rglob("*"))
            if path.is_file() and not path.is_symlink() and path.name != NAME and same(path) not in recorded]


def render(entries):
    """The notices as text. A text that is the same as an earlier one is not repeated, only pointed to."""
    out = ["Third-party notices", "",
           "This copy of Sedjem contains the projects listed here, each with its own licence. Sedjem's own licence is",
           "in the file LICENSE. The list was made with this copy, from the files in it. The speech models are not in",
           "it: each has its licence where it is downloaded from.", ""]
    titles = [f"{e.name} {e.version}".strip() for e in entries]
    out += [f"  {title}: {e.licence}" for title, e in zip(titles, entries)]
    seen = {}
    for title, e in zip(titles, entries):
        out += ["", RULE, title, f"Licence: {e.licence}"]
        out += [f"Files: {e.where}"] if e.where else []
        out += [f"Note: {e.note}"] if e.note else []
        out += [f"Source: {e.source}"] if e.source else []
        out.append(RULE)
        for name, text in e.texts:
            if text in seen:
                out += ["", f"--- {name}: the same text as {seen[text]}, above"]
            else:
                seen[text] = f"{name} of {title}"
                out += ["", f"--- {name}", "", text]
    return "\n".join(out) + "\n"


def write(work, internal, root):
    """Write the notices of the build in the folder internal. SystemExit, with the list, if anything has no entry."""
    entries, problems = collect(work, root)
    problems += unrecorded(work, internal)
    if problems:
        sys.exit("desktop/notices.py: not everything in this build has a licence entry, so it has no " + NAME +
                 " (docs/10-desktop.md, Third-party notices):\n  " + "\n  ".join(problems))
    path = Path(internal) / NAME
    path.write_text(render(entries), encoding="utf-8", newline="\n")
    return path, len(entries)
