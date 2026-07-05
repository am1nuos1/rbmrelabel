import json
from pathlib import Path

from fastapi.testclient import TestClient

from relabel_tool.app import RelabelTool, create_app, workspace_root
from relabel_tool.package_upload import build_upload_package


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_scanner_splits_each_camera_and_keeps_missing_rows(tmp_path: Path) -> None:
    tool = RelabelTool(root=workspace_root(), annotations_dir=tmp_path)
    rows, stats = tool.scan_rows()

    assert stats["physical_trajectories"] == 131
    assert stats["physical_with_mp4"] == 124
    assert stats["physical_without_mp4"] == 7
    assert stats["camera_rows_with_mp4"] == 372
    assert stats["camera_rows"] == 379
    assert stats["h5_open_errors"] >= 1
    assert all(row["camera"] for row in rows)


def test_unreviewed_rows_default_to_successful_quality(tmp_path: Path) -> None:
    tool = RelabelTool(root=workspace_root(), annotations_dir=tmp_path)
    rows, _ = tool.scan_rows()

    row = next(item for item in rows if item["source_folder_label"] == "failure" and not item["is_placeholder"])
    assert row["reviewed"] is False
    assert row["quality_label"] == "successful"
    assert row["partial_success"] == 1.0


def test_reviewed_saved_quality_is_preserved(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    rows = client.get("/api/trajectories").json()["rows"]
    row = next(item for item in rows if item["source_folder_label"] == "failure" and item["exportable"])
    client.patch(
        f"/api/annotations/{row['id']}",
        json={"quality_label": "failure", "partial_success": 0.0},
    )

    reloaded = client.get(f"/api/trajectories/{row['id']}").json()
    assert reloaded["reviewed"] is True
    assert reloaded["quality_label"] == "failure"
    assert reloaded["partial_success"] == 0.0


def test_partial_success_drives_quality_and_quality_sets_endpoint_partial(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    rows = client.get("/api/trajectories").json()["rows"]
    row = next(item for item in rows if item["exportable"])

    response = client.patch(f"/api/annotations/{row['id']}", json={"partial_success": 0.45})
    assert response.status_code == 200
    assert response.json()["quality_label"] == "suboptimal"
    assert response.json()["partial_success"] == 0.45

    response = client.patch(f"/api/annotations/{row['id']}", json={"partial_success": 1.0})
    assert response.json()["quality_label"] == "successful"
    assert response.json()["partial_success"] == 1.0

    response = client.patch(f"/api/annotations/{row['id']}", json={"partial_success": 0.0})
    assert response.json()["quality_label"] == "failure"
    assert response.json()["partial_success"] == 0.0

    response = client.patch(f"/api/annotations/{row['id']}", json={"quality_label": "successful"})
    assert response.json()["quality_label"] == "successful"
    assert response.json()["partial_success"] == 1.0

    response = client.patch(f"/api/annotations/{row['id']}", json={"quality_label": "suboptimal"})
    assert response.json()["quality_label"] == "suboptimal"
    assert response.json()["partial_success"] == 0.5


def test_api_save_reload_and_export(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    rows = client.get("/api/trajectories").json()["rows"]
    row = next(item for item in rows if not item["is_placeholder"])

    patch = {
        "task": "put the sausage in the bowl",
        "quality_label": "failure",
        "partial_success": 0.5,
        "frames": row["frames"],
        "data_source": "droid_chaoxiang",
        "is_robot": True,
        "preference_group_id": "sausage-bowl",
        "preference_rank": 2,
        "notes": "test note",
    }
    saved = client.patch(f"/api/annotations/{row['id']}", json=patch)
    assert saved.status_code == 200
    assert saved.json()["task"] == patch["task"]

    reloaded = client.get("/api/trajectories").json()["rows"]
    same = next(item for item in reloaded if item["id"] == row["id"])
    assert same["partial_success"] == 0.5
    assert same["preference_rank"] == 2

    exported = client.post("/api/export")
    assert exported.status_code == 200
    body = exported.json()
    assert body["stats"]["exported_rows"] > 0
    assert (tmp_path / "robometer_labels.jsonl").exists()
    assert (tmp_path / "robometer_manifest.jsonl").exists()
    assert (tmp_path / "dataset_success_cutoff.txt").read_text(encoding="utf-8") == "droid_chaoxiang,0.95\n"


def test_config_persists_task_shortcuts(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    response = client.patch(
        "/api/config",
        json={
            "task_shortcuts": [
                "put the sausage in the bowl",
                "move the object to a new position",
                "open or close curtain",
                "fold or spread cloth",
            ]
        },
    )

    assert response.status_code == 200
    assert response.json()["task_shortcuts"][0] == "put the sausage in the bowl"
    assert len(response.json()["task_shortcuts"]) == 4

    loaded = client.get("/api/trajectories").json()
    assert loaded["config"]["task_shortcuts"][2] == "open or close curtain"


def test_drop_rows_are_saved_but_not_exported(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    rows = client.get("/api/trajectories").json()["rows"]
    row = next(item for item in rows if item["exportable"])

    response = client.patch(f"/api/annotations/{row['id']}", json={"drop": True})
    assert response.status_code == 200
    assert response.json()["drop"] is True
    assert response.json()["exportable"] is False

    exported = client.post("/api/export").json()
    assert exported["stats"]["dropped_rows"] == 1

    labels_text = (tmp_path / "robometer_labels.jsonl").read_text(encoding="utf-8")
    manifest_text = (tmp_path / "robometer_manifest.jsonl").read_text(encoding="utf-8")
    assert f'"id": "{row["id"]}"' in labels_text
    assert f'"id": "{row["id"]}"' not in manifest_text


def test_insufficient_info_blocks_export_with_clear_message(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    initial = client.get("/api/trajectories").json()
    initial_insufficient = initial["stats"]["insufficient_info_rows"]
    rows = initial["rows"]
    row = next(item for item in rows if item["exportable"])

    client.post("/api/export")
    assert any(item["frames"] == row["frames"] for item in read_jsonl(tmp_path / "robometer_manifest.jsonl"))

    response = client.patch(f"/api/annotations/{row['id']}", json={"task": ""})
    assert response.status_code == 200
    body = response.json()
    assert body["insufficient_info"] is True
    assert body["exportable"] is False
    assert body["validation_errors"] == ["not enough information"]

    exported = client.post("/api/export").json()
    assert exported["stats"]["insufficient_info_rows"] == initial_insufficient + 1

    labels_text = (tmp_path / "robometer_labels.jsonl").read_text(encoding="utf-8")
    manifest_rows = read_jsonl(tmp_path / "robometer_manifest.jsonl")
    assert f'"insufficient_info": true' in labels_text
    assert any(item["frames"] == row["frames"] for item in manifest_rows)
    assert exported["stats"]["removed_registry_rows"] == 0
    assert any(item["errors"] == ["not enough information"] for item in exported["invalid_preview"])


def test_required_info_check_is_default_on_and_can_be_disabled(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    initial = client.get("/api/trajectories").json()
    initial_insufficient = initial["stats"]["insufficient_info_rows"]
    row = next(item for item in initial["rows"] if item["exportable"])
    assert row["required_info_check"] is True

    client.post("/api/export")
    assert any(item["frames"] == row["frames"] for item in read_jsonl(tmp_path / "robometer_manifest.jsonl"))

    response = client.patch(
        f"/api/annotations/{row['id']}",
        json={"task": "", "required_info_check": False},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["required_info_check"] is False
    assert body["insufficient_info"] is False
    assert body["exportable"] is False
    assert body["validation_errors"] == ["task is empty"]

    exported = client.post("/api/export").json()
    assert exported["stats"]["insufficient_info_rows"] == initial_insufficient
    assert exported["stats"]["removed_registry_rows"] == 0

    labels_text = (tmp_path / "robometer_labels.jsonl").read_text(encoding="utf-8")
    manifest_rows = read_jsonl(tmp_path / "robometer_manifest.jsonl")
    assert f'"required_info_check": false' in labels_text
    assert any(item["frames"] == row["frames"] for item in manifest_rows)
    assert any(item["errors"] == ["task is empty"] for item in exported["invalid_preview"])


def test_task_variants_are_saved_but_ignored_by_default(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    rows = client.get("/api/trajectories").json()["rows"]
    row = next(item for item in rows if item["exportable"])
    variant_task = "ignored variant task"

    response = client.patch(
        f"/api/annotations/{row['id']}",
        json={
            "task_variants": [
                {
                    "variant_id": "wrong_drawer",
                    "variant_type": "negative",
                    "task": variant_task,
                    "quality_label": "failure",
                    "partial_success": 0.0,
                    "drop": False,
                }
            ]
        },
    )
    assert response.status_code == 200
    assert response.json()["task_variants"][0]["task"] == variant_task
    assert response.json()["exportable_variant_count"] == 0

    client.post("/api/export")
    manifest_rows = read_jsonl(tmp_path / "robometer_manifest.jsonl")
    same_video = [item for item in manifest_rows if item["frames"] == row["frames"]]
    assert any(item["id"] == row["id"] for item in same_video)
    assert not any(item["id"] == f"{row['id']}__task_variant__wrong_drawer" for item in same_video)
    assert not any(item["task"] == variant_task for item in same_video)


def test_export_registry_keeps_multiple_tasks_per_video_and_overwrites_same_task(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    rows = client.get("/api/trajectories").json()["rows"]
    row = next(item for item in rows if item["exportable"])
    task_a = "registry unit task A"
    task_b = "registry unit task B"

    client.patch(
        f"/api/annotations/{row['id']}",
        json={
            "task": task_a,
            "quality_label": "successful",
            "partial_success": 1.0,
            "frames": row["frames"],
            "data_source": "droid_chaoxiang",
            "is_robot": True,
        },
    )
    client.post("/api/export")

    reloaded = client.get("/api/trajectories").json()["rows"]
    reloaded_row = next(item for item in reloaded if item["id"] == row["id"])
    assert any(item["task"] == task_a for item in reloaded_row["registry_tasks"])

    client.patch(
        f"/api/annotations/{row['id']}",
        json={
            "task": task_b,
            "quality_label": "failure",
            "partial_success": 0.0,
            "frames": row["frames"],
            "data_source": "droid_chaoxiang",
            "is_robot": True,
        },
    )
    client.post("/api/export")

    manifest_rows = read_jsonl(tmp_path / "robometer_manifest.jsonl")
    same_video = [item for item in manifest_rows if item["frames"] == row["frames"]]
    assert sum(1 for item in same_video if item["task"] == task_a) == 1
    assert sum(1 for item in same_video if item["task"] == task_b) == 1

    client.patch(
        f"/api/annotations/{row['id']}",
        json={
            "task": task_b,
            "quality_label": "suboptimal",
            "partial_success": 0.4,
            "frames": row["frames"],
            "data_source": "droid_chaoxiang",
            "is_robot": True,
        },
    )
    client.post("/api/export")

    manifest_rows = read_jsonl(tmp_path / "robometer_manifest.jsonl")
    task_b_rows = [item for item in manifest_rows if item["frames"] == row["frames"] and item["task"] == task_b]
    assert len(task_b_rows) == 1
    assert task_b_rows[0]["quality_label"] == "suboptimal"
    assert task_b_rows[0]["partial_success"] == 0.4

    client.patch(f"/api/annotations/{row['id']}", json={"drop": True})
    client.post("/api/export")

    manifest_rows = read_jsonl(tmp_path / "robometer_manifest.jsonl")
    assert not any(item["frames"] == row["frames"] for item in manifest_rows)


def test_delete_exported_registry_task_updates_manifest(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    rows = client.get("/api/trajectories").json()["rows"]
    row = next(item for item in rows if item["exportable"])
    task = "delete registry task unit"

    client.patch(
        f"/api/annotations/{row['id']}",
        json={
            "task": task,
            "quality_label": "failure",
            "partial_success": 0.0,
            "frames": row["frames"],
            "data_source": "droid_chaoxiang",
            "is_robot": True,
        },
    )
    client.post("/api/export")

    reloaded = client.get(f"/api/trajectories/{row['id']}").json()
    exported_task = next(item for item in reloaded["registry_tasks"] if item["task"] == task)
    assert exported_task["export_key"]

    response = client.delete(f"/api/export_registry/{exported_task['export_key']}")
    assert response.status_code == 200
    assert response.json()["removed"][0]["task"] == task

    manifest_rows = read_jsonl(tmp_path / "robometer_manifest.jsonl")
    assert not any(item["frames"] == row["frames"] and item["task"] == task for item in manifest_rows)

    reloaded = client.get(f"/api/trajectories/{row['id']}").json()
    assert not any(item["task"] == task for item in reloaded["registry_tasks"])


def test_delete_exported_registry_task_can_apply_to_same_physical_trajectory(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    rows = client.get("/api/trajectories").json()["rows"]
    physical_id = next(item["physical_id"] for item in rows if item["exportable"])
    physical_rows = [item for item in rows if item["physical_id"] == physical_id and item["exportable"]]
    assert len(physical_rows) >= 2
    task = "delete same physical unit"

    for row in physical_rows:
        client.patch(
            f"/api/annotations/{row['id']}",
            json={
                "task": task,
                "quality_label": "failure",
                "partial_success": 0.0,
                "frames": row["frames"],
                "data_source": "droid_chaoxiang",
                "is_robot": True,
            },
        )
    client.post("/api/export")

    reloaded = client.get(f"/api/trajectories/{physical_rows[0]['id']}").json()
    exported_task = next(item for item in reloaded["registry_tasks"] if item["task"] == task)

    response = client.delete(f"/api/export_registry/{exported_task['export_key']}?same_physical=true")
    assert response.status_code == 200
    assert response.json()["stats"]["removed_registry_rows"] == len(physical_rows)

    manifest_rows = read_jsonl(tmp_path / "robometer_manifest.jsonl")
    physical_frames = {row["frames"] for row in physical_rows}
    assert not any(item["frames"] in physical_frames and item["task"] == task for item in manifest_rows)


def test_task_shortcuts_can_export_multiple_tasks_per_video(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    task_a = "shortcut multi task A"
    task_b = "shortcut multi task B"
    task_c = "shortcut multi task C"
    config = client.patch("/api/config", json={"task_shortcuts": [task_a, task_b, task_c]})
    assert config.status_code == 200

    rows = client.get("/api/trajectories").json()["rows"]
    row = next(item for item in rows if item["exportable"])

    client.patch(
        f"/api/annotations/{row['id']}",
        json={
            "task": task_a,
            "selected_tasks": [task_a],
            "quality_label": "successful",
            "partial_success": 1.0,
            "frames": row["frames"],
            "data_source": "droid_chaoxiang",
            "is_robot": True,
        },
    )
    client.post("/api/export")

    client.patch(
        f"/api/annotations/{row['id']}",
        json={
            "task": task_b,
            "selected_tasks": [task_b, task_c],
            "quality_label": "failure",
            "partial_success": 0.0,
            "frames": row["frames"],
            "data_source": "droid_chaoxiang",
            "is_robot": True,
        },
    )
    client.post("/api/export")

    manifest_rows = read_jsonl(tmp_path / "robometer_manifest.jsonl")
    same_video = [item for item in manifest_rows if item["frames"] == row["frames"]]
    assert sum(1 for item in same_video if item["task"] == task_a) == 1
    assert sum(1 for item in same_video if item["task"] == task_b) == 1
    assert sum(1 for item in same_video if item["task"] == task_c) == 1


def test_successful_shortcut_auto_exports_other_shortcuts_as_failures(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    task_a = "auto fail success task A"
    task_b = "auto fail other task B"
    task_c = "auto fail other task C"
    config = client.patch("/api/config", json={"task_shortcuts": [task_a, task_b, task_c]})
    assert config.status_code == 200

    rows = client.get("/api/trajectories").json()["rows"]
    row = next(item for item in rows if item["exportable"])

    client.patch(
        f"/api/annotations/{row['id']}",
        json={
            "task": task_a,
            "selected_tasks": [task_a],
            "quality_label": "successful",
            "partial_success": 1.0,
            "frames": row["frames"],
            "data_source": "droid_chaoxiang",
            "is_robot": True,
        },
    )
    client.post("/api/export")

    manifest_rows = read_jsonl(tmp_path / "robometer_manifest.jsonl")
    same_video = [item for item in manifest_rows if item["frames"] == row["frames"]]
    task_a_rows = [item for item in same_video if item["task"] == task_a]
    task_b_rows = [item for item in same_video if item["task"] == task_b]
    task_c_rows = [item for item in same_video if item["task"] == task_c]

    assert len(task_a_rows) == 1
    assert task_a_rows[0]["quality_label"] == "successful"
    assert task_a_rows[0]["partial_success"] == 1.0
    assert len(task_b_rows) == 1
    assert task_b_rows[0]["quality_label"] == "failure"
    assert task_b_rows[0]["partial_success"] == 0.0
    assert len(task_c_rows) == 1
    assert task_c_rows[0]["quality_label"] == "failure"
    assert task_c_rows[0]["partial_success"] == 0.0


def test_auto_fail_other_shortcuts_can_be_disabled(tmp_path: Path) -> None:
    app = create_app(root=workspace_root(), annotations_dir=tmp_path)
    client = TestClient(app)

    task_a = "auto fail disabled success task A"
    task_b = "auto fail disabled other task B"
    config = client.patch(
        "/api/config",
        json={
            "task_shortcuts": [task_a, task_b],
            "auto_fail_other_shortcuts_on_success": False,
        },
    )
    assert config.status_code == 200
    assert config.json()["auto_fail_other_shortcuts_on_success"] is False

    rows = client.get("/api/trajectories").json()["rows"]
    row = next(item for item in rows if item["exportable"])

    client.patch(
        f"/api/annotations/{row['id']}",
        json={
            "task": task_a,
            "selected_tasks": [task_a],
            "quality_label": "successful",
            "partial_success": 1.0,
            "frames": row["frames"],
            "data_source": "droid_chaoxiang",
            "is_robot": True,
        },
    )
    client.post("/api/export")

    manifest_rows = read_jsonl(tmp_path / "robometer_manifest.jsonl")
    same_video = [item for item in manifest_rows if item["frames"] == row["frames"]]
    assert sum(1 for item in same_video if item["task"] == task_a) == 1
    assert not any(item["task"] == task_b for item in same_video)


def test_upload_package_copies_only_reviewed_non_drop_rows(tmp_path: Path) -> None:
    annotations_dir = tmp_path / "annotations"
    app = create_app(root=workspace_root(), annotations_dir=annotations_dir)
    client = TestClient(app)

    rows = client.get("/api/trajectories").json()["rows"]
    exportable_rows = [item for item in rows if item["exportable"]]
    keep = exportable_rows[0]
    dropped = exportable_rows[1]

    client.patch(
        f"/api/annotations/{keep['id']}",
        json={
            "task": "upload package keep task",
            "quality_label": "failure",
            "partial_success": 0.0,
            "frames": keep["frames"],
            "data_source": "droid_chaoxiang",
            "is_robot": True,
            "drop": False,
        },
    )
    client.patch(
        f"/api/annotations/{dropped['id']}",
        json={
            "task": "upload package drop task",
            "quality_label": "failure",
            "partial_success": 0.0,
            "frames": dropped["frames"],
            "data_source": "droid_chaoxiang",
            "is_robot": True,
            "drop": True,
        },
    )

    output_dir = tmp_path / "upload_this"
    summary = build_upload_package(
        root=workspace_root(),
        annotations_dir=annotations_dir,
        output_dir=output_dir,
    )

    manifest_rows = read_jsonl(output_dir / "annotations" / "robometer_manifest.jsonl")
    assert summary["packaged_label_rows"] == 1
    assert summary["manifest_rows"] == 1
    assert summary["copied_videos"] == 1
    assert manifest_rows[0]["id"] == keep["id"]
    assert manifest_rows[0]["task"] == "upload package keep task"
    assert (output_dir / keep["frames"]).exists()
    assert not (output_dir / dropped["frames"]).exists()
    assert (output_dir / "annotations" / "dataset_success_cutoff.txt").read_text(encoding="utf-8") == (
        "droid_chaoxiang,0.95\n"
    )
