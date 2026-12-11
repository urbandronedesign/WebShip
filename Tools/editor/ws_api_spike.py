import unreal
def P(n, ok): print("SPIKE %s = %s" % (n, "present" if ok else "ABSENT"))
def cls_attr(cn, cls, a): P(cn+"."+a, hasattr(cls, a))
def has(path):
    parts = path.split("."); o = unreal
    try:
        for p in parts[1:]: o = getattr(o, p)
        return True
    except Exception: return False
for n in ["GeometryScript_UVs.auto_generate_x_atlas_mesh_u_vs","GeometryScript_UVs.auto_generate_patch_builder_mesh_u_vs","GeometryScript_UVs.get_mesh_uv_size_info","GeometryScript_UVs.repack_mesh_u_vs","GeometryScript_UVs.get_mesh_per_vertex_u_vs","GeometryScript_UVs.compute_mesh_local_uv_param","GeometryScript_MeshQueries.get_num_uv_sets","GeometryScript_MeshQueries.get_mesh_boundary_loops","GeometryScript_MeshSpatial.build_bvh_for_mesh","GeometryScript_MeshSpatial.find_nearest_ray_intersection_with_mesh","StaticMeshEditorSubsystem.get_lod_build_settings","StaticMeshEditorSubsystem.set_lod_build_settings","LevelEditorSubsystem.build_light_maps"]:
    P("unreal."+n, has("unreal."+n))
for cn in ["GeometryScript_MeshQueries","GeometryScript_MeshSpatial","GeometryScript_Normals","GeometryScript_MeshRepair","GeometryScript_MeshBasicEdits"]:
    c = getattr(unreal, cn, None)
    if c is None: print("SPIKE class %s = ABSENT" % cn); continue
    names = [m for m in dir(c) if any(k in m for k in ("open_border","is_closed","closed","boundary","flip","invert","orientation","winding"))]
    print("SPIKE %s matching methods = %s" % (cn, names))
def props(label, factory, names):
    try: o = factory()
    except Exception as e:
        print("SPIKE %s = ABSENT (instantiate: %s)" % (label, e)); return
    for n in names:
        try: o.get_editor_property(n); P(label+"."+n, True)
        except Exception as e: P(label+"."+n, False)
props("MeshBuildSettings", unreal.MeshBuildSettings, ["min_lightmap_resolution","generate_lightmap_u_vs","src_lightmap_index","dst_lightmap_index","remove_degenerates"])
props("LightmassPrimitiveSettings", unreal.LightmassPrimitiveSettings, ["use_two_sided_lighting","shadow_indirect_only","diffuse_boost","use_emissive_for_static_lighting"])
props("LightmassWorldInfoSettings", unreal.LightmassWorldInfoSettings, ["compress_lightmaps","volumetric_lightmap_detail_cell_size","volumetric_lightmap_maximum_brick_memory_mb","static_lighting_level_scale"])
# class default objects for non-structs
def cdo_props(label, cls, names):
    try: o = unreal.get_default_object(cls)
    except Exception as e:
        print("SPIKE %s = ABSENT (cdo: %s)" % (label, e)); return
    for n in names:
        try: o.get_editor_property(n); P(label+"."+n, True)
        except Exception: P(label+"."+n, False)
cdo_props("StaticMeshComponent", unreal.StaticMeshComponent, ["lightmass_settings","override_light_map_res","overridden_light_map_res"])
try:
    c = unreal.get_default_object(unreal.StaticMeshComponent)
    ls = c.get_editor_property("lightmass_settings")
    ls.set_editor_property("use_two_sided_lighting", True)
    c.set_editor_property("lightmass_settings", ls)
    print("SPIKE StaticMeshComponent.lightmass_settings set_editor_property(struct) = works on CDO; readback=%s" % c.get_editor_property("lightmass_settings").get_editor_property("use_two_sided_lighting"))
except Exception as e:
    print("SPIKE StaticMeshComponent.lightmass_settings set = FAILED %s" % e)
cdo_props("WorldSettings", unreal.WorldSettings, ["packed_light_and_shadow_map_texture_size"])
P("unreal.LightingBuildInfo", hasattr(unreal,"LightingBuildInfo"))
P("unreal.MapBuildDataRegistry", hasattr(unreal,"MapBuildDataRegistry"))
cdo_props("GLTFExportOptions", unreal.GLTFExportOptions, ["export_lightmaps"]) if hasattr(unreal,"GLTFExportOptions") else print("SPIKE unreal.GLTFExportOptions = ABSENT")
cdo_props("DatasmithStaticMeshImportOptions", unreal.DatasmithStaticMeshImportOptions, ["min_lightmap_resolution","max_lightmap_resolution","generate_lightmap_u_vs"]) if hasattr(unreal,"DatasmithStaticMeshImportOptions") else print("SPIKE unreal.DatasmithStaticMeshImportOptions = ABSENT")
print("SPIKE Lightmass/Lightmap classes = %s" % [n for n in dir(unreal) if "lightmass" in n.lower() or "lightmap" in n.lower()])
print("SPIKE DONE")
