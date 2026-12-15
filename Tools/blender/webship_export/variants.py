"""WebShip for Blender, Variants: the material variant groups and grabbable objects of a scene, edited in the sidebar
(tab WebShip > Variants), stored in the .blend (Scene.webship_variants) and exported in the sidecar (`variants`, see
variants_spec.py for the contract and why option materials travel on swatches).

A group = a target material (the surface to swap: every mesh slot wearing it) + options (other materials; the first,
material None, is the target as it is). The baked lighting is kept on a swap: the lightmap is the light arriving on the
mesh, the material only changes what the surface does with it (the viewer remakes the slot's material with the same
lightmap; merge_static / cull_small keep the targets' meshes apart so a swap reaches them).

The property classes register on their own (register_props) so Tools/blender/from_webship.py, which runs with
--factory-startup (no add-on), can write the groups an Unreal scene brought (its variants.json) into the .blend it makes.
"""
import bpy

from . import variants_spec as vs


# ---------------------------------------------------------------- data (stored in the .blend)

class WebShipVariantOption(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", description="The option's label in the viewer's menu")
    # None = the target as it is (the original). A pointer property is a real user of the material: an option material
    # nothing in the scene wears survives save / reload (an orphan would be purged)
    material: bpy.props.PointerProperty(type=bpy.types.Material, name="Material",
                                        description="The material this option puts on the target's slots (empty: the original)")


class WebShipVariantGroup(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", description="The group's title in the viewer's menu")
    target: bpy.props.PointerProperty(type=bpy.types.Material, name="Target",
                                      description="The material to swap: every mesh slot wearing it")
    options: bpy.props.CollectionProperty(type=WebShipVariantOption)
    active_option: bpy.props.IntProperty(default=0)
    default: bpy.props.IntProperty(name="Default", default=0, min=0,
                                   description="The option shown when the scene opens")


class WebShipGrabPattern(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Pattern",
                                   description="Object name, or a wildcard (* ?): matching objects can be picked up in VR")


class WebShipVariants(bpy.types.PropertyGroup):
    groups: bpy.props.CollectionProperty(type=WebShipVariantGroup)
    active_group: bpy.props.IntProperty(default=0)
    grabbable: bpy.props.CollectionProperty(type=WebShipGrabPattern)
    active_grab: bpy.props.IntProperty(default=0)
    pick: bpy.props.PointerProperty(type=bpy.types.Material, name="Material",
                                    description="A material to add as an option of the active group")


PROP_CLASSES = (WebShipVariantOption, WebShipVariantGroup, WebShipGrabPattern, WebShipVariants)


def register_props():
    """The property classes and Scene.webship_variants; safe to call twice (from_webship, then the add-on)."""
    for c in PROP_CLASSES:
        if not getattr(c, "is_registered", False):
            bpy.utils.register_class(c)
    if not hasattr(bpy.types.Scene, "webship_variants"):
        bpy.types.Scene.webship_variants = bpy.props.PointerProperty(type=WebShipVariants)


def unregister_props():
    if hasattr(bpy.types.Scene, "webship_variants"):
        del bpy.types.Scene.webship_variants
    for c in reversed(PROP_CLASSES):
        if getattr(c, "is_registered", False):
            bpy.utils.unregister_class(c)


# ---------------------------------------------------------------- editing (operators and from_webship share these)

def add_group(scene, target, name=None):
    """A group for `target` (a Material), with the Original option; an existing group for it is returned instead.
    -> (group, created)."""
    v = scene.webship_variants
    for i, g in enumerate(v.groups):
        if g.target == target:
            v.active_group = i
            return g, False
    g = v.groups.add()
    g.name = vs.unique_name(name or vs.default_group_name(target.name if target else None), [x.name for x in v.groups][:-1])
    g.target = target
    o = g.options.add()
    o.name = vs.ORIGINAL
    v.active_group = len(v.groups) - 1
    return g, True


def add_option(group, material, name=None):
    """Adds `material` as an option of `group` unless it is the target or already there. -> the option or None."""
    if material is None or material == group.target or any(o.material == material for o in group.options):
        return None
    o = group.options.add()
    o.name = vs.unique_name(name or vs.short_name(material.name), [x.name for x in group.options][:-1])
    o.material = material
    group.active_option = len(group.options) - 1
    return o


def plain_groups(scene):
    """The scene's groups as plain dicts with material NAMES (what the sidecar carries)."""
    out = []
    for g in scene.webship_variants.groups:
        out.append({"name": g.name, "target": g.target.name if g.target else None, "default": g.default,
                    "options": [{"name": o.name, "material": o.material.name if o.material else None}
                                for o in g.options]})
    return out


def _target_uv_density(scene, target):
    """(world area m2, UV area) of the faces wearing `target` on the scene's meshes (first UV map), for the swatch size."""
    world = uv = 0.0
    unit = scene.unit_settings.scale_length or 1.0
    for o in scene.objects:
        if o.type != "MESH" or o.hide_render or not o.data.uv_layers:
            continue
        slots = [i for i, s in enumerate(o.material_slots) if s.material == target]
        if not slots:
            continue
        me = o.data
        lay = me.uv_layers[0].data
        sc = o.matrix_world.to_scale()
        f = abs(sc[0] * sc[1] * sc[2]) ** (2.0 / 3.0) * unit * unit
        for p in me.polygons:
            if p.material_index not in slots:
                continue
            world += p.area * f
            co = [lay[li].uv for li in p.loop_indices]
            a = 0.0
            for k in range(1, len(co) - 1):                 # fan triangulation of the UV polygon
                a += abs((co[k].x - co[0].x) * (co[k + 1].y - co[0].y) - (co[k + 1].x - co[0].x) * (co[k].y - co[0].y)) / 2
            uv += a
    return world, uv


def add_swatches(scene, undo, report):
    """The export's material library: one swatch (a square quad, UV 0..1, `LIBRARY_PREFIX` name, `LIBRARY_PROPERTY`)
    per option material, linked to the scene so the material bake and the USD see it. Its side is the target's metres
    per UV unit (swatch_side_m), so a UV-space bake gets the resolution it would get on the target. The swatches sit at
    the origin; the export unlinks them after the USD (hide_swatches) and `undo` removes them. -> [swatch objects]."""
    if not hasattr(scene, "webship_variants"):
        return []
    v = scene.webship_variants
    made, sides = [], {}
    for g in v.groups:
        if g.target is None:
            continue
        for o in g.options:
            m = o.material
            if m is None or m == g.target or m.name in sides:
                continue
            sides[m.name] = vs.swatch_side_m(*_target_uv_density(scene, g.target))
            n = len(made)
            me = bpy.data.meshes.new(vs.LIBRARY_PREFIX + str(n))
            s = sides[m.name] / 2.0
            me.from_pydata([(-s, -s, 0.0), (s, -s, 0.0), (s, s, 0.0), (-s, s, 0.0)], [], [(0, 1, 2, 3)])
            uv = me.uv_layers.new(name="UVMap")
            for li, (a, b) in zip(range(4), ((0, 0), (1, 0), (1, 1), (0, 1))):
                uv.data[li].uv = (a, b)
            me.materials.append(m)
            ob = bpy.data.objects.new(vs.LIBRARY_PREFIX + str(n), me)
            ob[vs.LIBRARY_PROPERTY] = m.name
            scene.collection.objects.link(ob)
            made.append(ob)
            undo.append(lambda ob=ob, me=me: (bpy.data.objects.remove(ob, do_unlink=True), bpy.data.meshes.remove(me)))
    if made:
        scene.view_layers[0].update()
        report.setdefault("variants", {})["swatches"] = [{"object": o.name, "material": o[vs.LIBRARY_PROPERTY],
                                                          "side_m": sides[o[vs.LIBRARY_PROPERTY]]} for o in made]
    return made


def hide_swatches(scene, swatches):
    """Out of the scene once the USD is written (the probes' room finder and the look must not see them); the objects
    stay until the export's undo removes them (the material bake's undo still restores their slots)."""
    for o in swatches:
        try:
            if o.name in scene.collection.objects:
                scene.collection.objects.unlink(o)
        except ReferenceError:
            pass
    if swatches:
        scene.view_layers[0].update()


def sidecar_variants(scene, swatches, prim_of, groups=None):
    """The sidecar's `variants` (variants_spec.sidecar_block) from the scene; prim_of(object name) -> the swatch's Xform
    prim path; groups: plain_groups read BEFORE the material bake (it renames a baked original '<name>__ws_src' while
    its Principled duplicate takes the name, until the export's undo). None when the scene has neither groups nor
    grabbable patterns."""
    if not hasattr(scene, "webship_variants"):
        return None
    v = scene.webship_variants
    groups = plain_groups(scene) if groups is None else groups
    pats = [p.name for p in v.grabbable]
    if not groups and not pats:
        return None
    lib = [{"material": o[vs.LIBRARY_PROPERTY], "object": o.name, "prim": prim_of(o.name)} for o in swatches]
    return vs.sidecar_block(groups, pats, lib)


# ---------------------------------------------------------------- operators

def _group(context):
    v = context.scene.webship_variants
    return v.groups[v.active_group] if 0 <= v.active_group < len(v.groups) else None


class WEBSHIP_OT_variant_group_add(bpy.types.Operator):
    bl_idname = "webship.variant_group_add"
    bl_label = "Add group from selection"
    bl_description = ("A variant group for the active object's active material slot: every slot wearing that material "
                      "is swapped by the group's options")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.active_material is not None

    def execute(self, context):
        o = context.active_object
        g, created = add_group(context.scene, o.active_material)
        self.report({'INFO'}, ("Group %s added for %s" if created else "%s already swaps %s") % (g.name, o.active_material.name))
        return {'FINISHED'}


class WEBSHIP_OT_variant_option_add(bpy.types.Operator):
    bl_idname = "webship.variant_option_add"
    bl_label = "Add options"
    bl_description = ("Add materials as options of the active group: the material named here, else every material of "
                      "the selected objects (the target itself and those already listed are skipped)")
    bl_options = {'REGISTER', 'UNDO'}
    material: bpy.props.StringProperty(default="")

    @classmethod
    def poll(cls, context):
        return _group(context) is not None

    def execute(self, context):
        g = _group(context)
        if self.material:
            mats = [bpy.data.materials.get(self.material)]
        else:
            mats = []
            for o in context.selected_objects:
                for s in getattr(o, "material_slots", []):
                    if s.material is not None and s.material not in mats:
                        mats.append(s.material)
        added = [m.name for m in mats if m is not None and add_option(g, m) is not None]
        self.report({'INFO'} if added else {'WARNING'},
                    ("%s: %d options added (%s)" % (g.name, len(added), ", ".join(added))) if added
                    else "No new material: pick one, or select objects wearing other materials")
        return {'FINISHED'}


class WEBSHIP_OT_variant_remove(bpy.types.Operator):
    bl_idname = "webship.variant_remove"
    bl_label = "Remove"
    bl_description = "Remove the active group (what='group'), its active option (what='option') or the active grabbable pattern"
    bl_options = {'REGISTER', 'UNDO'}
    what: bpy.props.EnumProperty(items=[("group", "Group", ""), ("option", "Option", ""), ("grab", "Grabbable", "")])

    def execute(self, context):
        v = context.scene.webship_variants
        if self.what == "group" and 0 <= v.active_group < len(v.groups):
            v.groups.remove(v.active_group)
            v.active_group = max(0, min(v.active_group, len(v.groups) - 1))
        elif self.what == "option":
            g = _group(context)
            if g is not None and 0 <= g.active_option < len(g.options):
                g.options.remove(g.active_option)
                if g.default >= len(g.options) or g.default == g.active_option:
                    g.default = 0
                elif g.default > g.active_option:
                    g.default -= 1
                g.active_option = max(0, min(g.active_option, len(g.options) - 1))
        elif self.what == "grab" and 0 <= v.active_grab < len(v.grabbable):
            v.grabbable.remove(v.active_grab)
            v.active_grab = max(0, min(v.active_grab, len(v.grabbable) - 1))
        return {'FINISHED'}


class WEBSHIP_OT_variant_move(bpy.types.Operator):
    bl_idname = "webship.variant_move"
    bl_label = "Move"
    bl_description = "Move the active group or option up or down (the menu's order)"
    bl_options = {'REGISTER', 'UNDO'}
    what: bpy.props.EnumProperty(items=[("group", "Group", ""), ("option", "Option", "")])
    step: bpy.props.IntProperty(default=-1)

    def execute(self, context):
        v = context.scene.webship_variants
        if self.what == "group":
            i, j = v.active_group, v.active_group + self.step
            if 0 <= i < len(v.groups) and 0 <= j < len(v.groups):
                v.groups.move(i, j)
                v.active_group = j
        else:
            g = _group(context)
            if g is None:
                return {'CANCELLED'}
            i, j = g.active_option, g.active_option + self.step
            if 0 <= i < len(g.options) and 0 <= j < len(g.options):
                g.options.move(i, j)
                g.active_option = j
                if g.default == i:                       # the default follows its option
                    g.default = j
                elif g.default == j:
                    g.default = i
        return {'FINISHED'}


class WEBSHIP_OT_variant_default(bpy.types.Operator):
    bl_idname = "webship.variant_default"
    bl_label = "Set as default"
    bl_description = "The active option is the one shown when the scene opens"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        g = _group(context)
        if g is None or not g.options:
            return {'CANCELLED'}
        g.default = g.active_option
        return {'FINISHED'}


class WEBSHIP_OT_grabbable_toggle(bpy.types.Operator):
    bl_idname = "webship.grabbable_toggle"
    bl_label = "Grabbable on / off"
    bl_description = ("The selected objects become grabbable in VR (their names added as patterns), or stop being "
                      "(their exact names removed; wildcard patterns are edited in the list)")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects)

    def execute(self, context):
        v = context.scene.webship_variants
        have = [p.name for p in v.grabbable]
        names = [o.name for o in context.selected_objects if o.type == "MESH" or o.instance_type == "COLLECTION"]
        on = any(n not in have for n in names)
        for n in names:
            if on and n not in have:
                v.grabbable.add().name = n
                have.append(n)
            elif not on and n in have:
                v.grabbable.remove(have.index(n))
                have.remove(n)
        self.report({'INFO'}, "%d objects %s" % (len(names), "grabbable" if on else "no longer grabbable"))
        return {'FINISHED'}


class WEBSHIP_UL_variant_groups(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False, icon='MATERIAL')
        row.label(text=(item.target.name if item.target else "(no target)") + "  %d" % len(item.options))


class WEBSHIP_UL_variant_options(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False, icon='CHECKMARK' if index == data.default else 'BLANK1')
        row.label(text=item.material.name if item.material else "(original)")


class WEBSHIP_UL_grab(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        layout.prop(item, "name", text="", emboss=False, icon='HAND')


class WEBSHIP_PT_variants(bpy.types.Panel):
    bl_label = "Variants"
    bl_idname = "WEBSHIP_PT_variants"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "WebShip"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        v = context.scene.webship_variants
        col = self.layout.column()
        col.operator("webship.variant_group_add", icon='ADD')
        row = col.row()
        row.template_list("WEBSHIP_UL_variant_groups", "", v, "groups", v, "active_group", rows=3)
        side = row.column(align=True)
        side.operator("webship.variant_remove", text="", icon='REMOVE').what = "group"
        op = side.operator("webship.variant_move", text="", icon='TRIA_UP'); op.what, op.step = "group", -1
        op = side.operator("webship.variant_move", text="", icon='TRIA_DOWN'); op.what, op.step = "group", 1
        g = _group(context)
        if g is not None:
            box = col.box().column()
            box.prop(g, "target")
            row = box.row()
            row.template_list("WEBSHIP_UL_variant_options", "", g, "options", g, "active_option", rows=3)
            side = row.column(align=True)
            side.operator("webship.variant_remove", text="", icon='REMOVE').what = "option"
            op = side.operator("webship.variant_move", text="", icon='TRIA_UP'); op.what, op.step = "option", -1
            op = side.operator("webship.variant_move", text="", icon='TRIA_DOWN'); op.what, op.step = "option", 1
            side.operator("webship.variant_default", text="", icon='CHECKMARK')
            if 0 <= g.active_option < len(g.options):
                box.prop(g.options[g.active_option], "material", text="Option")
            row = box.row(align=True)
            row.prop(v, "pick", text="")
            row.operator("webship.variant_option_add", text="Add").material = v.pick.name if v.pick else ""
            box.operator("webship.variant_option_add", text="Add from selected objects", icon='RESTRICT_SELECT_OFF').material = ""
        col.separator()
        col.label(text="Grabbable in VR")
        row = col.row()
        row.template_list("WEBSHIP_UL_grab", "", v, "grabbable", v, "active_grab", rows=2)
        row.column(align=True).operator("webship.variant_remove", text="", icon='REMOVE').what = "grab"
        col.operator("webship.grabbable_toggle", icon='HAND')


UI_CLASSES = (WEBSHIP_OT_variant_group_add, WEBSHIP_OT_variant_option_add, WEBSHIP_OT_variant_remove,
              WEBSHIP_OT_variant_move, WEBSHIP_OT_variant_default, WEBSHIP_OT_grabbable_toggle,
              WEBSHIP_UL_variant_groups, WEBSHIP_UL_variant_options, WEBSHIP_UL_grab, WEBSHIP_PT_variants)


def register():
    register_props()
    for c in UI_CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(UI_CLASSES):
        bpy.utils.unregister_class(c)
    unregister_props()
