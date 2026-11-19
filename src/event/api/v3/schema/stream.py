from pydantic import BaseModel, Field


class StreamTicket(BaseModel):
    ticket: str = Field(
        description="Opens one stream once: `GET /event/v3/me/stream?ticket=...`."
    )
    expires_in: int = Field(description="Seconds the ticket stays valid.")
