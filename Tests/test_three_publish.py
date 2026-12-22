"""The site's packager (webship/three.py make_site) reads Tools/three/publish_files.json, the list the native app
(native/build.mjs), serve.py and shots.mjs read too. No Unreal:

    python Tests/test_three_publish.py

A synthetic export in a temp folder: the fallbacks (the project's variants.json, thumb.jpg), the optional files, the
scene_c/ folder, never the raw glb, and site.json with the thumb only when one was copied.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Plugins" / "WebShip" / "Content" / "Python"))

from webship import three  # noqa: E402


def test_lists_come_from_the_manifest():
    pf = json.loads((ROOT / "Tools" / "three" / "publish_files.json").read_text(encoding="utf-8"))
    assert [n for n, _ in three.SCENE_FILES] == [f["name"] for f in pf["scene"]["files"]]
    assert dict(three.SCENE_FILES)["variants.json"] == "../variants.json"
    assert three.SCENE_DIRS == tuple(d["name"] for d in pf["scene"]["dirs"])
    assert three.SCENE_DIRS[:3] == ("scene_c", "scene_c_hd", "audio")
    assert three.SCENE_DIR_MARKERS["audio"] == "audio.json"
    assert "scene.glb" in three.NEVER_PUBLISH


def test_make_site_copies_what_the_viewer_reads():
    with tempfile.TemporaryDirectory() as tmp:
        proj = os.path.join(tmp, "Proj_A")
        src = os.path.join(proj, "WebShip", "three")
        os.makedirs(os.path.join(src, "scene_c", "layers"))
        os.makedirs(os.path.join(src, "audio"))
        for f in ("collision.glb", "collision.json", "lights.json", "tour.json", "glass_presets.json", "credits.json",
                  "scene.glb", "scene_c/scene.gltf", "scene_c/layers/base.json", "audio/audio.json", "audio/fountain.ogg"):
            Path(src, f).write_text(f, encoding="utf-8")
        Path(proj, "WebShip", "variants.json").write_text('{"project": 1}', encoding="utf-8")
        site = os.path.join(tmp, "site")
        three.make_site(proj, site)
        scene = Path(site, "scene")
        for f in ("collision.glb", "lights.json", "tour.json", "glass_presets.json", "credits.json", "variants.json",
                  "scene_c/layers/base.json", "audio/audio.json", "audio/fountain.ogg"):
            assert (scene / f).is_file(), f
        assert not (scene / "scene.glb").exists()
        assert json.loads((scene / "variants.json").read_text(encoding="utf-8")) == {"project": 1}
        info = json.loads(Path(site, "site.json").read_text(encoding="utf-8"))
        assert info == {"title": "Proj_A"}, info                      # no thumb.jpg: no thumb key
        Path(proj, "WebShip", "thumb.jpg").write_bytes(b"jpg")
        three.make_site(proj, site)
        assert json.loads(Path(site, "site.json").read_text(encoding="utf-8"))["thumb"] == "scene/thumb.jpg"
        assert (scene / "thumb.jpg").is_file()


def _min_export(tmp, name="Proj_B"):
    proj = os.path.join(tmp, name)
    src = os.path.join(proj, "WebShip", "three")
    os.makedirs(os.path.join(src, "scene_c"))
    for f in ("collision.glb", "scene_c/scene.gltf"):
        Path(src, f).write_text(f, encoding="utf-8")
    return proj, src


def test_probes_placed_but_not_baked():
    # blenderprobes "not baked": probes_blender.json and NO probes_blender/ folder. The marker beside the folder
    # (../probes_blender.json) passed the old check and copytree raised FileNotFoundError (G4 galerie, 2026-12-22)
    with tempfile.TemporaryDirectory() as tmp:
        proj, src = _min_export(tmp)
        Path(src, "probes_blender.json").write_text('{"probes": [{"name": "p0"}]}', encoding="utf-8")
        r = three.make_site(proj, os.path.join(tmp, "site"))
        assert "probes_blender.json" in r["files"] and "probes_blender/" not in r["files"], r["files"]
        os.makedirs(os.path.join(src, "probes_blender"))                       # baked: the folder is published
        Path(src, "probes_blender", "p0.hdr").write_bytes(b"hdr")
        r = three.make_site(proj, os.path.join(tmp, "site"))
        assert "probes_blender/" in r["files"] and Path(tmp, "site", "scene", "probes_blender", "p0.hdr").is_file()


def test_a_failed_site_does_not_block_its_retry():
    with tempfile.TemporaryDirectory() as tmp:
        proj, _ = _min_export(tmp)
        site = os.path.join(tmp, "site")
        three.make_site(proj, site)
        assert Path(site, ".webship-site").is_file()
        # what a copy that raised before 0.6.2 left: the viewer and scene/, no marker (it was written last)
        os.remove(os.path.join(site, ".webship-site"))
        os.remove(os.path.join(site, "site.json"))
        three.make_site(proj, site)
        assert Path(site, ".webship-site").read_text(encoding="utf-8").strip()
        # someone else's folder is still refused, and left as it was
        other = os.path.join(tmp, "mine")
        os.makedirs(os.path.join(other, "scene"))
        Path(other, "thesis.docx").write_text("x", encoding="utf-8")
        try:
            three.make_site(proj, other)
            raise AssertionError("a folder WebShip did not make was emptied")
        except RuntimeError:
            pass
        assert Path(other, "thesis.docx").is_file()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
