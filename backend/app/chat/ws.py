"""Live inbox connections. Held in process memory, so run the API as a single worker."""
from collections import defaultdict

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        # tenant_id -> {websocket: user_id}
        self.active: dict[str, dict[WebSocket, str]] = defaultdict(dict)

    async def connect(self, ws: WebSocket, tenant_id: str, user_id: str):
        await ws.accept()
        self.active[tenant_id][ws] = user_id

    def disconnect(self, ws: WebSocket, tenant_id: str):
        self.active[tenant_id].pop(ws, None)
        if not self.active[tenant_id]:
            del self.active[tenant_id]

    def is_connected(self, tenant_id: str, user_id: str) -> bool:
        return tenant_id in self.active and user_id in self.active[tenant_id].values()

    async def broadcast_to_tenant(self, tenant_id: str, event: dict):
        if tenant_id not in self.active:
            return
        for ws in list(self.active[tenant_id]):
            try:
                await ws.send_json(event)
            except Exception:
                self.disconnect(ws, tenant_id)
                if tenant_id not in self.active:
                    return


manager = ConnectionManager()
