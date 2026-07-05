from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

from relabel_tool.app import (
    RelabelTool,
    atomic_write_text,
    export_registry_key,
    manifest_payloads,
    normalize_task_key,
    workspace_root,
)


def safe_output_dir(root: Path, output_dir: Path) -> Path:
    root = root.resolve()
    output_dir = output_dir.resolve()
    if output_dir == root or root not in output_dir.parents:
        raise ValueError(f"Output directory must be inside the workspace: {root}")
    protected = {root / "data", root / "annotations", root / "relabel_tool"}
    if output_dir in {path.resolve() for path in protected}:
        raise ValueError(f"Refusing to use protected directory as output: {output_dir}")
    return output_dir


def clean_output_dir(root: Path, output_dir: Path) -> None:
    output_dir = safe_output_dir(root, output_dir)
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)


def copy_manifest_video(root: Path, output_dir: Path, frames: str) -> None:
    source = (root / frames).resolve()
    root = root.resolve()
    if root not in source.parents:
        raise ValueError(f"Frames path escapes workspace: {frames}")
    if not source.exists():
        raise FileNotFoundError(f"Frames file does not exist: {frames}")
    destination = output_dir / frames
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def build_upload_package(
    root: Path | None = None,
    annotations_dir: Path | None = None,
    output_dir: Path | None = None,
    clean: bool = True,
) -> dict[str, Any]:
    root = (root or workspace_root()).resolve()
    annotations_dir = (annotations_dir or root / "annotations").resolve()
    output_dir = safe_output_dir(root, output_dir or root / "upload_this")
    tool = RelabelTool(root=root, annotations_dir=annotations_dir)
    rows, stats = tool.scan_rows()
    config = tool.load_config()

    manifest_by_key: dict[str, dict[str, Any]] = {}
    selected_rows = []
    for row in rows:
        if not row.get("reviewed") or row.get("drop") or not row.get("exportable"):
            continue
        selected_rows.append(row)
        for payload in manifest_payloads(row, config):
            manifest_by_key[export_registry_key(payload)] = payload

    manifest_rows = sorted(
        manifest_by_key.values(),
        key=lambda item: (
            str(item.get("frames") or ""),
            normalize_task_key(item.get("task")),
            str(item.get("id") or ""),
        ),
    )
    frames = sorted({str(row.get("frames") or "") for row in manifest_rows if row.get("frames")})

    if clean:
        clean_output_dir(root, output_dir)
    else:
        output_dir.mkdir(parents=True, exist_ok=True)

    for frame in frames:
        copy_manifest_video(root, output_dir, frame)

    output_annotations = output_dir / "annotations"
    output_annotations.mkdir(parents=True, exist_ok=True)
    manifest_text = "\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in manifest_rows)
    atomic_write_text(output_annotations / "robometer_manifest.jsonl", manifest_text + ("\n" if manifest_text else ""))
    atomic_write_text(
        output_annotations / "dataset_success_cutoff.txt",
        f"{config['data_source']},{config['success_cutoff']}\n",
    )

    return {
        "output_dir": str(output_dir),
        "manifest": str(output_annotations / "robometer_manifest.jsonl"),
        "cutoff": str(output_annotations / "dataset_success_cutoff.txt"),
        "reviewed_rows": sum(1 for row in rows if row.get("reviewed")),
        "packaged_label_rows": len(selected_rows),
        "manifest_rows": len(manifest_rows),
        "copied_videos": len(frames),
        "skipped_unreviewed_rows": sum(1 for row in rows if not row.get("reviewed")),
        "skipped_drop_rows": sum(1 for row in rows if row.get("reviewed") and row.get("drop")),
        "skipped_invalid_reviewed_rows": sum(
            1 for row in rows if row.get("reviewed") and not row.get("drop") and not row.get("exportable")
        ),
        "source_camera_rows": stats["camera_rows"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Copy reviewed non-drop Robometer labels and MP4 files into upload_this/."
    )
    parser.add_argument("--root", type=Path, default=workspace_root(), help="Dataset workspace root.")
    parser.add_argument("--annotations-dir", type=Path, default=None, help="Annotation directory. Defaults to ROOT/annotations.")
    parser.add_argument("--output", type=Path, default=None, help="Output directory. Defaults to ROOT/upload_this.")
    parser.add_argument(
        "--keep-existing",
        action="store_true",
        help="Do not delete the output directory before copying. Default is to rebuild it.",
    )
    args = parser.parse_args()

    summary = build_upload_package(
        root=args.root,
        annotations_dir=args.annotations_dir,
        output_dir=args.output,
        clean=not args.keep_existing,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
