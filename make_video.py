#!/usr/bin/env python3
"""Urdu Story Video Factory — story.txt → 1080p narrated MP4 (zero-cost defaults)."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

WIDTH = 1920
HEIGHT = 1080
FPS = 25
AUDIO_RATE = 44100
AUDIO_CHANNELS = 2
# Keep speech clear and loud; strip rumble, normalize to podcast-ish level.
VOICE_AF = (
    f"aresample={AUDIO_RATE},"
    f"aformat=sample_rates={AUDIO_RATE}:channel_layouts=stereo,"
    "highpass=f=80,lowpass=f=10000,"
    "loudnorm=I=-16:TP=-1.5:LRA=11"
)
USER_AGENT = "UrduStoryVideoFactory/1.0"
TEXT_API = "https://text.pollinations.ai/openai"
IMAGE_API = "https://image.pollinations.ai/prompt"
DEFAULT_VOICE = "ur-PK-UzmaNeural"
VOICE_MALE = "ur-PK-AsadNeural"
DEFAULT_FONT = "/System/Library/Fonts/NotoNastaliq.ttc"
FONT_FALLBACKS = [
    "/System/Library/Fonts/NotoNastaliq.ttc",
    "/System/Library/Fonts/SFArabic.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
]


def log(msg: str) -> None:
    print(msg, flush=True)


def run(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=check, capture_output=True, text=True)


def require_ffmpeg() -> None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        sys.exit("ffmpeg/ffprobe not found. Install with: brew install ffmpeg")


def resolve_font(preferred: str | None) -> str:
    candidates = [preferred] if preferred else []
    candidates.extend(FONT_FALLBACKS)
    for path in candidates:
        if path and Path(path).exists():
            return path
    sys.exit("No Urdu-capable font found. Pass --font /path/to/NotoNastaliq.ttc")


def http_json(url: str, payload: dict, timeout: int = 120) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_text(prompt: str, timeout: int = 120) -> str:
    url = f"https://text.pollinations.ai/{urllib.parse.quote(prompt)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def http_download(url: str, dest: Path, timeout: int = 180) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp, dest.open("wb") as out:
        shutil.copyfileobj(resp, out)


def audio_duration(path: Path) -> float:
    result = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ]
    )
    return float(result.stdout.strip())


def escape_ass_text(text: str) -> str:
    return (
        text.replace("\\", r"\\")
        .replace("{", r"\{")
        .replace("}", r"\}")
        .replace("\n", r"\N")
    )


def wrap_urdu(text: str, width: int = 42) -> str:
    words = text.split()
    if not words:
        return text
    lines: list[str] = []
    current: list[str] = []
    length = 0
    for word in words:
        add = len(word) + (1 if current else 0)
        if current and length + add > width:
            lines.append(" ".join(current))
            current = [word]
            length = len(word)
        else:
            current.append(word)
            length += add
    if current:
        lines.append(" ".join(current))
    return r"\N".join(escape_ass_text(line) for line in lines)


def write_ass(path: Path, text: str, duration: float, font_name: str) -> None:
    end = f"{int(duration // 3600):01d}:{int((duration % 3600) // 60):02d}:{duration % 60:05.2f}"
    body = wrap_urdu(text)
    content = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {WIDTH}
PlayResY: {HEIGHT}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font_name},54,&H00FFFFFF,&H000000FF,&H80000000,&H80000000,0,0,0,0,100,100,0,0,1,3,1,2,80,80,70,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,{end},Caption,,0,0,0,,{body}
"""
    path.write_text(content, encoding="utf-8")


def font_family_name(font_path: str) -> str:
    name = Path(font_path).stem
    mapping = {
        "NotoNastaliq": "Noto Nastaliq Urdu",
        "SFArabic": "SF Arabic",
        "Arial Unicode": "Arial Unicode MS",
    }
    return mapping.get(name, name.replace("-", " "))


