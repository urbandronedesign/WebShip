"""Reads what the pre-import check needs from a USD stage (B3). Needs `pxr` (usd-core, or the one Blender bundles).

    in process:   from webship import usd_stage; usd_stage.read(path)           (when `import pxr` works)
    out of process: <python with pxr> usd_stage.py <stage.usdc>  ->  one JSON line on stdout
                  (Unreal's own Python has no pxr; check_usd runs Blender's bundled python this way)

Standalone on purpose (stdlib + pxr, no webship imports): the subprocess runs it by path with `-I`.

Returns plain JSON-safe data, units in CENTIMETRES so that the Datasmith reader's thresholds (500 m backdrops, 1 cm
duplicates) apply unchanged:
  meters_per_unit, up_axis,
  units:   [{"name", "proto" (prototype path or None), "tris", "pos_cm": [x, y, z] (world bounding-box centre),
             "size_cm" (largest bounding-box side), "pose": [...10 numbers, check._pose layout], "mirrored": bool}]
           one per placed thing: a mesh prim outside any instance, or an instance prim (its prototype's triangles)
  meshes_unique: mesh prims outside instances + mesh prims inside prototypes
  proto_tris: {prototype path: triangles}
  cameras: [{"name", "pos_cm"}]
"""

from __future__ import annotations

import json
import sys


def _tris(mesh) -> int:
    counts = mesh.GetFaceVertexCountsAttr().Get()
    if counts is None:
        return 0
    return int(sum(max(0, int(c) - 2) for c in counts))


def _proto_of(prim):
    return prim.GetPrototype() if hasattr(prim, "GetPrototype") else prim.GetMaster()


def read(path: str) -> dict:
    from pxr import Gf, Usd, UsdGeom

    stage = Usd.Stage.Open(str(path))
    if stage is None:
        raise RuntimeError("cannot open stage")
    mpu = float(stage.GetMetadata("metersPerUnit") or 1.0)
    to_cm = mpu * 100.0
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    xc = UsdGeom.XformCache(Usd.TimeCode.Default())

    proto_tris: dict = {}
    proto_meshes: dict = {}

    def proto_stats(proto):
        key = str(proto.GetPath())
        if key not in proto_tris:
            t = n = 0
            for p in Usd.PrimRange(proto):
                if p.IsA(UsdGeom.Mesh):
                    t += _tris(UsdGeom.Mesh(p))
                    n += 1
                elif p.IsInstance():            # an instance nested in a prototype: its prototype's triangles
                    sub = _proto_of(p)
                    if sub and sub.IsValid() and str(sub.GetPath()) != key:
                        st, sn = proto_stats(sub)
                        t += st
                        n += sn
            proto_tris[key], proto_meshes[key] = t, n
        return proto_tris[key], proto_meshes[key]

    def placed(prim, name, proto, tris):
        m = xc.GetLocalToWorldTransform(prim)
        box = cache.ComputeWorldBound(prim).ComputeAlignedRange()
        if box.IsEmpty():
            c = m.ExtractTranslation()
            centre, size = (c[0], c[1], c[2]), 0.0
        else:
            c = box.GetMidpoint()
            s = box.GetSize()
            centre, size = (c[0], c[1], c[2]), max(s[0], s[1], s[2])
        rows = [Gf.Vec3d(m[i][0], m[i][1], m[i][2]) for i in range(3)]
        sc = [r.GetLength() for r in rows]
        det = m.GetDeterminant3()
        q = m.RemoveScaleShear().ExtractRotationQuat()
        im = q.GetImaginary()
        pose = [centre[0] * to_cm, centre[1] * to_cm, centre[2] * to_cm, im[0], im[1], im[2], q.GetReal(),
                sc[0], sc[1], sc[2]]
        return {"name": name, "proto": proto, "tris": tris, "pos_cm": [round(v * to_cm, 2) for v in centre],
                "size_cm": round(size * to_cm, 1), "pose": [round(v, 5) for v in pose], "mirrored": det < 0}

    units, cameras, unique = [], [], 0
    for prim in stage.Traverse():       # the default predicate skips what lives under an instance
        if prim.IsInstance():
            proto = _proto_of(prim)
            if proto and proto.IsValid():
                t, _n = proto_stats(proto)
                units.append(placed(prim, str(prim.GetPath()), str(proto.GetPath()), t))
        elif prim.IsA(UsdGeom.Mesh):
            unique += 1
            units.append(placed(prim, str(prim.GetPath()), None, _tris(UsdGeom.Mesh(prim))))
        elif prim.IsA(UsdGeom.Camera):
            t = xc.GetLocalToWorldTransform(prim).ExtractTranslation()
            cameras.append({"name": prim.GetName(), "pos_cm": [round(t[i] * to_cm, 2) for i in range(3)]})
    unique += sum(proto_meshes.values())
    return {"meters_per_unit": mpu, "up_axis": str(UsdGeom.GetStageUpAxis(stage)), "units": units,
            "meshes_unique": unique, "proto_tris": proto_tris, "cameras": cameras}


if __name__ == "__main__":
    sys.stdout.write(json.dumps(read(sys.argv[1]), separators=(",", ":")) + "\n")
