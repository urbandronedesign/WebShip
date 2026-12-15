"""WebShip Export: Blender scene -> USD + webship_blender.json for WebShip.

The work lives in `exporter.py`, `material_bake.py`, `lightmap_uv.py`, `light_bake.py` (and the bpy-free
`sidecar.py`); this file is only the buttons.  The Variants section (material variant groups, grabbable objects) is
`variants.py` with its own panel.  Headless: Tools/blender/export_blend.py and
Tools/blender/bake_blend.py (the light bake; the button runs the same code in a background Blender).
"""
bl_info = {
    "name": "WebShip for Blender",
    "author": "WebShip",
    "version": (0, 3, 0),
    "blender": (4, 2, 0),
    "location": "3D View > Sidebar > WebShip",
    "description": "Export the scene to USD plus a sidecar for WebShip",
    "category": "Import-Export",
}

try:
    import bpy
except ImportError:          # the pure-Python tests import the package without Blender
    bpy = None

if bpy is not None:
    import os

    class WEBSHIP_OT_export(bpy.types.Operator):
        bl_idname = "webship.export"
        bl_label = "Export for WebShip"
        bl_description = ("Export this scene to USD with a WebShip sidecar. Works in memory: "
                          "the .blend is never saved")

        def execute(self, context):
            from . import exporter
            out = bpy.path.abspath(context.scene.webship_out_dir)
            if not out:
                self.report({'ERROR'}, "Choose an output folder first")
                return {'CANCELLED'}
            context.window.cursor_set('WAIT')
            try:
                rep = exporter.export(out, context.scene,
                                      lightmaps={"settings": context.scene.webship_lightmap_profile})
            finally:
                context.window.cursor_set('DEFAULT')
            if not rep["ok"]:
                self.report({'ERROR'}, "; ".join(rep["errors"])[:300] or "export failed")
                return {'CANCELLED'}
            c = rep["counts"]
            self.report({'INFO'}, "Exported %d objects, %d frozen, %d UV maps added -> %s"
                        % (c["objects_in_sidecar"], c["frozen"], c["uv_maps_added"], out))
            return {'FINISHED'}

    class WEBSHIP_OT_lightmap_uvs(bpy.types.Operator):
        bl_idname = "webship.lightmap_uvs"
        bl_label = "Make lightmap UVs"
        bl_description = ("Give every mesh in this scene a wsLightmap UV map, sized by the profile's texel density "
                          "and checked texel by texel (the export uses it; you may edit it and save)")
        bl_options = {'REGISTER', 'UNDO'}

        @classmethod
        def poll(cls, context):
            return context.mode == 'OBJECT'      # the UV operators switch the meshes in and out of Edit Mode

        def execute(self, context):
            from . import lightmap_uv
            context.window.cursor_set('WAIT')
            try:
                res = lightmap_uv.make_lightmap_uvs(
                    context.scene, lightmap_uv.settings_from(context.scene.webship_lightmap_profile), mode="refresh",
                    log=print)
            finally:
                context.window.cursor_set('DEFAULT')
            st = res["stats"]
            freeze = sum(1 for o in context.scene.objects if o.type == 'MESH' and lightmap_uv.needs_freeze(o))
            msg = "Lightmap UVs: %d meshes, %.2f M texels, %d not laid out%s" % (
                st["made"] + st["kept"], st["texels"] / 1e6, st["failed"] + st["linked"],
                ("; %d objects have modifiers that duplicate faces: the export freezes them and lays them out "
                 "again" % freeze) if freeze else "")
            for name, why in sorted(res["failed"].items()):
                print("WebShip lightmap UVs: %s: %s" % (name, why))
            self.report({'WARNING'} if res["failed"] else {'INFO'}, msg)
            return {'FINISHED'}

    class WEBSHIP_OT_bake_lighting(bpy.types.Operator):
        bl_idname = "webship.bake_lighting"
        bl_label = "Bake lighting (Cycles)"
        bl_description = ("Bake this scene's lighting with Cycles into lightmap atlases (EXR + bake.json in "
                          "<folder>/cycles). Runs in a background Blender on a saved copy: this file is not changed")

        _proc = None
        _timer = None
        _log = None
        _out = None

        @classmethod
        def poll(cls, context):
            return context.mode == 'OBJECT' and bool(context.scene.webship_out_dir)

        def execute(self, context):
            import json
            import subprocess
            import tempfile
            from . import light_bake
            out = os.path.join(bpy.path.abspath(context.scene.webship_out_dir), "cycles")
            os.makedirs(out, exist_ok=True)
            tmp = tempfile.mkdtemp(prefix="webship_lightbake_")
            copy = os.path.join(tmp, "scene.blend")
            # the copy keeps relative paths to libraries and textures valid from the temp folder
            bpy.ops.wm.save_as_mainfile(filepath=copy, copy=True, relative_remap=True)
            from . import exporter
            # the compute type (OptiX, CUDA, ...) is a user preference the background Blender (--factory-startup)
            # does not have: it travels in the job. The scene's render settings travel in the saved copy itself
            job = {"out_dir": out, "preset": context.scene.webship_bake_preset, "scene": context.scene.name,
                   "lightmaps": context.scene.webship_lightmap_profile, "blend": bpy.data.filepath or None,
                   "compute_type": exporter.cycles_compute_type()}
            job_path = os.path.join(tmp, "job.json")
            with open(job_path, "w", encoding="utf-8") as f:
                json.dump(job, f, indent=1)
            pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            expr = ("import sys, os; sys.path.insert(0, %r); from %s import light_bake as B; "
                    "c, l = B.run_job_file(%r); print(l); sys.stdout.flush(); os._exit(c)"
                    % (pkg_parent, os.path.basename(os.path.dirname(os.path.abspath(__file__))), job_path))
            self._log = os.path.join(tmp, "bake.log")
            self._out = out
            # -Y: no auto-run scripts in the copy; --factory-startup: the user's add-ons and device prefs untouched
            self._proc = subprocess.Popen([bpy.app.binary_path, "-b", "-Y", "--factory-startup", copy,
                                           "--python-expr", expr], stdout=open(self._log, "w", encoding="utf-8"),
                                          stderr=subprocess.STDOUT)
            self._tag = light_bake.PASS_TAG
            self._ptag = light_bake.PROGRESS_TAG
            self._timer = context.window_manager.event_timer_add(1.0, window=context.window)
            context.window_manager.modal_handler_add(self)
            self.report({'INFO'}, "Light bake started (%s): log %s" % (job["preset"], self._log))
            return {'RUNNING_MODAL'}

        def modal(self, context, event):
            if event.type != 'TIMER':
                return {'PASS_THROUGH'}
            lines = []
            try:
                with open(self._log, encoding="utf-8", errors="replace") as f:
                    lines = f.read().splitlines()
            except OSError:
                pass
            prog = [l for l in lines if l.startswith(self._ptag)]
            if prog:
                context.workspace.status_text_set("WebShip light bake: " + prog[-1][len(self._ptag) + 1:])
            if self._proc.poll() is None:
                return {'PASS_THROUGH'}
            context.window_manager.event_timer_remove(self._timer)
            context.workspace.status_text_set(None)
            last = [l for l in lines if l.startswith(self._tag)]
            msg = last[-1] if last else "%s FAIL no result line (see %s)" % (self._tag, self._log)
            ok = " PASS " in msg
            self.report({'INFO'} if ok else {'ERROR'}, msg[len(self._tag) + 1:][:400])
            return {'FINISHED'} if ok else {'CANCELLED'}

    class WEBSHIP_PT_panel(bpy.types.Panel):
        bl_label = "WebShip Export"
        bl_idname = "WEBSHIP_PT_panel"
        bl_space_type = 'VIEW_3D'
        bl_region_type = 'UI'
        bl_category = "WebShip"

        def draw(self, context):
            col = self.layout.column()
            col.prop(context.scene, "webship_out_dir", text="Folder")
            col.operator("webship.export", icon='EXPORT')
            col.separator()
            col.prop(context.scene, "webship_lightmap_profile", text="Lightmaps")
            col.operator("webship.lightmap_uvs", icon='UV')
            col.separator()
            col.prop(context.scene, "webship_bake_preset", text="Bake")
            _draw_bake_settings(col, context)
            col.operator("webship.bake_lighting", icon='LIGHT_SUN')

    def _draw_bake_settings(col, context):
        """What the light bake will use, read from the scene (preset "scene") or the preset: compact, read-only."""
        from . import exporter, light_bake
        scene = context.scene
        cy = getattr(scene, "cycles", None)
        preset = scene.webship_bake_preset
        box = col.box().column(align=True)
        box.scale_y = 0.8
        if cy is None:
            box.label(text="Cycles is not enabled", icon='ERROR')
            return
        if preset == "scene":
            ct = exporter.cycles_compute_type()
            dev = "CPU" if cy.device == "CPU" else "GPU %s" % (ct or "(best found)")
            box.label(text="Samples %d, %s" % (cy.samples, dev))
            if cy.use_adaptive_sampling:
                box.label(text="Bakes take every sample (no adaptive)")
            den = "on" if cy.use_denoising else "off"
        else:
            p = light_bake.PRESETS[preset]
            box.label(text="Samples %d, best GPU" % p["samples"])
            den = "on"
        box.label(text="Bounces %d: diffuse %d, glossy %d, transm. %d"
                  % (cy.max_bounces, cy.diffuse_bounces, cy.glossy_bounces, cy.transmission_bounces))
        box.label(text="Clamp direct %g, indirect %g" % (cy.sample_clamp_direct, cy.sample_clamp_indirect))
        box.label(text="Denoise %s (per lightmap chart)" % den)
        box.label(text="Edit them in Render Properties", icon='INFO')

    _classes = (WEBSHIP_OT_export, WEBSHIP_OT_lightmap_uvs, WEBSHIP_OT_bake_lighting, WEBSHIP_PT_panel)

    def register():
        bpy.types.Scene.webship_out_dir = bpy.props.StringProperty(
            name="Output folder", subtype='DIR_PATH', default="",
            description="Where the USD, textures, sidecar and report are written")
        bpy.types.Scene.webship_lightmap_profile = bpy.props.EnumProperty(
            name="Lightmap density", default="interior",
            items=[("interior", "Interior", "Structure 16-40, props 8-20 texels per metre"),
                   ("exterior", "Exterior", "Structure 8-40, props 4-16 texels per metre"),
                   ("large_site", "Large site", "Structure 4-32, props 2-12 texels per metre"),
                   ("product", "Product", "Structure 32-80, props 24-64 texels per metre")],
            description="The scene profile whose texel density bands size each mesh's lightmap (as WebShip's "
                        "lighting step does)")
        bpy.types.Scene.webship_bake_preset = bpy.props.EnumProperty(
            name="Bake settings", default="scene",
            items=[("scene", "Scene render", "This scene's Render Properties: samples, device, denoise, light paths "
                                             "and clamps; the light's direction and texel density by importance, as "
                                             "Production"),
                   ("preview", "Preview", "64 samples, texel density by size bands: minutes, to judge the lightmap "
                                          "resolution"),
                   ("production", "Production", "512 samples, the light's direction, texel density by importance (where "
                                                "the scene's cameras look and the light changes)"),
                   ("final", "Final", "2048 samples, the light's direction, texel density by importance")],
            description="Where Bake lighting takes its samples and denoising from: the scene's render settings, or a "
                        "preset (the light paths and clamps are the scene's either way)")
        for c in _classes:
            bpy.utils.register_class(c)
        from . import variants          # the Variants section (its own panel, below this one) + Scene.webship_variants
        variants.register()

    def unregister():
        from . import variants
        variants.unregister()
        for c in reversed(_classes):
            bpy.utils.unregister_class(c)
        del bpy.types.Scene.webship_out_dir
        del bpy.types.Scene.webship_lightmap_profile
        del bpy.types.Scene.webship_bake_preset
