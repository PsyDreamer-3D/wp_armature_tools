# SPDX-License-Identifier: GPL-2.0-or-later

import math
import textwrap

import bpy

from ..core.utils import find_armature_with_bone, get_armature_object


class WPAT_OT_assign_automatic_from_bones(bpy.types.Operator):
    """Set the weights of the groups matching the attached armatures selected bones, using the distance between the vertices and the bones"""
    bl_idname = "wpat.assign_automatic_from_bones"
    bl_label = "Assign Automatic Weights"
    bl_options = {'REGISTER', 'UNDO'}
    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH' and get_armature_object(context) is not None

    def execute(self, context):
        return bpy.ops.paint.weight_from_bones(type='AUTOMATIC')


class WPAT_OT_assign_automatic_from_envelopes(bpy.types.Operator):
    """Set weights from envelopes with user defined radius."""
    bl_idname = "wpat.assign_automatic_from_envelopes"
    bl_label = "Assign Envelope Weights"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH' and get_armature_object(context) is not None

    def execute(self, context):
        return bpy.ops.paint.weight_from_bones(type='ENVELOPES')


class WPAT_OT_normalize_all_weights(bpy.types.Operator):
    """Normalize all vertex groups on the active mesh so they sum to 1"""
    bl_idname = "wpat.normalize_all_weights"
    bl_label = "Normalize All Weights"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH' and len(obj.vertex_groups) > 0

    def execute(self, context):
        bpy.ops.object.vertex_group_normalize_all(lock_active=False)
        self.report({'INFO'}, "All vertex groups normalized.")
        return {'FINISHED'}


# Edit Armature > Subdivide produces exactly collinear segments, so this only
# needs to absorb float error. Kept tight on purpose: rigs often give a knee or
# elbow a few degrees of IK pre-bend, and that joint must end the chain.
_COLLINEAR_COS = math.cos(math.radians(0.1))


def _continues_chain(parent, child, axis):
    """True if child carries on parent's segment: pointing along the chain axis,
    and attached at parent's tail (connected, or unconnected with its head on
    the tail, which is how hand-built straight chains often end up)."""
    direction = child.tail_local - child.head_local
    if direction.length < 1e-6:
        return False
    if direction.normalized().dot(axis) < _COLLINEAR_COS:
        return False
    if child.use_connect:
        return True
    gap_tol = 1e-4 * max((parent.tail_local - parent.head_local).length, 1e-6)
    return (child.head_local - parent.tail_local).length <= gap_tol


def _chain_by_name(arm, base_name):
    """[base_name, base_name.001, base_name.002, …] for as long as those bones
    exist. This is how Rigify names a limb's deform segments (DEF-upper_arm.L,
    DEF-upper_arm.L.001, …: every segment is created with the same name and
    Blender's unique-naming appends the number), and also what Edit Armature >
    Subdivide produces."""
    if base_name not in arm.bones:
        return []
    chain = [base_name]
    i = 1
    while f"{base_name}.{i:03d}" in arm.bones:
        chain.append(f"{base_name}.{i:03d}")
        i += 1
    return chain


def _chain_by_hierarchy(arm, base_name):
    """The straight run of bones starting at base_name, ignoring names.

    Walks tip-ward only: the source group carries the first segment's name, so
    anything root-ward isn't part of what gets split. Each step needs exactly
    one child continuing the segment. Collinearity is checked against the
    first bone's axis rather than the previous bone's, so slight per-joint
    drift can't add up to a bend. A bent joint (the knee after a subdivided
    thigh), or two candidate children, ends the chain.
    """
    bone = arm.bones.get(base_name)
    if bone is None:
        return []
    axis = bone.tail_local - bone.head_local
    if axis.length < 1e-6:
        return [bone.name]
    axis.normalize()

    chain = [bone]
    while True:
        nxt = [c for c in chain[-1].children if _continues_chain(chain[-1], c, axis)]
        if len(nxt) != 1:
            break
        chain.append(nxt[0])
    return [b.name for b in chain]


