from pathlib import Path

import pytest

from vtf.eval.fingerprints import fingerprint_dataset, fingerprint_task_set
from vtf.questions.templates import generate_tasks
from vtf.scene.generator import generate_scene


def _tasks(image_path: Path):
    return [
        task.model_copy(update={"image_path": image_path})
        for task in generate_tasks(generate_scene(seed=21, chart_type="bar", n_series=2, n_points=3))[:2]
    ]


def test_dataset_fingerprint_is_stable_and_tracks_exact_content(tmp_path: Path) -> None:
    artifact = tmp_path / "dataset.jsonl"
    artifact.write_bytes(b'{"task_id":"t1"}\n')
    first = fingerprint_dataset(artifact)
    assert fingerprint_dataset(artifact) == first

    artifact.write_bytes(b'{"task_id":"t2"}\n')
    assert fingerprint_dataset(artifact) != first


def test_ordered_task_fingerprint_is_stable_and_tracks_inputs(tmp_path: Path) -> None:
    image = tmp_path / "chart.png"
    image.write_bytes(b"image-one")
    tasks = _tasks(image)

    baseline = fingerprint_task_set(tasks)
    assert fingerprint_task_set(tasks) == baseline
    assert fingerprint_task_set(list(reversed(tasks))) != baseline

    changed_question = [tasks[0].model_copy(update={"question": "Changed question?"}), tasks[1]]
    assert fingerprint_task_set(changed_question) != baseline

    image.write_bytes(b"image-two")
    assert fingerprint_task_set(tasks) != baseline


def test_task_fingerprint_requires_images_and_unique_ids(tmp_path: Path) -> None:
    image = tmp_path / "chart.png"
    image.write_bytes(b"image")
    tasks = _tasks(image)

    with pytest.raises(ValueError, match="duplicate task ID"):
        fingerprint_task_set([tasks[0], tasks[0]])

    missing = tasks[0].model_copy(update={"image_path": tmp_path / "missing.png"})
    with pytest.raises(FileNotFoundError):
        fingerprint_task_set([missing])
