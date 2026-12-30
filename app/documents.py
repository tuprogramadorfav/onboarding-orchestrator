"""The coded documents table: lookups during a request, checked changes outside of it."""

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

TABLE_PATH = Path(__file__).parent.parent / "data" / "documents.json"


class Table(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    documents: dict[str, str]  # document id -> name shown to the prospect
    mandatory: list[str]  # can never be removed by a proposed change
    products: dict[str, list[str]]
    match_types: dict[str, list[str]]


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["add", "remove"]
    table: Literal["products", "match_types"]
    row: str
    document: str
    reason: str
    quote: str  # the exact words of the policy that ask for this change


def load_table(path: Path = TABLE_PATH) -> Table:
    return Table.model_validate_json(path.read_text())


async def prepare_documentation(product: str, client_data: dict[str, Any], *, idempotency_key: str) -> dict[str, Any]:
    """Pure lookup, no LLM. An empty list means there is no rule for this product or match type."""
    table = load_table()
    rows = [table.products.get(product)]
    rows += [table.match_types.get(match.get("type")) for match in client_data.get("matches", [])]
    if any(row is None for row in rows):
        return {"documents": [], "version": table.version}
    ids = dict.fromkeys(document for row in rows for document in row)  # no duplicates, order kept
    return {"documents": [table.documents[id] for id in ids], "version": table.version}


def apply_changes(table: Table, changes: list[Change]) -> Table:
    """Returns the next version of the table, or raises ValueError if any change is not allowed."""
    if not changes:
        raise ValueError("there are no changes")
    new = table.model_copy(deep=True)
    for change in changes:
        rows: dict[str, list[str]] = getattr(new, change.table)
        if change.row not in rows:
            raise ValueError(f"unknown row: {change.table}.{change.row}")
        if change.document not in new.documents:
            raise ValueError(f"unknown document: {change.document}")
        row = rows[change.row]
        if change.action == "add":
            if change.document in row:
                raise ValueError(f"{change.document} is already in {change.row}")
            row.append(change.document)
        else:
            if change.document in new.mandatory:
                raise ValueError(f"{change.document} is mandatory and cannot be removed")
            if change.document not in row:
                raise ValueError(f"{change.document} is not in {change.row}")
            row.remove(change.document)
            if not row:
                raise ValueError(f"{change.row} would have no documents")
    new.version += 1
    return new
