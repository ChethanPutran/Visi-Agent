"""A clean install gets everything the code imports, and an image holds none of the owner's files."""
import ast
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Where the name to install differs from the name to import
PACKAGES = {"yaml": "pyyaml", "cv2": "opencv-python-headless", "whisper": "openai-whisper", "faiss": "faiss-cpu",
            "multipart": "python-multipart", "pydantic_settings": "pydantic-settings", "botocore": "boto3",
            "starlette": "fastapi", "dotenv": "pydantic-settings"}


def declared() -> set:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    return {re.split(r"[<>=!\[ ;]", line)[0].lower() for line in project["dependencies"]}


def imported() -> set:
    names = set()
    for folder in ("src", "frontend"):
        for path in (ROOT / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    names |= {alias.name.split(".")[0] for alias in node.names}
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names.add(node.module.split(".")[0])
    return names - set(sys.stdlib_module_names) - {"src"}


def test_everything_imported_is_declared() -> None:
    missing = {name for name in imported() if PACKAGES.get(name, name.replace("_", "-")).lower() not in declared()}
    assert not missing


def test_packages_loaded_only_by_other_libraries_are_declared() -> None:
    # FAISS and HuggingFaceEmbeddings load these, FastAPI needs them for uploads and templates
    assert {"faiss-cpu", "sentence-transformers", "python-multipart", "jinja2", "langchain-openai",
            "langchain-google-genai"} <= declared()


def test_an_image_holds_none_of_the_owners_files() -> None:
    ignored = set((ROOT / ".dockerignore").read_text().split())
    assert {"data/", "logs/", "temp/", ".env*", ".venv/", ".git"} <= ignored


def test_git_holds_none_of_the_owners_files() -> None:
    ignored = set((ROOT / ".gitignore").read_text().split())
    assert {"data/", "logs/", "temp/", ".venv/"} <= ignored  # temp/ holds live recordings
