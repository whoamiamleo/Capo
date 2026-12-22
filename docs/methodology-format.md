# Methodology seed format

A methodology is a versioned catalogue of test cases, with optional chain edges between
them, authored as a single **JSON file**. This is the one format Capo loads. It is used
by the shipped OWASP WSTG methodology, by the CLI seeder
(`python -m seeder path/to/file.json`), and by the root-only in-app **Import
methodology** feature (Settings then Import methodology). All three run the same
validation and the same idempotent upsert, so a file that imports in the app seeds
identically from the CLI.

Write a file that satisfies this spec and it loads without you reading any code.

> **Looking for methodologies to import?** See **[`../methodologies/`](../methodologies/)**,
> the folder of ready-to-load files (download a file, then Settings then Import
> methodology). It is also where a deleted methodology is restored from. Just re-import
> its file. The seeder reads that folder in place, so those files are exactly what the
> instance ships and are a working reference for this spec.

## Shape

```jsonc
{
  "name": "OWASP Web Security Testing Guide",   // required, 1-255 chars
  "version": "4.2",                             // required, 1-50 chars
  "description": "...",                         // optional
  "categories": [                               // required, at least 1
    {
      "key": "INFO",                            // required, 1-32 chars, your short handle
      "name": "Information Gathering",          // required, 1-255 chars
      "order": 1,                               // required, >= 1, unique across categories
      "test_cases": [                           // required, at least 1
        {
          "id": "WSTG-INFO-01",                 // required, 1-64 chars, globally unique in the file
          "order": 1,                           // required, >= 1, unique within the category
          "name": "Conduct Search Engine Discovery",   // required, 1-512 chars
          "description": "...",                 // optional
          "base_priority": "low",               // optional, low | medium | high | critical (default medium)
          "reference_url": "https://owasp.org/..."     // optional, absolute http(s)
        }
      ]
    }
  ],
  "chains": [                                    // optional (default [])
    {
      "from": "WSTG-ATHZ-04",                   // the SOURCE test-case id in this file
      "to": [                                   // at least 1 target, each with its OWN rationale
        {
          "id": "WSTG-ATHZ-03",                 // the TARGET test-case id in this file
          "rationale": "Swap the identifier for an administrator's object."  // required
        }
      ]
    }
  ]
}
```

## Fields

**Top level.** `name` (required), `version` (required), `description` (optional),
`categories` (required, at least 1), `chains` (optional). A methodology is identified by
`(name, version)`. Re-loading the same pair updates it in place. A new `version` creates
a separate methodology alongside the old one, so in-flight engagements are untouched.

**Category.** `key`, `name`, and `order` are all required, plus `test_cases` (at least
1). `order` sets the methodological sequence of categories.

**Test case.** `id` (required, the stable external identifier the upsert matches on),
`order` (required, sequence within its category), `name` (required), `description`
(optional), `base_priority` (optional, default `medium`), `reference_url` (optional). A
`reference_url`, when present, is a plain absolute `http(s)://` URL authored directly.
There is no composition and no slug pattern. Omit it if there is no reference.

**Chain.** `from` is the source test-case id and `to` is a list of `{id, rationale}`
targets. Each entry becomes one **directed edge per target**, meaning "pwning *from*
unlocks trying *to*". Edges are directed, so `A` to `B` does not imply `B` to `A`.
Marking the **source** Pwned surfaces the targets as chain suggestions on the source's
card. Pwning a target surfaces nothing.

**`rationale` is per-edge and required.** It says why *this* target follows from *this*
source, and it is shown with the suggestion so the tester can judge the chain's
relevance at a glance. It cannot be hoisted to cover several targets at once. One
rationale broad enough to fit every target of a source is too generic to help judge any
of them. Two targets of the same source must each say their own specific thing. Write
"SQL injection commonly yields authentication bypass and exposure of secrets" for both
and you have described neither.

## Validation rules

