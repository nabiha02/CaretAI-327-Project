from contextlib import asynccontextmanager
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, conversations, visits, messages, reports, care_plan
from app.services.ai_service import close_http_client, open_http_client


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await open_http_client()
    try:
        yield
    finally:
        await close_http_client()


app = FastAPI(
    title="CARETAI API",
    description="Clinical Analysis for Responsive Evaluation & Tracking using AI",
    version="0.1.0",
    lifespan=lifespan,
)

frontend_origins = [
    origin.strip()
    for origin in os.getenv(
        "CARETAI_FRONTEND_ORIGINS",
        "http://localhost:8443,http://127.0.0.1:8443",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=frontend_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(doctor.router)
app.include_router(visits.router)
app.include_router(messages.router)
app.include_router(reports.router)
app.include_router(conversations.router)
app.include_router(care_plan.router)


@app.get("/")
def root():
    return {
        "message": "CARETAI backend is running",
        "status": "healthy",
    }


@app.get("/health")
def health_check():
    return {"status": "ok"}