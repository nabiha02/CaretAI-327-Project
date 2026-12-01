from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

import uploads
from db import init_db, pool
from store import load_care_plan


@asynccontextmanager
async def lifespan(_: FastAPI):
    pool.open(wait=True)
    init_db()
    yield
    pool.close()


app = FastAPI(title="CaretAI Care Plan", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(uploads.router)


@app.get("/api/care-plan")
def get_care_plan(patient: str = Query(default="", max_length=120)):
    """Read-only: the patient's current care plan, as written by the doctor."""
    with pool.connection() as conn:
        plan = load_care_plan(conn, patient)
    if plan is None:
        raise HTTPException(404, "No care plan has been shared yet.")
    return plan
