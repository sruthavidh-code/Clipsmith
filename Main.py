import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal, Optional

import yt_dlp
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, HttpUrl

app = FastAPI(title="Media Processing API")


class ExtractAudioRequest(BaseModel):
    url: HttpUrl
    format: Literal["mp3", "wav", "m4a", "flac", "opus"] = "mp3"
    quality: str = Field(default="192", pattern=r"^\d{1,3}$")


class RenderRequest(BaseModel):
    url: HttpUrl
    start_time: Optional[str] = Field(
        default=None,
        description="Start timestamp (e.g. '00:00:10' or '10')",
        pattern=r"^(\d{1,2}:)?(\d{1,2}:)?\d+(\.\d+)?$",
    )
    duration: Optional[float] = Field(default=None, gt=0, le=3600)
    height: Optional[int] = Field(default=None, ge=144, le=2160)


def cleanup_dir(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


@app.post("/extract-audio")
def extract_audio(req: ExtractAudioRequest, background_tasks: BackgroundTasks):
    work_dir = Path(tempfile.mkdtemp(prefix="audio_"))
    background_tasks.add_task(cleanup_dir, work_dir)

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": str(work_dir / "source.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": req.format,
                "preferredquality": req.quality,
            }
        ],
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(str(req.url), download=True)
            expected = Path(ydl.prepare_filename(info)).with_suffix(f".{req.format}")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Audio extraction failed: {exc}")

    output_file = expected if expected.exists() else next(work_dir.glob(f"*.{req.format}"), None)
    if not output_file or not output_file.exists():
        raise HTTPException(status_code=500, detail="Converted audio file not found.")

    return FileResponse(
        path=output_file,
        filename=f"audio.{req.format}",
        media_type=f"audio/{req.format}",
    )


@app.post("/render")
def render_video(req: RenderRequest, background_tasks: BackgroundTasks):
    work_dir = Path(tempfile.mkdtemp(prefix="render_"))
    background_tasks.add_task(cleanup_dir, work_dir)

    ydl_opts = {
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": str(work_dir / "input.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(str(req.url), download=True)
            input_path = Path(ydl.prepare_filename(info))
            if not input_path.exists():
                input_path = input_path.with_suffix(".mp4")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Video download failed: {exc}")

    output_path = work_dir / "rendered.mp4"
    cmd = ["ffmpeg", "-y"]

    if req.start_time:
        cmd += ["-ss", req.start_time]

    cmd += ["-i", str(input_path)]

    if req.duration:
        cmd += ["-t", str(req.duration)]

    if req.height:
        cmd += ["-vf", f"scale=-2:{req.height}"]

    cmd += [
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(output_path),
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not output_path.exists():
        raise HTTPException(
            status_code=500,
            detail=f"FFmpeg render failed: {result.stderr[-500:]}",
        )

    return FileResponse(
        path=output_path,
        filename="rendered.mp4",
        media_type="video/mp4",
    )
