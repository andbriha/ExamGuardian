from pydantic_settings import BaseSettings
from pydantic import Field

class Settings(BaseSettings):
    core_api_url:    str   = "http://api:8080/api/violations"
    jwt_issuer: str = ""
    jwt_audience: str = ""
    identity_threshold: float = 0.40
    yaw_threshold:   float = 0.19
    pitch_threshold: float = 0.17
    yolo_confidence: float = 0.50
    vad_aggressiveness:    int   = 2
    vad_threshold_seconds: float = 3.0
    ai_api_key: str = ""
    inference_stagger_camera_start: bool = False
    inference_frame_budget_fps: int = Field(default=0, ge=0, le=512)
    inference_frame_workers: int = Field(default=1, ge=1, le=4)
    inference_queue_limit: int = Field(default=16, ge=1, le=256)
    inference_wait_seconds: float = Field(default=5, gt=0, le=30)
    login_session_cache_seconds: float = Field(default=10.0, ge=0, le=60)
    analysis_receipt_interval_seconds: float = Field(default=10.0, ge=0, le=30)
    identity_check_interval_seconds: int = Field(default=60, ge=15, le=300)
    identity_check_warmup_seconds: int = Field(default=120, ge=0, le=600)
    identity_check_warmup_interval_seconds: int = Field(default=30, ge=15, le=120)
    live_audio_transcription: bool = False

    class Config:
        env_file = ".env"
        extra = "allow"

settings = Settings()
