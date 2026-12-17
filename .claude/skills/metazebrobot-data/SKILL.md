---
name: metazebrobot-data
description: Read-only access to the lab's MetaZebrobot data (dishes, larvae, care checks, transfers, recordings' usage links, crosses, cached PyRAT crossings and tanks) from an agent on the MetaZebrobot workstation. Use when asked to look up, count, list, report on or cross-check fish, dishes, crosses or tanks, e.g. "which of my tanks are old", "what's in dish 19668_20", "which fish did this recording use". Never writes.
---

# MetaZebrobot data (read-only)

MetaZebrobot is the lab's record of embryo/larva dishes, individually
tracked fish, care, screening and the PyRAT crosses they came from. One
service on the MetaZebrobot workstation owns the database. This skill lets
an agent on that workstation **read** it. Changing anything is the
operator's job, done in the operator's own session.

## Rules (all of them, every time)

1. **Read only.**
   - HTTP: send `GET` only. Never send `POST`, `PUT`, `PATCH` or `DELETE`, even when a route looks harmless or the docs describe it.
   - SQL: open the database read-only (see below) and run `SELECT` only.
   - If the user wants something changed (a count, a dish, a care check, a fish move), stop. Tell them what you would change and that the MetaZebrobot operator makes changes. Don't try another route to it.
2. **Never expose the service or the data.**
   - Don't bind, proxy, tunnel or port-forward the API.
   - Don't copy the database off the workstation.
   - Don't paste query results into external services (web search, issue trackers, chat tools) unless the user asks for that specific transfer.
   - Records hold real people's names and PyRAT IDs.
3. **PyRAT is read-only too.**
   - Use your own user's PyRAT tokens. Never read another person's keyring, token files or credentials helpers.
   - Prefer the cached tables and the API (below) to live PyRAT calls.
4. **The repo is public.** If you write code or docs from this, use fake people (e.g. Ada Lovelace, `lovelacea`) in tests and examples. Keep real names, usernames, user IDs and hostnames out of commits.
5. **Report what you read, not what you infer.** Say which route or table a number came from, and flag the gotchas below when they apply.

## How to reach the data

### 1. The HTTP API (preferred)

The base URL is `http://127.0.0.1:8000`. It is reachable from any account on the workstation and from nowhere else.

| Need | GET |
|---|---|
| Is it up, which build | `/health`, `/version` |
| Every route and schema | `/openapi.json` (live); the stable consumer subset is `docs/api/consumer_openapi.json` |
| Dishes | `/dishes?status=active&cross_id=…&limit=&offset=` |
| One dish | `/dishes/{dish_id}`, `/dishes/by-uuid/{dish_uuid}` |
| Fish in a dish | `/dishes/{dish_id}/fish?include_ended=true` |
| One fish and its story | `/fish/{fish_id}`, `/fish/{fish_id}/history`, `/fish/{fish_id}/timeline` |
| Housing units | `/dishes/{dish_id}/units`, `/units/{unit_id}`, `/units/{unit_id}/checks` |
| Which fish a recording used | `/usage-links?fish_id=…` or `?dish_id=…` or `?active_at=…`, `/usage-links/{recording_ref}` |
| Crosses (cached from PyRAT) | `/crosses?has_active_dishes=true`, `/crosses/{cross_id}`, `/crosses/{cross_id}/fish`, `/crosses/{cross_id}/lineage`, `/crosses/{cross_id}/provenance` |
| A tank's ancestry | `/tanks/{tank_id}/heritage?generations=N` |
| Transgene constructs | `/constructs`, `/constructs/{construct_key}` |

- JSON lists come as `{"items": [...]}`.
- Routes ending in `/` are HTML pages for people. Don't scrape them; use the JSON route or SQL.
- A cross lookup can fill the local PyRAT cache. That's expected and harmless.

### 2. SQL, only for what the API doesn't serve

There is no JSON route for care checks, transfers, count events or the
PyRAT tank and crossing cache, so read those with SQL.

```bash
sqlite3 "file:/nvme1/zebrobot.db?mode=ro" "SELECT …;"
```

