"""The human-facing ``methodologies/`` folder: canonical, valid, importable.

``methodologies/*.json`` is the folder users browse, download and re-import via
Settings → Import methodology (the recovery path after an accidental delete). The
seeder reads those same files IN PLACE, so there is exactly one copy of each
methodology in the repo.

These tests defend that guarantee:
  * the seeder's discovery directory IS the published folder (not a private copy);
  * no second copy of a methodology definition exists anywhere else in the tree,
    so a fork that could silently drift cannot be reintroduced;
  * every published file passes seed validation — a file offered for download is
    always importable;
  * the published WSTG file imports through the real app endpoint to exactly the
    catalogue the seeder produces (1 methodology / 97 cases / 45 chain edges).
"""

from __future__ import annotations

import json

from config import settings
from schemas.seed import MethodologySeed
from seeder import METHODOLOGIES_DIR, load_seed

API = settings.API_PREFIX

WSTG_FILE = "owasp_wstg_v4.2.json"
WSTG_NAME = "OWASP Web Security Testing Guide"
WSTG_VERSION = "4.2"
WSTG_CASES = 97
WSTG_EDGES = 45

# Directories that never hold methodology definitions and are expensive to walk.
_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist", "coverage"}


def _json_files_outside_the_folder():
    """Every .json in the tree that is not part of the published folder."""
    root = METHODOLOGIES_DIR.parent  # /app in the image, <repo> in a checkout
    for path in root.rglob("*.json"):
        if METHODOLOGIES_DIR in path.parents:
            continue
        if _SKIP_DIRS.intersection(path.parts):
            continue
        yield path


# --- The folder is the single canonical source -----------------------------
def test_seeder_reads_the_published_human_facing_folder():
    """The seeder loads the same files users download — not a private duplicate."""
    assert METHODOLOGIES_DIR.is_dir(), METHODOLOGIES_DIR
    assert METHODOLOGIES_DIR.name == "methodologies"
    assert (METHODOLOGIES_DIR / WSTG_FILE).is_file()
    # The shipped image/checkout must actually offer something to bootstrap from.
    assert sorted(p.name for p in METHODOLOGIES_DIR.glob("*.json")) == [WSTG_FILE]


def test_no_second_copy_of_any_methodology_can_drift():
    """No methodology definition exists outside the published folder.

    This is the anti-drift guard: with one copy, the seeded catalogue and the
    downloadable file cannot diverge. If someone reintroduces a private fork (a
    resurrected ``backend/seeds/``, a stray copy), it parses as a MethodologySeed
    here and this test fails.
    """
    duplicates = []
    for path in _json_files_outside_the_folder():
        try:
            MethodologySeed.model_validate(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            continue  # not a methodology definition — unrelated JSON
        duplicates.append(str(path))
    assert not duplicates, (
        "methodology definitions found outside methodologies/ — they can drift from "
        f"the published file: {duplicates}"
    )

    # The pre-standardisation location specifically must stay gone.
    root = METHODOLOGIES_DIR.parent
    assert not (root / "seeds").is_dir()
    assert not (root / "backend" / "seeds").is_dir()


# --- Every published file is importable ------------------------------------
def test_every_published_file_passes_seed_validation():
    """A file offered for download must always import — no broken downloads."""
    files = sorted(METHODOLOGIES_DIR.glob("*.json"))
    assert files
    for path in files:
        seed_def = load_seed(path)  # raises ValidationError if malformed
        assert seed_def.name and seed_def.version and seed_def.categories


# --- The published WSTG file imports through the real app endpoint ---------
async def test_published_wstg_imports_via_app_import_endpoint(make_user):
    """The exact bytes a user downloads, uploaded through Settings → Import, yield
    the same catalogue the seeder builds — this is the recovery path after a delete.
    """
    root = await make_user(role="root")
    body = (METHODOLOGIES_DIR / WSTG_FILE).read_bytes()

    r = await root.client.post(
        f"{API}/methodologies/import",
        files={"file": (WSTG_FILE, body, "application/json")},
        data={"confirm": "true"},
    )
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["name"] == WSTG_NAME and result["version"] == WSTG_VERSION
    # inserted vs updated depends on whether another test seeded it first; the
    # resulting catalogue is what matters.
    assert result["cases"] == WSTG_CASES
    assert result["chains"] == WSTG_EDGES

    # Exactly one WSTG v4.2 in the catalogue (import is an upsert, never a dupe).
    listed = (await root.client.get(f"{API}/methodologies", params={"limit": 500})).json()
    matches = [
        m for m in listed if m["name"] == WSTG_NAME and m["version"] == WSTG_VERSION
    ]
    assert len(matches) == 1

    tcs = (
        await root.client.get(
            f"{API}/test-cases", params={"methodology_id": matches[0]["id"], "limit": 500}
        )
    ).json()
    assert len(tcs) == WSTG_CASES
    assert all(t["external_id"].startswith("WSTG-") for t in tcs)
