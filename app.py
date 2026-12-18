import os, re, asyncio, tempfile, shutil
import requests, yt_dlp
from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from shazamio import Shazam
from mutagen.id3 import ID3, TIT2, TPE1, TCON, APIC, ID3NoHeaderError

app = FastAPI()
safe = lambda s: re.sub(r'[\\/:*?"<>|]', '', s).strip()

def fmt(t):
    return {"title": t["title"], "artist": t["subtitle"],
            "cover": (t.get("images") or {}).get("coverart", ""),
            "genre": (t.get("genres") or {}).get("primary", "")}

async def shazam_file(path):
    r = await Shazam().recognize(path)
    if not r.get("track"):
        raise HTTPException(404, "آهنگ پیدا نشد")
    return fmt(r["track"])

@app.post("/api/recognize")
async def recognize(file: UploadFile = File(...)):
    ext = os.path.splitext(file.filename or "")[1] or ".webm"
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f:
        f.write(await file.read()); p = f.name
    try:
        return [await shazam_file(p)]
    finally:
        os.remove(p)

class Q(BaseModel):
    q: str

@app.post("/api/search")
async def search(b: Q):
    q = b.q.strip()
    if q.startswith("http"):          # لینک ریلز / ویدیو
        d = tempfile.mkdtemp()
        try:
            o = {"format": "bestaudio/best", "outtmpl": d + "/a.%(ext)s", "quiet": True,
                 "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}]}
            await asyncio.to_thread(lambda: yt_dlp.YoutubeDL(o).download([q]))
            return [await shazam_file(d + "/a.mp3")]
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(400, "دانلود از این لینک ممکن نشد (اینستا سرورها رو بلاک می‌کنه). از میکروفون استفاده کن.")
        finally:
            shutil.rmtree(d, ignore_errors=True)
    r = await Shazam().search_track(query=q, limit=5)
    hits = [fmt(h["track"]) for h in (r.get("tracks") or {}).get("hits", [])]
    if not hits:
        raise HTTPException(404, "چیزی پیدا نشد")
    return hits

@app.get("/api/download")
async def download(title: str, artist: str, cover: str = "", genre: str = "", bg: BackgroundTasks = None):
    d = tempfile.mkdtemp()
    o = {"format": "bestaudio/best", "outtmpl": d + "/a.%(ext)s", "quiet": True, "noplaylist": True,
         "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]}
    try:
        await asyncio.to_thread(lambda: yt_dlp.YoutubeDL(o).download([f"ytsearch1:{artist} - {title} audio"]))
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(500, "دانلود ناموفق بود")
    p = d + "/a.mp3"
    try: tags = ID3(p)
    except ID3NoHeaderError: tags = ID3()
    tags.add(TIT2(encoding=3, text=title)); tags.add(TPE1(encoding=3, text=artist))
    if genre: tags.add(TCON(encoding=3, text=genre))
    if cover:
        try:
            img = requests.get(cover, timeout=10).content
            tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=img))
        except Exception: pass
    tags.save(p)
    bg.add_task(shutil.rmtree, d, True)
    return FileResponse(p, media_type="audio/mpeg", filename=f"{safe(title)} - {safe(artist)}.mp3")

app.mount("/", StaticFiles(directory="static", html=True), name="static")
