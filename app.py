"""
ClipCut - download just the part of a YouTube video you need,
and search its transcript to find the good moments.

Run:  python app.py   then open http://127.0.0.1:5050
"""
import json
import os
import re
import shutil
import threading
import time
import urllib.request
import uuid
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request, send_file, send_from_directory
import yt_dlp
from yt_dlp.utils import download_range_func

try:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG = shutil.which("ffmpeg")

try:
    from youtube_transcript_api import YouTubeTranscriptApi
except Exception:
    YouTubeTranscriptApi = None

BASE = Path(__file__).resolve().parent
# CLIPCUT_HOSTED=1 is set when running on a server (Render etc.):
# clips go to a temp folder and are deleted after a while.
HOSTED = bool(os.environ.get("CLIPCUT_HOSTED"))
CLIPS_DIR = Path("/tmp/clipcut") if HOSTED else BASE / "clips"
CLIPS_DIR.mkdir(parents=True, exist_ok=True)
PORT = int(os.environ.get("PORT") or os.environ.get("CLIPCUT_PORT", "5050"))
CLIP_TTL = 30 * 60  # hosted: delete clips and jobs after 30 minutes

# On a server, YouTube cookies can be given as an env var instead of a file.
COOKIES_FILE = BASE / "cookies.txt"
if os.environ.get("YT_COOKIES"):
    COOKIES_FILE = Path("/tmp/clipcut-cookies.txt")
    COOKIES_FILE.write_text(os.environ["YT_COOKIES"])

app = Flask(__name__, static_folder=None)
JOBS = {}


def cleanup_loop():
    """Hosted mode: free disk and memory by removing old clips and jobs."""
    while True:
        time.sleep(300)
        cutoff = time.time() - CLIP_TTL
        for f in CLIPS_DIR.glob("*"):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except OSError:
                pass
        for jid, j in list(JOBS.items()):
            if j.get("created", 0) < cutoff:
                JOBS.pop(jid, None)


if HOSTED:
    threading.Thread(target=cleanup_loop, daemon=True).start()


# ---------------------------------------------------------------- helpers
def video_id_from(url: str):
    url = url.strip()
    if re.fullmatch(r"[\w-]{11}", url):
        return url
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([\w-]{11})", url)
    return m.group(1) if m else None


def safe_name(s: str, limit=60):
    s = re.sub(r'[\\/:*?"<>|]+', "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit] or "clip"


def hms(sec: float):
    sec = int(sec)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}h{m:02d}m{s:02d}s" if h else f"{m}m{s:02d}s"


def clean_err(e):
    msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "").split("\n")[0]
    msg = re.split(r";\s*please report|\(caused by", msg)[0].strip()
    msg = re.sub(r"^\[youtube\] [\w-]{11}: ", "", msg)
    return msg[:220]


def base_opts():
    o = {"quiet": True, "no_warnings": True, "noplaylist": True}
    if FFMPEG:
        o["ffmpeg_location"] = FFMPEG
    if COOKIES_FILE.exists():
        o["cookiefile"] = str(COOKIES_FILE)
    return o


# ------------------------------------------------------------- transcript
def transcript_via_api(vid):
    """Free captions via youtube-transcript-api (no speech-to-text)."""
    api = YouTubeTranscriptApi()
    tlist = api.list(vid)
    items = list(tlist)
    manual = [t for t in items if not t.is_generated]
    auto = [t for t in items if t.is_generated]

    def en(ts):
        return [t for t in ts if t.language_code.lower().startswith("en")]

    pick = (en(manual) or en(auto) or manual or auto or [None])[0]
    if pick is None:
        raise RuntimeError("No captions")
    fetched = pick.fetch()
    lines = [
        {"start": float(s.start), "dur": float(s.duration), "text": s.text}
        for s in fetched
    ]
    return lines, pick.language, pick.is_generated


