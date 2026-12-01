"""Who is asking and which brands they may analyze. Comes from a trusted source, never from the conversation."""

from pydantic import BaseModel, ConfigDict, model_validator


class UserScope(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: str
    all_brands: bool
    brands: frozenset[str]

    @model_validator(mode="after")
    def _either_all_brands_or_a_brand_list(self) -> "UserScope":
        if self.all_brands == bool(self.brands):
            raise ValueError("a scope grants either all brands or a non-empty brand list, not both or neither")
        return self

    @classmethod
    def unrestricted(cls, user_id: str) -> "UserScope":
        return cls(user_id=user_id, all_brands=True, brands=frozenset())

    @classmethod
    def for_brands(cls, user_id: str, brands: frozenset[str]) -> "UserScope":
        return cls(user_id=user_id, all_brands=False, brands=brands)
