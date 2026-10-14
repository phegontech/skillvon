# app/services/upload_progress_store.py
import asyncio
from typing import Dict, Any


class UploadProgressStore:
    def __init__(self):
        self._store: Dict[int, Dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    async def update(self, lecture_id: int, progress: int, status: str, message: str):
        async with self._lock:
            self._store[lecture_id] = {
                "progress": progress,
                "status": status,
                "message": message,
            }

    async def get(self, lecture_id: int) -> Dict[str, Any]:
        async with self._lock:
            return self._store.get(
                lecture_id,
                {"progress": 0, "status": "idle", "message": "Waiting to upload..."},
            )

    async def remove(self, lecture_id: int):
        async with self._lock:
            self._store.pop(lecture_id, None)


progress_store = UploadProgressStore()
