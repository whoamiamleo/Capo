"""Schemas for methodology seed-definition files.

These validate the structure and integrity of a methodology definition before it
is loaded, so a malformed or internally inconsistent file is rejected with a clear
error rather than producing a corrupt catalogue.

Reference format: each test case carries a direct, optional ``reference_url`` (a
plain absolute ``http(s)://`` URL). There is exactly ONE way to express a
reference — the old composition mechanism (``reference_base`` / ``reference_path``
/ ``page`` slug) has been removed. Unknown keys (including those removed fields)
are rejected (``extra="forbid"``) so the format stays unambiguous.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from models.enums import Priority
from schemas.test_case import validate_optional_http_url


class TestCaseSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1, max_length=64)
    # Explicit within-category sequence (do not infer from list/id order).
    order: int = Field(..., ge=1, le=2_147_483_647)
    name: str = Field(..., min_length=1, max_length=512)
    description: str | None = None
    base_priority: Priority = Priority.MEDIUM
    # Direct, optional reference. A plain absolute http(s) URL, authored per case
    # (or omitted). No composition, no slug pattern. Same scheme guard as the direct
    # test-case API — ONE rule, imported, so the import path and the API path cannot
    # diverge on what a reference_url may be.
    reference_url: str | None = Field(default=None, max_length=1024)

    _check_reference_url = field_validator("reference_url")(validate_optional_http_url)


class CategorySeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=255)
    # Explicit methodological position of this category.
    order: int = Field(..., ge=1, le=2_147_483_647)
    test_cases: list[TestCaseSeed] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_test_case_order(self) -> "CategorySeed":
        orders = [tc.order for tc in self.test_cases]
        if len(orders) != len(set(orders)):
            raise ValueError(f"Duplicate test case order in category {self.key}")
        return self


class ChainTargetSeed(BaseModel):
    """One directed chain edge's target, with the rationale for THAT edge.

    The rationale is per-edge and required: it must say why THIS target follows
    from THIS source. It deliberately cannot be hoisted to the entry to cover
    several targets at once — a rationale broad enough to fit every target of a
    source is, by construction, too generic to help the tester judge any of them.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1, max_length=64)
    rationale: str = Field(..., min_length=1)


class ChainSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_id: str = Field(..., alias="from", min_length=1)
    to: list[ChainTargetSeed] = Field(..., min_length=1)


class MethodologySeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    version: str = Field(..., min_length=1, max_length=50)
    description: str | None = None
    categories: list[CategorySeed] = Field(..., min_length=1)
    chains: list[ChainSeed] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_integrity(self) -> "MethodologySeed":
        category_orders = [c.order for c in self.categories]
        if len(category_orders) != len(set(category_orders)):
            raise ValueError("Duplicate category order values")

        ids: set[str] = set()
        for category in self.categories:
            for tc in category.test_cases:
                if tc.id in ids:
                    raise ValueError(f"Duplicate test case id: {tc.id}")
                ids.add(tc.id)

        # Every edge must reference real cases, never link a case to itself, and
        # never repeat — a typo'd or duplicated edge is rejected loudly here rather
        # than becoming a silent dangling or redundant edge at seed time. This is
        # the integrity gate protecting community-contributed chains.
        seen_edges: set[tuple[str, str]] = set()
        for chain in self.chains:
            if chain.from_id not in ids:
                raise ValueError(f"Chain 'from' references unknown id: {chain.from_id}")
            for target in chain.to:
                if target.id not in ids:
                    raise ValueError(f"Chain 'to' references unknown id: {target.id}")
                if target.id == chain.from_id:
                    raise ValueError(
                        f"Chain cannot link a test case to itself: {target.id}"
                    )
                edge = (chain.from_id, target.id)
                if edge in seen_edges:
                    raise ValueError(
                        f"Duplicate chain edge: {chain.from_id} -> {target.id}"
                    )
                seen_edges.add(edge)
        return self

    def all_test_case_ids(self) -> set[str]:
        return {tc.id for cat in self.categories for tc in cat.test_cases}
