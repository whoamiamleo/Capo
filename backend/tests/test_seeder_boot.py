"""The boot seeder never overrides root's catalogue.

On boot the seeder loads the bundled methodologies only into an empty catalogue,
so a fresh install can bootstrap at once while root's later edits and deletions
survive every restart. ``make seed`` and ``make prod-seed`` still update the
catalogue from the files on request. Every load that changes the catalogue is
audited.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select, update

import seeder
from helpers import methodology_seed_payload
from models.audit import AuditLogEntry
from models.methodology import Methodology


async def test_boot_seed_leaves_an_existing_catalogue_alone(db_session, tmp_path):
    path = tmp_path / "m.json"
    name = f"Boot {uuid.uuid4().hex[:6]}"
    path.write_text(json.dumps(methodology_seed_payload(name)))
    await seeder.seed_from_files(db_session, [path])
    await db_session.execute(
        update(Methodology).where(Methodology.name == name).values(description="edited by root")
    )
    await db_session.commit()

    assert await seeder.boot_seed(db_session, [path]) is None
    await db_session.commit()
    desc = await db_session.scalar(select(Methodology.description).where(Methodology.name == name))
    assert desc == "edited by root"


async def test_boot_seed_fills_an_empty_catalogue(db_session, tmp_path, monkeypatch):
    path = tmp_path / "m.json"
    name = f"Fresh {uuid.uuid4().hex[:6]}"
    path.write_text(json.dumps(methodology_seed_payload(name)))

    async def empty(_db):
        return 0

    monkeypatch.setattr(seeder, "_catalogue_size", empty)
    results = await seeder.boot_seed(db_session, [path])
    assert results and results[0].methodology == name


async def test_seeding_is_audited(db_session, tmp_path):
    path = tmp_path / "m.json"
    name = f"Audited {uuid.uuid4().hex[:6]}"
    path.write_text(json.dumps(methodology_seed_payload(name)))
    await seeder._main([str(path)])

    rows = (
        await db_session.execute(
            select(AuditLogEntry).where(AuditLogEntry.event_type == "catalogue_changed")
        )
    ).scalars().all()
    mine = [r.detail for r in rows if r.detail.get("name") == name]
    assert mine and mine[0]["via"] == "seeder" and mine[0]["result"] == "created"
