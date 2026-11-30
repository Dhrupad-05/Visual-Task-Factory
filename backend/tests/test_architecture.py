import ast
from pathlib import Path

VTF_ROOT = Path(__file__).resolve().parent.parent / "vtf"


def test_scene_render_and_questions_modules_do_not_import_model_clients() -> None:
    forbidden_fragments = ("openai", "anthropic", "google.generativeai", "google.genai", "model_sdk")
    module_paths = [
        VTF_ROOT / "scene",
        VTF_ROOT / "render",
        VTF_ROOT / "questions",
    ]

    for directory in module_paths:
        for path in directory.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    imported = [node.module or ""]
                else:
                    continue
                assert not any(
                    any(fragment in name.lower() for fragment in forbidden_fragments)
                    for name in imported
                ), f"Forbidden model import in {path}: {imported}"


def test_api_does_not_import_pipeline_generation_modules() -> None:
    api_path = VTF_ROOT / "api.py"
    if not api_path.exists():
        return
    tree = ast.parse(api_path.read_text(encoding="utf-8"))
    forbidden = ("vtf.scene", "vtf.render", "vtf.questions", "vtf.dataset", "vtf.pipeline")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported = [node.module or ""]
        else:
            continue
        assert not any(
            name.startswith(prefix) for name in imported for prefix in forbidden
        ), f"API must stay thin and not import pipeline modules: {imported}"
