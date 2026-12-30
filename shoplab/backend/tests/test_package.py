"""The wheel must not install names that could clash with a user's own code."""

import subprocess
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).parents[3]


def test_the_wheel_holds_only_rootproof(tmp_path):
    command = ["uv", "build", "--quiet", "--wheel", "--out-dir", str(tmp_path)]
    subprocess.run(command, cwd=ROOT, check=True)
    [wheel] = tmp_path.glob("*.whl")

    top = {name.split("/")[0] for name in ZipFile(wheel).namelist()}
    assert top == {"rootproof", "rootproof-0.1.0.dist-info"}
    assert "rootproof/connectors/postgres/migrations/0001_tables.sql" in ZipFile(wheel).namelist()
