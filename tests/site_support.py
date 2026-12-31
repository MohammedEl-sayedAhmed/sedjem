"""Made-up numbers for the website's tests (tests/test_site.py and tests/test_ui_site.py): the stats branch's files as
.github/scripts/repo_stats.py writes them, docs/usage.json as tools/usage_totals.py writes it, large enough to need
thousands separators, and the latest release as GitHub's API gives it, with its SHA256SUMS.txt and the list of
releases. Nothing here is real,
and nothing is fetched.
"""
import json
from datetime import date, timedelta
from pathlib import Path

DAY = date(2026, 12, 2)  # the day of the newest stats
# The downloads of five days: 0.9.2 alone, then 0.10.0, numbered so that it is newer than 0.9.2 only as numbers and
# first counted on the last day, with a preview and the checksum lists, which aren't the app
DOWNLOADS = [
    ("2026-11-28", "v0.9.2", "Sedjem-0.9.2-setup.exe", 380),
    ("2026-11-29", "v0.9.2", "Sedjem-0.9.2-setup.exe", 388),
    ("2026-11-30", "v0.9.2", "Sedjem-0.9.2-setup.exe", 395),
    ("2026-12-01", "v0.9.2", "Sedjem-0.9.2-setup.exe", 400),
    ("2026-12-02", "v0.9.2", "Sedjem-0.9.2-setup.exe", 402),
    ("2026-12-02", "v0.9.2", "Sedjem-0.9.2-linux-x64.tar.gz", 61),
    ("2026-12-02", "v0.9.2", "SHA256SUMS.txt", 9),
    ("2026-12-02", "v0.10.0", "Sedjem-0.10.0-setup.exe", 1180),
    ("2026-12-02", "v0.10.0", "Sedjem-0.10.0-linux-x64.tar.gz", 96),
    ("2026-12-02", "v0.10.0", "SHA256SUMS.txt", 12),
    ("2026-12-02", "v0.10.1-preview.20261201", "Sedjem-0.10.1-preview.20261201-setup.exe", 7),
]
TOTAL, LATEST, RELEASE = 402 + 61 + 1180 + 96 + 7, 1180 + 96, "0.10.0"
STARS = 1021
# Page views for the 40 days to the day before DAY (GitHub's traffic numbers lag a day)
VIEWS = [(DAY - timedelta(days), 3 + days * 7 % 11, 1 + days % 4) for days in range(40, 0, -1)]
VIEWS_30 = sum(n for d, n, _ in VIEWS if d >= DAY - timedelta(30))
# The newest month of the totals, and an older one the page must not show
APP = {"month": "2026-11", "installs": 1204, "countries": 23, "transcriptions": 5310, "hours": 2750.5,
       "model": "whisper_medium"}
WEBSITE = {"page_views": 12345, "countries": 31, "clicks": 678}


# The newest month's installs by country, folded as the totals file has them: the page names the five with the most
# and adds Jordan to "other"
WHERE = {"EG": 640, "SA": 210, "AE": 120, "US": 60, "DE": 41, "JO": 30, "other": 103}


def totals(month, installs, countries, transcriptions, hours, models, where=None, more=None):
    """An app month as tools/usage_totals.py writes it, with the parts the page reads filled in; more is merged into
    its installs, hardware and runs ({"installs": {...}, "hardware": {...}, "runs": {...}})."""
    more = more or {}
    return {"month": month, "exported": "2026-12-03", "weekly": {"active_installs": {}},
            "installs": {"active": installs, "new": 40,
                         "countries": {"count": countries, "installs": where or {"EG": 5, "other": installs - 5}},
                         **more.get("installs", {})},
            "hardware": more.get("hardware", {}), **({"weekly": more["weekly"]} if "weekly" in more else {}),
            "runs": {"transcriptions": transcriptions, "hours": hours, "models": models, "hosted_share": 0.1,
                     **more.get("runs", {})},
            "skipped": 0}


