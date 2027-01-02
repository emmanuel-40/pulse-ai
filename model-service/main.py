import logging

from category_model import get_transformer_classifier
from embedding_service import embed_texts
from fastapi import FastAPI, HTTPException
from hf_nlp import get_finetuned_summarizer
from schemas import AnalyzeRequest, AnalyzeResponse, EmbedRequest, EmbedResponse
from service import analyze_text

logger = logging.getLogger(__name__)
app = FastAPI(title="PulseAI Model Service", version="0.1.0")


@app.on_event("startup")
def preload_models() -> None:
    """Warm the locally stored models so the first request is not slow.

    Failures are logged but do not stop startup: the service still answers with
    its rule-based fallback.
    """
    for loader in (get_finetuned_summarizer, get_transformer_classifier):
        try:
            loader()
        except Exception:
            logger.warning("Could not preload %s", loader.__name__, exc_info=True)
    try:
        embed_texts(["warmup"])
    except Exception:
        logger.warning("Could not preload embedding model", exc_info=True)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "pulseai-model-service"}


@app.post("/analyze", response_model=AnalyzeResponse)
def analyze(request: AnalyzeRequest) -> AnalyzeResponse:
    try:
        return analyze_text(request)
    except RuntimeError:
        # Production has no extractive fallback: fail the request instead of
        # returning an invented summary.
        raise HTTPException(
            status_code=503,
            detail="No summarizer available for this note",
        )


@app.post("/embed", response_model=EmbedResponse)
def embed(request: EmbedRequest) -> EmbedResponse:
    return embed_texts(request.texts, request.model)
