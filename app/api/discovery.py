from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.crawler import discovery
from app.db import get_db

router = APIRouter()


class DiscoveryRequest(BaseModel):
    sources: list[str] = ["hot"]
    keywords: list[str] = []
    authors: list[str] = []
    top_n: int = 20


@router.post("/run")
def run_discovery(body: DiscoveryRequest, db: Session = Depends(get_db)):
    return discovery.discover(db, sources=body.sources, keywords=body.keywords,
                              authors=body.authors, top_n=body.top_n)
