"""Publish the IPA selected in the WaYH dashboard. Never execute package contents."""
import hashlib
import json
import os
import pathlib
import plistlib
import re
import subprocess
import tempfile
import zipfile
import requests

meta = json.loads(pathlib.Path("release.json").read_text())
app = json.loads(pathlib.Path("source.json").read_text())["apps"][0]
version = meta["version"]
digest = meta["sha256"]
assert re.fullmatch(r"\d+\.\d+\.\d+", version) and version == app["version"]
assert re.fullmatch("[0-9a-f]{64}", digest)
assert 0 < app["size"] == meta["size"] < 2**31
tag = "v" + version
name = "WaYH-" + tag + ".ipa"
endpoint = "https://yh.elrazi.co.il/api/v1/wayh/mirror"
headers = {"X-WaYH-Sync": os.environ.pop("WAYH_SYNC"), "Accept": "application/json"}
params = {"version": version, "sha256": digest}


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True).strip()


def receipt(state):
    res = requests.post(endpoint, headers=headers, json={**params, "state": state},
                        allow_redirects=False, timeout=45)
    if res.status_code != 204:
        raise RuntimeError(f"Receipt rejected: HTTP {res.status_code}")


def download(dest):
    sha = hashlib.sha256()
    with requests.get(endpoint, params=params, headers=headers, stream=True,
                      allow_redirects=False, timeout=120) as res:
        if res.status_code != 200:
            raise RuntimeError(f"Mirror returned HTTP {res.status_code}")
        with dest.open("wb") as f:
            for chunk in res.iter_content(1024 * 1024):
                f.write(chunk)
                sha.update(chunk)
                assert f.tell() <= meta["size"]
    assert dest.stat().st_size == meta["size"] and sha.hexdigest() == digest
    with zipfile.ZipFile(dest) as z:
        root = "Payload/WhatsApp.app/"
        assert not any(n.lower().endswith((".mobileprovision",".p12",".pem",".key",".pfx")) for n in z.namelist())
        assert root+"YosriWaH.dylib" in z.namelist()
        assert z.read(root+"WaYH-version.txt").decode() == version
        info = plistlib.loads(z.read(root+"Info.plist"))
        assert info["CFBundleIdentifier"] == "com.yosrihadi.wa"
        assert info["YosriWaHTestVersion"] == version
        assert info["CFBundleShortVersionString"] == meta["whatsapp"]


def matching(release):
    return any(a["name"] == name and a["size"] == meta["size"] and
               a.get("digest") == "sha256:"+digest for a in release["assets"])


def publish(folder):
    api = "repos/{owner}/{repo}/releases"
    releases = json.loads(gh("api", api+"?per_page=100"))
    release = next((r for r in releases if r["tag_name"] == tag), None)
    notes = folder/"notes.md"
    notes.write_text("WhatsApp " + meta["whatsapp"] + " · iOS 15.5+\n\n" +
                     app["versionDescription"] + "\n\n[تحميل WaYH](https://yh.elrazi.co.il/wayh/download)")
    if not release or not matching(release):
        path = folder/name
        download(path)
        if not release:
            gh("release","create",tag,str(path),"--draft","--title","WaYH "+tag,
               "--target",os.environ["GITHUB_SHA"],"--notes-file",str(notes))
        else:
            gh("release","upload",tag,str(path),"--clobber")
        release = next(r for r in json.loads(gh("api",api+"?per_page=100")) if r["tag_name"] == tag)
    assert matching(release), "GitHub asset hash mismatch"
    gh("release","edit",tag,"--draft=false","--latest","--notes-file",str(notes))
    published = json.loads(gh("api",api+"/"+str(release["id"])))
    assert not published["draft"] and matching(published)
    print("Verified", name, digest)


try:
    with tempfile.TemporaryDirectory() as folder:
        publish(pathlib.Path(folder))
    receipt("ready")
except Exception:
    receipt("failed")
    raise