def split_fallback(story: str) -> list[dict]:
    chunks = [c.strip() for c in re.split(r"\n\s*\n+", story.strip()) if c.strip()]
    if len(chunks) < 2:
        sentences = [s.strip() for s in re.split(r"[۔!?]\s*", story) if s.strip()]
        chunks = sentences or [story.strip()]
    scenes = []
    for i, urdu in enumerate(chunks, 1):
        scenes.append(
            {
                "urdu": urdu if urdu.endswith("۔") else urdu + "۔",
                "image_prompt": (
                    f"cinematic storybook illustration scene {i}, atmospheric lighting, "
                    "detailed environment, no text, no watermark, 16:9 composition"
                ),
            }
        )
    return scenes


def extract_json(text: str) -> list[dict]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\[.*\]", text, re.DOTALL)
        if not match:
            raise
        data = json.loads(match.group(0))
    if isinstance(data, dict) and "scenes" in data:
        data = data["scenes"]
    if not isinstance(data, list):
        raise ValueError("Expected a JSON list of scenes")
    cleaned = []
    for item in data:
        urdu = (item.get("urdu") or item.get("text") or "").strip()
        prompt = (item.get("image_prompt") or item.get("prompt") or "").strip()
        if urdu and prompt:
            cleaned.append({"urdu": urdu, "image_prompt": prompt})
    if not cleaned:
        raise ValueError("No usable scenes in model response")
    return cleaned


def segment_story(story: str, max_scenes: int) -> list[dict]:
    log("→ Segment: splitting story into scenes via Pollinations…")
    n = max(3, min(max_scenes, 8))
    prompt = (
        "Split this Urdu story into short cinematic video scenes. "
        f"Return ONLY a JSON array of {n} objects. Each object must have "
        '"urdu" (Urdu narration for that scene, keep original language) and '
        '"image_prompt" (vivid cinematic English illustration prompt, no text, no watermark).\n\n'
        f"STORY:\n{story}"
    )
    try:
        content = http_text(prompt)
        scenes = extract_json(content)
        log(f"  {len(scenes)} scenes from LLM")
        return scenes[:max_scenes]
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        log(f"  GET text failed ({exc}); trying chat API…")
    try:
        payload = {
            "model": "openai",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Return ONLY valid JSON list of objects with keys urdu and image_prompt."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
        }
        resp = http_json(TEXT_API, payload)
        content = resp["choices"][0]["message"]["content"]
        scenes = extract_json(content)
        log(f"  {len(scenes)} scenes from chat API")
        return scenes[:max_scenes]
    except (urllib.error.URLError, TimeoutError, KeyError, ValueError, json.JSONDecodeError) as exc:
        log(f"  LLM segment failed ({exc}); using paragraph fallback")
        return split_fallback(story)[:max_scenes]


def illustrate(scenes: list[dict], work: Path, model: str, seed: int | None) -> None:
    log("→ Illustrate: generating scene images…")
    for i, scene in enumerate(scenes):
        out = work / f"scene_{i:02d}.jpg"
        if out.exists() and out.stat().st_size > 1000:
            log(f"  reuse {out.name}")
            continue
        prompt = (
            scene["image_prompt"]
            + ", cinematic lighting, highly detailed, storybook atmosphere, "
            "no text, no letters, no watermark"
        )
        params = {
            "model": model,
            "width": str(WIDTH),
            "height": str(HEIGHT),
            "nologo": "true",
            "enhance": "true",
        }
        if seed is not None:
            params["seed"] = str(seed + i)
        url = f"{IMAGE_API}/{urllib.parse.quote(prompt)}?{urllib.parse.urlencode(params)}"
        log(f"  image {i + 1}/{len(scenes)}")
        try:
            http_download(url, out)
        except Exception as exc:
            log(f"  image failed ({exc}); creating solid placeholder")
            run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c=0x1a1a2e:s={WIDTH}x{HEIGHT}",
                    "-frames:v",
                    "1",
                    str(out),
                ]
            )


