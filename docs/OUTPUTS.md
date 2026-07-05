# Output Files And Schemas

The tool writes two classes of outputs:

- local working files under `annotations/`
- upload-ready files under `upload_this/`

Raw files under `data/` are never modified.

## Local Working Files

### `annotations/robometer_labels.jsonl`

Local saved label state for every scanned row.

Contains:

- reviewed rows
- unreviewed rows
- drop rows
- rows with missing video or incomplete information
- UI-only metadata such as notes, selected tasks, validation state, and source metadata

This is not the Robometer training manifest.

### `annotations/export_registry.jsonl`

Historical Web export registry.

Key logic:

```text
export_key = sha1(frames + normalized task)
```

Exporting the same video with the same task overwrites that task entry. Exporting the same video with a different task keeps both rows.

### `annotations/robometer_manifest.jsonl`

Manifest rebuilt from `export_registry.jsonl` when the Web `Export` button is pressed.

This file can contain historical rows from earlier export operations. For a clean upload of only current reviewed labels, use `upload_this/annotations/robometer_manifest.jsonl`.

### `annotations/dataset_config.json`

Local config:

```json
{
  "data_source": "droid_chaoxiang",
  "success_cutoff": 0.95,
  "is_robot": true,
  "task_shortcuts": [],
  "auto_fail_other_shortcuts_on_success": true
}
```

### `annotations/dataset_success_cutoff.txt`

Dataset-level cutoff:

```text
droid_chaoxiang,0.95
```

### `annotations/browser_mp4_cache/`

Browser-playable H.264 preview cache generated from source MP4 files. This is only for local playback and should not be uploaded for training.

## Upload Package

Run:

```powershell
uv run python -m relabel_tool.package_upload --root .
```

This recreates:

```text
upload_this/
  annotations/
    robometer_manifest.jsonl
    dataset_success_cutoff.txt
  data/
    ... copied MP4 files referenced by the manifest
```

`upload_this/` includes only rows where:

- `reviewed = true`
- `drop = false`
- row is exportable
- referenced `frames` file exists

## Robometer Manifest Schema

Each line in `robometer_manifest.jsonl` is one JSON object:

```json
{
  "id": "data_failure_2026-07-02_example_32640896__abc123",
  "task": "put the cube in the bowl",
  "data_source": "droid_chaoxiang",
  "frames": "data/failure/2026-07-02/example/recordings/MP4/32640896.mp4",
  "is_robot": true,
  "quality_label": "suboptimal",
  "partial_success": 0.5,
  "preference_group_id": "task:put the cube in the bowl",
  "preference_rank": null
}
```

Fields:

- `id`: stable row id.
- `task`: task text used for Robometer training.
- `data_source`: dataset name.
- `frames`: relative path to the copied MP4 in the upload package.
- `is_robot`: boolean, normally `true`.
- `quality_label`: `successful`, `suboptimal`, or `failure`.
- `partial_success`: completion score from `0.0` to `1.0`.
- `preference_group_id`: optional comparable group id.
- `preference_rank`: optional rank inside the preference group.

Quality canonicalization:

- `partial_success = 1.0` -> `quality_label = successful`
- `partial_success = 0.0` -> `quality_label = failure`
- `0.0 < partial_success < 1.0` -> `quality_label = suboptimal`

## Drop Behavior

`drop` is stored only in local label state. Drop rows are excluded from `upload_this/` and are not copied into the upload package.

## Multi-Task Behavior

If one video has several selected tasks, `package_upload` emits one manifest row per selected task. The same MP4 is copied once, but can be referenced by multiple manifest rows.
