from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
def health() -> dict:
    """CONTRACT.md 2절: 인증 없음, 200 {"status": "ok"}"""
    return {"status": "ok"}