- Always use `mode=ro`, keep queries short, and don't hold a transaction open. The service writes in WAL mode.
- If another account can't open the file read-only, use the API, or ask the operator for a read-only snapshot. Don't change file permissions.
- Look up column names with `PRAGMA table_info(<table>)` before writing a query. Don't guess them.

| Table | What it holds |
|---|---|
| `dishes` | One row per dish. `dish_id` is `<cross>_<n>`, plus `dish_uuid`, `status` (active/inactive), `dof`, `species`, `genotype`, `responsible`, `fish_count` (start) vs `current_fish_count` (now), `termination_date/_reason`. |
| `fish_subjects` | Individually tracked fish. `fish_id` is a UUID. Also `dish_id` (where it is now), `origin_dish_id`, `current_unit_id`, `status` (alive/dead/…), `ended_at`, `end_reason`. |
| `quality_checks` | Dish care: `check_time`, `fed`, `feed_type`, `water_changed`, `vol_water_changed`, `num_dead`. |
| `dish_transfer_events` | Fish moved between dishes: `source_dish_id`, `destination_dish_id`, `count`, `event_datetime`. |
| `dish_count_events` | Count corrections, with a reason. |
| `usage_links`, `usage_link_members`, `usage_link_corrections` | Which fish and dish a recording used. |
| `screening_steps`, `screening_step_allocations` | Screening results per dish. |
| `crosses` | PyRAT crossings cache. The `data` JSON has `status`, `date_of_set_up`, `date_of_raise`, `responsible_id`, `strain_name`, `tanks`. |
| `cross_parents`, `cross_children` | The tanks a crossing requested as parents, and the tanks it produced (`date_of_birth`, `generation`). |
| `strains`, `strain_names`, `strain_ancestry`, `tank_origins` | Strain names and tank heritage. |
| `users` | Lab users synced from PyRAT. |

### 3. Live PyRAT, only when the cache is too old or lacks the field

Use `metazebrobot.utils.pyrat_api_client.PyratApiClient`. It is
GET-only, paged and paced. Its methods are `tanks(keys, **filters)`,
`tank_history`, `crossings_recorded`, `crossings_by_ids`, `strains` and
`user`.

- It reads the PyRAT tokens of whoever runs it, from the keyring.
- Run it with the repo's Python: `.pixi/envs/default/bin/python`.
- Keep the request count low.

## Gotchas that change answers

- **Times.**
  - Dish dates such as `dof`, `termination_date` and `cross_setup_date` are `YYYYMMDD`.
  - Care `check_time` and transfer `event_datetime` are lab-local, `YYYYMMDDTHH:MM:SS`, US Eastern.
  - `created_at` and `updated_at` are UTC.
- **Counts.**
  - `fish_count` is the starting estimate and `current_fish_count` is now.
  - Registering a fish doesn't change a dish's count. Moving a fish does.
  - See `docs/fish_count_and_screening_accuracy.md`.
- **Care-check `created_at` and `id` aren't reliable yet.** A dish save rewrites them. Trust `check_time` and the values.
- **Cross parents are requested, not confirmed.** People often pick a different tank in PyRAT than the one used, especially for stock lines. Match by strain/line as well as by tank.
- **Not every cross is a PyRAT number.**
  - Hand-requested clutches can have a local cross ID such as `DCER-20261209`, with `crosses.cross_status = 'local'`.
  - Don't `int()` a cross ID.
- **Ended fish** keep their rows (`status` is not alive). Filter on `status = 'alive'` for "fish we have".
- **PyRAT tank counts:**
  - `alive_count = male + female + unknown`.
  - `age_level` (larva/juvenile/adult) is set by PyRAT.
  - Sexing is often stale.
  - See `docs/crossing_performance_caveats.md` and `docs/pyrat_cross_date_fields.md`.

## Where to read more

- `docs/README.md` is the index. Only trust docs marked checked against a recent commit.
- `docs/fish_tracking_api.md` covers fish and housing units.
- `docs/zebrobot_snapshot.md` and `docs/identity_and_provenance_contract.md` cover how recordings name dishes and fish.
- `docs/schema.sql` has the schema. `PRAGMA table_info` on the live database wins over it.