async def _narrate_one(text: str, voice: str, rate: str, out: Path) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text, voice=voice, rate=rate)
    await communicate.save(str(out))


def enhance_voice(src: Path, dest: Path) -> None:
    """Resample/normalize TTS so speech stays clear in the final mix."""
    run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-af",
            VOICE_AF,
            "-ar",
            str(AUDIO_RATE),
            "-ac",
            str(AUDIO_CHANNELS),
            "-c:a",
            "pcm_s16le",
            str(dest),
        ]
    )


def narrate(scenes: list[dict], work: Path, voice: str, rate: str) -> list[float]:
    log("→ Narrate: synthesizing Urdu voiceover…")
    durations = []
    for i, scene in enumerate(scenes):
        raw = work / f"scene_{i:02d}_tts.mp3"
        out = work / f"scene_{i:02d}.wav"
        if not (out.exists() and out.stat().st_size > 1000):
            if not (raw.exists() and raw.stat().st_size > 500):
                # Keep backward-compat with older scene_XX.mp3 caches.
                legacy = work / f"scene_{i:02d}.mp3"
                if legacy.exists() and legacy.stat().st_size > 500:
                    raw = legacy
                else:
                    log(f"  voice {i + 1}/{len(scenes)}")
                    asyncio.run(_narrate_one(scene["urdu"], voice, rate, raw))
            else:
                log(f"  reuse {raw.name}")
            log(f"  enhance voice {i + 1}/{len(scenes)}")
            enhance_voice(raw, out)
        else:
            log(f"  reuse {out.name}")
        durations.append(audio_duration(out))
    return durations


def common_audio_args() -> list[str]:
    return [
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        str(AUDIO_RATE),
        "-ac",
        str(AUDIO_CHANNELS),
    ]


def animate_scene(
    index: int,
    scene: dict,
    duration: float,
    work: Path,
    font_path: str,
    font_name: str,
) -> Path:
    image = work / f"scene_{index:02d}.jpg"
    audio = work / f"scene_{index:02d}.wav"
    if not audio.exists():
        # Fallback if only legacy mp3 exists.
        audio = work / f"scene_{index:02d}.mp3"
    ass = work / f"scene_{index:02d}.ass"
    out = work / f"scene_{index:02d}.mp4"
    write_ass(ass, scene["urdu"], duration, font_name)

    # Slightly longer than audio so the last word isn't clipped.
    clip_dur = max(duration + 0.35, 2.5)
    frames = max(int(clip_dur * FPS), FPS)
    zoom_end = 1.12
    # zoompan uses frames on a pre-scaled larger canvas for smooth Ken Burns.
    ass_escaped = str(ass).replace("\\", "\\\\").replace(":", "\\:").replace("'", r"\'")
    fonts_dir = str(Path(font_path).parent).replace("\\", "\\\\").replace(":", "\\:")
    vf = (
        f"scale={WIDTH * 2}:{HEIGHT * 2}:force_original_aspect_ratio=increase,"
        f"crop={WIDTH * 2}:{HEIGHT * 2},"
        f"zoompan=z='min(1.0+((on/{frames})*{zoom_end - 1.0}),{zoom_end})'"
        f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        f":d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},"
        f"subtitles='{ass_escaped}':fontsdir='{fonts_dir}'"
    )
    # Keep voice dry here; music (if any) is mixed only at assemble time.
    af = f"aresample={AUDIO_RATE},aformat=sample_rates={AUDIO_RATE}:channel_layouts=stereo"
    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-i",
        str(image),
        "-i",
        str(audio),
        "-vf",
        vf,
        "-af",
        af,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        *common_audio_args(),
        "-shortest",
        "-t",
        f"{clip_dur:.3f}",
        "-r",
        str(FPS),
        str(out),
    ]
    result = run(cmd, check=False)
    if result.returncode != 0:
        # Retry without custom fontsdir if fontconfig balks.
        vf_plain = (
            f"scale={WIDTH * 2}:{HEIGHT * 2}:force_original_aspect_ratio=increase,"
            f"crop={WIDTH * 2}:{HEIGHT * 2},"
            f"zoompan=z='min(1.0+((on/{frames})*{zoom_end - 1.0}),{zoom_end})'"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},"
            f"subtitles='{ass_escaped}'"
        )
        cmd[cmd.index(vf)] = vf_plain
        run(cmd)
    return out


