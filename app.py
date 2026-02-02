import os
import re
import sys
import shutil
import sqlite3
import zipfile
import queue
import threading
import platform
import argparse
import subprocess
import urllib.request
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_NAME = "YPF"
BIN_DIR = os.path.join(os.path.dirname(__file__), "bin")
FFMPEG_DIR = os.path.join(BIN_DIR, "ffmpeg")
DB_NAME = "downloads.sqlite"

JS_RUNTIMES = {"deno": {}}
REMOTE_COMPONENTS = ["ejs:github"]

SEP_CANDIDATES = (" - ", " – ", " — ", " | ", ": ")
INVALID_WIN_CHARS = r'<>:"/\|?*'


def _run(cmd, capture=True):
    p = subprocess.run(
        cmd,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )
    return p.returncode, p.stdout or ""


def _pip_install(pkg: str):
    return _run([sys.executable, "-m", "pip", "install", "-U", pkg])


def _which(exe: str):
    return shutil.which(exe)


def _download(url: str, dst: str):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with urllib.request.urlopen(url) as r, open(dst, "wb") as f:
        shutil.copyfileobj(r, f)


def _extract_zip(zip_path: str, dst_dir: str):
    os.makedirs(dst_dir, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as z:
        z.extractall(dst_dir)


def ensure_yt_dlp_module():
    try:
        import yt_dlp  # noqa
        return True, ""
    except Exception:
        rc, out = _pip_install("yt-dlp")
        try:
            import yt_dlp  # noqa
            return True, ""
        except Exception as e:
            return False, f"yt-dlp fail inst: {e!r}\n{out}"


def find_ffmpeg_location():
    if os.path.isdir(FFMPEG_DIR):
        for root, _, files in os.walk(FFMPEG_DIR):
            if "ffmpeg.exe" in files or "ffmpeg" in files:
                return FFMPEG_DIR
    if _which("ffmpeg"):
        return None
    return None


def ensure_ffmpeg_windows():
    if platform.system().lower() != "windows":
        return True, ""
    if _which("ffmpeg"):
        return True, ""
    if os.path.isdir(FFMPEG_DIR):
        for root, _, files in os.walk(FFMPEG_DIR):
            if "ffmpeg.exe" in files:
                return True, ""
    os.makedirs(BIN_DIR, exist_ok=True)
    ffzip = os.path.join(BIN_DIR, "ffmpeg-release-essentials.zip")
    try:
        _download("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip", ffzip)
        if os.path.isdir(FFMPEG_DIR):
            shutil.rmtree(FFMPEG_DIR, ignore_errors=True)
        os.makedirs(FFMPEG_DIR, exist_ok=True)
        _extract_zip(ffzip, FFMPEG_DIR)
        for root, _, files in os.walk(FFMPEG_DIR):
            if "ffmpeg.exe" in files:
                return True, ""
        return False, "ffmpeg done download but hha idk where is ffmpeg.exe"
    except Exception as e:
        return False, f"ffmpeg down also uncomp fail: {e!r}"


def bootstrap():
    os.makedirs(BIN_DIR, exist_ok=True)
    ok, msg = ensure_yt_dlp_module()
    if not ok:
        raise RuntimeError(msg)

    ffmpeg_location = find_ffmpeg_location()
    if platform.system().lower() == "windows":
        ok, msg = ensure_ffmpeg_windows()
        if not ok:
            raise RuntimeError(msg)
        ffmpeg_location = find_ffmpeg_location() or FFMPEG_DIR

    if not ffmpeg_location and not _which("ffmpeg"):
        plat = platform.system().lower()
        if plat == "linux":
            raise RuntimeError(
                "ffmpeg олдсонгүй.\n"
                "Debian/Ubuntu: sudo apt update && sudo apt install -y ffmpeg\n"
                "Fedora: sudo dnf install -y ffmpeg\n"
                "Arch: sudo pacman -S ffmpeg"
            )
        if plat == "darwin":
            raise RuntimeError("ffmpeg miss.\nHomebrew: brew install ffmpeg")
        raise RuntimeError("ffmpeg miss. PATH or bin empty.")
    return ffmpeg_location


def clean_base_name(s: str) -> str:
    s = (s or "").strip()
    s = re.sub(r'(?i)\bOST\b', '', s)
    s = s.replace('"', '').replace('_', '')
    s = re.sub(r"\([^)]*\)", "", s)
    s = re.sub(r"\[[^\]]*\]", "", s)
    s = re.sub(r"\{[^}]*\}", "", s)
    s = re.sub(r"【[^】]*】", "", s)
    s = re.sub(rf"[{re.escape(INVALID_WIN_CHARS)}]", "_", s)
    s = re.sub(r"\s+\d+$", "", s)
    s = re.sub(r"\s+", " ", s).strip().rstrip(". ")
    return s if s else "untitled"


def split_artist_title(title: str):
    t = (title or "").strip()
    for sep in SEP_CANDIDATES:
        if sep in t:
            a, b = t.split(sep, 1)
            a, b = a.strip(), b.strip()
            if a and b and len(a) <= 80:
                return a, b
    return "", t


def unique_base(out_dir: str, base: str, ext: str) -> str:
    base = clean_base_name(base)
    p = os.path.join(out_dir, f"{base}.{ext}")
    if not os.path.exists(p):
        return base
    i = 2
    while True:
        b2 = f"{base} ({i})"
        p2 = os.path.join(out_dir, f"{b2}.{ext}")
        if not os.path.exists(p2):
            return b2
        i += 1


def db_init(db_path: str):
    con = sqlite3.connect(db_path)
    con.execute("""
        CREATE TABLE IF NOT EXISTS downloads(
            video_id TEXT PRIMARY KEY,
            url TEXT,
            base TEXT,
            ext TEXT,
            saved_path TEXT,
            downloaded_at TEXT
        )
    """)
    con.commit()
    return con


def db_is_downloaded(con, video_id: str) -> bool:
    cur = con.execute("SELECT 1 FROM downloads WHERE video_id = ?", (video_id,))
    return cur.fetchone() is not None


def db_mark(con, video_id: str, url: str, base: str, ext: str, saved_path: str):
    con.execute(
        "INSERT OR REPLACE INTO downloads(video_id,url,base,ext,saved_path,downloaded_at) VALUES (?,?,?,?,?,?)",
        (video_id, url, base, ext, saved_path, datetime.now().isoformat(timespec="seconds"))
    )
    con.commit()


def _ydl_common_opts(ffmpeg_location):
    opts = {
        "ignoreerrors": True,
        "retries": 10,
        "fragment_retries": 10,
        "noprogress": True,
        "consoletitle": False,
        "js_runtimes": JS_RUNTIMES,
        "remote_components": REMOTE_COMPONENTS,
    }
    if ffmpeg_location:
        opts["ffmpeg_location"] = ffmpeg_location
    return opts


def extract_entries(url: str, ffmpeg_location):
    import yt_dlp
    ydl_opts = {
        **_ydl_common_opts(ffmpeg_location),
        "quiet": True,
        "skip_download": True,
        "extract_flat": "in_playlist",
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if not info:
        return "", []

    if info.get("_type") == "playlist" or ("entries" in info and info.get("entries")):
        pl_title = info.get("title") or ""
        entries = info.get("entries") or []
        out = []
        for e in entries:
            if not e:
                continue
            vid_id = e.get("id") or ""
            out.append({
                "title": e.get("title") or "(no title)",
                "id": vid_id,
                "url": e.get("url") or (f"https://www.youtube.com/watch?v={vid_id}" if vid_id else ""),
                "playlist_title": pl_title,
                "playlist_index": e.get("playlist_index"),
            })
        return pl_title, out

    return "", [{
        "title": info.get("title") or "(no title)",
        "id": info.get("id") or "",
        "url": info.get("webpage_url") or info.get("url") or url,
        "playlist_title": "",
        "playlist_index": 1,
    }]


def get_full_info(video_url: str, ffmpeg_location):
    import yt_dlp
    ydl_opts = {
        **_ydl_common_opts(ffmpeg_location),
        "quiet": True,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(video_url, download=False)


def build_audio_opts(out_dir: str, base: str, use_aac256: bool, resume: bool, embed_thumb: bool, pp_args, ffmpeg_location):
    outtmpl = os.path.join(out_dir, f"{base}.%(ext)s")
    common = {
        **_ydl_common_opts(ffmpeg_location),
        "outtmpl": outtmpl,
        "windowsfilenames": True,
        "continuedl": bool(resume),
        "overwrites": False,
    }

    if use_aac256:
        postprocessors = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "m4a", "preferredquality": "256"},
            {"key": "FFmpegMetadata"},
        ]
        if embed_thumb:
            common["writethumbnail"] = True
            postprocessors.insert(1, {"key": "EmbedThumbnail"})
        return {
            **common,
            "format": "bestaudio/best",
            "postprocessors": postprocessors,
            "postprocessor_args": {"FFmpegExtractAudio": pp_args, "FFmpegMetadata": pp_args},
        }

    postprocessors = [
        {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"},
        {"key": "FFmpegMetadata"},
    ]
    if embed_thumb:
        common["writethumbnail"] = True
        postprocessors.insert(1, {"key": "EmbedThumbnail"})
    return {
        **common,
        "format": "bestaudio/best",
        "postprocessors": postprocessors,
        "postprocessor_args": {"FFmpegExtractAudio": pp_args, "FFmpegMetadata": pp_args},
    }


def video_format_selector(vquality: str):
    q = (vquality or "best").strip().lower()
    if q == "best":
        return "bv*+ba/b"
    if q.isdigit():
        h = int(q)
        return f"bv*[height<={h}]+ba/b[height<={h}]"
    return "bv*+ba/b"


def build_video_opts(out_dir: str, base: str, resume: bool, ffmpeg_location, container: str, vquality: str):
    outtmpl = os.path.join(out_dir, f"{base}.%(ext)s")
    return {
        **_ydl_common_opts(ffmpeg_location),
        "outtmpl": outtmpl,
        "windowsfilenames": True,
        "continuedl": bool(resume),
        "overwrites": False,
        "format": video_format_selector(vquality),
        "merge_output_format": container or "mp4",
    }


def parse_range(spec: str, n: int):
    m = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", spec or "")
    if not m:
        raise ValueError("range buruu bnaa. 1-50")
    a = max(1, int(m.group(1)))
    b = min(n, int(m.group(2)))
    if a > b:
        return []
    return list(range(a - 1, b))


def compute_base_and_tags(entry, info_full, out_dir, ext, pl_title, manual_artist, manual_album, auto_tags):
    raw_title = entry.get("title") or (info_full.get("title") or "")
    a_guess, t_guess = split_artist_title(raw_title)

    artist = manual_artist if manual_artist not in ("", "untitled") else ""
    if not artist:
        artist = a_guess or info_full.get("artist") or info_full.get("creator") or info_full.get("uploader") or "Unknown Artist"
    title = t_guess if a_guess else (info_full.get("title") or raw_title or "untitled")

    artist = clean_base_name(artist)
    title = clean_base_name(title)

    album = manual_album if manual_album not in ("", "untitled") else ""
    if auto_tags and not album:
        album = clean_base_name(pl_title) if pl_title else clean_base_name(info_full.get("album") or "")

    upload_date = info_full.get("upload_date") or ""
    year = upload_date[:4] if len(upload_date) >= 4 else ""

    pl_index = entry.get("playlist_index") or (entry.get("_idx_fallback") or 0)
    track = str(pl_index) if (auto_tags and pl_index) else ""

    base = unique_base(out_dir, f"{artist} - {title}", ext)

    pp_args = []
    if artist: pp_args += ["-metadata", f"artist={artist}"]
    if album and album != "untitled": pp_args += ["-metadata", f"album={album}"]
    if year: pp_args += ["-metadata", f"date={year}"]
    if track: pp_args += ["-metadata", f"track={track}"]

    return base, pp_args


def cli_main():
    ap = argparse.ArgumentParser(prog="app.py", add_help=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", default=os.getcwd())
    ap.add_argument("--mode", choices=["audio", "video"], default="audio")
    ap.add_argument("--aac256", action="store_true")
    ap.add_argument("--mp3", action="store_true")
    ap.add_argument("--vquality", default="best")
    ap.add_argument("--container", default="mp4")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--range", dest="range_spec", default="")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--no-resume", action="store_true")
    ap.add_argument("--thumb", action="store_true")
    ap.add_argument("--no-thumb", action="store_true")
    ap.add_argument("--artist", default="")
    ap.add_argument("--album", default="")
    ap.add_argument("--no-auto-tags", action="store_true")
    args = ap.parse_args()

    ffmpeg_location = bootstrap()

    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)

    pl_title, entries = extract_entries(args.url, ffmpeg_location)
    if not entries:
        raise RuntimeError("URL- empty list or private,blocked магадгүй")

    n = len(entries)
    if n == 1 and not args.all and not args.range_spec:
        idxs = [0]
    else:
        if args.all:
            idxs = list(range(n))
        elif args.range_spec:
            idxs = parse_range(args.range_spec, n)
        else:
            raise RuntimeError("Playlist zaawal --all or --range 1-50 must be bro.")

    resume = True
    if args.no_resume:
        resume = False
    if args.resume:
        resume = True

    thumb = True
    if args.no_thumb:
        thumb = False
    if args.thumb:
        thumb = True

    auto_tags = not args.no_auto_tags
    workers = max(1, min(32, int(args.workers)))

    use_aac256 = True
    if args.mp3:
        use_aac256 = False
    if args.aac256:
        use_aac256 = True

    manual_artist = clean_base_name(args.artist)
    manual_album = clean_base_name(args.album)

    if args.mode == "video":
        ext = (args.container or "mp4").lower()
    else:
        ext = "m4a" if use_aac256 else "mp3"

    db_path = os.path.join(out_dir, DB_NAME)
    db_init(db_path).close()

    def download_one(i):
        import yt_dlp
        entry = dict(entries[i])
        entry["_idx_fallback"] = i + 1
        url = entry.get("url") or ""
        info = get_full_info(url, ffmpeg_location) or {}
        vid = entry.get("id") or info.get("id") or ""
        if not vid:
            return ("error", i, "no video id")

        base, pp_args = compute_base_and_tags(entry, info, out_dir, ext, pl_title, manual_artist, manual_album, auto_tags)
        final_path = os.path.join(out_dir, f"{base}.{ext}")

        con = db_init(db_path)
        try:
            if db_is_downloaded(con, vid):
                return ("skip(db)", i, os.path.basename(final_path))
            if os.path.exists(final_path):
                db_mark(con, vid, url, base, ext, final_path)
                return ("skip(file)", i, os.path.basename(final_path))

            if args.mode == "video":
                ydl_opts = build_video_opts(out_dir, base, resume, ffmpeg_location, args.container, args.vquality)
            else:
                ydl_opts = build_audio_opts(out_dir, base, use_aac256, resume, thumb, pp_args, ffmpeg_location)

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])

            if os.path.exists(final_path):
                db_mark(con, vid, url, base, ext, final_path)
            return ("done", i, os.path.basename(final_path))
        finally:
            con.close()

    target = f"{args.mode}:{('AAC256' if use_aac256 else 'MP3') if args.mode=='audio' else (args.container + ' ' + args.vquality)}"
    print(f"Items: {len(idxs)} / {n} -> {target}")
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(download_one, i) for i in idxs]
        for fut in as_completed(futs):
            st, i, name = fut.result()
            print(f"[{st}] {i+1}/{n} {name}")