A file is rejected, with a clear error, unless all hold:

- **Category `order` values are unique**, and **test-case `order` is unique within each
  category**.
- **Test-case `id` is globally unique** across the whole file.
- **Chain integrity.** Every `from` and every `to[].id` resolves to a real test case in
  the file, an edge may not link a case to itself, and there are no duplicate directed
  `(from, to)` edges (whether authored twice or repeated inside one `to` list).
- **Every chain edge carries a non-empty `rationale`.** A `to` entry is an object
  `{id, rationale}`. A bare id string, or an entry-level `rationale` covering the whole
  `to` list, is rejected.
- **`reference_url`, if present, is an absolute `http(s)://` URL** (at most 1024 chars).
  Omit it rather than supplying a relative or non-http value.
- **No unknown keys.** The format is closed, so any field not listed above is rejected.
  In particular the removed composition fields `reference_base` (top level),
  `reference_path` (category), and `page` (test case) are rejected, not ignored. Author
  `reference_url` directly instead.

## Load semantics (idempotent, version-aware)

- A methodology is upserted by `(name, version)`. Test cases are matched within it by
  `id` and upserted, so existing rows are updated in place and new ones inserted.
- Test cases present in the database but absent from the file are **retained, never
  deleted** (deleting them would cascade-delete coverage items on live engagements).
  They are reported as "retained".
- Chain edges for each source in the file are rebuilt from the file (idempotent
  replace).
- Re-loading an unchanged file is a no-op.

> In the app, re-importing a methodology that engagements have already bootstrapped from
> warns you and requires an explicit confirm before it proceeds. Existing coverage is
> retained, but test-case details may change.

## Minimal complete example

```json
{
  "name": "Acme Internal Web Methodology",
  "version": "1.0",
  "description": "Acme's baseline web-app checks.",
  "categories": [
    {
      "key": "RECON",
      "name": "Reconnaissance",
      "order": 1,
      "test_cases": [
        {
          "id": "ACME-RECON-01",
          "order": 1,
          "name": "Enumerate subdomains",
          "base_priority": "medium",
          "reference_url": "https://wiki.acme.example/methodology/recon/subdomains"
        },
        {
          "id": "ACME-RECON-02",
          "order": 2,
          "name": "Identify tech stack",
          "description": "Fingerprint frameworks and versions."
        }
      ]
    },
    {
      "key": "AUTHZ",
      "name": "Authorization",
      "order": 2,
      "test_cases": [
        {
          "id": "ACME-AUTHZ-01",
          "order": 1,
          "name": "Test for IDOR",
          "base_priority": "high"
        }
      ]
    }
  ],
  "chains": [
    {
      "from": "ACME-RECON-02",
      "to": [
        {
          "id": "ACME-AUTHZ-01",
          "rationale": "Knowing the ORM tells you how object ids are shaped, so you know what to tamper with."
        },
        {
          "id": "ACME-RECON-01",
          "rationale": "A fingerprinted stack names the default hostnames its tooling ships with, so feed them to the subdomain sweep."
        }
      ]
    }
  ]
}
```

> Note how the two targets of `ACME-RECON-02` say **different** things. That is the point
> of per-edge rationales. Each explains why *that* target is worth pursuing.

## Loading it

- **In the app (root only).** Settings then Import methodology, choose the `.json`, then
  Import.
- **From the CLI or on the host.** `docker compose run --rm --entrypoint python api -m seeder path/to/file.json`
  (dev), or `docker compose -f docker-compose.prod.yml exec api python -m seeder /path/to/file.json` (prod).
- **Shipped with the instance.** Drop the file in [`../methodologies/`](../methodologies/).
  A fresh install loads that folder on first boot, into its empty catalogue. On an
  existing instance, `make prod-seed` (or `make seed` in development) loads it. Boot
  never touches a catalogue that already has methodologies, so root's edits and
  deletions survive restarts. This is optional. Importing through Settings needs no
  repo change.
