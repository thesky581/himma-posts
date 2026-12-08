"""Turn a post's pictures into still videos that carry a Quran recitation, so an automatic post has sound.

Each picture becomes one video that shows the picture without moving. Every slide plays the whole passage
from its start (a recitation is never cut in the middle). Ayat come from everyayah.com, one file per ayah;
a passage stops at the last whole ayah that fits in Instagram's 60 seconds. Needs ffmpeg and ffprobe.
"""
import shutil
import subprocess
import urllib.request
from pathlib import Path

AYAH_URL = "https://everyayah.com/data/{reciter}/{surah:03d}{ayah:03d}.mp3"
MIN_SECONDS = 5      # Instagram needs at least 3 seconds
MAX_SECONDS = 59     # longest video allowed inside a carousel is 60


def ensure_ffmpeg():
    if not shutil.which("ffmpeg"):
        subprocess.run("sudo apt-get update -qq && sudo apt-get install -y -qq ffmpeg", shell=True, check=True)


def duration(audio) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(audio)],
                         check=True, capture_output=True, text=True).stdout
    return float(out.strip())


def build_track(sound, work, opener=urllib.request.urlopen) -> Path:
    """Download the passage's ayat and join them, keeping only whole ayat that fit."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    parts, total = [], 0.0
    for surah, ayah in sound["ayat"]:
        part = work / f"{surah:03d}{ayah:03d}.mp3"
        with opener(AYAH_URL.format(reciter=sound["reciter"], surah=surah, ayah=ayah), timeout=60) as reply:
            part.write_bytes(reply.read())
        length = duration(part)
        if parts and total + length > MAX_SECONDS - 1:
            break
        parts.append(part)
        total += length
    listing = work / "list.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    track = work / "track.m4a"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-c:a", "aac", "-b:a", "128k", "-ar", "44100", str(track)], check=True)
    return track


def make_videos(pictures, track, out_dir) -> list:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    length = min(max(duration(track) + 0.8, MIN_SECONDS), MAX_SECONDS + 1)
    files = []
    for i, picture in enumerate(pictures, 1):
        out = out_dir / f"{i}.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-loop", "1", "-framerate", "30", "-i", str(picture), "-i", str(track),
            "-filter_complex", f"[1:a]apad,atrim=0:{length:.2f}[a]",
            "-map", "0:v", "-map", "[a]", "-t", f"{length:.2f}",
            "-c:v", "libx264", "-tune", "stillimage", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-movflags", "+faststart", str(out)], check=True)
        files.append(out)
    return files


def push_media(folder, repo, token) -> str:
    """Put the videos online on the 'media' branch (replaced each time) and return its commit id."""
    run = lambda *a: subprocess.run(["git", *a], cwd=folder, check=True, capture_output=True, text=True).stdout
    run("init", "-q", "-b", "media")
    run("add", ".")
    run("-c", "user.name=himma-bot", "-c", "user.email=himma-bot@users.noreply.github.com", "commit", "-qm", "media")
    run("push", "-qf", f"https://x-access-token:{token}@github.com/{repo}.git", "media")
    return run("rev-parse", "HEAD").strip()