def make_title_card(work: Path, text: str, seconds: float, name: str, font_name: str, font_path: str) -> Path:
    out = work / f"{name}.mp4"
    ass = work / f"{name}.ass"
    write_ass(ass, text, seconds, font_name)
    ass_escaped = str(ass).replace("\\", "\\\\").replace(":", "\\:").replace("'", r"\'")
    fonts_dir = str(Path(font_path).parent).replace("\\", "\\\\").replace(":", "\\:")
    run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r={AUDIO_RATE}:cl=stereo",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x0b1020:s={WIDTH}x{HEIGHT}:d={seconds}:r={FPS}",
            "-vf",
            f"subtitles='{ass_escaped}':fontsdir='{fonts_dir}'",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            *common_audio_args(),
            "-shortest",
            "-t",
            f"{seconds:.2f}",
            str(out),
        ]
    )
    return out


def concat_clips(clips: list[Path], work: Path, output: Path) -> None:
    """Re-encode concat so every clip shares the same A/V params (copy breaks audio)."""
    listing = work / "concat.txt"
    listing.write_text("".join(f"file '{c.resolve()}'\n" for c in clips), encoding="utf-8")
    run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            *common_audio_args(),
            "-movflags",
            "+faststart",
            str(output),
        ]
    )


def assemble(
    clips: list[Path],
    work: Path,
    output: Path,
    music: Path | None,
    music_volume: float,
) -> None:
    log("→ Assemble: stitching scenes…")
    concat_out = work / "concat_raw.mp4"
    concat_clips(clips, work, concat_out)
    total = audio_duration(concat_out)

    if music is None:
        # No auto sine pad — that constant tone buried/garbled the voice.
        shutil.copy2(concat_out, output)
        log(f"✓ Done: {output} ({total:.1f}s)")
        return

    log("→ Assemble: mixing background music under narration…")
    # Keep narration dominant; never let amix auto-normalize crush speech.
    filt = (
        f"[0:a]aformat=sample_rates={AUDIO_RATE}:channel_layouts=stereo,volume=1.25[voice];"
        f"[1:a]aformat=sample_rates={AUDIO_RATE}:channel_layouts=stereo,"
        f"volume={music_volume},atrim=0:{total:.3f},asetpts=PTS-STARTPTS[bg];"
        f"[voice][bg]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
        f"loudnorm=I=-16:TP=-1.5:LRA=11[a]"
    )
    run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(concat_out),
            "-stream_loop",
            "-1",
            "-i",
            str(music),
            "-filter_complex",
            filt,
            "-map",
            "0:v",
            "-map",
            "[a]",
            "-c:v",
            "copy",
            *common_audio_args(),
            "-shortest",
            "-movflags",
            "+faststart",
            str(output),
        ]
    )
    log(f"✓ Done: {output} ({total:.1f}s)")


def story_title(story: str) -> str:
    first = re.split(r"[۔\n]", story.strip())[0].strip()
    return first[:60] if first else "اردو کہانی"


