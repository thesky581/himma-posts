"""Turn a post's pictures into still videos that carry a Quran recitation, so an automatic post has sound.

Each picture becomes one video that shows the picture without moving. The recitation goes on from slide to
slide (see slide_tracks). Ayat come from everyayah.com, one file per ayah. Needs ffmpeg and ffprobe.
"""
import os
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


REEL_SECONDS = int(os.environ.get("REEL_SECONDS") or 30)   # the hook picture as a silent video, so the owner can post it as a Reel and add music


def still_video(picture, out, seconds=None):
    """One picture as a still video with a silent sound track (Instagram adds music to videos, not to a lone picture)."""
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", "30", "-i", str(picture),
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", str(seconds or REEL_SECONDS),
                    "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p", "-vf", "scale=1080:1920",
                    "-c:a", "aac", "-b:a", "64k", "-shortest", "-movflags", "+faststart", str(out)], check=True)
    return out


def duration(audio) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(audio)],
                         check=True, capture_output=True, text=True).stdout
    return float(out.strip())


def _download(sound, index, work, opener):
    surah, ayah = sound["ayat"][index]
    part = Path(work) / f"{surah:03d}{ayah:03d}.mp3"
    if not part.exists():
        with opener(AYAH_URL.format(reciter=sound["reciter"], surah=surah, ayah=ayah), timeout=60) as reply:
            part.write_bytes(reply.read())
    return part


def _join(parts, out):
    listing = out.with_suffix(".txt")
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-c:a", "aac", "-b:a", "128k", "-ar", "44100", str(out)], check=True)
    return out


def slide_tracks(sound, slides, work, opener=urllib.request.urlopen) -> list:
    """One recitation per slide. A single picture gets the chosen passage. Several slides continue the
    recitation: slide 1 starts at the chosen ayah, slide 2 goes on with the next ayah, and so on; a short ayah
    is joined with the next so each slide lasts at least MIN_SECONDS. Never cut inside an ayah (except an ayah
    longer than a whole video). If the surah ends first, the remaining slides start again from the beginning."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    if slides == 1:
        parts, total = [], 0.0
        for i in range(sound.get("pick", len(sound["ayat"]))):
            part = _download(sound, i, work, opener)
            length = duration(part)
            if parts and total + length > MAX_SECONDS - 1:
                break
            parts.append(part)
            total += length
        return [_join(parts, work / "slide1.m4a")]
    tracks, index = [], 0
    for n in range(1, slides + 1):
        parts, total = [], 0.0
        while total < MIN_SECONDS:
            if index >= len(sound["ayat"]):
                index = 0
            part = _download(sound, index, work, opener)
            length = duration(part)
            if parts and total + length > MAX_SECONDS - 1:
                break
            parts.append(part)
            total += length
            index += 1
        tracks.append(_join(parts, work / f"slide{n}.m4a"))
    return tracks


def make_videos(pictures, tracks, out_dir) -> list:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for i, (picture, track) in enumerate(zip(pictures, tracks), 1):
        length = min(max(duration(track) + 0.6, MIN_SECONDS), MAX_SECONDS + 1)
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
