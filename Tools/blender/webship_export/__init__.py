"""WebShip Export: Blender scene -> USD + webship_blender.json for WebShip.

The work lives in `exporter.py` (and the bpy-free `sidecar.py`); this file is only the
button.  Headless: Tools/blender/export_blend.py.
"""
bl_info = {
    "name": "WebShip Export",
    "author": "WebShip",
    "version": (0, 1, 0),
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
                rep = exporter.export(out, context.scene)
            finally:
                context.window.cursor_set('DEFAULT')
            if not rep["ok"]:
                self.report({'ERROR'}, "; ".join(rep["errors"])[:300] or "export failed")
                return {'CANCELLED'}
            c = rep["counts"]
            self.report({'INFO'}, "Exported %d objects, %d frozen, %d UV maps added -> %s"
                        % (c["objects_in_sidecar"], c["frozen"], c["uv_maps_added"], out))
            return {'FINISHED'}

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

    _classes = (WEBSHIP_OT_export, WEBSHIP_PT_panel)

    def register():
        bpy.types.Scene.webship_out_dir = bpy.props.StringProperty(
            name="Output folder", subtype='DIR_PATH', default="",
            description="Where the USD, textures, sidecar and report are written")
        for c in _classes:
            bpy.utils.register_class(c)

    def unregister():
        for c in reversed(_classes):
            bpy.utils.unregister_class(c)
        del bpy.types.Scene.webship_out_dir
