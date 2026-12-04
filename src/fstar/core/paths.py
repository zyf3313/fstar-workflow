"""What an initialized project looks like on disk (design 6.3, 6.9, 7.2).

Data root: every storage mode keeps tasks and knowledge under one root that
travels with the project (project-shared, project-local) or lives under the
user root (user-directory). Runtime state, which is machine-local by nature,
lives in the user-level runtime directory keyed by the project.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

SCHEMA_MARKER = ".schema-version"
CONFIG_NAME = "config.yaml"
KNOWLEDGE_DIR = "knowledge"
TASKS_DIR = "tasks"
ARCHIVE_DIR = "archive"

DEFAULT_LANGUAGE = "zh-CN"
DEFAULT_VERIFY_TIMEOUT = 600

RUNTIME_FILES = ("mode.json", "usage.json", "dispatch.json", "inject.json",
                 "hook.log", "plugins.json", "repos.json")


def schema_path(data_root: Path) -> Path:
    return data_root / SCHEMA_MARKER


def read_schema(data_root: Path) -> Optional[int]:
    path = schema_path(data_root)
    if not path.is_file():
        return None
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def init_skeleton(data_root: Path, project_id: Optional[str]) -> list:
    """Create the directories and files init owns. Never overwrites content.

    Returns the paths created; existing files are skipped so a second init
    only fills what is missing (A-040).
    """
    created = []
    for directory in (data_root, data_root / KNOWLEDGE_DIR, data_root / TASKS_DIR, data_root / ARCHIVE_DIR):
        if not directory.exists():
            directory.mkdir(parents=True)
            created.append(directory)
    marker = schema_path(data_root)
    if not marker.exists():
        marker.write_text("%d\n" % 2, encoding="utf-8")
        created.append(marker)
    elif read_schema(data_root) == 1 and not any((data_root / TASKS_DIR).rglob("task.json")):
        # A data root that never held a task is trivially schema 2: a fresh
        # 0.15 init rewrites the 0.14 marker instead of demanding a migration.
        marker.write_text("%d\n" % 2, encoding="utf-8")
        created.append(marker)
    config = data_root / CONFIG_NAME
    if not config.exists():
        import uuid
        project_id = project_id or str(uuid.uuid4())
        config.write_text("schema_version: 2\nproject:\n  id: \"%s\"\nlanguage: \"%s\"\nverify_timeout: %d\n"
                          % (project_id, DEFAULT_LANGUAGE, DEFAULT_VERIFY_TIMEOUT), encoding="utf-8")
        created.append(config)
    index = data_root / KNOWLEDGE_DIR / "index.md"
    if not index.exists():
        index.write_text("# 知识库索引\n\n<!-- 由 fstar 自动生成，不要手改。 -->\n", encoding="utf-8")
        created.append(index)
    return created


def knowledge_path(data_root: Path) -> Path:
    return data_root / KNOWLEDGE_DIR


def inbox_path(user_root: Path, project: str) -> Path:
    return user_root / "inbox" / ("%s.md" % project)


def inbox_all_path(user_root: Path) -> Path:
    return user_root / "inbox" / "_all.md"


def user_knowledge_path(user_root: Path) -> Path:
    return user_root / KNOWLEDGE_DIR


def manual_path(user_root: Path) -> Path:
    return user_root / "manual"


def plugins_path(user_root: Optional[Path], data_root: Optional[Path]) -> list:
    """Plugin directories in lookup order: project first, then user."""
    found = []
    if data_root is not None:
        found.append(data_root / "plugins")
    if user_root is not None:
        found.append(user_root / "plugins")
    return found


def language(config: dict) -> str:
    value = config.get("language")
    return value if isinstance(value, str) and value else DEFAULT_LANGUAGE


def verify_timeout(config: dict) -> int:
    value = config.get("verify_timeout")
    return value if isinstance(value, int) and value > 0 else DEFAULT_VERIFY_TIMEOUT


def exit_checks(config: dict) -> dict:
    value = config.get("exit_checks")
    return dict(value) if isinstance(value, dict) else {}
