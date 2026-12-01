"""Port to the source of user identities and their brand access (a profiles file now, an identity provider later)."""

from abc import ABC, abstractmethod

from pydantic import BaseModel, ConfigDict

from retail_agent.domain.user_scope import UserScope


class UnknownUserError(LookupError):
    def __init__(self, user_id: str, known_user_ids: tuple[str, ...]) -> None:
        super().__init__(f"Unknown user {user_id!r}. Known users: {', '.join(known_user_ids)}")
        self.user_id = user_id
        self.known_user_ids = known_user_ids


class UserProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    display_name: str
    scope: UserScope


class UserDirectory(ABC):
    @abstractmethod
    def get(self, user_id: str) -> UserProfile:
        """The profile for `user_id`; raises UnknownUserError when there is none."""
