"""Turn a post's pictures into still videos that carry a sound, so an automatic post can have audio.

Each picture becomes one video that shows the picture without moving, with the sound behind it.
If the sound is long enough it is shared out across the slides (slide 1 plays the start, slide 2 the next
part, ...); a short sound (like one ayah) plays in full on every slide. Needs ffmpeg and ffprobe.
"""
import subprocess
from pathlib import Path

MIN_SECONDS = 5      # Instagram needs at least 3 seconds; 5 leaves time to read
MAX_SECONDS = 60     # longest video allowed inside a carousel


def duration(audio) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(audio)],
                         check=True, capture_output=True, text=True).stdout
    return float(out.strip())


def plan(sound_seconds: float, slides: int, per_slide: float = 15.0):
    """(start, length) of the sound for each slide."""
    if sound_seconds >= slides * MIN_SECONDS * 2:  # long sound: each slide continues where the last stopped
        each = min(per_slide, sound_seconds / slides, MAX_SECONDS)
        return [(i * each, each) for i in range(slides)]
    whole = min(max(sound_seconds + 0.7, MIN_SECONDS), MAX_SECONDS)  # short sound: whole clip on every slide
    return [(0.0, whole)] * slides


def make_videos(pictures, sound, out_dir) -> list:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for i, (picture, (start, length)) in enumerate(zip(pictures, plan(duration(sound), len(pictures))), 1):
        out = out_dir / f"{i}.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-loop", "1", "-framerate", "30", "-i", str(picture),
            "-ss", f"{start:.2f}", "-i", str(sound),
            "-filter_complex", f"[1:a]apad,atrim=0:{length:.2f},afade=t=out:st={max(length - 0.6, 0):.2f}:d=0.6[a]",
            "-map", "0:v", "-map", "[a]", "-t", f"{length:.2f}",
            "-c:v", "libx264", "-tune", "stillimage", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-movflags", "+faststart", str(out)], check=True)
        files.append(out)
    return files