def transcript_via_ytdlp(info):
    """Fallback: read the caption track URL straight from yt-dlp's info."""
    for key, generated in (("subtitles", False), ("automatic_captions", True)):
        tracks = info.get(key) or {}
        langs = sorted(tracks, key=lambda l: (not l.startswith("en"), "-orig" not in l))
        for lang in langs:
            for f in tracks[lang]:
                if f.get("ext") == "json3" and f.get("url"):
                    with urllib.request.urlopen(f["url"], timeout=20) as r:
                        data = json.loads(r.read().decode("utf-8"))
                    lines = []
                    for ev in data.get("events", []):
                        segs = ev.get("segs")
                        if not segs:
                            continue
                        text = "".join(s.get("utf8", "") for s in segs).strip()
                        if text:
                            lines.append({
                                "start": ev.get("tStartMs", 0) / 1000,
                                "dur": ev.get("dDurationMs", 0) / 1000,
                                "text": text,
                            })
                    if lines:
                        return lines, lang, generated
    raise RuntimeError("No captions")


def group_lines(lines, target=12.0):
    """Merge tiny caption fragments into readable ~12s chunks."""
    out, cur = [], None
    for ln in lines:
        text = re.sub(r"\s+", " ", ln["text"].replace("\n", " ")).strip()
        if not text or text in ("[Music]", "[Applause]"):
            continue
        if cur is None:
            cur = {"start": ln["start"], "end": ln["start"] + ln["dur"], "text": text}
            continue
        cur["text"] += " " + text
        cur["end"] = max(cur["end"], ln["start"] + ln["dur"])
        if cur["end"] - cur["start"] >= target and re.search(r"[.?!]$", text) or \
           cur["end"] - cur["start"] >= target * 2:
            out.append(cur)
            cur = None
    if cur:
        out.append(cur)
    return out


# ----------------------------------------------------------------- routes
@app.get("/")
def index():
    if HOSTED:
        # There's no local clips folder on a server, so hide that button.
        html = (BASE / "index.html").read_text(encoding="utf-8")
        html = html.replace("</head>", "<style>#openFolder{display:none}</style></head>", 1)
        return html
    return send_from_directory(BASE, "index.html")


@app.get("/healthz")
def healthz():
    return "ok"


@app.post("/api/load")
def load():
    url = (request.json or {}).get("url", "")
    vid = video_id_from(url)
    if not vid:
        return jsonify(error="That doesn't look like a YouTube link."), 400

    info, info_err = None, None
    try:
        with yt_dlp.YoutubeDL({**base_opts(), "skip_download": True}) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
    except Exception as e:
        info_err = clean_err(e)

    lines, lang, generated, t_err = [], None, None, None
    try:
        if YouTubeTranscriptApi is None:
            raise RuntimeError("youtube-transcript-api not installed")
        lines, lang, generated = transcript_via_api(vid)
    except Exception as e:
        t_err = clean_err(e)
        if info:
            try:
                lines, lang, generated = transcript_via_ytdlp(info)
                t_err = None
            except Exception as e2:
                t_err = t_err or str(e2)

    if not info and not lines:
        return jsonify(error=f"Couldn't load this video. {info_err or ''}"), 400

    return jsonify(
        id=vid,
        title=(info or {}).get("title") or "YouTube video",
        channel=(info or {}).get("channel") or (info or {}).get("uploader") or "",
        duration=(info or {}).get("duration") or (lines[-1]["start"] + lines[-1]["dur"] if lines else 0),
        thumbnail=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        chapters=[{"start": c["start_time"], "title": c["title"]}
                  for c in ((info or {}).get("chapters") or [])],
        transcript=group_lines(lines),
        transcript_lang=lang,
        transcript_auto=generated,
        transcript_error=None if lines else (t_err or "No captions on this video."),
    )


QUALITY = {
    "1080": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
    "720": "bv*[height<=720][ext=mp4]+ba[ext=m4a]/bv*[height<=720]+ba/b[height<=720]/b",
    "best": "bv*+ba/b",
    "mp3": "ba/b",
}


