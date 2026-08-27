# Methodologies you can import

Each `.json` file in this folder is a complete, ready-to-load Capo methodology.
Download one and load it into your instance. No code, no rebuild.

| File | Methodology | Version | Test cases |
| --- | --- | --- | --- |
| [`owasp_wstg_v4.2.json`](owasp_wstg_v4.2.json) | OWASP Web Security Testing Guide | 4.2 | 97 (12 categories, 45 chain edges) |

## Load one

**In the app (root only)**, the usual way:

1. Download the `.json` file from this folder.
2. Sign in as **root**, then go to **Settings**, then **Import methodology**.
3. Choose the file, then **Import**.

**From the CLI**, if you prefer:

```bash
# dev
docker compose run --rm --entrypoint python api -m seeder methodologies/owasp_wstg_v4.2.json
# prod
docker compose -f docker-compose.prod.yml exec api python -m seeder /app/methodologies/owasp_wstg_v4.2.json
```

Both paths run the same validation and the same idempotent upsert, so importing in the
app and seeding from the CLI produce an identical catalogue. Running either with no
argument loads **every** file in this folder, which is what a fresh deploy does
automatically on first boot.

## Deleted a methodology? Re-import it

Methodologies are just files. There is no special "bundled" status and nothing to
restore from a backup. If a methodology is deleted from the catalogue, grab its file
here and import it again. That is the whole recovery path.

Re-importing is safe by design. A methodology is keyed by `(name, version)`, so a
re-import updates it in place rather than duplicating it, and test cases the database
has but the file lacks are retained, never deleted. If live engagements have already
bootstrapped from it, the app warns you and requires an explicit confirm before
proceeding.

> Note: a methodology that any engagement is using cannot be deleted in the first place.
> The delete is refused so coverage is never destroyed.

## Write your own

The file format is documented in **[../docs/methodology-format.md](../docs/methodology-format.md)**,
with every field, the validation rules, and a minimal complete example you can copy.
Author a `.json`, import it through Settings, and it behaves exactly like the one shipped
here.

Dropping your file in this folder is optional. It is only needed if you want it seeded
automatically on deploy, or kept alongside the others for re-import.

> **Trust note.** Methodology files are operator-controlled input and importing is
> root-only. Review any file you did not author before importing it.
