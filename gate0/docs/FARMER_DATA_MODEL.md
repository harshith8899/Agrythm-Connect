# Farmer data model (ACK-104)

Agrythm Connect's own tables for farmers, farms, crop cycles, crop inputs, visits and advisories.

**Why Agrythm Connect has its own copy.** The Trust AI API is not available yet. With these tables Agrythm Connect can run now. When Trust
AI connects, a migration script maps Trust AI's Supabase tables onto these, and the farmer data reader (ACK-106) switches
its source. Nothing else in Agrythm Connect reads these tables directly.

**Where they live.** Code: `backend/weathercall/adapters/farm_data.py`. The same tables are created in SQLite (local work
and tests) and in the Agrythm Connect Supabase, in the `agrythm` schema with row level security on, like every other table
(see `SUPABASE.md`). The API creates any missing table when it starts, so nothing has to be run by hand.

**Safety rules built in.**
- A farmer is a **demo farmer unless marked real**: `is_demo` starts at 1. A real calling run never includes demo farmers;
  only the demo and test tools ask for them.
- Only consented, active farmers with a phone number are callable.
- Phone numbers are stored because a call needs them. They are never printed, logged or shown in summaries.
- No farmer data goes into git: local database files (`*.db`) are ignored.

**Conventions.** Times are India time as text (`YYYY-MM-DD HH:MM:SS`), dates as `YYYY-MM-DD`. Flags are integers, 1 for
yes and 0 for no. Rows point at each other by id (a farm's `farmer_id` and so on). These are not enforced as foreign keys,
so a record from Trust AI can arrive before its parent. Every table has `created_at` (when Agrythm Connect first stored the row)
and `updated_at` (when Agrythm Connect last changed it).

Tables that can come from Trust AI also have `source` and `source_id`:

| Column | Meaning |
|---|---|
| `source` | Where the row came from: `connect` (entered in Agrythm Connect or the demo tools) or `trust_ai` (copied from Trust AI). |
| `source_id` | The row's id in that source, so a later sync updates the same row instead of adding another. |

## How the tables fit together

```
farmers 1 ── n farms 1 ── n crop_cycles 1 ── n crop_inputs
   │                            │
   └──────── n visits ──────────┘
                │
                └── n advisories (one approved advisory per visit, with versions)
```

## `farmers`

One row per farmer.

| Column | Meaning |
|---|---|
| `farmer_id` | Agrythm Connect's id for the farmer (key). |
| `name` | Name, as the agent says it. |
| `phone` | Number to call. Sensitive: never shown in full, logged or put in git. |
| `language` | Call language: `hi`, `kn`, `te` or `en`. |
| `consent` | 1 if the farmer agreed to be called. 0 means never called. |
| `consent_on` | Date the consent was taken. |
| `active` | 1 if the farmer is in the programme now. 0 means never called. |
| `is_demo` | 1 for a made-up demo farmer (team test phones only), 0 for a real farmer. Starts at 1. |
| `state` | State, for example Karnataka. |
| `district` | District, for example Bidar. |
| `taluk` | Taluk (sub-district). |
| `village` | Village. |
| `agronomist` | Agronomist (SME) responsible for this farmer. |
| `fpo_operator` | FPO field operator who onboarded the farmer. |
| `source` | See above. |
| `source_id` | See above. |
| `created_at` | See above. |
| `updated_at` | See above. |

## `farms`

One row per plot a farmer works. GPS sets the weather for the farm.

| Column | Meaning |
|---|---|
| `farm_id` | Id of the plot (key). |
| `farmer_id` | The farmer who works it. |
| `survey_no` | Survey number on the government land record. |
| `hissa_no` | Hissa (sub-division) number on the land record. |
| `recorded_area_acres` | Area on the land record, in acres. |
| `area_acres` | Area of the plot, in acres. |
| `cultivated_acres` | Area under the current crop, in acres. |
| `land_type` | For example irrigated upland. |
| `soil_type` | For example red loam. |
| `irrigation_source` | For example borewell or canal. |
| `irrigation_method` | For example drip or flood. |
| `lat` | Latitude of the plot (decimal degrees). |
| `lon` | Longitude of the plot (decimal degrees). |
| `weather_station_id` | The farm's own weather station, if it has one; empty means the forecast for the GPS point is used. |
| `source` | See above. |
| `source_id` | See above. |
| `created_at` | See above. |
| `updated_at` | See above. |

## `crop_cycles`

One row per crop grown on a plot in a season. Calls always use the farmer's `active` cycle, never an old season.

| Column | Meaning |
|---|---|
| `cycle_id` | Id of the crop cycle (key). |
| `farm_id` | The plot it is grown on. |
| `farmer_id` | The farmer (copied for quick lookups). |
| `season` | For example Kharif 2026. |
| `crop` | For example Ginger. |
| `variety` | For example Mahima. |
| `establishment_method` | For example rhizome planting or transplanting. |
| `planned_planting_date` | Planned planting date. |
| `actual_planting_date` | Actual planting date. |
| `stage` | Current crop stage, for example rhizome development. |
| `seed_treatment` | Seed treatment done before planting, in plain words; empty if none. |
| `status` | `active` (the current crop) or `closed` (harvested or ended). |
| `source` | See above. |
| `source_id` | See above. |
| `created_at` | See above. |
| `updated_at` | See above. |

## `crop_inputs`

What has gone on the crop: basal inputs, sprays and irrigation events. One row each.

| Column | Meaning |
|---|---|
| `input_id` | Number given by the database (key). |
| `cycle_id` | The crop cycle it was used on. |
| `kind` | `basal`, `spray` or `irrigation`. |
| `product` | What was used, for example DAP or a fungicide. |
| `quantity` | How much, as a number. |
| `unit` | Unit of the quantity, for example kg/acre. |
| `target` | For a spray: the problem it was for, for example leaf spot. |
| `applied_on` | Date it was applied. |
| `note` | Anything else, in plain words. |
| `created_at` | See above. |
| `updated_at` | See above. |

## `visits`

One row per field visit by the agronomist or field operator. Marking a visit done starts the visit acknowledgement call.

| Column | Meaning |
|---|---|
| `visit_id` | Id of the visit (key). |
| `farmer_id` | The farmer visited. |
| `farm_id` | The plot visited. |
| `cycle_id` | The crop cycle the visit was about. |
| `visited_by` | Who visited. |
| `visited_on` | Date of the visit. |
| `observation` | What was seen, as recorded by the visitor. The call speaks only this, never adds to it. |
| `status` | `planned` or `done`. |
| `done_at` | When the visit was marked done. |
| `source` | See above. |
| `source_id` | See above. |
| `created_at` | See above. |
| `updated_at` | See above. |

## `advisories`

The advice for a farmer after a visit. The agent reads out only an `approved` advisory, word for word.

| Column | Meaning |
|---|---|
| `advisory_id` | Id of the advisory (key). |
| `farmer_id` | The farmer it is for. |
| `cycle_id` | The crop cycle it is for. |
| `visit_id` | The visit it follows. |
| `items` | The steps, as a JSON list; each step has `product`, `dose`, `method` and `timing`. |
| `notes` | Extra advice in plain words, for example clearing a drain. |
| `status` | `draft`, `approved` or `withdrawn`. Only `approved` is ever spoken. |
| `version` | Goes up by one each time the advisory changes; a call planned for an older version is cancelled. |
| `spoken` | Custom advisory only: the translation the agronomist approved, when the farmer speaks another language than the advice was typed in. |
| `one_way` | Custom advisory only: 1 when the text is the whole call, played once with nothing added or asked. |
| `follow_up` | Custom advisory only: 1 when Agrythm Connect calls again to ask whether it was done. A product advisory is always asked about. |
| `recommendation` | Product advisory only: 1 when it is told as what the agronomist recommends and has approved, in a shorter call. |
| `approved_by` | Who approved it (the agronomist). |
| `approved_on` | Date it was approved. |
| `source` | See above. |
| `source_id` | See above. |
| `created_at` | See above. |
| `updated_at` | See above. |

## Mapping from Trust AI (later)

Field names follow the mock Trust AI (`gate0/backend/trust_ai_demo/demo_data.json`), which mirrors what we expect from Trust AI. When
the real API contract is agreed (task A1), its field names are mapped here, in the migration script and in the reader,
not in the rest of Agrythm Connect.
