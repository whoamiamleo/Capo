"""Methodology seeder.

Loads versioned methodology definition files (``methodologies/*.json``) into the
Methodology / TestCase tables. Designed to live alongside the application so it
can be run as a management command:

    python -m seeder                # seed every file in methodologies/
    python -m seeder path/to/file.json

``methodologies/`` is the repository's human-facing methodology folder: the SAME
files a user downloads and re-imports through Settings → Import methodology. The
seeder reads them in place, so there is exactly ONE copy of each methodology in
the repo and the shipped catalogue cannot silently drift from the published file.

Update semantics (idempotent, version-aware):
  * A methodology is identified by ``(name, version)`` and upserted.
  * Test cases are matched within a methodology by ``external_id`` and upserted:
    existing ones are updated in place, new ones inserted.
  * Test cases present in the database but **absent** from the file are
    **retained, never deleted** — deleting them would cascade-delete coverage
    items on live engagements. They are reported as "retained".
  * Re-running the same file is a no-op (idempotent); editing it updates fields
    without duplicating rows. A new ``version`` produces a separate methodology
    with its own test case set, leaving in-flight engagements untouched.
"""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from database import AsyncSessionLocal
from models.methodology import Methodology
from models.test_case import TestCase, test_case_chains
from schemas.seed import MethodologySeed


def _resolve_methodologies_dir() -> Path:
    """Locate the repository's human-facing ``methodologies/`` folder.

    It sits beside the backend package in a source checkout (``<repo>/methodologies``)
    and is copied next to the app in the image (``/app/methodologies``), so try both.
    """
    here = Path(__file__).resolve().parent  # /app (image) | <repo>/backend (checkout)
    for candidate in (here / "methodologies", here.parent / "methodologies"):
        if candidate.is_dir():
            return candidate
    return here / "methodologies"


METHODOLOGIES_DIR = _resolve_methodologies_dir()


@dataclass
class SeedResult:
    methodology: str
    version: str
    inserted: int = 0
    updated: int = 0
    retained: list[str] = field(default_factory=list)
    chains: int = 0
    created: bool = False

    def __str__(self) -> str:
        retained = f", retained={len(self.retained)}" if self.retained else ""
        return (
            f"{self.methodology} v{self.version}: "
            f"inserted={self.inserted}, updated={self.updated}, "
            f"chains={self.chains}{retained}"
        )


