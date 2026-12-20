from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    analyzer_engine: str = "rules"  # rules | hf
    hf_summarization_model: str = "sshleifer/distilbart-cnn-12-6"
    hf_max_input_chars: int = 4000
    hf_min_length: int = 20
    hf_max_length: int = 90

    # Track B: local fine-tuned summarizer artifact (preferred when present)
    use_finetuned_summarizer: bool = True
    finetuned_summarizer_path: str = "../ml/artifacts/summarizer_finetuned/model"

    # Embeddings used by backend RAG via POST /embed.
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dimensions: int = 384

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