def _detect_chain(arm, base_name):
    """Naming first, since that's the Rigify layout this operator was built
    for and it's unambiguous when it matches. The hierarchy walk is the
    fallback for renamed segments or rigs with their own naming scheme.
    Empty if base_name isn't a bone."""
    named = _chain_by_name(arm, base_name)
    if len(named) >= 2:
        return named
    return _chain_by_hierarchy(arm, base_name)


def _split_armature(context, source_vg, bone_names=()):
    """The armature whose bones the split targets. With several Armature
    modifiers on the mesh, the first one's rig is often not the one holding
    the source group's bone (a body rig listed before a hair rig), so look for
    the bone by name: the source group first, then the first hand-typed chain
    bone. Fall back to the first linked armature so validation can still say
    which bones are missing and where."""
    for name in (source_vg, *bone_names[:1]):
        arm_obj = find_armature_with_bone(context, name)
        if arm_obj is not None:
            return arm_obj
    return get_armature_object(context)


def _clicked_bone_without_group(context):
    """Name of the bone Ctrl+clicked in Weight Paint if it has no vertex group
    on the active mesh, else None.

    Clicking a bone in Weight Paint makes its vertex group active, but only if
    the group exists (vgroup_select_by_name in pose_select.cc). Otherwise the
    previously active group stays active, and an operator that targets the
    active group's bone would silently act on a bone the user didn't click.

    Only the no-group case is caught. A clicked bone that does have a group,
    with a different group picked in the Vertex Groups list afterward, is a
    deliberate choice and is left alone. context.pose_object is only set while
    Weight Paint's bone selection is in use, so without it nothing was clicked.
    """
    if context.pose_object is None or context.active_pose_bone is None:
        return None
    name = context.active_pose_bone.name
    if name in context.active_object.vertex_groups:
        return None
    return name


def _refuse_clicked_bone_without_group(op, context):
    """Report and return True if invoke() should stop (see
    _clicked_bone_without_group)."""
    name = _clicked_bone_without_group(context)
    if name is None:
        return False
    vg = context.active_object.vertex_groups.active
    active = f" (the active group is still '{vg.name}')" if vg else ""
    op.report(
        {'ERROR'},
        f"Selected bone '{name}' has no vertex group{active}. "
        f"Select a bone that has one, or create a '{name}' group first",
    )
    return True


def _on_source_vg_changed(self, context):
    # Re-detect whenever Source VG changes (including the assignment in
    # invoke()), so the Bone Chain field never shows the chain of a group the
    # user has since switched away from. Overwrites a hand-typed chain on
    # purpose: a new source group invalidates it.
    arm_obj = _split_armature(context, self.source_vg)
    if arm_obj is None:
        return
    self.bone_chain = ", ".join(_detect_chain(arm_obj.data, self.source_vg))


def _chain_problem(source_vg, names):
    """User-facing explanation when the chain is too short to split, else None.
    Shared by draw() (shown before OK is pressed) and execute() (report)."""
    if not names:
        return (
            f"No bone named '{source_vg}': the source group's name must match "
            f"the first bone of the chain, or list the bones manually"
        )
    if len(names) == 1:
        return (
            f"'{names[0]}' has no '{names[0]}.001' or straight, attached child to split into. "
            f"To cut it, use Subdivide Bone & Split Weights instead, "
            f"or list 2+ bones manually"
        )
    return None


