from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "PulseAI"
    app_env: str = "development"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/pulseai"
    db_statement_timeout_seconds: int = 30
    redis_url: str = "redis://localhost:6379/0"

    # Auth (short-lived JWT access cookie + rotating refresh cookie)
    jwt_secret_key: str = "change-me-in-env"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    auth_cookie_name: str = "pulseai_access"
    refresh_cookie_name: str = "pulseai_refresh"
    token_xor_key: str = "pulseai-xor-key"
    cookie_secure: bool = False
    cookie_samesite: str = "lax"  # lax for local dev, none for cross-site production
    cookie_domain: str = ""

    # Email / Brevo (code-based verification & password reset)
    brevo_api_key: str = ""
    brevo_sender_email: str = ""
    brevo_sender_name: str = "PulseAI"
    email_code_expire_minutes: int = 15
    email_code_resend_seconds: int = 60
    frontend_url: str = "http://localhost:5173"

    # Auth rate limits (fixed window, per IP and per email)
    # Keep these generous for real users; they exist to stop brute force/spam.
    auth_register_limit: int = 10
    auth_register_window_seconds: int = 3600
    auth_login_limit: int = 10
    auth_login_window_seconds: int = 300
    auth_verify_limit: int = 12
    auth_verify_window_seconds: int = 900
    auth_resend_limit: int = 5
    auth_resend_window_seconds: int = 3600
    auth_forgot_limit: int = 5
    auth_forgot_window_seconds: int = 3600
    auth_reset_limit: int = 12
    auth_reset_window_seconds: int = 900
    auth_refresh_limit: int = 60
    auth_refresh_window_seconds: int = 900
    # Broad per-IP throttle across every /api endpoint to stop rapid button-mashing
    # or accidental retry storms from overwhelming the free-tier process.
    general_rate_limit: int = 120
    general_rate_window_seconds: int = 60
    # Set true only behind a trusted reverse proxy that appends the real client IP.
    trust_proxy_headers: bool = False

    # Abuse protection (per-user and global demo quotas)
    daily_total_limit: int = 10        # total actions per user/day (notes + transcribe + ask + agent + reindex)
    daily_total_global_limit: int = 100
    daily_note_limit: int = 10
    daily_note_global_limit: int = 100
    daily_ai_limit: int = 10          # Groq chat total per user/day (Ask + Assistant)
    daily_ai_global_limit: int = 100   # Groq chat total across all users/day
    daily_transcribe_limit: int = 10  # Whisper/Groq audio transcriptions per user/day
    daily_transcribe_global_limit: int = 100
    daily_reindex_limit: int = 5
    daily_reindex_global_limit: int = 50
    daily_email_limit: int = 3        # verification/reset emails per email address/day
    daily_email_global_limit: int = 30 # Brevo emails total/day (demo safety cap)

    # Agent upgrades. LLM planning costs an extra Groq call per agent request,
    # so it is opt-in for free-tier deployments; rules are the safe default.
    agent_llm_planner: bool = False
    agent_max_tool_steps: int = 2
    agent_memory_enabled: bool = True
    agent_memory_ttl_seconds: int = 900

    # Free-tier demo: run the outbox/event poller inside the web process because
    # no always-free separate worker exists on common hosts. Keep off in k8s.
    inprocess_worker_enabled: bool = False
    inprocess_worker_interval_seconds: float = 1.0

    # Kafka (local Redpanda when available; managed Kafka in cloud)
    event_broker: str = "kafka"
    kafka_bootstrap_servers: str = "localhost:19092"
    kafka_security_protocol: str = "PLAINTEXT"
    kafka_sasl_mechanism: str = ""
    kafka_sasl_username: str = ""
    kafka_sasl_password: str = ""
    kafka_notes_topic: str = "pulseai.notes"
    kafka_dlq_topic: str = "pulseai.notes.dlq"
    kafka_consumer_group: str = "pulseai-worker"

    # Model/LLM services
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    groq_whisper_model: str = "whisper-large-v3-turbo"
    model_service_url: str = "http://localhost:8001"
    max_audio_upload_mb: int = 15

    # RAG / embeddings
    rag_enabled: bool = False
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dimensions: int = 384

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()

