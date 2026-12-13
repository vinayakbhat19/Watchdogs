"""Bundle the compiled web app as Python package data."""
from pathlib import Path
import shutil
root=Path(__file__).resolve().parents[1]
source=root/"dist"
target=root/"watchdog"/"ui"
if not (source/"index.html").is_file():raise SystemExit("Build the web UI first")
if target.exists():shutil.rmtree(target)
shutil.copytree(source,target)
notice=root/"THIRD_PARTY_NOTICES.txt"
if notice.exists():shutil.copy2(notice,target/notice.name)