class GUI(tk.Tk):
    def __init__(self, ffmpeg_location):
        super().__init__()
        self.ffmpeg_location = ffmpeg_location
        self.uiq = queue.Queue()
        self.entries = []
        self.playlist_title = ""
        self.marked = set()
        self.row_status = {}
        self.title("YPF")
        self._build_ui()
        self.after(60, self._poll)

    def _build_ui(self):
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")

        ttk.Label(top, text="URL:").grid(row=0, column=0, sticky="w")
        self.url_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.url_var, width=92).grid(row=0, column=1, padx=8, sticky="we")
        self.btn_load = ttk.Button(top, text="Load", command=self.load)
        self.btn_load.grid(row=0, column=2, sticky="e")

        ttk.Label(top, text="Folder:").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.out_var = tk.StringVar(value=os.getcwd())
        ttk.Entry(top, textvariable=self.out_var, width=92).grid(row=1, column=1, padx=8, pady=(8, 0), sticky="we")
        ttk.Button(top, text="Browse", command=self.pick_folder).grid(row=1, column=2, pady=(8, 0), sticky="e")
        top.grid_columnconfigure(1, weight=1)

        opts = ttk.Frame(self, padding=(10, 0, 10, 10))
        opts.pack(fill="x")

        self.mode_var = tk.StringVar(value="audio")
        ttk.Radiobutton(opts, text="Audio", value="audio", variable=self.mode_var).grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(opts, text="Video", value="video", variable=self.mode_var).grid(row=0, column=1, sticky="w")

        self.use_aac_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="AAC 256 (M4A)  [uncheck = MP3 192]", variable=self.use_aac_var).grid(row=0, column=2, padx=(16, 0), sticky="w")

        ttk.Label(opts, text="Video quality:").grid(row=0, column=3, padx=(16, 0), sticky="w")
        self.vq_var = tk.StringVar(value="best")
        ttk.Combobox(opts, textvariable=self.vq_var, values=["best", "1080", "720", "480", "360"], width=8, state="readonly").grid(row=0, column=4, sticky="w")

        self.resume_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Resume", variable=self.resume_var).grid(row=0, column=5, padx=(16, 0), sticky="w")

        self.thumb_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opts, text="Thumb", variable=self.thumb_var).grid(row=0, column=6, padx=(16, 0), sticky="w")

        ttk.Label(opts, text="Parallel:").grid(row=0, column=7, padx=(16, 0), sticky="w")
        self.workers_var = tk.IntVar(value=3)
        ttk.Spinbox(opts, from_=1, to=16, textvariable=self.workers_var, width=4).grid(row=0, column=8, sticky="w")

        meta = ttk.Frame(self, padding=(10, 0, 10, 10))
        meta.pack(fill="x")

        ttk.Label(meta, text="Artist:").grid(row=0, column=0, sticky="w")
        self.artist_var = tk.StringVar()
        ttk.Entry(meta, textvariable=self.artist_var, width=28).grid(row=0, column=1, padx=8, sticky="w")

        ttk.Label(meta, text="Album:").grid(row=0, column=2, sticky="w")
        self.album_var = tk.StringVar()
        ttk.Entry(meta, textvariable=self.album_var, width=28).grid(row=0, column=3, padx=8, sticky="w")

        self.auto_tags_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(meta, text="Auto album/year/track", variable=self.auto_tags_var).grid(row=0, column=4, padx=(16, 0), sticky="w")

        bar = ttk.Frame(self, padding=(10, 0, 10, 10))
        bar.pack(fill="x")
        ttk.Button(bar, text="Mark all", command=self.mark_all).pack(side="left")
        ttk.Button(bar, text="Unmark", command=self.unmark_all).pack(side="left", padx=8)
        ttk.Button(bar, text="Invert", command=self.invert_marks).pack(side="left")
        self.btn_download = ttk.Button(bar, text="Download marked", command=self.download_marked)
        self.btn_download.pack(side="right")

        wrap = ttk.Frame(self, padding=(10, 0, 10, 10))
        wrap.pack(fill="both", expand=True)

        cols = ("idx", "m", "title", "status", "pct")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="extended", height=20)
        for c, t in [("idx", "#"), ("m", "M"), ("title", "Title"), ("status", "Status"), ("pct", "%")]:
            self.tree.heading(c, text=t)
        self.tree.column("idx", width=55, anchor="e", stretch=False)
        self.tree.column("m", width=35, anchor="center", stretch=False)
        self.tree.column("title", width=760, anchor="w")
        self.tree.column("status", width=120, anchor="w", stretch=False)
        self.tree.column("pct", width=60, anchor="e", stretch=False)

        yscroll = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")
        self.tree.bind("<space>", self.toggle_mark_selected)

        logf = ttk.Frame(self, padding=(10, 0, 10, 10))
        logf.pack(fill="both")
        ttk.Label(logf, text="Log:").pack(anchor="w")
        self.log = tk.Text(logf, height=7)
        self.log.pack(fill="both", expand=True)

    def logln(self, s):
        self.log.insert("end", s + "\n")
        self.log.see("end")

    def pick_folder(self):
        d = filedialog.askdirectory(initialdir=self.out_var.get() or os.getcwd())
        if d:
            self.out_var.set(d)

    def load(self):
        url = self.url_var.get().strip()
        if not url:
            messagebox.showerror("Missing", "URL оруул.")
            return
        self.btn_load.config(state="disabled")
        self.logln("Loading...")

        def worker():
            try:
                pl_title, entries = extract_entries(url, self.ffmpeg_location)
                self.uiq.put(("loaded", pl_title or "", entries))
            except Exception as e:
                self.uiq.put(("error", f"{e!r}"))

        threading.Thread(target=worker, daemon=True).start()

    def render(self):
        self.tree.delete(*self.tree.get_children())
        for i, e in enumerate(self.entries, start=1):
            idx = i - 1
            m = "✓" if idx in self.marked else ""
            st, pct = self.row_status.get(idx, ("idle", 0))
            self.tree.insert("", "end", iid=str(idx), values=(i, m, e.get("title", ""), st, f"{int(pct)}"))

    def _refresh_row(self, idx):
        iid = str(idx)
        if not self.tree.exists(iid):
            return
        v = list(self.tree.item(iid, "values"))
        v[1] = "✓" if idx in self.marked else ""
        st, pct = self.row_status.get(idx, ("idle", 0))
        v[3] = st
        v[4] = f"{int(pct)}"
        self.tree.item(iid, values=tuple(v))

    def toggle_mark_selected(self, _evt=None):
        for iid in self.tree.selection():
            idx = int(iid)
            if idx in self.marked:
                self.marked.remove(idx)
            else:
                self.marked.add(idx)
            self._refresh_row(idx)

    def mark_all(self):
        self.marked = set(range(len(self.entries)))
        for iid in self.tree.get_children():
            self._refresh_row(int(iid))

    def unmark_all(self):
        self.marked.clear()
        for iid in self.tree.get_children():
            self._refresh_row(int(iid))

    def invert_marks(self):
        all_idx = set(range(len(self.entries)))
        self.marked = all_idx - self.marked
        for iid in self.tree.get_children():
            self._refresh_row(int(iid))

    def download_marked(self):
        out_dir = self.out_var.get().strip()
        if not out_dir or not os.path.isdir(out_dir):
            messagebox.showerror("Folder", "Зөв folder heregtei shvv hha.")
            return
        idxs = sorted(self.marked)
        if not idxs:
            messagebox.showwarning("Empty", "Marked empty !!!!!!!!!!.")
            return

        mode = self.mode_var.get()
        use_aac256 = bool(self.use_aac_var.get())
        vq = self.vq_var.get().strip()
        resume = bool(self.resume_var.get())
        thumb = bool(self.thumb_var.get())
        auto_tags = bool(self.auto_tags_var.get())
        workers = int(self.workers_var.get())

        manual_artist = clean_base_name(self.artist_var.get())
        manual_album = clean_base_name(self.album_var.get())

        ext = "mp4" if mode == "video" else ("m4a" if use_aac256 else "mp3")

        db_path = os.path.join(out_dir, DB_NAME)
        db_init(db_path).close()

        self.btn_download.config(state="disabled")
        self.btn_load.config(state="disabled")
        self.logln(f"Downloading {len(idxs)} -> {mode}:{('AAC256' if use_aac256 else 'MP3') if mode=='audio' else ('mp4 ' + vq)}")

        def hook_factory(idx):
            def hook(d):
                st = d.get("status")
                if st == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    done = d.get("downloaded_bytes") or 0
                    pct = (done / total * 100) if total else 0
                    self.uiq.put(("progress", idx, pct, "downloading"))
                elif st == "finished":
                    self.uiq.put(("progress", idx, 100, "processing"))
            return hook

        def download_one(idx):
            import yt_dlp
            entry = dict(self.entries[idx])
            entry["_idx_fallback"] = idx + 1
            url = entry.get("url") or ""
            info = get_full_info(url, self.ffmpeg_location) or {}
            vid = entry.get("id") or info.get("id") or ""
            if not vid:
                return ("error", idx, "no video id")

            base, pp_args = compute_base_and_tags(entry, info, out_dir, ext, self.playlist_title, manual_artist, manual_album, auto_tags)
            final_path = os.path.join(out_dir, f"{base}.{ext}")

            con = db_init(db_path)
            try:
                if db_is_downloaded(con, vid):
                    return ("skip(db)", idx, os.path.basename(final_path))
                if os.path.exists(final_path):
                    db_mark(con, vid, url, base, ext, final_path)
                    return ("skip(file)", idx, os.path.basename(final_path))

                if mode == "video":
                    ydl_opts = build_video_opts(out_dir, base, resume, self.ffmpeg_location, "mp4", vq)
                else:
                    ydl_opts = build_audio_opts(out_dir, base, use_aac256, resume, thumb, pp_args, self.ffmpeg_location)

                ydl_opts["progress_hooks"] = [hook_factory(idx)]
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([url])

                if os.path.exists(final_path):
                    db_mark(con, vid, url, base, ext, final_path)
                return ("done", idx, os.path.basename(final_path))
            finally:
                con.close()

        def manager():
            try:
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futs = []
                    for idx in idxs:
                        self.row_status[idx] = ("queued", 0)
                        self.uiq.put(("refresh", idx))
                        futs.append(ex.submit(download_one, idx))
                    for fut in as_completed(futs):
                        st, idx, name = fut.result()
                        self.uiq.put(("progress", idx, 100 if st == "done" else 0, st))
                        self.uiq.put(("log", f"[{st}] {name}"))
            finally:
                self.uiq.put(("done",))

        threading.Thread(target=manager, daemon=True).start()

    def _poll(self):
        try:
            while True:
                item = self.uiq.get_nowait()
                k = item[0]
                if k == "loaded":
                    _, pl_title, entries = item
                    self.playlist_title = pl_title
                    self.entries = entries or []
                    self.marked.clear()
                    self.row_status.clear()
                    if not self.artist_var.get().strip() and self.entries:
                        a, _ = split_artist_title(self.entries[0].get("title", ""))
                        if a:
                            self.artist_var.set(a)
                    if self.auto_tags_var.get() and not self.album_var.get().strip() and self.playlist_title:
                        self.album_var.set(self.playlist_title)
                    self.render()
                    self.logln(f"Loaded {len(self.entries)}")
                    self.btn_load.config(state="normal")
                elif k == "error":
                    _, msg = item
                    self.logln(msg)
                    self.btn_load.config(state="normal")
                    self.btn_download.config(state="normal")
                elif k == "progress":
                    _, idx, pct, st = item
                    self.row_status[idx] = (st, pct)
                    self._refresh_row(idx)
                elif k == "refresh":
                    _, idx = item
                    self._refresh_row(idx)
                elif k == "log":
                    _, msg = item
                    self.logln(msg)
                elif k == "done":
                    self.logln("Finished")
                    self.btn_download.config(state="normal")
                    self.btn_load.config(state="normal")
        except queue.Empty:
            pass
        self.after(60, self._poll)


def gui_main(ffmpeg_location):
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    app = GUI(ffmpeg_location)
    app.minsize(1180, 740)
    app.mainloop()


def main():
    if "--gui" in sys.argv:
        sys.argv.remove("--gui")
        ffmpeg_location = bootstrap()
        gui_main(ffmpeg_location)
        return

    if "--url" in sys.argv:
        cli_main()
        return

    print("GUI: python app.py --gui")
    print("CLI audio: python app.py --url <URL> --out <FOLDER> --all --workers 6")
    print("CLI video: python app.py --url <URL> --out <FOLDER> --mode video --vquality 720 --all --workers 3")


if __name__ == "__main__":
    main()
