"""The cleanup script stops this project's programs and nothing else, and the page starts without a debugger."""
import os
import runpy
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from flask import Flask

ROOT = Path(__file__).resolve().parents[2]


def waiting(folder: Path) -> subprocess.Popen:
    (folder / "main.py").write_text("import time\ntime.sleep(60)\n")
    return subprocess.Popen([sys.executable, "main.py"], cwd=folder)


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="needs /proc")
def test_cleaning_stops_only_this_projects_programs(tmp_path: Path) -> None:
    project, other, stubs = tmp_path / "project", tmp_path / "other", tmp_path / "bin"
    for folder in (project / "scripts", project / "temp", other, stubs):
        folder.mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "clean_env.sh", project / "scripts")
    (project / "temp" / "left.wav").write_text("x")
    called = tmp_path / "called"
    for name in ("pkill", "ipcrm", "redis-cli"):  # would reach the whole machine; only recorded here
        (stubs / name).write_text(f"#!/bin/sh\necho {name} >> {called}\n")
        (stubs / name).chmod(0o755)
    ours, theirs = waiting(project), waiting(other)
    try:
        time.sleep(0.5)
        subprocess.run(["bash", str(project / "scripts" / "clean_env.sh")], cwd=tmp_path, check=True, timeout=30,
                       env={**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"})

        assert ours.wait(timeout=5) != 0
        assert theirs.poll() is None
        assert not called.exists()
        assert list((project / "temp").iterdir()) == []
    finally:
        for process in (ours, theirs):
            process.kill()
            process.wait()


def test_the_page_starts_without_the_debugger(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list = []
    monkeypatch.setattr(Flask, "run", lambda self, *args, **options: started.append(options))

    runpy.run_path(str(ROOT / "frontend" / "app.py"), run_name="__main__")

    assert started == [{"port": 5000}]
