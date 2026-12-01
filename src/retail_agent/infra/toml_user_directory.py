"""User profiles from a local TOML file. The prototype's stand-in for identity-provider claims (JWT scopes).

Prototype shortcut (docs/HLD.md section 8, item 5): production reads the user and their brands from a validated JWT.
"""

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from retail_agent.domain.user_directory import UnknownUserError, UserDirectory, UserProfile
from retail_agent.domain.user_scope import UserScope


class _ProfileEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    display_name: str
    all_brands: bool = False
    brands: frozenset[str] = frozenset()


class TomlUserDirectory(UserDirectory):
    def __init__(self, path: Path) -> None:
        with path.open("rb") as profiles_file:
            raw_users = tomllib.load(profiles_file).get("users", {})
        self._entries = {user_id: _ProfileEntry.model_validate(entry) for user_id, entry in raw_users.items()}

    def get(self, user_id: str) -> UserProfile:
        entry = self._entries.get(user_id)
        if entry is None:
            raise UnknownUserError(user_id, tuple(sorted(self._entries)))
        scope = UserScope(user_id=user_id, all_brands=entry.all_brands, brands=entry.brands)
        return UserProfile(display_name=entry.display_name, scope=scope)
