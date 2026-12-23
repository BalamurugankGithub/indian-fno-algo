from pydantic import BaseModel


class ProviderStatus(BaseModel):
    provider_id: str
    enabled: bool
    readiness: str
    can_connect: bool
    live_connection_implemented: bool = False
