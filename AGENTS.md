# Weight Paint Armature Tools — Agent Guidelines

Blender add-on exposing armature operators and bone layer/collection controls
inside Weight Paint mode. All source code lives in `wp_armature_tools/`.

See `../AGENTS.md` for workspace-wide conventions (hot-reload pattern, the
`bpy.ops` rules, package-layout diagram, and where the local Blender docs/source
live). This file only covers what's specific to *this* repo.

## Hard constraints (from ../AGENTS.md, section on `bpy.ops`)

- No `bpy.ops` for data-level manipulation (mesh/object/collection edits go
  through `bpy.data`/`bmesh` directly).
- Bmesh vertex deletion is vertex-first, not face-delete-then-cleanup.
- Diagnostics never assume a console — use a `bpy.data.texts` block, not
  `print()`. (Not currently needed here: this add-on has no debug/report
  output beyond `self.report(...)`, which is already console-independent.)

## Package layout

Split into the standard four-subpackage layout:

```
wp_armature_tools/
├── __init__.py          # orchestration only — hot-reload guard, register/unregister
├── blender_manifest.toml
├── core/utils.py         # get_armature_object(s), find_armature_with_bone, is_cloudrig, tag_redraw_all, _any_solo_active
├── operators/
│   ├── bone_layers.py    # WPAT_OT_clear_solo, WPAT_OT_bone_layers_popup
│   ├── pose.py           # toggle/clear pose operators
│   └── weights.py        # normalize, split-weights-along-bone-chain, subdivide-bone-split-weights operators
├── properties/preferences.py  # WPATPreferences (keymap UI)
└── ui/panel.py            # WPAT_PT_armature_panel
```

`operators/__init__.py` owns the M-key "3D View" keymap registration (not
top-level `__init__.py`) because the shortcut is tied one-to-one to
`WPAT_OT_bone_layers_popup`, which lives in that subpackage. Register order is
`properties → operators → ui` (reversed for unregister), matching each
subpackage's internal class-registration order.

## Key design decisions

- **`bl_info` is retained and is load-bearing, not legacy cruft.**
  `blender_manifest.toml` is only read by Blender's Extensions platform
  (4.2+). This add-on declares `blender_version_min = "3.0.0"` in the
  manifest, and pre-4.2 Blender has no concept of that file — it discovers
  add-ons exclusively via the `bl_info` dict in `__init__.py`. Don't remove
  `bl_info` while the minimum stays below 4.2, even though newer scaffolded
  projects in this workspace skip it.
- **Blender 3.0–4.x compatibility gate**: `core/utils._USE_BONE_COLLECTIONS`
  detects whether the running Blender has named `BoneCollection`s (4.0+,
  with native `is_visible`/`is_solo`) or only legacy 32-bit armature layers
  (3.x). Every UI/operator branch that touches bone visibility checks this
  flag — don't assume `BoneCollection` exists.
- **CloudRig interop**: `is_cloudrig()` checks both a structural marker
  (`hasattr(arm, "cloudrig")`, present while CloudRig is installed) and a data
  marker (a `"cloudrig"` custom property baked into generated rigs, present
  even without CloudRig installed) so detection survives CloudRig being
  uninstalled after rig generation.
- **M-key registered on the "3D View" keymap, not "Weight Paint"** — the
  mode-specific keymap swallows key events (CloudRig hit the same bug; see
  their own changelog entry for it). Registering broadly and gating with
  `poll()` lets the addon's item run first, and fall through to CloudRig's own
  handler when `poll()` returns `False` on a CloudRig rig.
- **Deliberate `bpy.ops` exceptions** in `operators/pose.py` and
  `operators/weights.py` (`object.mode_set`, `pose.transforms_clear`,
  `object.vertex_group_normalize_all`, `armature.subdivide`): these are
  used inside `execute()`, which the workspace rule generally forbids. Kept
  as-is because `object.mode_set` has no data-API equivalent at all (`Object.mode`
  is read-only outside operators), and reimplementing transform-clear via `bmesh`
  would mean re-deriving Blender's own pose-transform math — a large, risky
  rewrite of stable, already-shipped behavior that nobody asked for.
  `armature.subdivide` is the same call: rebuilding it with `edit_bones.new()`
  means copying every EditBone field (roll, B-Bone, envelope, collections,
  inherit flags) by hand, a worse copy of Blender's own. It's aimed at one
  bone with `temp_override(selected_editable_bones=...)` so no other bone's
  selection changes (the new segments copy the cut bone's selection flag, as
  with Subdivide anywhere). That override bypasses Blender's own X-mirror
  handling (the context member adds each bone's twin when
  `Armature.use_mirror_x` is on, in `screen_context.cc`), so the operator adds
  the twin itself. Each call
  site sets `view_layer.objects.active` immediately before the
  matching `mode_set`, so context is never ambiguous at the call site.
