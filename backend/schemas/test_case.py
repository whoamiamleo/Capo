"""Pydantic schemas for the TestCase resource."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from schemas.partial import reject_explicit_nulls

from models.enums import Priority


def validate_optional_http_url(value: str | None) -> str | None:
    """THE reference_url rule: an optional ABSOLUTE ``http(s)://`` URL, nothing else.

    Allowlists http/https and rejects every other scheme — ``javascript:``,
    ``data:``, ``vbscript:``, scheme-relative ``//host`` — because the value is
    rendered as a link ``href`` in the SPA and React does NOT sanitize hrefs, so a
    stored ``javascript:`` URL would execute in the browser of every user who views
    that test case. Shared by every write path (the direct test-case API AND the
    methodology-file import) so the guard cannot hold on one route and silently not
    on another — the exact split this fixes.
    """
    if value is not None and not value.startswith(("http://", "https://")):
        raise ValueError(
            f"reference_url must be an absolute http(s):// URL (got {value!r}); "
            "omit it if there is no reference"
        )
    return value


class TestCaseBase(BaseModel):
    external_id: str | None = Field(default=None, max_length=64)
    category: str = Field(..., min_length=1, max_length=255)
    # Explicit methodological ordering (see TestCase model).
    category_order: int = Field(default=0, ge=0, le=2_147_483_647)
    order_index: int = Field(default=0, ge=0, le=2_147_483_647)
    name: str = Field(..., min_length=1, max_length=512)
    description: str | None = None
    reference_url: str | None = Field(default=None, max_length=1024)
    base_priority: Priority = Priority.MEDIUM
    compliance_mappings: dict[str, list[str]] = Field(default_factory=dict)

    # Applies to create + read (TestCaseRead extends this). Every stored value is
    # already http(s) — this keeps a hostile scheme from ever being written, and a
    # corrupt row from ever being served as a live href.
    _check_reference_url = field_validator("reference_url")(validate_optional_http_url)


class TestCaseCreate(TestCaseBase):
    methodology_id: uuid.UUID
    # IDs of test cases this one can chain into.
    chained_test_case_ids: list[uuid.UUID] = Field(default_factory=list)


class TestCaseUpdate(BaseModel):
    category: str | None = Field(default=None, min_length=1, max_length=255)
    name: str | None = Field(default=None, min_length=1, max_length=512)
    description: str | None = None
    reference_url: str | None = Field(default=None, max_length=1024)
    base_priority: Priority | None = None
    compliance_mappings: dict[str, list[str]] | None = None
    chained_test_case_ids: list[uuid.UUID] | None = None

    # Same scheme guard as create/import — this schema does NOT inherit TestCaseBase,
    # so the validator is applied explicitly rather than picked up by inheritance.
    _check_reference_url = field_validator("reference_url")(validate_optional_http_url)

    @model_validator(mode="after")
    def _no_null_required(self) -> "TestCaseUpdate":
        # An empty list clears the chains. null is not a way to say that.
        reject_explicit_nulls(
            self,
            ("category", "name", "base_priority", "compliance_mappings", "chained_test_case_ids"),
        )
        return self


class TestCaseRef(BaseModel):
    """Lightweight reference used when embedding chained test cases."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    external_id: str | None = None
    category: str
    name: str
    base_priority: Priority
    # WHY this specific edge exists (source -> this case), authored in the
    # methodology file. A property of the EDGE, not of this test case: the same
    # case reached from a different source carries a different rationale. Read-only
    # — it is authored in the file, never set through the API. NULL when the edge
    # was wired ad hoc through the API.
    rationale: str | None = None


class TestCaseRead(TestCaseBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    methodology_id: uuid.UUID
    chained_test_cases: list[TestCaseRef] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="before")
    @classmethod
    def _carry_edge_rationale(cls, obj: object) -> object:
        """Fold each chain edge's rationale into the ref for its target.

        ``chained_test_cases`` is a ``secondary=`` relationship, so it yields bare
        target TestCase objects with no edge columns. The rationale cannot simply
        be hung off those objects either: a target reachable from two sources is
        the SAME identity-mapped instance, so writing per-edge data onto it would
        have one edge's rationale overwrite the other's. Reading it from the edge
        rows (``chain_edges``) keeps each edge's reasoning with that edge.

        Only applies to ORM input with ``chain_edges`` eager-loaded; dict input
        and un-loaded relationships pass straight through.
        """
        edges = getattr(obj, "chain_edges", None)
        if edges is None:
            return obj
        rationale_by_target = {e.chained_test_case_id: e.rationale for e in edges}
        data = {name: getattr(obj, name) for name in cls.model_fields}
        data["chained_test_cases"] = [
            TestCaseRef.model_validate(target).model_copy(
                update={"rationale": rationale_by_target.get(target.id)}
            )
            for target in obj.chained_test_cases
        ]
        return data
