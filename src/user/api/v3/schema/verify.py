from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


class VerifyTokenRequestV3(BaseModel):
    email: EmailStr
    collective_id: UUID | None = Field(
        default=None,
        description=(
            "The collective whose link brought the person here; the letter's link "
            "carries it back to the sign-in page."
        ),
    )
