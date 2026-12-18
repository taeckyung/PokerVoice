"""Build PokerVoice-Setup.exe (self-extracting, one double-click) on Linux.

Stage layout:  python/ (portable CPython for Windows + tkinter + wheels), app/, setup_app.py
Output:        dist/PokerVoice-Setup.exe = 7zSD.sfx + config + stage.7z

Inputs are downloaded once into build/cache and checked against the sha256 recorded in build/cache/hashes.json.
Needs 7zz (7-Zip) and msiextract (msitools) on PATH, or their paths in the env vars SEVENZZ and MSIEXTRACT.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "build", "cache")
STAGE = os.path.join(ROOT, "build", "stage")
DIST = os.path.join(ROOT, "dist")
PY = "3.12.10"
ABI = "cp312-cp312-win_amd64"
WHEELS = {  # name -> (version, wheel tag); installed without dependency resolution
    "numpy": ("2.5.5", ABI),
    "onnxruntime": ("1.32.0", ABI),
    "sounddevice": ("0.5.6", "py3-none-win_amd64"),
    "cffi": ("2.1.1", ABI),
    "pycparser": ("3.12", "py3-none-any"),
    "pystray": ("0.19.5", "py2.py3-none-any"),
    "six": ("1.17.0", "py2.py3-none-any"),
    "pillow": ("13.0.0", ABI),
    "msvc-runtime": ("14.51.36231", ABI),  # msvcp140.dll etc. for onnxruntime on a PC without the VC++ redistributable
}
URLS = {
    "python.nupkg": f"https://api.nuget.org/v3-flatcontainer/python/{PY}/python.{PY}.nupkg",
    "tcltk.msi": f"https://www.python.org/ftp/python/{PY}/amd64/tcltk.msi",
    "lzma.7z": "https://www.7-zip.org/a/lzma2301.7z",
}
PY_DROP = ("Lib/test/", "Lib/idlelib/", "Lib/turtledemo/", "Lib/ensurepip/", "Lib/lib2to3/", "Lib/site-packages/pip", "Lib/venv/scripts/", "Lib/pydoc_data/", "include/", "libs/")
APP_FILES = ("autostart.py", "config.py", "core.py", "engine.py", "gui.py", "i18n.py", "presets.py", "pokervoice.py", "tray.py", "viewmodel.py", "pokervoice_app.pyw", "sigh.onnx")
# 7zSD.sfx config strings use C-style escapes, so the path separator is written as two backslashes in the file.
SFX_CONFIG = ';!@Install@!UTF-8!\r\nTitle="PokerVoice"\r\nProgress="yes"\r\nRunProgram="python\\\\pythonw.exe setup_app.py"\r\n;!@InstallEnd@!\r\n'


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(name, url, hashes):
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        print("download", url)
        urllib.request.urlretrieve(url, path)
    digest = sha256(path)
    if hashes.setdefault(name, digest) != digest:
        sys.exit(f"sha256 mismatch for {name}: delete it from build/cache or fix hashes.json")
    return path


def wheel_url(name, version, tag):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json") as r:
        for f in json.load(r)["urls"]:
            if f["filename"].endswith(tag + ".whl"):
                return f["filename"], f["url"]
    sys.exit(f"no wheel {name} {version} {tag}")


def cached_wheel(name, version, tag, hashes):
    prefix = f"{name.replace('-', '_')}-{version}-"
    for f in os.listdir(CACHE):
        if f.startswith(prefix) and f.endswith(tag + ".whl"):
            return fetch(f, None, hashes)
    filename, url = wheel_url(name, version, tag)
    return fetch(filename, url, hashes)


def unpack_wheel(path, pydir):
    site = os.path.join(pydir, "Lib", "site-packages")
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if n.endswith("/"):
                continue
            parts = n.split("/")
            if parts[0].endswith(".data"):
                kind, rest = parts[1], parts[2:]
                if kind in ("purelib", "platlib"):
                    dest = os.path.join(site, *rest)
                elif kind == "data" and len(rest) == 1 and rest[0].lower().endswith(".dll"):
                    dest = os.path.join(pydir, rest[0])  # runtime DLLs next to python.exe
                else:
                    continue
            else:
                dest = os.path.join(site, *parts)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(n) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)


def main():
    sevenzz = os.environ.get("SEVENZZ") or shutil.which("7zz") or sys.exit("7zz not found (set SEVENZZ)")
    msiextract = os.environ.get("MSIEXTRACT") or shutil.which("msiextract") or sys.exit("msiextract not found (set MSIEXTRACT)")
    os.makedirs(CACHE, exist_ok=True)
    os.makedirs(DIST, exist_ok=True)
    hashes_path = os.path.join(CACHE, "hashes.json")
    hashes = json.load(open(hashes_path)) if os.path.exists(hashes_path) else {}
    files = {name: fetch(name, url, hashes) for name, url in URLS.items()}
    wheels = [cached_wheel(n, v, t, hashes) for n, (v, t) in WHEELS.items()]
    json.dump(hashes, open(hashes_path, "w"), indent=1, sort_keys=True)

    shutil.rmtree(STAGE, ignore_errors=True)
    pydir = os.path.join(STAGE, "python")
    with zipfile.ZipFile(files["python.nupkg"]) as z:
        for n in z.namelist():
            if not n.startswith("tools/") or n.endswith("/"):
                continue
            rel = n[len("tools/"):]
            if rel.startswith(PY_DROP) or "/__pycache__/" in rel:
                continue
            dest = os.path.join(pydir, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(n) as src, open(dest, "wb") as dst:
                shutil.copyfileobj(src, dst)

    tk = os.path.join(ROOT, "build", "tcltk")
    shutil.rmtree(tk, ignore_errors=True)
    os.makedirs(tk)
    subprocess.run([msiextract, "-C", tk, files["tcltk.msi"]], check=True, stdout=subprocess.DEVNULL)
    for name in ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll", "zlib1.dll"):
        shutil.copy2(os.path.join(tk, "DLLs", name), os.path.join(pydir, "DLLs", name))
    shutil.copytree(os.path.join(tk, "Lib", "tkinter"), os.path.join(pydir, "Lib", "tkinter"), ignore=shutil.ignore_patterns("test", "__pycache__"))
    shutil.copytree(os.path.join(tk, "tcl"), os.path.join(pydir, "tcl"), ignore=shutil.ignore_patterns("*.lib", "*.sh", "demos", "tzdata"))

    for w in wheels:
        unpack_wheel(w, pydir)

    os.makedirs(os.path.join(STAGE, "app"))
    for f in APP_FILES:
        shutil.copy2(os.path.join(ROOT, "app", f), os.path.join(STAGE, "app", f))
    shutil.copy2(os.path.join(ROOT, "setup_app.py"), os.path.join(STAGE, "setup_app.py"))

    sfx_dir = os.path.join(ROOT, "build", "sfx")
    subprocess.run([sevenzz, "x", "-y", f"-o{sfx_dir}", files["lzma.7z"], "bin/7zSD.sfx"], check=True, stdout=subprocess.DEVNULL)
    archive = os.path.join(ROOT, "build", "stage.7z")
    if os.path.exists(archive):
        os.remove(archive)
    subprocess.run([sevenzz, "a", "-t7z", "-mx=9", "-m0=lzma2", "-ms=on", archive, "python", "app", "setup_app.py"], cwd=STAGE, check=True, stdout=subprocess.DEVNULL)
    out = os.path.join(DIST, "PokerVoice-Setup.exe")
    with open(out, "wb") as o:
        for part in (os.path.join(sfx_dir, "bin", "7zSD.sfx"), None, archive):
            o.write(SFX_CONFIG.encode("utf-8") if part is None else open(part, "rb").read())
    n = sum(len(f) for _, _, f in os.walk(STAGE))
    size = sum(os.path.getsize(os.path.join(d, x)) for d, _, f in os.walk(STAGE) for x in f)
    print(f"stage: {n} files, {size / 2**20:.0f} MB -> {out} {os.path.getsize(out) / 2**20:.1f} MB sha256 {sha256(out)[:16]}")


if __name__ == "__main__":
    main()
