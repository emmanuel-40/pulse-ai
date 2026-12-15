from fastapi import FastAPI

from schemas import AnalyzeRequest, AnalyzeResponse
from service import analyze_text

app = FastAPI(title="PulseAI Model Service", version="0.1.0")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "pulseai-model-service"}


@app.post("/analyze", response_model=AnalyzeResponse)
def analyze(request: AnalyzeRequest) -> AnalyzeResponse:
    return analyze_text(request)
