"""Particle catalogue sanity (plain python, no unreal). Run: python Tests/test_particles_catalog.py"""
import fnmatch, json, sys
from pathlib import Path

CAT = Path(__file__).resolve().parent.parent / "Plugins/WebShip/Templates/Particles/catalog.json"
TYPES = {"fire", "candle", "smoke", "steam", "fountain", "water_jet", "waterfall", "rain", "snow", "leaves", "dust", "fog", "confetti"}
KEYS = {"id", "type", "confidence", "match", "defaults", "unreal", "quest"}
DEFAULTS = {"size_m", "rate", "speed", "colour", "light", "sprite"}


def hit(label, entry):
    return any(fnmatch.fnmatchcase(label.lower(), p.lower()) for p in entry["match"]["labels"])


def entries_for(label, entries, card=None):
    return [e for e in entries if hit(label, e) and (card is None or bool(e["match"]["card"]) == card)]


def main():
    cat = json.loads(CAT.read_text(encoding="utf-8"))
    entries = cat["entries"]
    ids = [e["id"] for e in entries]
    assert len(ids) == len(set(ids)), "duplicate ids"
    for e in entries:
        assert KEYS <= set(e), f"{e.get('id')}: missing {KEYS - set(e)}"
        assert e["type"] in TYPES, e["type"]
        assert e["confidence"] in ("verified", "guess"), e["id"]
        m = e["match"]
        assert isinstance(m["labels"], list) and isinstance(m["card"], bool), e["id"]
        if m["card"]:
            assert len(m["card_size_cm"]) == 2, e["id"]
        for p in m["labels"]:
            assert isinstance(p, str) and p, e["id"]
            fnmatch.translate(p)  # raises if invalid
        if not m["labels"]:
            assert m.get("scene_wide"), f"{e['id']}: no labels needs scene_wide"
        d = e["defaults"]
        assert DEFAULTS <= set(d), e["id"]
        assert len(d["colour"]) == 3 and all(0 <= c <= 1 for c in d["colour"]), e["id"]
        assert d["size_m"] > 0 and d["rate"] > 0, e["id"]
        if d["light"] is not None:
            assert {"colour", "intensity_cd", "flicker"} <= set(d["light"]), e["id"]
        assert e["unreal"]["niagara"].startswith("/WebShip/FX/NS_"), e["id"]      # plugin library (fx_library.FX_DIR)
        assert e["quest"]["max_particles"] > 0 and isinstance(e["quest"]["half_res"], bool), e["id"]
    # the two verified anchors
    f = entries_for("Fountain_A", entries)
    assert [x["type"] for x in f] == ["fountain"], f
    c = entries_for("flame_1", entries)
    assert len(c) == 1 and c[0]["type"] == "fire" and c[0]["match"]["card"] is True, c
    w = entries_for("Waterfall", entries)
    assert [x["type"] for x in w] == ["waterfall"], w
    # audio anchors never become particles, except the fountain label (documented)
    for lab in cat["audio_anchors"]["labels"]:
        lab = lab.replace("*", "1")
        got = [x["type"] for x in entries_for(lab, entries)]
        assert got in ([], ["fountain"]), (lab, got)
    # no two entries match one label
    probe = ["Fountain_A", "flame_1", "Waterfall", "Waterfall_2", "Calm_Forest_A", "Far_talking_crowd", "Fire_01",
             "Fire_02", "Indoor_wood_fire", "Ethanol_fire", "Candle_flame", "Candle", "Smoke_01", "Chimney_smoke",
             "Steam", "Water_jet_01", "Animated_water_jet", "Shower", "Dripping_water", "Ground_fog", "Fog_card_3",
             "Mist", "Dust", "Falling_leaves", "Flame", "Beech_Tree_Trunk", "Lights", "Scene_graph", "Palmetto"]
    for lab in probe:
        got = entries_for(lab, entries)
        assert len(got) <= 1, (lab, [x["id"] for x in got])
    for e in entries:  # every pattern is reachable by some entry only (no overlap between patterns of different entries)
        for p in e["match"]["labels"]:
            probe_label = p.replace("*", "x").replace("?", "x")
            owners = [x["id"] for x in entries_for(probe_label, entries)]
            assert owners == [e["id"]], (p, owners)
    print(f"ok: {len(entries)} entries, {sum(e['confidence'] == 'verified' for e in entries)} verified")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as ex:
        print("FAIL:", ex)
        sys.exit(1)