def run_job(job_id, vid, start, end, quality, title):
    job = JOBS[job_id]
    name = f"{safe_name(title)} [{hms(start)}-{hms(end)}]"
    outtmpl = str(CLIPS_DIR / f"{name}.%(ext)s")

    def hook(d):
        if d["status"] == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate")
            if tot:
                job["progress"] = min(95, round(d.get("downloaded_bytes", 0) / tot * 90, 1))
            job["stage"] = "Downloading"
        elif d["status"] == "finished":
            job["stage"] = "Cutting & finishing"
            job["progress"] = max(job["progress"], 92)

    opts = {
        **base_opts(),
        "format": QUALITY.get(quality, QUALITY["1080"]),
        "outtmpl": outtmpl,
        "download_ranges": download_range_func(None, [(start, end)]),
        "force_keyframes_at_cuts": True,
        "progress_hooks": [hook],
        "overwrites": True,
    }
    if quality == "mp3":
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                   "preferredcodec": "mp3", "preferredquality": "192"}]
    else:
        opts["merge_output_format"] = "mp4"

    try:
        if not FFMPEG:
            raise RuntimeError("ffmpeg not found. Run: pip install imageio-ffmpeg")
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([f"https://www.youtube.com/watch?v={vid}"])
        ext = "mp3" if quality == "mp3" else "mp4"
        path = CLIPS_DIR / f"{name}.{ext}"
        if not path.exists():
            found = sorted(CLIPS_DIR.glob(f"{glob_escape(name)}.*"),
                           key=lambda p: p.stat().st_mtime, reverse=True)
            if not found:
                raise RuntimeError("Download finished but the file wasn't found.")
            path = found[0]
        job.update(status="done", progress=100, stage="Ready",
                   file=str(path), filename=path.name,
                   size=path.stat().st_size)
    except Exception as e:
        job.update(status="error", error=clean_err(e))


def glob_escape(s):
    return re.sub(r"([\[\]*?])", r"[\1]", s)


@app.post("/api/clip")
def clip():
    d = request.json or {}
    vid = video_id_from(d.get("id", ""))
    try:
        start, end = float(d["start"]), float(d["end"])
    except Exception:
        return jsonify(error="Bad start/end time."), 400
    if not vid or end <= start:
        return jsonify(error="End time must be after start time."), 400
    job_id = uuid.uuid4().hex[:10]
    JOBS[job_id] = {"status": "running", "progress": 0, "stage": "Starting",
                    "created": time.time()}
    threading.Thread(target=run_job, daemon=True,
                     args=(job_id, vid, start, end, d.get("quality", "1080"),
                           d.get("title", "clip"))).start()
    return jsonify(job=job_id)


@app.get("/api/job/<job_id>")
def job_status(job_id):
    j = JOBS.get(job_id)
    if not j:
        return jsonify(error="Unknown job"), 404
    return jsonify({k: v for k, v in j.items() if k != "file"})


@app.get("/api/file/<job_id>")
def job_file(job_id):
    j = JOBS.get(job_id)
    if not j or j.get("status") != "done":
        return "Not ready", 404
    return send_file(j["file"], as_attachment=True, download_name=j["filename"])


@app.post("/api/open-folder")
def open_folder():
    if HOSTED:
        return jsonify(ok=False, path="(not available on the hosted version)")
    try:
        if os.name == "nt":
            os.startfile(CLIPS_DIR)  # noqa
        elif shutil.which("open"):
            os.system(f'open "{CLIPS_DIR}"')
        else:
            os.system(f'xdg-open "{CLIPS_DIR}"')
    except Exception:
        pass
    return jsonify(ok=True, path=str(CLIPS_DIR))


if __name__ == "__main__":
    url = f"http://127.0.0.1:{PORT}"
    print(f"\n  ClipCut is running -> {url}\n  Clips are saved in: {CLIPS_DIR}\n  (Press Ctrl+C to stop)\n")
    if not os.environ.get("CLIPCUT_NO_BROWSER"):
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=PORT, debug=False, threaded=True)