# The newest month's other breakdowns, folded as the totals file has them where it folds them (the systems, the versions
# and the regions), unfolded where it doesn't (the hardware, languages and lengths): the page folds those under 3
MORE = {"installs": {"systems": {"Windows": 1000, "Linux": 150, "other": 54},
                     "versions": {"0.10.0": 900, "0.9.2": 250, "other": 54},
                     "regions": {"EG: Cairo": 300, "EG: Giza": 200, "other": 704}},
        "hardware": {"gpu": {"none": 400, "nvidia": 500, "intel": 2, "amd": 1, "unknown": 301},
                     "ram": {"under 8": 100, "8-16": 700, "16-32": 400, "over 32": 4},
                     "kind": {"installer": 1000, "source": 204}},
        "runs": {"languages": {"ar": 4000, "en": 1000, "auto": 2},
                 "lengths": {"under 5": 900, "5-30": 2000, "30-60": 2, "over 60": 0}}}


# The website's November: its visits as totals, by country (unfolded) and by day, adding up to the same 14
VISITS = {"total": 14, "countries": {"EG": 6, "US": 3, "SA": 2, "FR": 1, "other": 1, "XX": 1},
          "days": {f"2026-11-{d:02d}": n for d, n in zip(range(1, 31), [0, 1, 0, 0, 2, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 2, 0, 0, 1, 2, 2])}}
WEBSITE_MORE = {"visits": VISITS, "systems": {"Windows": 6000, "Android": 4000, "iOS": 1000, "other": 1345},
                "sources": {"none": 10000, "tags": {"linkedin": 2000, "other": 345}}}

# October's website totals are from before the visits were counted: page views, visitors and clicks, and no visits
USAGE = {
    "about": "Made up for the website's tests",
    "months": {
        "2026-10": totals("2026-10", 7, 2, 19, 4.0, {"cohere": 19, "whisper_medium": 0, "whisper_large": 0,
                                                       "other_local": 0, "hosted": 0}),
        "2026-11": totals("2026-11", 1204, 23, 5310, 2750.5, {"cohere": 1800, "whisper_medium": 2900, "whisper_large": 110,
                                                               "other_local": 0, "hosted": 500}, WHERE, MORE),
    },
    "website": {
        "2026-10": {"month": "2026-10", "page_views": 99, "visitors": 80, "countries": {"count": 1, "page_views": {"other": 99}},
                    "downloads": {"clicks": 3, "platforms": {"windows": 3, "linux": 0, "source": 0}}},
        "2026-11": {"month": "2026-11", "exported": "2026-12-03", "page_views": 12345, "visitors": 7000,
                    "countries": {"count": 31, "page_views": {"EG": 6000, "US": 3000, "SA": 1500, "XX": 345, "other": 1500}},
                    "pages": {"en": 6000, "ar": 6300, "404": 45}, "devices": {"phone": 7000, "tablet": 345, "desktop": 5000},
                    "referrers": {"none": 8000, "sites": {"linkedin.com": 3000, "other": 1345}},
                    "downloads": {"clicks": 678, "platforms": {"windows": 600, "linux": 60, "source": 18}}, "skipped": 0,
                    **WEBSITE_MORE},
    },
}

# The month so far: December, to the 2nd, beside November, with the headline numbers of its app and website parts
# alone, as tools/usage_totals.py writes them: no breakdown
SO_FAR = {"month": "2026-12", "through": "2026-12-02",
          "app": {"month": "2026-12", "exported": "2026-12-02", "installs": {"active": 33, "new": 3, "countries": {"count": 3}},
                  "runs": {"transcriptions": 120, "hours": 61.0}},
          "website": {"month": "2026-12", "exported": "2026-12-02", "page_views": 210, "visitors": 150,
                      "countries": {"count": 4}, "downloads": {"clicks": 9},
                      "visits": {"total": 3, "countries": {"EG": 2, "SA": 1}, "days": {"2026-12-01": 1, "2026-12-02": 2}}}}
USAGE_SO_FAR = {**USAGE, "so_far": SO_FAR}