class WPAT_OT_split_coaxial_weights(bpy.types.Operator):
    """Split a vertex group across a chain of existing bones, by each vertex's position along the chain.
The chain is the bone named like the group plus its <name>.001, <name>.002 segments (Rigify, Subdivide), or else its straight run of child bones"""
    # bl_idname and the class name intentionally don't match bl_label: the
    # operator was once labeled "Split Coaxial Weights", and the ID stays as-is
    # so users' keymaps, Quick Favorites and scripts that call it still resolve.
    bl_idname = "wpat.split_coaxial_weights"
    bl_label = "Split Weights Along Bone Chain"
    bl_options = {'REGISTER', 'UNDO'}

    # The update callback also fires for bpy.ops kwargs. Keep source_vg declared
    # before bone_chain: in 5.3.1 an explicit bone_chain= kwarg survived in
    # either argument order with this declaration order, i.e. the callback
    # ran first and the explicit chain then overwrote it.
    source_vg: bpy.props.StringProperty(name="Source VG", update=_on_source_vg_changed)
    bone_chain: bpy.props.StringProperty(
        name="Bone Chain",
        description="Comma-separated bone names in axis order (auto-detected from the Source VG's bone: <name>.001, <name>.002 segments, or else its straight run of child bones)",
    )

    blend_width: bpy.props.FloatProperty(
        name="Blend Width",
        description=(
            "Width of the soft transition zone at the split point, as a fraction of the "
            "combined bone axis length. 0 = hard cut."
        ),
        min=0.0, max=0.5, default=0.05, subtype='FACTOR',
    )
    smooth_iterations: bpy.props.IntProperty(
        name="Smooth Iterations",
        description=(
            "Edge-topology-aware smoothing passes applied to the split boundary. "
            "0 = off. Uses the same uniform Laplacian as Blender's Weight Paint smooth."
        ),
        min=0, max=10, default=0,
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        if not (obj and obj.type == 'MESH' and obj.vertex_groups.active):
            return False
        return get_armature_object(context) is not None

    def invoke(self, context, event):
        # Guarded in invoke() only: that's the click-then-run path. Scripts and
        # the redo panel go straight to execute() and name their source group
        # explicitly, so a stale bone selection means nothing there.
        if _refuse_clicked_bone_without_group(self, context):
            return {'CANCELLED'}
        active_vg = context.active_object.vertex_groups.active
        # Fires _on_source_vg_changed, which fills bone_chain.
        self.source_vg = active_vg.name if active_vg else ""
        return context.window_manager.invoke_props_dialog(self, width=380)

    def draw(self, context):
        obj     = context.active_object
        layout  = self.layout
        names   = self._parse_chain(self.bone_chain)
        arm_obj = _split_armature(context, self.source_vg, names)

        layout.prop_search(self, "source_vg", obj, "vertex_groups", text="Source VG")
        layout.prop(self, "bone_chain", text="Bone Chain")
        layout.label(text="Comma-separated, in axis order", icon='INFO')
        # With several Armature modifiers it isn't obvious which rig is used.
        layout.label(text=f"Armature: {arm_obj.name}", icon='ARMATURE_DATA')

        # Show per-bone validity at a glance.
        arm = arm_obj.data
        if names:
            layout.separator(factor=0.5)
            col = layout.column(align=True)
            for name in names:
                row = col.row()
                if name in arm.bones:
                    row.label(text=name, icon='BONE_DATA')
                else:
                    row.label(text=f"{name}  (not found)", icon='ERROR')

        # Explain a short chain up front rather than only failing on OK. The
        # message is long for one label row, so let it wrap.
        problem = _chain_problem(self.source_vg, names)
        if problem:
            layout.separator(factor=0.5)
            box = layout.box().column(align=True)
            for i, line in enumerate(textwrap.wrap(problem, 55)):
                box.label(text=line, icon='ERROR' if i == 0 else 'BLANK1')

        layout.separator(factor=0.5)
        layout.prop(self, "blend_width")
        layout.prop(self, "smooth_iterations")

    # ------------------------------------------------------------------

    @staticmethod
    def _parse_chain(bone_chain_str):
        """Return the list of stripped, non-empty bone name strings."""
        return [n.strip() for n in bone_chain_str.split(",") if n.strip()]

    @staticmethod
    def _do_split_chain(obj, arm_obj, source_vg_name, bone_names, blend_width=0.0):
        """Distribute source_vg_name's weights across N bones along their shared axis.

        Bones are sorted by their head position along the axis so the caller
        does not need to supply them in a particular order.  For each vertex
        in the source group the function finds the bone segment whose
        [head … tail] interval (projected onto the axis) contains the vertex
        and assigns the weight to that bone's vertex group.  The source group
        is cleared of any vertex that was redistributed.

        blend_width controls the half-width of a smoothstep transition zone at each
        internal split threshold (as a fraction of the total axis length), splitting
        a vertex's weight smoothly between the two bones on either side. 0 = hard cut.
        Assumes each segment is wider than blend_width; thinner segments may not blend
        against both neighbours correctly.

        Returns (counts, sorted_bone_names) on success — counts is a dict
        {bone_name: vertex_count} and sorted_bone_names is bone_names reordered along
        the axis (needed by the caller to smooth adjacent boundaries in order).
        Returns None when prerequisites are missing (silent — used for the mirrored
        pass).
        """
        arm = arm_obj.data

        if source_vg_name not in obj.vertex_groups:
            return None

        bones = []
        for name in bone_names:
            if name not in arm.bones:
                return None
            bones.append(arm.bones[name])

        if len(bones) < 2:
            return None

        # Combined axis: first-bone head → last-bone tail (in armature local space).
        # Bones are sorted by the projection of their head onto this direction so
        # the algorithm is independent of the order they were entered.
        p_start = bones[0].head_local.copy()
        p_end   = bones[-1].tail_local.copy()
        axis    = p_end - p_start
        axis_len_sq = axis.dot(axis)

        if axis_len_sq < 1e-10:
            return None

        def _head_t(bone):
            return (bone.head_local - p_start).dot(axis) / axis_len_sq

        bones_sorted = sorted(bones, key=_head_t)

        # Recompute axis endpoints from the sorted list (sorting may swap them).
        p_start = bones_sorted[0].head_local.copy()
        p_end   = bones_sorted[-1].tail_local.copy()
        axis    = p_end - p_start
        axis_len_sq = axis.dot(axis)

        # Split thresholds: t value at each bone's tail except the last.
        split_ts = [
            (bone.tail_local - p_start).dot(axis) / axis_len_sq
            for bone in bones_sorted[:-1]
        ]

        # Ensure destination VGs exist for every bone in the chain.
        dest_vgs = []
        for bone in bones_sorted:
            if bone.name in obj.vertex_groups:
                dest_vgs.append(obj.vertex_groups[bone.name])
            else:
                dest_vgs.append(obj.vertex_groups.new(name=bone.name))

        source_vg = obj.vertex_groups[source_vg_name]
        mesh_to_arm = arm_obj.matrix_world.inverted() @ obj.matrix_world
        vg_idx = source_vg.index

        # Classify every vertex that belongs to the source group into a hard
        # segment bucket, keeping its axis position (t) for the blend pass below.
        classified = []   # [(vert_idx, weight, seg, t), ...]

        for vert in obj.data.vertices:
            w = None
            for g in vert.groups:
                if g.group == vg_idx:
                    w = g.weight
                    break
            if w is None or w == 0.0:
                continue

            v_arm = mesh_to_arm @ vert.co
            t     = (v_arm - p_start).dot(axis) / axis_len_sq

            # Walk the split thresholds to find the owning bone segment.
            seg = len(bones_sorted) - 1          # default: last bone
            for i, threshold in enumerate(split_ts):
                if t <= threshold:
                    seg = i
                    break

            classified.append((vert.index, w, seg, t))

        # Distribute weights per segment, splitting across an internal threshold's
        # smoothstep blend zone when the vertex falls within half_w of it.
        half_w = blend_width / 2.0
        vg_weights = [{} for _ in bones_sorted]   # vg_weights[seg][vert_idx] = weight

        for idx, w, seg, t in classified:
            blended = False
            if half_w > 0.0:
                # Right boundary of this segment (toward seg + 1).
                if seg < len(split_ts):
                    delta = t - split_ts[seg]              # <= 0 within this bucket
                    if delta > -half_w:
                        zone_t = (delta + half_w) / (2.0 * half_w)
                        blend  = zone_t * zone_t * (3.0 - 2.0 * zone_t)
                        vg_weights[seg][idx]     = vg_weights[seg].get(idx, 0.0)     + w * (1.0 - blend)
                        vg_weights[seg + 1][idx] = vg_weights[seg + 1].get(idx, 0.0) + w * blend
                        blended = True
                # Left boundary of this segment (toward seg - 1).
                if not blended and seg > 0:
                    delta = t - split_ts[seg - 1]          # > 0 within this bucket
                    if delta < half_w:
                        zone_t = (delta + half_w) / (2.0 * half_w)
                        blend  = zone_t * zone_t * (3.0 - 2.0 * zone_t)
                        vg_weights[seg][idx]     = vg_weights[seg].get(idx, 0.0)     + w * blend
                        vg_weights[seg - 1][idx] = vg_weights[seg - 1].get(idx, 0.0) + w * (1.0 - blend)
                        blended = True
            if not blended:
                vg_weights[seg][idx] = vg_weights[seg].get(idx, 0.0) + w

        # Flush all classified vertices from the source group first, then
        # write them into the correct destination groups.
        all_indices = [idx for idx, _, _, _ in classified]
        if all_indices:
            source_vg.remove(all_indices)

        counts = {}
        for bone, vg, weights in zip(bones_sorted, dest_vgs, vg_weights):
            n = 0
            for idx, w in weights.items():
                if w >= 1e-6:
                    vg.add([idx], w, 'REPLACE')
                    n += 1
            counts[bone.name] = n

        return counts, [b.name for b in bones_sorted]

    # ------------------------------------------------------------------

    @staticmethod
    def _smooth_boundaries(obj, vg_a, vg_b, iterations, factor=0.5):
        """Uniform graph Laplacian smooth over the boundary vertices of vg_a and vg_b.

        Only vertices that have non-zero weight in BOTH groups are smoothed (the blend
        zone at the split boundary). Each iteration blends each boundary vertex toward
        its edge-neighbour average, then renormalises a+b to preserve the combined
        total weight — no weight is created or destroyed.

        Uses the same algorithm as Blender's vertex_group_smooth operator
        (vgroup_smooth_subset in object_vgroup.cc): uniform graph Laplacian with
        adjacency built from mesh.edges.
        """
        if iterations < 1:
            return

        mesh = obj.data
        idx_a = vg_a.index
        idx_b = vg_b.index

        # Build edge adjacency map  {vert_index: [neighbour_indices, ...]}
        adj = {}
        for edge in mesh.edges:
            v0, v1 = edge.vertices[0], edge.vertices[1]
            adj.setdefault(v0, []).append(v1)
            adj.setdefault(v1, []).append(v0)

        ifac = 1.0 - factor

        for _ in range(iterations):
            # Snapshot current weights for both groups
            wa = {}
            wb = {}
            for vert in mesh.vertices:
                for g in vert.groups:
                    if g.group == idx_a:
                        wa[vert.index] = g.weight
                    elif g.group == idx_b:
                        wb[vert.index] = g.weight

            # Only smooth vertices present in BOTH groups (the boundary zone)
            boundary = set(wa) & set(wb)
            if not boundary:
                break

            new_wa = dict(wa)
            new_wb = dict(wb)

            for vi in boundary:
                neighbours = adj.get(vi, [])
                if not neighbours:
                    continue
                n = len(neighbours)
                avg_a = sum(wa.get(nb, 0.0) for nb in neighbours) / n
                avg_b = sum(wb.get(nb, 0.0) for nb in neighbours) / n

                new_wa[vi] = ifac * wa[vi] + factor * avg_a
                new_wb[vi] = ifac * wb[vi] + factor * avg_b

                # Renormalise to preserve combined total (a + b = constant)
                total_before = wa[vi]     + wb[vi]
                total_after  = new_wa[vi] + new_wb[vi]
                if total_after > 1e-6:
                    scale = total_before / total_after
                    new_wa[vi] *= scale
                    new_wb[vi] *= scale

            # Write back, pruning near-zero entries
            for vi in boundary:
                w = new_wa[vi]
                if w < 1e-6:
                    vg_a.remove([vi])
                else:
                    vg_a.add([vi], w, 'REPLACE')

                w = new_wb[vi]
                if w < 1e-6:
                    vg_b.remove([vi])
                else:
                    vg_b.add([vi], w, 'REPLACE')

    # ------------------------------------------------------------------

    def execute(self, context):
        obj = context.active_object
        if self.source_vg not in obj.vertex_groups:
            self.report({'ERROR'}, f"Vertex group '{self.source_vg}' not found")
            return {'CANCELLED'}

        bone_names = self._parse_chain(self.bone_chain)
        arm_obj    = _split_armature(context, self.source_vg, bone_names)
        arm        = arm_obj.data

        problem = _chain_problem(self.source_vg, bone_names)
        if problem:
            self.report({'ERROR'}, problem)
            return {'CANCELLED'}

        missing = [n for n in bone_names if n not in arm.bones]
        if missing:
            self.report(
                {'ERROR'},
                f"Bone(s) not found in '{arm_obj.name}': {', '.join(missing)} "
                f"(names are case-sensitive)",
            )
            return {'CANCELLED'}

        if len(bone_names) != len(set(bone_names)):
            self.report({'ERROR'}, "Bone chain contains duplicate names")
            return {'CANCELLED'}

        result = self._do_split_chain(obj, arm_obj, self.source_vg, bone_names, self.blend_width)
        if result is None:
            self.report({'ERROR'}, "Bones are co-located — cannot determine a split axis")
            return {'CANCELLED'}
        counts, sorted_names = result

        summary = ", ".join(f"{n}: {c}v" for n, c in counts.items())
        msg = f"Split '{self.source_vg}' → {summary}"

        mesh = obj.data
        mirror_axes_active = obj.use_mesh_mirror_x or obj.use_mesh_mirror_y or obj.use_mesh_mirror_z
        mir_sorted_names = None
        if mesh.use_mirror_vertex_groups and mirror_axes_active:
            mir_source = bpy.utils.flip_name(self.source_vg)
            if mir_source != self.source_vg:
                # Flipped names keep a hand-typed chain working. Fall back to
                # walking the mirrored side's hierarchy when a flipped name is
                # missing, or didn't change at all (a segment renamed without
                # a side suffix): trusting that one would split the mirrored
                # group onto a bone of the source side.
                mir_bones = [bpy.utils.flip_name(n) for n in bone_names]
                if not all(m != n and m in arm.bones for m, n in zip(mir_bones, bone_names)):
                    mir_bones = _detect_chain(arm, mir_source)
                mir_result = self._do_split_chain(obj, arm_obj, mir_source, mir_bones, self.blend_width)
                if mir_result is not None:
                    mir_counts, mir_sorted_names = mir_result
                    mir_summary = ", ".join(f"{n}: {c}v" for n, c in mir_counts.items())
                    msg += f" | mirror → {mir_summary}"

        # Post-split boundary smooth (Laplacian) — only if requested. Smooths every
        # adjacent pair of bones along the chain, one boundary at a time.
        if self.smooth_iterations > 0:
            for a, b in zip(sorted_names, sorted_names[1:]):
                if a in obj.vertex_groups and b in obj.vertex_groups:
                    self._smooth_boundaries(
                        obj, obj.vertex_groups[a], obj.vertex_groups[b], self.smooth_iterations
                    )

            if mir_sorted_names is not None:
                for a, b in zip(mir_sorted_names, mir_sorted_names[1:]):
                    if a in obj.vertex_groups and b in obj.vertex_groups:
                        self._smooth_boundaries(
                            obj, obj.vertex_groups[a], obj.vertex_groups[b], self.smooth_iterations
                        )

        self.report({'INFO'}, msg)
        return {'FINISHED'}


def _subdivided_segments(edit_bones, original_name, new_names):
    """The bones Subdivide cut original_name into, root to tip: the original
    (which keeps its name as the first segment) followed by the new bones in
    its child chain. Found by walking children that were just created rather
    than by name, because when original_name.001 already exists (a Rigify DEF
    chain) Blender's unique-naming skips ahead and the numbers stop being in
    order."""
    chain = [original_name]
    current = edit_bones[original_name]
    while True:
        nxt = [c for c in current.children if c.name in new_names]
        if len(nxt) != 1:
            break
        current = nxt[0]
        chain.append(current.name)
    return chain


class WPAT_OT_subdivide_bone_split_weights(bpy.types.Operator):
    """Subdivide the active vertex group's bone into a chain and split that group's weights across the new segments.
Follows the armature's Edit-mode X-Axis Mirror (symmetry): the mirrored bone is cut and its group split too"""
    bl_idname = "wpat.subdivide_bone_split_weights"
    bl_label = "Subdivide Bone & Split Weights"
    bl_options = {'REGISTER', 'UNDO'}

    number_cuts: bpy.props.IntProperty(
        name="Number of Cuts",
        description="Cuts made in the bone; it ends up as this many plus one segments",
        min=1, max=100, default=1,
    )
    blend_width: bpy.props.FloatProperty(
        name="Blend Width",
        description=(
            "Width of the soft transition zone at each cut, as a fraction of the "
            "bone's length. 0 = hard cut."
        ),
        min=0.0, max=0.5, default=0.05, subtype='FACTOR',
    )
    smooth_iterations: bpy.props.IntProperty(
        name="Smooth Iterations",
        description=(
            "Edge-topology-aware smoothing passes applied to each cut. "
            "0 = off. Uses the same uniform Laplacian as Blender's Weight Paint smooth."
        ),
        min=0, max=10, default=0,
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        if context.mode != 'PAINT_WEIGHT' or not (obj and obj.type == 'MESH'):
            return False
        vg = obj.vertex_groups.active
        return vg is not None and find_armature_with_bone(context, vg.name) is not None

    def invoke(self, context, event):
        # Same invoke-only guard as Split Weights Along Bone Chain. Cutting the
        # wrong bone is worse than splitting the wrong group: it edits the rig.
        if _refuse_clicked_bone_without_group(self, context):
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self, width=300)

    def draw(self, context):
        layout = self.layout
        vg = context.active_object.vertex_groups.active
        arm_obj = find_armature_with_bone(context, vg.name)
        layout.label(text=f"{vg.name}  ({arm_obj.name})", icon='BONE_DATA')
        # The armature's own Edit-mode symmetry setting, shown here because
        # it decides whether the twin is cut too and it's otherwise only
        # reachable from Edit mode.
        row = layout.row()
        row.prop(arm_obj.data, "use_mirror_x", text="X-Axis Mirror")
        twin = bpy.utils.flip_name(vg.name)
        if arm_obj.data.use_mirror_x and twin != vg.name and twin in arm_obj.data.bones:
            row.label(text=f"also {twin}", icon='MOD_MIRROR')
        layout.prop(self, "number_cuts")
        layout.prop(self, "blend_width")
        layout.prop(self, "smooth_iterations")

    def execute(self, context):
        mesh_obj = context.active_object
        bone_name = mesh_obj.vertex_groups.active.name
        arm_obj = find_armature_with_bone(context, bone_name)
        if arm_obj is None:
            self.report({'ERROR'}, f"No linked armature has a bone named '{bone_name}'")
            return {'CANCELLED'}

        # Linked or overridden armatures can't enter Edit mode. Say so plainly
        # instead of letting mode_set fail halfway with the mesh switched out of
        # Weight Paint.
        for id_ in (arm_obj, arm_obj.data):
            if id_.library is not None or id_.override_library is not None:
                self.report({'ERROR'}, f"'{arm_obj.name}' is linked or a library override; its bones can't be subdivided here")
                return {'CANCELLED'}
        if arm_obj.name not in context.view_layer.objects or not arm_obj.visible_get():
            self.report({'ERROR'}, f"'{arm_obj.name}' must be visible to subdivide its bones")
            return {'CANCELLED'}

        # Deliberate bpy.ops exceptions (see AGENTS.md "Key design decisions"):
        # mode_set has no data-API equivalent, and armature.subdivide is reused
        # rather than rebuilt, because copying every EditBone field (roll,
        # B-Bone, envelope, collections, inherit flags) from Python would be a
        # worse copy of Blender's own. Active object is set right before each
        # mode_set, like Clear Bone Transforms.
        bpy.ops.object.mode_set(mode='OBJECT')
        context.view_layer.objects.active = arm_obj
        try:
            bpy.ops.object.mode_set(mode='EDIT')
            edit_bones = arm_obj.data.edit_bones
            targets = [edit_bones[bone_name]]
            # Subdivide normally gets the mirror twin from the
            # selected_editable_bones context member, which adds it when
            # Edit-mode X-Axis Mirror is on. Overriding that member to aim at
            # one bone (and leave the user's selection alone) bypasses it, so
            # add the twin here. A center bone flips to its own name; passing
            # it twice would subdivide it twice.
            if arm_obj.data.use_mirror_x:
                twin = edit_bones.get(bpy.utils.flip_name(bone_name))
                if twin is not None and twin.name != bone_name:
                    targets.append(twin)
            originals = [b.name for b in targets]

            before = {b.name for b in edit_bones}
            with context.temp_override(selected_editable_bones=targets):
                result = bpy.ops.armature.subdivide(number_cuts=self.number_cuts)
            new_names = {b.name for b in edit_bones} - before
            chains = [_subdivided_segments(edit_bones, n, new_names) for n in originals]
        finally:
            # Always get the user back to Weight Paint on the mesh, even if a
            # step above raised.
            bpy.ops.object.mode_set(mode='OBJECT')
            context.view_layer.objects.active = mesh_obj
            bpy.ops.object.mode_set(mode='WEIGHT_PAINT')

        if 'FINISHED' not in result or not new_names:
            self.report({'ERROR'}, f"Subdivide didn't cut '{bone_name}'")
            return {'CANCELLED'}

        parts = []
        for chain in chains:
            source = chain[0]
            if len(chain) < 2:
                parts.append(f"{source}: not cut")
                continue
            if source not in mesh_obj.vertex_groups:
                # A mirror twin with no group of its own: the bone is cut, but
                # there are no weights to split.
                parts.append(f"{source}: cut into {len(chain)}, no group to split")
                continue
            split = WPAT_OT_split_coaxial_weights._do_split_chain(
                mesh_obj, arm_obj, source, chain, self.blend_width)
            if split is None:
                parts.append(f"{source}: cut into {len(chain)}, weights not split")
                continue
            counts, sorted_names = split
            if self.smooth_iterations > 0:
                vgs = mesh_obj.vertex_groups
                for a, b in zip(sorted_names, sorted_names[1:]):
                    WPAT_OT_split_coaxial_weights._smooth_boundaries(
                        mesh_obj, vgs[a], vgs[b], self.smooth_iterations)
            parts.append(f"{source} → " + ", ".join(f"{n}: {c}v" for n, c in counts.items()))

        self.report({'INFO'}, " | ".join(parts))
        return {'FINISHED'}
