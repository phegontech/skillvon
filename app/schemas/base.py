from typing import Generic, TypeVar
from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

T = TypeVar("T")


class CamelBaseModel(BaseModel):

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,  # Accepts both 'firstName' AND 'first_name'
        from_attributes=True,  # Enables direct ORM conversion from SQLAlchemy models
        serialize_by_alias=True,  # Outputs JSON responses in camelCase
    )


class ApiResponse(CamelBaseModel, Generic[T]):

    status: int
    message: str
    data: T | None = None
