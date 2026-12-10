"""Web app settings. Local use needs none; a hosted deployment sets VAANI_HOSTED=1 and the values below."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

MODELS = ("flex", "gujlish")


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _number(name: str, default: float) -> float:
    value = os.environ.get(name, "").strip()
    return float(value) if value else default


def _on_cloud_run(name: str) -> str:
    """A setting that has the site use Google's services: only where it runs on Cloud Run (which sets K_SERVICE)."""
    return os.environ.get(name, "").strip() if os.environ.get("K_SERVICE") else ""


def _gpu_job() -> str:
    """The Cloud Run GPU job to transcribe on, only when this site itself runs on Cloud Run (which sets K_SERVICE).
    Anywhere else, e.g. `python app.py` on a Mac, transcription always runs on this computer: a local test never
    starts a paid Google GPU, whatever the environment says."""
    job = os.environ.get("VAANI_GPU_JOB", "").strip()
    if job and not os.environ.get("K_SERVICE"):
        print("VAANI_GPU_JOB ignored: not running on Cloud Run, so transcription runs on this computer.", flush=True)
        return ""
    return job


@dataclass(frozen=True)
class Settings:
    hosted: bool = False
    # Shared password for the whole site; empty means anyone with the link can use it.
    password: str = ""
    # Signs the session cookie that remembers each visitor. Must stay the same across restarts when hosted.
    secret_key: str = ""
    max_upload_mb: float = 4096
    max_minutes: float = 0  # 0 = no length limit
    retention_hours: float = 0  # 0 = keep runs until you delete them
    # Gemini runs on the owner's API key, so a hosted site offers it only when explicitly allowed.
    allow_gemini: bool = True
    models: tuple[str, ...] = field(default=MODELS)
    # Hosted: transcription runs on this Cloud Run GPU job (web/cloudjobs.py), so the website needs no GPU.
    gpu_job: str = ""
    project: str = ""
    region: str = ""
    # How many talks transcribe at once on the GPU job: no more than the project may have GPUs (its quota).
    gpus: int = 3
    # The storage bucket the data folder is in: recordings go from the browser straight to it (web/bucket.py).
    bucket: str = ""
    # The Cloud Tasks queue that wakes this site when a GPU job ends, and the address it calls (web/wakeups.py).
    wake_queue: str = ""
    site_url: str = ""
    # Stop starting transcriptions once the GPU has run this many hours this month (UTC). 0 = no limit.
    gpu_hours_per_month: float = 5
    # For the page's cost estimate: what an hour of the GPU job costs (L4 + 4 vCPU + 16 GiB, Singapore, Nov 2026).
    gpu_pounds_per_hour: float = 0.77
    # Running on Cloud Run (which sets K_SERVICE), where the site's own time is billed: each stage's time is kept
    # as a cost record.
    cloud_run: bool = False

    @classmethod
    def from_env(cls) -> Settings:
        hosted = _flag("VAANI_HOSTED")
        models = tuple(m.strip() for m in os.environ.get("VAANI_MODELS", "").split(",") if m.strip()) or MODELS
        unknown = set(models) - set(MODELS)
        if unknown:
            raise ValueError(f"VAANI_MODELS lists unknown models: {', '.join(sorted(unknown))}")
        settings = cls(
            hosted=hosted,
            password=os.environ.get("VAANI_ACCESS_PASSWORD", ""),
            secret_key=os.environ.get("VAANI_SECRET_KEY", ""),
            max_upload_mb=_number("VAANI_MAX_UPLOAD_MB", 300 if hosted else 4096),
            max_minutes=_number("VAANI_MAX_MINUTES", 90 if hosted else 0),
            retention_hours=_number("VAANI_RETENTION_HOURS", 24 if hosted else 0),
            allow_gemini=_flag("VAANI_ALLOW_GEMINI") if hosted else True,
            models=models,
            gpu_job=_gpu_job(),
            project=os.environ.get("VAANI_PROJECT", "").strip(),
            region=os.environ.get("VAANI_REGION", "").strip(),
            gpus=int(_number("VAANI_GPUS", cls.gpus)),
            bucket=_on_cloud_run("VAANI_BUCKET"),
            wake_queue=_on_cloud_run("VAANI_WAKE_QUEUE"),
            site_url=os.environ.get("VAANI_SITE_URL", "").strip().rstrip("/"),
            gpu_hours_per_month=_number("VAANI_GPU_HOURS_PER_MONTH", cls.gpu_hours_per_month),
            gpu_pounds_per_hour=_number("VAANI_GPU_POUNDS_PER_HOUR", cls.gpu_pounds_per_hour),
            cloud_run=bool(os.environ.get("K_SERVICE")),
        )
        if settings.gpu_job and not (settings.project and settings.region):
            raise ValueError("VAANI_GPU_JOB needs VAANI_PROJECT and VAANI_REGION too")
        if settings.gpus < 1:
            raise ValueError("VAANI_GPUS must be at least 1")
        if hosted and len(settings.secret_key) < 32:
            raise ValueError("VAANI_HOSTED needs VAANI_SECRET_KEY set to a random value of at least 32 characters")
        return settings