# The latest release, as gh api repos/OWNER/NAME/releases/latest gives it (the parts the page reads), with the sums
# its SHA256SUMS.txt lists and GitHub's digests of the same files
TAG = "v0.10.0"
FILES = {"windows": ("Sedjem-0.10.0-setup.exe", 91924074, "d4e1374575e5b9c9c9f6cc727ee51e753646526cd4975318289bb8258a31291c"),
         "linux": ("Sedjem-0.10.0-linux-x64.tar.gz", 199486407, "663b79805b8c17d1243d30af02497b02a8c716650145966732fbe1c986f7f2a7")}
# the same release with a disk image for macOS too
MAC_FILES = {**FILES, "macos": ("Sedjem-0.10.0-macos-arm64.dmg", 104857600, "0f343b0931126a20f133d67c2b018a3b5e1a7f0a9b8c7d6e5f4a3b2c1d0e9f8a")}
SUMS = "".join(f"{sha}  {name}\n" for name, _, sha in FILES.values())


# The day each release was published, as GitHub gives it (UTC). 0.10.0 came out in the evening of 1 December, after
# that day's stats run, so the stats first counted it on 2 December
PUBLISHED = {"v0.9.2": "2026-11-20T10:04:11Z", "v0.10.0": "2026-12-01T19:30:00Z",
             "v0.10.1-preview.20261201": "2026-12-01T08:00:00Z"}


def releases_json(published=PUBLISHED):
    """releases.json, the list of releases as gh api --paginate --slurp gives it: a list of pages, newest first."""
    rows = [{"tag_name": tag, "published_at": when, "prerelease": "-" in tag, "draft": False}
            for tag, when in sorted(published.items(), key=lambda kv: kv[1], reverse=True)]
    return [rows]


def release_json(tag=TAG, files=FILES, digests=True, **extra):
    """release.json for the release with tag and files, each with GitHub's digest when digests is True."""
    assets = [{"name": name, "size": size, "browser_download_url": f"https://github.com/MohammedEl-sayedAhmed/sedjem/releases/download/{tag}/{name}",
               **({"digest": f"sha256:{sha}"} if digests else {})} for name, size, sha in files.values()]
    assets.append({"name": "SHA256SUMS.txt", "size": len(SUMS),
                   "browser_download_url": f"https://github.com/MohammedEl-sayedAhmed/sedjem/releases/download/{tag}/SHA256SUMS.txt"})
    return {"tag_name": tag, "prerelease": False, "draft": False, "published_at": PUBLISHED.get(tag), "assets": assets,
            **extra}


def write_release(folder, data=None, sums=None, releases=None):
    """release.json (and SHA256SUMS.txt, when sums is given) and releases.json (releases, or releases_json(); none when
    releases is False) in folder; returns the folder."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "release.json").write_text(json.dumps(data or release_json()), encoding="utf-8")
    if releases is not False:
        (folder / "releases.json").write_text(json.dumps(releases or releases_json()), encoding="utf-8")
    if sums is not None:
        (folder / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")
    return folder


def write_stats(folder, downloads=DOWNLOADS, stars=STARS, views=VIEWS):
    """The three stats files in folder, as repo_stats.py writes them; returns the folder."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rows = lambda header, rows: header + "\n" + "".join(",".join(map(str, r)) + "\n" for r in rows)  # noqa: E731
    (folder / "downloads.csv").write_text(rows("date,release,asset,downloads", downloads), encoding="utf-8")
    (folder / "repo.csv").write_text(rows("date,stars,forks,watchers", [("2026-12-01", stars - 4, 30, 9),
                                                                        (DAY.isoformat(), stars, 31, 9)]), encoding="utf-8")
    (folder / "views.csv").write_text(rows("date,views,unique", [(d.isoformat(), n, u) for d, n, u in views]), encoding="utf-8")
    return folder


def write_usage(path, data=USAGE):
    """docs/usage.json with the made-up totals; returns its path."""
    path = Path(path)
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return path
