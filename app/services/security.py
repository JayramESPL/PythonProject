from fastapi import HTTPException

from app.config import Settings
from app.services.supabase_db import SupabaseService


class SecurityService:
    def __init__(self, settings: Settings):
        self.db = SupabaseService(settings)

    async def require_realtor_from_token(self, token: str | None) -> dict:
        if not token:
            raise HTTPException(status_code=401, detail="Missing token")
        realtor = await self.db.get_realtor_by_token(token)
        if not realtor:
            raise HTTPException(status_code=401, detail="Invalid token")
        return realtor
