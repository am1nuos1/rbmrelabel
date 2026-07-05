# Dataset Adapter Guide

This tool is intentionally small: the UI and export logic are generic, while dataset-specific behavior is concentrated in a few scanner methods in `relabel_tool/app.py`.

## Current DROID Assumptions

The bundled adapter expects this layout:

```text
ROOT/
  data/
    success|failure/
      YYYY-MM-DD/
        TRAJECTORY_DIR/
          trajectory.h5
          recordings/
            MP4/
              32640896.mp4
              13263313.mp4
              23804457.mp4
```

Scanner behavior:

- Discovers trajectories with `data/**/trajectory.h5`.
- Treats each MP4 camera file as a separate Robometer row.
- Uses a stable row id from `trajectory_dir + camera`.
- Reads H5 attrs for initial task metadata.
- Keeps corrupt H5 or missing-video rows visible instead of crashing.

## Interface To Modify For Another Dataset

Modify these functions/methods in `relabel_tool/app.py`.

### `RelabelTool.data_root`

Controls where raw dataset files are searched.

Current behavior:

```python
return self.root / "data"
```

Change this if your dataset folder is not called `data`.

### `RelabelTool.scan_rows()`

This is the main dataset scanner. It must return:

```python
tuple[list[dict[str, Any]], dict[str, Any]]
```

Each returned row must eventually pass through `finalize_row()`.

Change this when:

- your trajectory marker is not `trajectory.h5`
- one folder should produce a different number of label rows
- task/quality defaults come from another metadata file
- you need image sequences, encoded frame paths, or external media references instead of MP4

### `RelabelTool.video_entries(trajectory_dir)`

Returns the video files for one physical trajectory.

Required entry schema:

```python
{
    "camera": "32640896",
    "path": "data/.../recordings/MP4/32640896.mp4",
    "filename": "32640896.mp4",
    "bytes": 12345678,
}
```

`path` must be relative to `root`, because it is stored in the Robometer manifest as `frames`.

### `infer_task(attrs)`

Extracts the initial task string from metadata.

Current priority:

1. `new_tasks`
2. `fixed_tasks`
3. `current_task`

Change this if your task is stored in JSON, CSV, folder names, filenames, or another H5 field.

### `RelabelTool.default_annotation(...)`

Controls default saved label values, including:

- `task`
- `selected_tasks`
- `quality_label`
- `partial_success`
- `data_source`
- `is_robot`
- `drop`
- `required_info_check`

For a new dataset, usually change `data_source` through `DEFAULT_CONFIG` or `annotations/dataset_config.json`, not by hardcoding every row.

### `RelabelTool.base_row(...)`

Controls non-label metadata shown in the UI:

- `trajectory_dir`
- `trajectory_h5`
- `videos`
- `source_folder_label`
- metadata read errors

You can add metadata fields here if they help annotators, but keep the required label fields in `default_annotation()`.

### `RelabelTool.validate_row(row)`

Validates whether a row can enter the Robometer manifest.

Current export requirements:

- nonempty `task` or `selected_tasks`
- valid `quality_label`
- `partial_success` in `[0, 1]`
- nonempty `data_source`
- boolean `is_robot`
- existing `frames` path
- `drop = false`

Change this if your Robometer conversion accepts remote paths, image folders, or non-MP4 assets.

### `manifest_payloads(row, config)`

Expands one saved label into Robometer manifest rows.

Current behavior:

- if `selected_tasks` has multiple values, emit one manifest row per task
- otherwise emit the single `task`
- optional auto-fail behavior can emit other saved shortcuts as `failure`

Change this if your training pipeline needs one row per physical trajectory instead of one row per camera, or if you need extra manifest fields.

### `relabel_tool/package_upload.py`

This creates `upload_this/`.

Current behavior:

- recomputes the manifest from current labels
- includes only `reviewed=true`, `drop=false`, `exportable=true`
- copies MP4 files referenced by `frames`
- writes `annotations/robometer_manifest.jsonl`
- writes `annotations/dataset_success_cutoff.txt`

Change this if your upload package needs H5 files, image folders, calibration files, or a different server layout.

## Required Row Contract

The UI expects every row to contain these label fields:

```python
{
    "id": str,
    "physical_id": str,
    "camera": str,
    "task": str,
    "selected_tasks": list[str],
    "quality_label": "successful" | "suboptimal" | "failure",
    "partial_success": float,
    "frames": str,
    "data_source": str,
    "is_robot": bool,
    "preference_group_id": str | None,
    "preference_rank": int | None,
    "notes": str,
    "primary_camera": str,
    "reviewed": bool,
    "drop": bool,
    "required_info_check": bool,
}
```

Recommended metadata fields:

```python
{
    "trajectory_dir": str,
    "trajectory_h5": str,
    "videos": list[dict],
    "source_folder_label": str,
    "h5_success": str | None,
    "h5_failure": str | None,
    "h5_read_error": str | None,
    "is_placeholder": bool,
}
```

`physical_id` groups camera rows from the same physical trajectory. Same trajectory mode uses this id for batch operations.

## Minimal Porting Checklist

1. Set `DEFAULT_CONFIG["data_source"]` and `success_cutoff`.
2. Update `data_root` if the raw dataset folder is not `data`.
3. Update `scan_rows()` to discover your trajectories.
4. Update `video_entries()` or equivalent media discovery.
5. Update task inference.
6. Run the app and confirm rows appear.
7. Label a few rows, run `package_upload`, and inspect `upload_this/annotations/robometer_manifest.jsonl`.
8. Add or update scanner tests for expected row counts and missing/corrupt media behavior.
