"""Tables described as Pydantic models: the single source of truth for what the agent knows about the data.

A model's docstring describes the table; each field's `description` says what the column means and how to use it;
`Literal` types list the allowed values; `Annotated[..., PII]` marks personal data. The prompt schema, the PII list
used by the SQL policy and the schema drift tests are all derived from these models.
"""

import inspect
import types
import typing
from dataclasses import dataclass
from datetime import date, datetime
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict
from pydantic.fields import FieldInfo


class PersonalData:
    """Marker: the column holds personal data. It is never queried and never shown to the model."""


PII = PersonalData()


@dataclass(frozen=True)
class SqlType:
    """Marker for a warehouse type that cannot be inferred from the Python annotation, e.g. GEOGRAPHY."""

    name: str


_SQL_TYPES: dict[type, str] = {int: "INTEGER", float: "FLOAT", str: "STRING", datetime: "TIMESTAMP", date: "DATE"}


class TableModel(BaseModel):
    """Base for table models. Subclasses set `table_name` and describe the table in their docstring."""

    model_config = ConfigDict(frozen=True)

    table_name: ClassVar[str]


class ColumnSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    sql_type: str
    description: str
    allowed_values: tuple[str, ...] = ()
    is_pii: bool = False


class TableSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    description: str
    columns: tuple[ColumnSpec, ...]

    def visible_columns(self) -> tuple[ColumnSpec, ...]:
        return tuple(column for column in self.columns if not column.is_pii)


def table_spec(model: type[TableModel]) -> TableSpec:
    columns = tuple(column_spec(name, field) for name, field in model.model_fields.items())
    description = " ".join(inspect.cleandoc(model.__doc__ or "").split())
    return TableSpec(name=model.table_name, description=description, columns=columns)


def column_spec(name: str, field: FieldInfo) -> ColumnSpec:
    if not field.description:
        raise ValueError(f"column {name!r} needs a description: the model relies on it")
    annotation = without_none(field.annotation)
    return ColumnSpec(
        name=name,
        sql_type=sql_type_of(annotation, field.metadata),
        description=field.description,
        allowed_values=literal_values(annotation),
        is_pii=any(isinstance(marker, PersonalData) for marker in field.metadata),
    )


def without_none(annotation: object) -> object:
    if isinstance(annotation, types.UnionType) or typing.get_origin(annotation) is typing.Union:
        options = [option for option in typing.get_args(annotation) if option is not type(None)]
        return options[0] if len(options) == 1 else annotation
    return annotation


def literal_values(annotation: object) -> tuple[str, ...]:
    if typing.get_origin(annotation) is not Literal:
        return ()
    return tuple(str(value) for value in typing.get_args(annotation))


def sql_type_of(annotation: object, metadata: list[object]) -> str:
    explicit = next((marker.name for marker in metadata if isinstance(marker, SqlType)), None)
    if explicit:
        return explicit
    if typing.get_origin(annotation) is Literal:
        return "STRING"
    if isinstance(annotation, type) and annotation in _SQL_TYPES:
        return _SQL_TYPES[annotation]
    raise ValueError(f"no warehouse type for annotation {annotation!r}; add SqlType(...)")
