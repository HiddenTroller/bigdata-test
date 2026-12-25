"""Build on the target OS and smoke-test the binary, including the bundled dataset."""
from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from scripts.dataset import dataset

ROOT = Path(__file__).resolve().parent


def build():
    import PyInstaller.__main__
    files = [(ROOT / path, ".") for path in ("index_lsh.html", "report_lsh.html")]
    files += [(ROOT / "static", "static"), (dataset(), "data")]
    files += [(ROOT / "data" / (file + ".json"), "data") for file in
              ("jochiwon_pcy_bonferroni_rules","casualty_tree","candidates","validation_report","lsh_benchmark","mining")]
    args = ["--name", "FireRiskMap", "--onefile", "--noconfirm", "--clean", "--noupx"]
    for source, destination in files:
        args.extend(["--add-data", f"{source}{os.pathsep}{destination}"])
    PyInstaller.__main__.run([*args, "server_lsh.py"])


def smoke(exe):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port = sock.getsockname()[1]
    env = dict(os.environ, VWORLD_API_KEY="your_test_only", UPSTAGE_API_KEY="your_test_only")
    proc = subprocess.Popen([str(exe), "--port", str(port), "--no-browser"], env=env)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(180):
            if proc.poll() is not None:
                raise RuntimeError("Executable stopped")
            try:
                with urllib.request.urlopen(base+"/api/vworld/status", timeout=2) as resp:
                    assert json.load(resp)["configured"] is False
                break
            except OSError:
                time.sleep(.25)
        else:
            raise TimeoutError("Server startup")
        for path in ("", "api/demo", "static/score.js", "static/leaflet/leaflet.min.js",
                     "data/casualty_tree.json", "report_lsh.html", "data/validation_report.json"):
            with urllib.request.urlopen(base+"/"+path, timeout=5) as response:
                assert response.status == 200 and response.read()
        req = urllib.request.Request(base+"/api/fires/similar", data=b'{"top_k":1}',
                                     headers={"Content-Type":"application/json"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            assert json.load(resp)["lsh_stats"]["total_indexed_fires"] == 148337
        print("Packaged application smoke test passed")
    finally:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], check=False)
        else:
            proc.terminate()
        proc.wait(timeout=20)


if __name__ == "__main__":
    os.chdir(ROOT)
    build()
    smoke(ROOT / "dist" / ("FireRiskMap.exe" if os.name=="nt" else "FireRiskMap"))
