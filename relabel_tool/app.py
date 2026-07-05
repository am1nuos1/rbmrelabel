from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import h5py
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


QUALITY_LABELS = {"successful", "suboptimal", "failure"}
NOT_ENOUGH_INFORMATION = "not enough information"
DEFAULT_CONFIG = {
    "data_source": "droid_chaoxiang",
    "success_cutoff": 0.95,
    "is_robot": True,
    "task_shortcuts": [],
    "auto_fail_other_shortcuts_on_success": True,
}
MANIFEST_FIELDS = [
    "id",
    "task",
    "data_source",
    "frames",
    "is_robot",
    "quality_label",
    "partial_success",
    "preference_group_id",
    "preference_rank",
]


def workspace_root() -> Path:
    return Path(os.environ.get("RELABEL_ROOT") or Path.cwd()).resolve()


def rel_path(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def slugify(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", value.strip())
    value = re.sub(r"_+", "_", value).strip("_")
    return value or "row"


def stable_id(*parts: str) -> str:
    raw = "::".join(parts)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    return f"{slugify(raw)[:110]}__{digest}"


def parse_list_attr(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = ast.literal_eval(value)
    except Exception:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item).strip() for item in parsed if str(item).strip()]


def normalize_attr_value(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if hasattr(value, "tolist"):
        value = value.tolist()
    return str(value)


def read_h5_attrs(path: Path) -> tuple[dict[str, str], str | None]:
    attrs: dict[str, str] = {}
    errors: list[str] = []
    try:
        with h5py.File(path, "r") as handle:
            for key in list(handle.attrs.keys()):
                try:
                    attrs[key] = normalize_attr_value(handle.attrs[key])
                except Exception as exc:  # corrupted attrs should not block the row
                    attrs[key] = ""
                    errors.append(f"{key}: {type(exc).__name__}: {exc}")
    except Exception as exc:
        return attrs, f"{type(exc).__name__}: {exc}"
    return attrs, "; ".join(errors) if errors else None


def infer_task(attrs: dict[str, str]) -> str:
    for key in ("new_tasks", "fixed_tasks"):
        values = parse_list_attr(attrs.get(key))
        if values:
            return values[0]
    return (attrs.get("current_task") or "").strip()


def infer_quality(folder_label: str, attrs: dict[str, str]) -> str:
    label = folder_label.lower()
    if label == "success":
        return "successful"
    if label == "failure":
        return "failure"
    if (attrs.get("success") or "").lower() == "true":
        return "successful"
    if (attrs.get("failure") or "").lower() == "true":
        return "failure"
    return "failure"


def to_bool(value: Any, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if value.lower() in {"true", "1", "yes"}:
            return True
        if value.lower() in {"false", "0", "no"}:
            return False
    return default


def to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


def to_optional_int(value: Any) -> int | None:
    if value in ("", None):
        return None
    try:
        return int(value)
    except Exception:
        return None


def normalize_task_variants(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    variants: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            continue
        task = str(item.get("task") or "").strip()
        quality_label = str(item.get("quality_label") or "failure").strip()
        if quality_label not in QUALITY_LABELS:
            quality_label = "failure"
        partial_success = min(1.0, max(0.0, to_float(item.get("partial_success"), 0.0)))
        variant_id = str(item.get("variant_id") or item.get("id") or f"variant_{index + 1}").strip()
        variants.append(
            {
                "variant_id": slugify(variant_id)[:80] or f"variant_{index + 1}",
                "variant_type": str(item.get("variant_type") or "negative").strip() or "negative",
                "task": task,
                "quality_label": quality_label,
                "partial_success": partial_success,
                "drop": to_bool(item.get("drop"), False),
                "notes": str(item.get("notes") or ""),
            }
        )
    return variants


def normalize_task_shortcuts(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    shortcuts: list[str] = []
    seen: set[str] = set()
    for item in value:
        task = str(item).strip()
        if not task or task in seen:
            continue
        shortcuts.append(task)
        seen.add(task)
        if len(shortcuts) >= 30:
            break
    return shortcuts


def normalize_selected_tasks(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    tasks: list[str] = []
    seen: set[str] = set()
    for item in value:
        task = str(item or "").strip()
        key = normalize_task_key(task)
        if not task or key in seen:
            continue
        tasks.append(task)
        seen.add(key)
        if len(tasks) >= 50:
            break
    return tasks


def quality_from_partial(partial_success: Any) -> str | None:
    partial = to_float(partial_success, -1.0)
    if partial < 0 or partial > 1:
        return None
    if partial == 1.0:
        return "successful"
    if partial == 0.0:
        return "failure"
    return "suboptimal"


def partial_for_quality(quality_label: Any, current_partial: Any = 0.5) -> float:
    if quality_label == "successful":
        return 1.0
    if quality_label == "failure":
        return 0.0
    current = to_float(current_partial, 0.5)
    if current <= 0.0 or current >= 1.0:
        return 0.5
    return current


def normalize_task_key(task: Any) -> str:
    return re.sub(r"\s+", " ", str(task or "").strip()).casefold()


def export_registry_key(payload: dict[str, Any]) -> str:
    frames = str(payload.get("frames") or "").strip()
    task = normalize_task_key(payload.get("task"))
    raw = f"{frames}\0{task}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def registry_entry_from_manifest(payload: dict[str, Any], source_row_id: str) -> dict[str, Any]:
    entry = {key: payload.get(key) for key in MANIFEST_FIELDS}
    entry["export_key"] = export_registry_key(payload)
    entry["source_row_id"] = source_row_id
    entry["updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    return entry


def manifest_payload_from_registry(entry: dict[str, Any]) -> dict[str, Any]:
    return {key: entry.get(key) for key in MANIFEST_FIELDS}


def registry_task_summary(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": entry.get("id"),
        "export_key": entry.get("export_key"),
        "task": entry.get("task"),
        "quality_label": entry.get("quality_label"),
        "partial_success": entry.get("partial_success"),
        "source_row_id": entry.get("source_row_id"),
        "updated_at": entry.get("updated_at"),
    }


@dataclass
class RelabelTool:
    root: Path
    annotations_dir: Path

    @property
    def data_root(self) -> Path:
        return self.root / "data"

    @property
    def labels_path(self) -> Path:
        return self.annotations_dir / "robometer_labels.jsonl"

    @property
    def config_path(self) -> Path:
        return self.annotations_dir / "dataset_config.json"

    @property
    def manifest_path(self) -> Path:
        return self.annotations_dir / "robometer_manifest.jsonl"

    @property
    def registry_path(self) -> Path:
        return self.annotations_dir / "export_registry.jsonl"

    @property
    def cutoff_path(self) -> Path:
        return self.annotations_dir / "dataset_success_cutoff.txt"

    @property
    def browser_cache_dir(self) -> Path:
        return self.annotations_dir / "browser_mp4_cache"

    def load_config(self) -> dict[str, Any]:
        if not self.config_path.exists():
            return dict(DEFAULT_CONFIG)
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            return dict(DEFAULT_CONFIG)
        config = dict(DEFAULT_CONFIG)
        config.update({k: v for k, v in data.items() if k in DEFAULT_CONFIG})
        config["success_cutoff"] = to_float(config.get("success_cutoff"), DEFAULT_CONFIG["success_cutoff"])
        config["is_robot"] = to_bool(config.get("is_robot"), DEFAULT_CONFIG["is_robot"])
        config["task_shortcuts"] = normalize_task_shortcuts(config.get("task_shortcuts"))
        config["auto_fail_other_shortcuts_on_success"] = to_bool(
            config.get("auto_fail_other_shortcuts_on_success"),
            DEFAULT_CONFIG["auto_fail_other_shortcuts_on_success"],
        )
        return config

    def save_config(self, config: dict[str, Any]) -> dict[str, Any]:
        next_config = dict(DEFAULT_CONFIG)
        next_config.update({k: v for k, v in config.items() if k in DEFAULT_CONFIG})
        next_config["success_cutoff"] = to_float(next_config.get("success_cutoff"), DEFAULT_CONFIG["success_cutoff"])
        next_config["is_robot"] = to_bool(next_config.get("is_robot"), DEFAULT_CONFIG["is_robot"])
        next_config["task_shortcuts"] = normalize_task_shortcuts(next_config.get("task_shortcuts"))
        next_config["auto_fail_other_shortcuts_on_success"] = to_bool(
            next_config.get("auto_fail_other_shortcuts_on_success"),
            DEFAULT_CONFIG["auto_fail_other_shortcuts_on_success"],
        )
        self.annotations_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self.config_path, json.dumps(next_config, indent=2, ensure_ascii=False) + "\n")
        return next_config

    def load_saved_annotations(self) -> dict[str, dict[str, Any]]:
        if not self.labels_path.exists():
            return {}
        out: dict[str, dict[str, Any]] = {}
        for line in self.labels_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            row_id = item.get("id")
            if isinstance(row_id, str) and row_id:
                out[row_id] = item
        return out

    def write_annotations(self, rows: list[dict[str, Any]]) -> None:
        self.annotations_dir.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(annotation_payload(row), ensure_ascii=False, sort_keys=True) for row in rows]
        atomic_write_text(self.labels_path, "\n".join(lines) + ("\n" if lines else ""))

    def load_export_registry(self) -> dict[str, dict[str, Any]]:
        if not self.registry_path.exists():
            return {}
        registry: dict[str, dict[str, Any]] = {}
        for line in self.registry_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not item.get("frames") or not item.get("task"):
                continue
            export_key = str(item.get("export_key") or export_registry_key(item))
            item["export_key"] = export_key
            registry[export_key] = item
        return registry

    def write_export_registry(self, registry: dict[str, dict[str, Any]]) -> None:
        rows = sorted(
            registry.values(),
            key=lambda item: (
                str(item.get("frames") or ""),
                normalize_task_key(item.get("task")),
                str(item.get("id") or ""),
            ),
        )
        lines = [json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows]
        atomic_write_text(self.registry_path, "\n".join(lines) + ("\n" if lines else ""))

    def write_manifest_from_registry(self, registry: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        registry_rows = sorted(
            registry.values(),
            key=lambda item: (
                str(item.get("frames") or ""),
                normalize_task_key(item.get("task")),
                str(item.get("id") or ""),
            ),
        )
        manifest_rows = [manifest_payload_from_registry(row) for row in registry_rows]
        self.annotations_dir.mkdir(parents=True, exist_ok=True)
        manifest_lines = [json.dumps(row, ensure_ascii=False, sort_keys=True) for row in manifest_rows]
        atomic_write_text(self.manifest_path, "\n".join(manifest_lines) + ("\n" if manifest_lines else ""))
        return manifest_rows

    def attach_registry_tasks(
        self, rows: list[dict[str, Any]], registry: dict[str, dict[str, Any]] | None = None
    ) -> None:
        registry = registry if registry is not None else self.load_export_registry()
        tasks_by_frames: dict[str, list[dict[str, Any]]] = {}
        for entry in registry.values():
            frames = str(entry.get("frames") or "").strip()
            if not frames:
                continue
            tasks_by_frames.setdefault(frames, []).append(registry_task_summary(entry))
        for summaries in tasks_by_frames.values():
            summaries.sort(key=lambda item: (normalize_task_key(item.get("task")), str(item.get("updated_at") or "")))
        for row in rows:
            row["registry_tasks"] = list(tasks_by_frames.get(row.get("frames") or "", []))

    def scan_rows(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        config = self.load_config()
        saved = self.load_saved_annotations()
        registry = self.load_export_registry()
        rows: list[dict[str, Any]] = []
        physical_count = 0
        h5_open_errors = 0
        physical_with_mp4 = 0

        for h5_path in sorted(self.data_root.glob("**/trajectory.h5")):
            physical_count += 1
            trajectory_dir = h5_path.parent
            parts = h5_path.relative_to(self.root).parts
            source_folder_label = parts[1] if len(parts) > 1 else ""
            trajectory_rel_dir = rel_path(trajectory_dir, self.root)
            physical_id = stable_id(trajectory_rel_dir)
            attrs, h5_error = read_h5_attrs(h5_path)
            if h5_error and h5_error.startswith(("OSError", "FileNotFoundError")):
                h5_open_errors += 1

            inferred_task = infer_task(attrs)
            default_quality = "successful"
            default_partial = 1.0
            videos = self.video_entries(trajectory_dir)
            if videos:
                physical_with_mp4 += 1
                for video in videos:
                    row_id = stable_id(trajectory_rel_dir, video["camera"])
                    defaults = self.default_annotation(
                        row_id=row_id,
                        physical_id=physical_id,
                        camera=video["camera"],
                        task=inferred_task,
                        quality_label=default_quality,
                        partial_success=default_partial,
                        frames=video["path"],
                        config=config,
                    )
                    row = self.base_row(
                        row_id=row_id,
                        physical_id=physical_id,
                        camera=video["camera"],
                        h5_path=h5_path,
                        trajectory_dir=trajectory_dir,
                        source_folder_label=source_folder_label,
                        attrs=attrs,
                        h5_error=h5_error,
                        videos=videos,
                        is_placeholder=False,
                    )
                    row.update(merge_annotation(defaults, saved.get(row_id)))
                    rows.append(self.finalize_row(row))
            else:
                row_id = stable_id(trajectory_rel_dir, "missing_camera")
                defaults = self.default_annotation(
                    row_id=row_id,
                    physical_id=physical_id,
                    camera="missing_camera",
                    task=inferred_task,
                    quality_label=default_quality,
                    partial_success=default_partial,
                    frames="",
                    config=config,
                )
                row = self.base_row(
                    row_id=row_id,
                    physical_id=physical_id,
                    camera="missing_camera",
                    h5_path=h5_path,
                    trajectory_dir=trajectory_dir,
                    source_folder_label=source_folder_label,
                    attrs=attrs,
                    h5_error=h5_error,
                    videos=[],
                    is_placeholder=True,
                )
                row.update(merge_annotation(defaults, saved.get(row_id)))
                rows.append(self.finalize_row(row))

        self.attach_registry_tasks(rows, registry)
        stats = {
            "physical_trajectories": physical_count,
            "physical_with_mp4": physical_with_mp4,
            "physical_without_mp4": physical_count - physical_with_mp4,
            "camera_rows": len(rows),
            "camera_rows_with_mp4": sum(1 for row in rows if not row["is_placeholder"]),
            "h5_open_errors": h5_open_errors,
            "exportable_rows": sum(1 for row in rows if row["exportable"]),
            "dropped_rows": sum(1 for row in rows if row["drop"]),
            "insufficient_info_rows": sum(1 for row in rows if row["insufficient_info"]),
            "invalid_rows": sum(1 for row in rows if row["validation_errors"]),
            "unlabeled_rows": sum(1 for row in rows if row["annotation_status"] == "needs_review"),
            "registry_rows": len(registry),
        }
        return rows, stats

    def video_entries(self, trajectory_dir: Path) -> list[dict[str, Any]]:
        mp4_dir = trajectory_dir / "recordings" / "MP4"
        if not mp4_dir.exists():
            return []
        entries = []
        for path in sorted(mp4_dir.glob("*.mp4"), key=lambda p: (p.stem != "32640896", p.stem)):
            entries.append(
                {
                    "camera": path.stem,
                    "path": rel_path(path, self.root),
                    "filename": path.name,
                    "bytes": path.stat().st_size,
                }
            )
        return entries

    def default_annotation(
        self,
        row_id: str,
        physical_id: str,
        camera: str,
        task: str,
        quality_label: str,
        partial_success: float,
        frames: str,
        config: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "id": row_id,
            "physical_id": physical_id,
            "camera": camera,
            "task": task,
            "selected_tasks": [],
            "quality_label": quality_label,
            "partial_success": partial_success,
            "frames": frames,
            "data_source": config["data_source"],
            "is_robot": config["is_robot"],
            "preference_group_id": None,
            "preference_rank": None,
            "notes": "",
            "primary_camera": camera,
            "reviewed": False,
            "drop": False,
            "required_info_check": True,
            "insufficient_info": False,
            "task_variants": [],
        }

    def base_row(
        self,
        row_id: str,
        physical_id: str,
        camera: str,
        h5_path: Path,
        trajectory_dir: Path,
        source_folder_label: str,
        attrs: dict[str, str],
        h5_error: str | None,
        videos: list[dict[str, Any]],
        is_placeholder: bool,
    ) -> dict[str, Any]:
        return {
            "id": row_id,
            "physical_id": physical_id,
            "camera": camera,
            "trajectory_dir": rel_path(trajectory_dir, self.root),
            "trajectory_h5": rel_path(h5_path, self.root),
            "videos": [
                {
                    **video,
                    "url": f"/media/{row_id}/{video['camera']}",
                    "preview_url": f"/preview_media/{row_id}/{video['camera']}",
                }
                for video in videos
            ],
            "source_folder_label": source_folder_label,
            "h5_success": attrs.get("success"),
            "h5_failure": attrs.get("failure"),
            "h5_current_task": attrs.get("current_task"),
            "h5_new_tasks": attrs.get("new_tasks"),
            "h5_fixed_tasks": attrs.get("fixed_tasks"),
            "h5_read_error": h5_error,
            "is_placeholder": is_placeholder,
        }

    def finalize_row(self, row: dict[str, Any]) -> dict[str, Any]:
        row["partial_success"] = to_float(row.get("partial_success"), 0.0)
        canonical_quality = quality_from_partial(row["partial_success"])
        if canonical_quality:
            row["quality_label"] = canonical_quality
        row["is_robot"] = to_bool(row.get("is_robot"), True)
        row["preference_rank"] = to_optional_int(row.get("preference_rank"))
        row["preference_group_id"] = row.get("preference_group_id") or None
        row["notes"] = row.get("notes") or ""
        row["primary_camera"] = row.get("primary_camera") or row.get("camera")
        row["reviewed"] = to_bool(row.get("reviewed"), False)
        row["drop"] = to_bool(row.get("drop"), False)
        row["required_info_check"] = to_bool(row.get("required_info_check"), True)
        row["insufficient_info"] = False
        row["selected_tasks"] = normalize_selected_tasks(row.get("selected_tasks"))
        row["task_variants"] = normalize_task_variants(row.get("task_variants"))
        errors, warnings = self.validate_row(row)
        row["insufficient_info"] = row["required_info_check"] and errors == [NOT_ENOUGH_INFORMATION]
        row["validation_errors"] = errors
        row["validation_warnings"] = warnings
        row["exportable"] = not errors and not row["drop"]
        row["exportable_variant_count"] = count_exportable_variants(row)
        row["annotation_status"] = "reviewed" if row["reviewed"] else "needs_review"
        return row

    def validate_row(self, row: dict[str, Any]) -> tuple[list[str], list[str]]:
        errors: list[str] = []
        warnings: list[str] = []
        task = (row.get("task") or "").strip()
        selected_tasks = normalize_selected_tasks(row.get("selected_tasks"))
        if not task and not selected_tasks:
            errors.append("task is empty")
        if row.get("quality_label") not in QUALITY_LABELS:
            errors.append("quality_label must be successful, suboptimal, or failure")
        partial = row.get("partial_success")
        if not isinstance(partial, (int, float)) or partial < 0 or partial > 1:
            errors.append("partial_success must be in [0, 1]")
        if not (row.get("data_source") or "").strip():
            errors.append("data_source is empty")
        if not isinstance(row.get("is_robot"), bool):
            errors.append("is_robot must be boolean")
        frames = (row.get("frames") or "").strip()
        if not frames:
            errors.append("frames is empty")
        elif not self.safe_path(frames).exists():
            errors.append("frames file does not exist")
        if errors and row.get("required_info_check", True):
            return [NOT_ENOUGH_INFORMATION], warnings
        if errors:
            return errors, warnings
        if row.get("quality_label") == "successful" and partial != 1.0:
            warnings.append("successful rows usually use partial_success=1.0")
        if row.get("quality_label") in {"failure", "suboptimal"} and partial == 1.0:
            warnings.append("failure/suboptimal rows should usually be below 1.0")
        if row.get("h5_read_error"):
            warnings.append("trajectory.h5 metadata could not be fully read")
        return errors, warnings

    def validate_task_variants(self, row: dict[str, Any]) -> tuple[list[str], list[str]]:
        errors: list[str] = []
        warnings: list[str] = []
        for index, variant in enumerate(row.get("task_variants", []), start=1):
            if variant.get("drop"):
                continue
            if not variant.get("task"):
                errors.append(f"variant {index}: task is empty")
            if variant.get("quality_label") not in QUALITY_LABELS:
                errors.append(f"variant {index}: invalid quality_label")
            partial = variant.get("partial_success")
            if not isinstance(partial, (int, float)) or partial < 0 or partial > 1:
                errors.append(f"variant {index}: partial_success must be in [0, 1]")
            if variant.get("quality_label") == "successful" and partial != 1.0:
                warnings.append(f"variant {index}: successful usually uses partial_success=1.0")
            if variant.get("quality_label") in {"failure", "suboptimal"} and partial == 1.0:
                warnings.append(f"variant {index}: failure/suboptimal should usually be below 1.0")
        return errors, warnings

    def safe_path(self, relative: str) -> Path:
        candidate = (self.root / relative).resolve()
        root = self.root.resolve()
        if candidate != root and root not in candidate.parents:
            raise HTTPException(status_code=400, detail="path escapes workspace")
        return candidate

    def browser_preview_path(self, source_relative: str) -> Path:
        source = self.safe_path(source_relative)
        if not source.exists():
            raise HTTPException(status_code=404, detail="source video not found")
        stat = source.stat()
        cache_key = hashlib.sha1(f"{source_relative}:{stat.st_size}:{stat.st_mtime_ns}".encode("utf-8")).hexdigest()
        output = self.browser_cache_dir / f"{cache_key}.mp4"
        if output.exists() and output.stat().st_size > 0:
            return output

        self.browser_cache_dir.mkdir(parents=True, exist_ok=True)
        temp_output = output.with_suffix(".tmp.mp4")
        if temp_output.exists():
            temp_output.unlink()

        try:
            from imageio_ffmpeg import get_ffmpeg_exe
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail="imageio-ffmpeg is required for browser preview transcoding. Restart with --with imageio-ffmpeg.",
            ) from exc

        command = [
            get_ffmpeg_exe(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(temp_output),
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, text=True)
        except subprocess.CalledProcessError as exc:
            if temp_output.exists():
                temp_output.unlink()
            detail = (exc.stderr or exc.stdout or str(exc)).strip()[-1000:]
            raise HTTPException(status_code=500, detail=f"ffmpeg preview transcode failed: {detail}") from exc

        temp_output.replace(output)
        return output

    def get_row(self, row_id: str) -> dict[str, Any]:
        rows, _ = self.scan_rows()
        for row in rows:
            if row["id"] == row_id:
                return row
        raise HTTPException(status_code=404, detail="row not found")

    def patch_annotation(self, row_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        rows, _ = self.scan_rows()
        found = False
        allowed = {
            "task",
            "selected_tasks",
            "quality_label",
            "partial_success",
            "frames",
            "data_source",
            "is_robot",
            "preference_group_id",
            "preference_rank",
            "notes",
            "primary_camera",
            "reviewed",
            "drop",
            "required_info_check",
            "insufficient_info",
            "task_variants",
        }
        for row in rows:
            if row["id"] != row_id:
                continue
            found = True
            for key, value in patch.items():
                if key in allowed:
                    row[key] = value
            if "quality_label" in patch and "partial_success" not in patch:
                row["partial_success"] = partial_for_quality(row.get("quality_label"), row.get("partial_success"))
            row["reviewed"] = True
            self.finalize_row(row)
            break
        if not found:
            raise HTTPException(status_code=404, detail="row not found")
        self.write_annotations(rows)
        return self.get_row(row_id)

    def batch_patch(self, ids: list[str], patch: dict[str, Any]) -> dict[str, Any]:
        rows, _ = self.scan_rows()
        target_ids = set(ids)
        count = 0
        updated_rows: list[dict[str, Any]] = []
        allowed = {
            "task",
            "selected_tasks",
            "data_source",
            "is_robot",
            "quality_label",
            "partial_success",
            "preference_group_id",
            "preference_rank",
            "notes",
            "reviewed",
            "drop",
            "required_info_check",
            "insufficient_info",
            "task_variants",
        }
        for row in rows:
            if row["id"] not in target_ids:
                continue
            for key, value in patch.items():
                if key in allowed:
                    row[key] = value
            if "quality_label" in patch and "partial_success" not in patch:
                row["partial_success"] = partial_for_quality(row.get("quality_label"), row.get("partial_success"))
            row["reviewed"] = True
            self.finalize_row(row)
            updated_rows.append(row)
            count += 1
        self.write_annotations(rows)
        return {"updated": count, "rows": updated_rows}

    def export(self) -> dict[str, Any]:
        rows, stats = self.scan_rows()
        self.write_annotations(rows)
        config = self.save_config(self.load_config())
        registry = self.load_export_registry()
        upserted_keys: set[str] = set()
        removed_keys: set[str] = set()

        for row in rows:
            if row.get("drop") and row.get("frames"):
                frame_keys = [key for key, entry in registry.items() if entry.get("frames") == row["frames"]]
                for key in frame_keys:
                    del registry[key]
                    removed_keys.add(key)
                continue

            for payload in manifest_payloads(row, config):
                key = export_registry_key(payload)
                registry[key] = registry_entry_from_manifest(payload, row["id"])
                upserted_keys.add(key)
                removed_keys.discard(key)

        self.write_export_registry(registry)
        manifest_rows = self.write_manifest_from_registry(registry)
        atomic_write_text(self.cutoff_path, f"{config['data_source']},{config['success_cutoff']}\n")
        invalid = [
            {
                "id": row["id"],
                "trajectory_dir": row["trajectory_dir"],
                "camera": row["camera"],
                "errors": row["validation_errors"],
                "warnings": row["validation_warnings"],
                "drop": row["drop"],
                "insufficient_info": row["insufficient_info"],
            }
            for row in rows
            if row["validation_errors"] or row["validation_warnings"] or row["drop"] or row["insufficient_info"]
        ]
        return {
            "stats": {
                **stats,
                "exported_rows": len(manifest_rows),
                "skipped_rows": len(rows) - stats["exportable_rows"],
                "registry_rows": len(registry),
                "upserted_registry_rows": len(upserted_keys),
                "removed_registry_rows": len(removed_keys),
            },
            "files": {
                "labels": rel_path(self.labels_path, self.root),
                "registry": rel_path(self.registry_path, self.root),
                "manifest": rel_path(self.manifest_path, self.root),
                "cutoff": rel_path(self.cutoff_path, self.root),
                "config": rel_path(self.config_path, self.root),
            },
            "invalid_preview": invalid[:50],
        }

    def delete_registry_task(self, export_key: str, same_physical: bool = False) -> dict[str, Any]:
        registry = self.load_export_registry()
        if export_key not in registry:
            raise HTTPException(status_code=404, detail="exported task not found")
        target = registry[export_key]
        removed_entries: list[dict[str, Any]] = []
        keys_to_remove = {export_key}
        if same_physical:
            rows, _ = self.scan_rows()
            source_row_id = str(target.get("source_row_id") or target.get("id") or "")
            source_row = next((row for row in rows if row["id"] == source_row_id), None)
            if source_row:
                physical_frames = {
                    str(row.get("frames") or "")
                    for row in rows
                    if row.get("physical_id") == source_row.get("physical_id") and row.get("frames")
                }
                task_key = normalize_task_key(target.get("task"))
                keys_to_remove = {
                    key
                    for key, entry in registry.items()
                    if str(entry.get("frames") or "") in physical_frames
                    and normalize_task_key(entry.get("task")) == task_key
                }
        for key in keys_to_remove:
            if key in registry:
                removed_entries.append(registry.pop(key))
        self.write_export_registry(registry)
        manifest_rows = self.write_manifest_from_registry(registry)
        rows, stats = self.scan_rows()
        return {
            "removed": [registry_task_summary(entry) for entry in removed_entries],
            "stats": {
                **stats,
                "exported_rows": len(manifest_rows),
                "registry_rows": len(registry),
                "removed_registry_rows": len(removed_entries),
            },
            "rows": rows,
        }


def merge_annotation(defaults: dict[str, Any], saved: dict[str, Any] | None) -> dict[str, Any]:
    if not saved:
        return defaults
    merged = dict(defaults)
    skip_keys: set[str] = set()
    if not to_bool(saved.get("reviewed"), False):
        skip_keys.update({"quality_label", "partial_success"})
    for key in defaults:
        if key in saved and key not in skip_keys:
            merged[key] = saved[key]
    return merged


def annotation_payload(row: dict[str, Any]) -> dict[str, Any]:
    keys = [
        "id",
        "physical_id",
        "camera",
        "task",
        "selected_tasks",
        "quality_label",
        "partial_success",
        "frames",
        "data_source",
        "is_robot",
        "preference_group_id",
        "preference_rank",
        "notes",
        "primary_camera",
        "reviewed",
        "drop",
        "required_info_check",
        "insufficient_info",
        "task_variants",
        "trajectory_dir",
        "trajectory_h5",
        "source_folder_label",
        "h5_success",
        "h5_failure",
        "h5_read_error",
        "is_placeholder",
    ]
    return {key: row.get(key) for key in keys}


def count_exportable_variants(row: dict[str, Any]) -> int:
    return 0


def manifest_tasks(row: dict[str, Any]) -> list[str]:
    selected_tasks = normalize_selected_tasks(row.get("selected_tasks"))
    if selected_tasks:
        return selected_tasks
    task = str(row.get("task") or "").strip()
    return [task] if task else []


def base_manifest_payload(
    row: dict[str, Any],
    task: str,
    quality_label: str | None = None,
    partial_success: float | None = None,
) -> dict[str, Any]:
    return {
        "id": row["id"],
        "task": task,
        "data_source": row["data_source"],
        "frames": row["frames"],
        "is_robot": row["is_robot"],
        "quality_label": quality_label or row["quality_label"],
        "partial_success": float(row["partial_success"] if partial_success is None else partial_success),
        "preference_group_id": row.get("preference_group_id"),
        "preference_rank": row.get("preference_rank"),
    }


def manifest_payloads(row: dict[str, Any], config: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    if not row.get("exportable"):
        return []
    tasks = manifest_tasks(row)
    payloads = [base_manifest_payload(row, task) for task in tasks]
    if row.get("quality_label") != "successful":
        return payloads
    if not to_bool(
        (config or {}).get("auto_fail_other_shortcuts_on_success"),
        DEFAULT_CONFIG["auto_fail_other_shortcuts_on_success"],
    ):
        return payloads

    selected_keys = {normalize_task_key(task) for task in tasks}
    for task in normalize_task_shortcuts((config or {}).get("task_shortcuts")):
        if normalize_task_key(task) in selected_keys:
            continue
        payloads.append(base_manifest_payload(row, task, quality_label="failure", partial_success=0.0))
    return payloads


def dropped_variant_key_payloads(row: dict[str, Any]) -> list[dict[str, Any]]:
    if row.get("drop"):
        return []
    frames = (row.get("frames") or "").strip()
    if not frames:
        return []
    payloads: list[dict[str, Any]] = []
    for variant in row.get("task_variants", []):
        task = (variant.get("task") or "").strip()
        if variant.get("drop") and task:
            payloads.append({"frames": frames, "task": task})
    return payloads


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False, newline="\n") as handle:
        handle.write(text)
        temp_name = handle.name
    Path(temp_name).replace(path)


def create_app(root: Path | None = None, annotations_dir: Path | None = None) -> FastAPI:
    root = (root or workspace_root()).resolve()
    annotations_dir = (annotations_dir or root / "annotations").resolve()
    tool = RelabelTool(root=root, annotations_dir=annotations_dir)

    app = FastAPI(title="DROID Robometer Relabel Tool")
    static_dir = Path(__file__).resolve().parent / "static"
    app.mount("/static", StaticFiles(directory=static_dir), name="static")
    app.state.tool = tool

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/api/trajectories")
    def trajectories(request: Request) -> dict[str, Any]:
        rows, stats = request.app.state.tool.scan_rows()
        return {"config": request.app.state.tool.load_config(), "stats": stats, "rows": rows}

    @app.patch("/api/config")
    async def patch_config(request: Request) -> dict[str, Any]:
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="body must be an object")
        config = request.app.state.tool.load_config()
        config.update({key: value for key, value in body.items() if key in DEFAULT_CONFIG})
        return request.app.state.tool.save_config(config)

    @app.get("/api/trajectories/{row_id}")
    def trajectory(row_id: str, request: Request) -> dict[str, Any]:
        return request.app.state.tool.get_row(row_id)

    @app.patch("/api/annotations/{row_id}")
    async def patch_annotation(row_id: str, request: Request) -> dict[str, Any]:
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="body must be an object")
        return request.app.state.tool.patch_annotation(row_id, body)

    @app.post("/api/batch")
    async def batch(request: Request) -> dict[str, Any]:
        body = await request.json()
        ids = body.get("ids", [])
        patch = body.get("patch", {})
        if not isinstance(ids, list) or not isinstance(patch, dict):
            raise HTTPException(status_code=400, detail="expected ids list and patch object")
        return request.app.state.tool.batch_patch([str(item) for item in ids], patch)

    @app.post("/api/export")
    def export(request: Request) -> dict[str, Any]:
        return request.app.state.tool.export()

    @app.delete("/api/export_registry/{export_key}")
    def delete_exported_task(export_key: str, request: Request, same_physical: bool = False) -> dict[str, Any]:
        return request.app.state.tool.delete_registry_task(export_key, same_physical=same_physical)

    @app.get("/media/{row_id}/{camera}")
    def media(row_id: str, camera: str, request: Request) -> FileResponse:
        row = request.app.state.tool.get_row(row_id)
        for video in row["videos"]:
            if video["camera"] == camera:
                path = request.app.state.tool.safe_path(video["path"])
                if not path.exists():
                    raise HTTPException(status_code=404, detail="video not found")
                return FileResponse(path, media_type="video/mp4")
        raise HTTPException(status_code=404, detail="camera not found")

    @app.get("/preview_media/{row_id}/{camera}")
    def preview_media(row_id: str, camera: str, request: Request) -> FileResponse:
        row = request.app.state.tool.get_row(row_id)
        for video in row["videos"]:
            if video["camera"] == camera:
                path = request.app.state.tool.browser_preview_path(video["path"])
                return FileResponse(path, media_type="video/mp4")
        raise HTTPException(status_code=404, detail="camera not found")

    return app


def main() -> None:
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="Run the local Robometer relabel Web tool.")
    parser.add_argument("--root", type=Path, default=workspace_root(), help="Dataset workspace root.")
    parser.add_argument(
        "--annotations-dir",
        type=Path,
        default=None,
        help="Annotation directory. Defaults to ROOT/annotations.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host. Use 127.0.0.1 for local-only access.")
    parser.add_argument("--port", type=int, default=8787, help="Bind port.")
    args = parser.parse_args()

    server_app = create_app(root=args.root, annotations_dir=args.annotations_dir)
    uvicorn.run(server_app, host=args.host, port=args.port, reload=False)


app = create_app()


if __name__ == "__main__":
    main()