def load_seed(path: str | Path) -> MethodologySeed:
    """Load and validate a methodology definition file."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return MethodologySeed.model_validate(raw)


async def _get_or_create_methodology(
    db: AsyncSession, seed: MethodologySeed
) -> Methodology:
    result = await db.execute(
        select(Methodology).where(
            Methodology.name == seed.name, Methodology.version == seed.version
        )
    )
    methodology = result.scalar_one_or_none()
    if methodology is None:
        methodology = Methodology(
            name=seed.name, version=seed.version, description=seed.description
        )
        db.add(methodology)
        await db.flush()
    elif methodology.description != seed.description:
        methodology.description = seed.description
    return methodology


# Arbitrary fixed key for the transaction-level advisory lock that serializes
# catalogue loads (in-app import, the boot seeder, make prod-seed).
_CATALOGUE_LOCK_KEY = 0x6361706F  # "capo"


async def lock_catalogue(db: AsyncSession) -> None:
    """Hold the catalogue-load lock until the transaction ends. Two loads of the
    same new methodology would otherwise both see it missing, both insert it,
    and one would fail on the unique (name, version) constraint. Re-entrant
    within one transaction."""
    await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _CATALOGUE_LOCK_KEY})


async def seed_methodology(db: AsyncSession, seed: MethodologySeed) -> SeedResult:
    """Upsert a methodology and its test cases idempotently. Caller commits."""
    await lock_catalogue(db)
    methodology = await _get_or_create_methodology(db, seed)
    result = SeedResult(methodology=seed.name, version=seed.version)

    existing = (
        await db.execute(
            select(TestCase).where(TestCase.methodology_id == methodology.id)
        )
    ).scalars().all()
    by_external = {tc.external_id: tc for tc in existing if tc.external_id}

    id_to_tc: dict[str, TestCase] = {}
    file_ids: set[str] = set()
    for category in seed.categories:
        for tcs in category.test_cases:
            file_ids.add(tcs.id)
            fields_ = {
                "category": category.name,
                "category_order": category.order,
                "order_index": tcs.order,
                "name": tcs.name,
                "description": tcs.description,
                # Direct per-case reference (absolute http(s) URL, or None).
                "reference_url": tcs.reference_url,
                "base_priority": tcs.base_priority,
            }
            tc = by_external.get(tcs.id)
            if tc is None:
                tc = TestCase(
                    methodology_id=methodology.id, external_id=tcs.id, **fields_
                )
                db.add(tc)
                result.inserted += 1
            else:
                for key, value in fields_.items():
                    setattr(tc, key, value)
                result.updated += 1
            id_to_tc[tcs.id] = tc
    await db.flush()  # assign ids to newly inserted test cases

    # Test cases in the DB but not in this file are retained (never deleted).
    result.retained = sorted(ext for ext in by_external if ext not in file_ids)

    # Rebuild chain edges for sources mentioned in the file (idempotent replace).
    # Keyed target -> rationale: each directed edge authors its own rationale, so
    # two targets of the same source keep their distinct reasons. Duplicate
    # (from, to) edges are rejected by seed validation, so each target maps to
    # exactly one rationale.
    targets_by_source: dict[str, dict[str, str]] = {}
    for chain in seed.chains:
        edges = targets_by_source.setdefault(chain.from_id, {})
        for target in chain.to:
            edges[target.id] = target.rationale

    # The chain graph is DECLARATIVE: the file is the source of truth for the edges
    # out of every case it defines. Clear them all up front rather than only for the
    # sources this file still mentions — otherwise an edge REMOVED from the file
    # lingers forever in an already-seeded database, because dropping a source's last
    # `to` entry also drops the source from the loop that would have cleared it.
    #
    # Unlike test cases (whose deletion cascades to coverage items, hence "retained,
    # never deleted"), removing an edge is safe: occurrences already materialised are
    # independent rows and are not touched — only future materialisation changes.
    await db.execute(
        delete(test_case_chains).where(
            test_case_chains.c.source_test_case_id.in_(
                [tc.id for tc in id_to_tc.values()]
            )
        )
    )

    for source_id, edges in targets_by_source.items():
        source = id_to_tc[source_id]
        rows = [
            {
                "source_test_case_id": source.id,
                "chained_test_case_id": id_to_tc[t].id,
                "rationale": edges[t],
            }
            for t in sorted(edges)
        ]
        if rows:
            await db.execute(test_case_chains.insert(), rows)
        result.chains += len(rows)

    return result


async def seed_from_files(db: AsyncSession, paths: list[Path]) -> list[SeedResult]:
    results = []
    for path in paths:
        seed = load_seed(path)
        await lock_catalogue(db)
        created = (
            await db.scalar(
                select(Methodology.id).where(
                    Methodology.name == seed.name, Methodology.version == seed.version
                )
            )
        ) is None
        result = await seed_methodology(db, seed)
        result.created = created
        await db.commit()
        results.append(result)
    return results


async def _catalogue_size(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(Methodology)) or 0


async def boot_seed(db: AsyncSession, paths: list[Path]) -> list[SeedResult] | None:
    """Load the bundled methodologies only into an EMPTY catalogue.

    Run on every boot. A fresh install gets a methodology to bootstrap from, and
    after that the catalogue belongs to root: their edits are never reverted and
    a methodology they delete is never brought back by a restart. Returns None
    when the catalogue already holds something. Loading or updating on purpose
    is ``make seed`` / ``make prod-seed``.
    """
    await lock_catalogue(db)
    if await _catalogue_size(db):
        await db.rollback()  # release the lock
        return None
    return await seed_from_files(db, paths)


async def _audit(results: list[SeedResult]) -> None:
    from models.audit import AuditEventType, AuditOutcome
    from services import audit

    for r in results:
        await audit.record(
            event_type=AuditEventType.CATALOGUE_CHANGED,
            outcome=AuditOutcome.SUCCESS,
            detail={
                "action": "import",
                "resource": "methodology",
                "name": r.methodology,
                "version": r.version,
                "result": "created" if r.created else "updated",
                "inserted": r.inserted,
                "updated": r.updated,
                "chains": r.chains,
                "via": "seeder",
            },
        )


def _discover(argv: list[str]) -> list[Path]:
    if argv:
        return [Path(p) for p in argv]
    return sorted(METHODOLOGIES_DIR.glob("*.json"))


async def _main(argv: list[str]) -> None:
    if_empty = "--if-empty" in argv
    paths = _discover([a for a in argv if a != "--if-empty"])
    if not paths:
        print(f"No methodology files found in {METHODOLOGIES_DIR}", file=sys.stderr)
        raise SystemExit(1)
    async with AsyncSessionLocal() as db:
        if if_empty:
            results = await boot_seed(db, paths)
            if results is None:
                print(
                    "The catalogue already holds methodologies, so boot seeding left it "
                    "as it is. Run `make prod-seed` to load or update the bundled files."
                )
                return
        else:
            results = await seed_from_files(db, paths)
    await _audit(results)
    for result in results:
        print(result)


if __name__ == "__main__":
    asyncio.run(_main(sys.argv[1:]))
