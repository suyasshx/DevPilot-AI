"""
DevPilot AI - Project Schemas.
"""

from typing import Optional
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .validators import clean_single_line, reject_control_chars


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120, examples=["EA Sports E-Commerce Core"])
    description: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        v = clean_single_line(v)
        if len(v) < 2:
            raise ValueError("Name must be at least 2 characters.")
        if not any(c.isalnum() for c in v):
            raise ValueError("Name must contain at least one letter or digit.")
        return v

    @field_validator("description")
    @classmethod
    def _clean_description(cls, v: Optional[str]) -> Optional[str]:
        return reject_control_chars(v.strip()) if v is not None else v


class ProjectResponse(BaseModel):
    id: str
    name: str
    slug: str
    description: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
