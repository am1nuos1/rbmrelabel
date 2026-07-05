# Robometer Relabel Tool

Local Web relabeler for building Robometer fine-tuning manifests from robot trajectory videos. The current adapter is implemented for the local DROID-style folder layout, where each physical trajectory can contain several MP4 camera views. Each camera view is treated as one independent Robometer training row.

Raw dataset files are never modified. Labels, exports, and upload packages are written to separate generated folders.

## Features

- FastAPI + vanilla HTML/CSS/JS local Web UI.
- Multi-camera MP4 preview with synchronized playback.
- One camera view equals one Robometer trajectory row.
- Multi-task labels per video through selected task shortcuts.
- Drop flag for videos that should not be uploaded or trained.
- Required information validation before export.
- Robometer-ready manifest and dataset cutoff generation.
- Clean `upload_this/` package that contains only reviewed, non-drop, exportable rows and referenced MP4 files.

## Quick Start

Install and run with `uv` from the project root:

```powershell
uv run python -m relabel_tool.app --root .
```

Then open:

```text
http://127.0.0.1:8787
```

For the current DROID workspace, the dataset root is this folder and raw videos are expected under:

```text
data/
```

You can also run the installed script entrypoint:

```powershell
uv run robometer-relabel --root .
```

## Build Upload Package

After labeling is complete, create a clean upload directory:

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

Upload `upload_this/` to the Robometer fine-tuning server. Do not upload `annotations/robometer_labels.jsonl` as the training manifest; that file is the local working label store and includes dropped or non-export rows.

## Output Summary

Generated local working files:

- `annotations/robometer_labels.jsonl`: saved labels for every scanned row, including drop and invalid rows.
- `annotations/export_registry.jsonl`: Web export registry keyed by `frames + task`.
- `annotations/robometer_manifest.jsonl`: manifest generated from the Web export registry.
- `annotations/dataset_config.json`: local config such as `data_source`, `success_cutoff`, task shortcuts, and toggles.
- `annotations/dataset_success_cutoff.txt`: dataset-level success cutoff.
- `annotations/browser_mp4_cache/`: H.264 browser preview cache.

Generated upload package:

- `upload_this/annotations/robometer_manifest.jsonl`: Robometer training manifest.
- `upload_this/annotations/dataset_success_cutoff.txt`: cutoff file, for example `droid_chaoxiang,0.95`.
- `upload_this/data/.../*.mp4`: copied videos referenced by the manifest.

See [docs/OUTPUTS.md](docs/OUTPUTS.md) for full field definitions and examples.

## Label Rules

Required Robometer fields:

- `task`
- `quality_label`: `successful`, `suboptimal`, or `failure`
- `partial_success`: `0.0` to `1.0`
- `frames`
- `data_source`
- `is_robot`

Quality and completion are canonicalized:

- `partial_success = 1.0` means `quality_label = successful`
- `partial_success = 0.0` means `quality_label = failure`
- `0.0 < partial_success < 1.0` means `quality_label = suboptimal`

Optional preference fields:

- `preference_group_id`
- `preference_rank`

Preference fields are optional. Use them only when you have comparable trajectories within the same preference group.

## Adapting Another Dataset

The current adapter assumes:

- trajectories are discovered by `data/**/trajectory.h5`
- MP4 files live in `recordings/MP4/*.mp4`
- task metadata can be inferred from H5 attrs such as `new_tasks`, `fixed_tasks`, and `current_task`

For another dataset, modify the scanner/adapter methods in [relabel_tool/app.py](relabel_tool/app.py):

- `RelabelTool.data_root`: where raw dataset files live.
- `RelabelTool.scan_rows()`: how annotation rows are discovered.
- `RelabelTool.video_entries()`: how video files are found for a trajectory.
- `infer_task()`: how initial task text is read.
- `RelabelTool.default_annotation()`: default label values.
- `RelabelTool.base_row()`: metadata shown in the UI.
- `RelabelTool.validate_row()`: validation rules if your media paths or required fields differ.
- `manifest_payloads()`: how one saved label expands into one or more Robometer manifest rows.
- `relabel_tool/package_upload.py`: only if your upload package needs non-MP4 assets or a different folder layout.

See [docs/DATASET_ADAPTER.md](docs/DATASET_ADAPTER.md) for the expected row contract and the minimum changes needed for a new dataset.

## Tests

Run:

```powershell
uv run --group dev pytest relabel_tool/test_relabel_tool.py
```

The tests cover scanner behavior, save/reload persistence, drop behavior, multi-task export, registry deletion, upload packaging, and quality/partial canonicalization.

## Release Checklist

Include these files/directories when publishing the project:

- `README.md`
- `pyproject.toml`
- `uv.lock`
- `relabel_tool/`
- `docs/`

Do not publish local data or generated artifacts:

- `data/`
- `data_backup/`
- `annotations/`
- `upload_this/`
- `.venv/`
- `*.log`

These are ignored by `.gitignore`.
