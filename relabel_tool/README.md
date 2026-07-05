# DROID Robometer Relabel Tool

Local Web relabeler for the DROID data folder. It treats each MP4 camera view as its own Robometer trajectory, so one physical trajectory with three cameras becomes three exportable rows.

The project-level documentation is in [../README.md](../README.md). Dataset adapter notes are in [../docs/DATASET_ADAPTER.md](../docs/DATASET_ADAPTER.md), and output schemas are in [../docs/OUTPUTS.md](../docs/OUTPUTS.md).

## Run

From `C:\Users\czhang30\Desktop\lab\data\droid`:

```powershell
uv run python -m relabel_tool.app --root .
```

Then open:

```text
http://127.0.0.1:8787
```

## Outputs

The raw data under `data/` is never modified. Saved labels and exports are written to:

- `annotations/robometer_labels.jsonl`
- `annotations/export_registry.jsonl`
- `annotations/robometer_manifest.jsonl`
- `annotations/dataset_config.json`
- `annotations/dataset_success_cutoff.txt`
- `annotations/browser_mp4_cache/` for browser-playable H.264 preview videos

To build a clean upload package containing only reviewed, non-drop, exportable labels and their MP4 files:

```powershell
uv run --with fastapi --with h5py python -m relabel_tool.package_upload
```

This recreates `upload_this/` with:

- `upload_this/annotations/robometer_manifest.jsonl`
- `upload_this/annotations/dataset_success_cutoff.txt`
- `upload_this/data/.../*.mp4` files referenced by the manifest

Default dataset config:

```text
droid_chaoxiang,0.95
```

## Labeling Notes

- Robometer export uses one `task` string per row.
- Export is registry-based: the stable key is `frames + task`. Re-exporting the same video with the same task overwrites that registry row; exporting the same video with a different task keeps both rows in the manifest.
- Saved task shortcuts are multi-select task choices. Selecting several shortcuts exports one independent manifest row per selected task for the current camera/video.
- `Auto-fail other shortcut tasks on success` is enabled by default. When enabled, exporting a row as `successful` also exports any other saved task shortcuts for the same camera/video as `failure` with `partial_success=0.0`.
- Browser preview videos are H.264 cache files; exported `frames` still point to the original MP4 files.
- `upload_this/` is generated from current saved labels, not from the full historical export registry. It includes only rows with `reviewed=true`, `drop=false`, valid required fields, and copied MP4 files referenced by the generated manifest.
- Task variants are kept in the schema for future advanced use, but the default UI hides them and default export ignores them.
- Dropping a camera/video removes every registry task for that `frames` path on the next export.
- Deleting an exported task removes one camera by default. With Same trajectory mode enabled, it removes the same task from all camera rows in that physical trajectory.
- `Required information check` is enabled by default and can be changed per row or selected rows. When it is enabled, missing required fields save the row but block export with `not enough information`.
- The right panel shows current and exported-registry tasks already associated with the selected video.
- The task shortcut bar stores shortcuts in `annotations/dataset_config.json` and shows all saved shortcuts vertically.
- `Auto group by task` fills `preference_group_id` as `task:<task text>` for the current row or batch task. Leave it off for manual preference groups.
- Same trajectory mode applies shared labels to all camera rows from the same physical trajectory. Each camera keeps its own `frames` path and remains a separate export row.
- Clicking a row only opens it for editing. Permanent selection and green highlighting happen only through checkboxes or explicit select buttons.