def build(args: argparse.Namespace) -> Path:
    require_ffmpeg()
    story_path = Path(args.story).expanduser().resolve()
    if not story_path.exists():
        sys.exit(f"Story not found: {story_path}")

    story = story_path.read_text(encoding="utf-8").strip()
    if not story:
        sys.exit("Story file is empty")

    voice = VOICE_MALE if args.voice == "male" else (args.voice if args.voice != "female" else DEFAULT_VOICE)
    font_path = resolve_font(args.font)
    font_name = args.font_name or font_family_name(font_path)

    out_dir = Path(args.output).expanduser().resolve() if args.output else story_path.with_suffix(".mp4")
    if out_dir.suffix.lower() != ".mp4":
        out_dir = out_dir / f"{story_path.stem}.mp4"
    out_dir.parent.mkdir(parents=True, exist_ok=True)

    work = Path(args.work_dir).expanduser().resolve() if args.work_dir else Path("output") / story_path.stem
    work.mkdir(parents=True, exist_ok=True)
    (work / "story.txt").write_text(story, encoding="utf-8")

    scenes_path = work / "scenes.json"
    if args.resume and scenes_path.exists():
        scenes = json.loads(scenes_path.read_text(encoding="utf-8"))
        log(f"→ Segment: resumed {len(scenes)} scenes from cache")
    else:
        scenes = segment_story(story, args.max_scenes)
        scenes_path.write_text(json.dumps(scenes, ensure_ascii=False, indent=2), encoding="utf-8")

    illustrate(scenes, work, args.image_model, args.seed)
    durations = narrate(scenes, work, voice, args.rate)

    log("→ Animate + caption: Ken Burns + Urdu subtitles…")
    clips: list[Path] = []
    if args.intro:
        title = args.title or story_title(story)
        clips.append(make_title_card(work, title, 3.0, "intro", font_name, font_path))
    for i, scene in enumerate(scenes):
        log(f"  clip {i + 1}/{len(scenes)} ({durations[i]:.1f}s)")
        clips.append(animate_scene(i, scene, durations[i], work, font_path, font_name))
    if args.outro:
        clips.append(make_title_card(work, args.outro_text, 3.0, "outro", font_name, font_path))

    music = None if args.no_music else (Path(args.music).expanduser().resolve() if args.music else None)
    if music and not music.exists():
        sys.exit(f"Music file not found: {music}")
    assemble(clips, work, out_dir, music, args.music_volume)
    return out_dir


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Turn an Urdu story into a 1080p narrated video (AI images + voice + captions)."
    )
    p.add_argument("story", help="Path to Urdu story .txt")
    p.add_argument("-o", "--output", help="Output MP4 path (default: <story>.mp4)")
    p.add_argument("--work-dir", help="Working directory for intermediates")
    p.add_argument("--voice", default="female", help="female | male | or full edge-tts voice id")
    p.add_argument("--rate", default="-5%", help="edge-tts speaking rate, e.g. -10%% or +5%%")
    p.add_argument("--font", help="Path to Urdu font (default: Noto Nastaliq on macOS)")
    p.add_argument("--font-name", help="Font family name for ASS subtitles")
    p.add_argument("--image-model", default="flux", help="Pollinations image model (default: flux)")
    p.add_argument("--seed", type=int, help="Base image seed for character/look consistency")
    p.add_argument("--max-scenes", type=int, default=6, help="Max scenes to generate")
    p.add_argument("--music", help="Optional background music file (mp3/wav). Off by default so voice stays clear")
    p.add_argument("--music-volume", type=float, default=0.08, help="Music volume vs narration (keep low)")
    p.add_argument("--no-music", action="store_true", help="Force no background music")
    p.add_argument("--intro", action="store_true", help="Add intro title card")
    p.add_argument("--outro", action="store_true", help="Add outro card")
    p.add_argument("--title", help="Intro title text (default: first sentence)")
    p.add_argument("--outro-text", default="شکریہ — دیکھتے رہیے", help="Outro text")
    p.add_argument("--resume", action="store_true", help="Reuse cached scenes/images/audio in work dir")
    return p.parse_args(argv)


def main() -> None:
    args = parse_args()
    try:
        build(args)
    except subprocess.CalledProcessError as exc:
        err = (exc.stderr or exc.stdout or str(exc)).strip()
        sys.exit(f"ffmpeg failed:\n{err[-2000:]}")
    except urllib.error.URLError as exc:
        sys.exit(f"Network error talking to Pollinations: {exc}")


if __name__ == "__main__":
    main()