- **Split Weights Along Bone Chain** (`operators/weights.py`; label renamed
  from "Split Coaxial Weights", `bl_idname` deliberately still
  `wpat.split_coaxial_weights` so keymaps, Quick Favorites and scripts keep
  working) generalizes a hard 2-bone cut into an N-bone chain: each internal
  boundary gets its own smoothstep blend zone (`blend_width`) and, optionally,
  a Laplacian boundary smooth (`smooth_iterations`) run pairwise across every
  adjacent bone in the sorted chain. See the class docstrings for the exact
  math — worth reading before changing either the blend or smoothing logic,
  since both assume segments are wider than `blend_width`. It only distributes
  weights onto bones that already exist; creating the segments is Blender's
  own Edit Armature → Subdivide, or the Subdivide Bone & Split Weights
  operator below. Chain detection (`_detect_chain`) is naming first: `<name>`,
  `<name>.001`, … is exactly how Rigify names a limb's deform segments (every
  segment is created as `DEF-upper_arm.L` and Blender's unique-naming appends
  the number, see `make_deform_bone` in Rigify's `limb_rigs.py`), which is the
  case this operator was built for. Only when that finds fewer than two bones
  does it fall back to the hierarchy walk: tip-ward from the bone named like
  the source group, through the one child per step that is collinear with the
  *first* bone's axis (0.1° tolerance) and attached at the parent's tail
  (connected, or unconnected with its head on the tail). That walk
  deliberately differs from Select Bone Chain's `_walk_chain`, which follows
  every connected child: it would run past a subdivided thigh into the shin
  and foot, and the split math projects onto one straight axis, so a bent
  chain would be split wrongly. The tolerance is tight because a few degrees
  of IK pre-bend at a knee or elbow has to end the chain. The mirror pass
  flips each name, and falls back to detecting from the mirrored group when a
  flipped name is missing or unchanged (a segment with no side suffix). The
  target armature comes from `_split_armature` (the linked rig that has the
  source group's bone), not `get_armature_object()`, which returns only the
  first Armature modifier's rig. A mesh deformed by a body rig plus a hair rig
  broke on exactly that. The rest of the add-on (panel, M popup, pose
  operators) still uses the first modifier; widening that is a separate
  decision. Chain detection lives in the `source_vg` update callback, not
  `invoke()`, so changing Source VG inside the dialog re-detects instead of
  leaving a stale chain from the originally active group.
- **Clicked-bone guard** (`_clicked_bone_without_group`): both split operators
  target the bone named like the active vertex group, and Ctrl+clicking a bone
  in Weight Paint only switches the active group when the bone has one
  (`vgroup_select_by_name` in `pose_select.cc`). Clicking a groupless bone
  would otherwise leave an unrelated group active, and the operator would act
  on a bone the user never clicked. The guard runs in `invoke()` only, since
  execute-only paths (scripts, F9 redo) name their target explicitly. It only
  fires when the clicked bone has *no* group, so picking a different group in
  the list after clicking a bone that has one is respected. Headless Blender
  skips `invoke()` for `'INVOKE_DEFAULT'`, so test it by calling `invoke()`
  directly or in the UI.
- **Subdivide Bone & Split Weights** (`operators/weights.py`) is Blender's
  Subdivide plus the split above in one undo step, run from Weight Paint mode:
  switch to the armature's Edit mode, subdivide the active group's bone (and
  its X-mirror twin when `use_mirror_x` is on), return to Weight Paint (in a
  `finally`, so a failure never strands the user in Edit mode), then split
  each cut bone's group with `_do_split_chain`. It finds the new segments by
  comparing bone names before and after and walking the cut bone's new
  children, not by name pattern: on a bone that already has a `.001` (a Rigify
  DEF chain), unique-naming numbers the new bones out of order. Only bones it
  actually cut get their group split; a twin with no group is cut and
  reported, not split. The target bone is the one named like the active vertex
  group, matching the split operator, which is also what Ctrl+clicking a bone
  in Weight Paint selects. Linked/overridden or hidden armatures are refused
  up front, because Edit mode can't be entered on them.

## Building & Releasing

Follows the workspace-wide convention in `../AGENTS.md` ("Versioning &
Release") — nothing project-specific here. Cut a release with
`scripts/prepare_release.sh <version>` on `main`; for a local sanity-check
build without tagging anything, use `scripts/build_dev.sh`.

## Testing

No automated test suite — Blender's `bpy` API isn't meaningfully mockable for
this add-on's geometry-heavy operators. Manual regression checklist:

1. Install via Blender Preferences → Extensions → Install from Disk, pointing
   at `wp_armature_tools/` (or build with `scripts/build_dev.sh` and install
   the zip from `dist/`).
2. On a mesh with an Armature modifier, enter Weight Paint mode and confirm
   the **Armature** tab appears in the N-panel.
3. Press **M** — the Bone Layers/Collections popup should open (32-layer grid
   on Blender <4.0, named collections with solo toggles on 4.0+). Confirm it
   does *not* open on a CloudRig-managed rig (CloudRig's own popup should fire
   instead, or nothing if CloudRig isn't installed). On Blender 4.1+, on an
   armature with nested bone collections, confirm children are indented under
   their parent, the expand arrow collapses/expands that branch, and
   `is_visible`/`is_solo` toggles still work per row. On an armature with many
   flat (sibling-only) collections, confirm the list has a fixed height with a
   scrollbar instead of an unbounded wall of rows, and that the funnel/search
   icon keeps a matched child's ancestor chain visible instead of filtering it
   out. On Blender 4.0.x, confirm the same popup still works as a flat,
   non-indented, scrollable list with no errors.
4. Toggle Pose/Rest position, run Clear Bone Transforms in Pose position;
   confirm it re-enters Weight Paint mode afterward.
5. Run Normalize All Weights on a mesh with multiple vertex groups.
6. Split Weights Along Bone Chain: on a Rigify rig, put a limb's weights in
   one group (e.g. `DEF-upper_arm.L`) and confirm the dialog lists
   `DEF-upper_arm.L`, `DEF-upper_arm.L.001`, …. Then rename a segment of a
   straight chain and confirm the hierarchy fallback still finds it but stops
   at a bent child (thigh → shin). Verify with `blend_width = 0` it's a hard
   cut, with `blend_width > 0` the boundary blends smoothly, and
   `smooth_iterations > 0` further softens it without changing total
   per-vertex weight. Repeat with Mirror Vertex Groups enabled on a mirrored
   mesh and confirm the mirrored chain splits too. With the dialog open,
   switch Source VG to another group and confirm Bone Chain re-detects. Open
   it on a single bone and confirm the in-dialog warning explains why it can't
   split. On a mesh with two Armature modifiers, confirm a group whose bone is
   in the second rig is found.
7. Subdivide Bone & Split Weights: in Weight Paint, Ctrl+click a bone that has
   a vertex group and run it with 2 cuts. Confirm it returns to Weight Paint,
   the bone is now 3 connected segments, no other bone's selection changed,
   and the group's weights are split across them. With the armature's X-Axis
   Mirror on, confirm the twin is cut and split too; with it off, only the one
   side. Change Number of Cuts in the redo panel (F9) and confirm it redoes
   cleanly. Ctrl+Z should undo the whole thing in one step. For both
   operators: Ctrl+click a bone with no vertex group and confirm they refuse
   with "has no vertex group" instead of acting on the previous group's bone.
8. In Edit Armature mode, select a bone with a connected chain (some
   `use_connect` children/parent) and a branch point; run **Select Bone
   Chain** from the new "Bone Chain" sidebar panel and confirm it selects the
   full connected run and stops at the branch. Repeat in Pose mode and in
   Weight Paint bone-select mode. Then select a bone outside the chain and
   confirm **Extend Bone Chain** adds the chain to the existing selection
   instead of replacing it.
