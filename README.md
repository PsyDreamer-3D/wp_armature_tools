# Weight Paint Armature Tools

A Blender add-on that surfaces common armature operators inside Weight Paint
mode, so you can adjust rig state without switching context. A few tools,
like bone chain selection, are also available directly in Pose and Edit
Armature modes.

---

## Features

### Sidebar Panel

Located in the **N-panel → Armature** tab while in Weight Paint mode.

| Section | Controls |
|---|---|
| **Armature** | Displays the name of the linked armature. Shows a *CloudRig* badge when a CloudRig-managed rig is detected. |
| **Pose Position** | `POSE` / `REST` enum buttons and a quick-toggle operator, wired directly to `armature.data.pose_position`. |
| **Bone Layers / Collections** | Opens the bone layer popup. Shows a *Clear Solo* button when a solo is active. Hidden for CloudRig rigs. |
| **Bone Selection** | **Select Bone Chain** and **Extend Bone Chain** — selects the connected bone chain through the active bone by walking `use_connect` parent/child links, stopping at branches (multiple connected children) or disconnected joins. *Extend* adds the chain to the current selection instead of replacing it. |
| **Pose** | **Auto IK**, **X-Axis Mirror**, **Relative Mirror**, and **Affect Only Locations** toggles — the same controls Blender exposes only in Pose Mode's header, wired directly to `pose.use_auto_ik` / `pose.use_mirror_x` / `pose.use_mirror_relative` and `tool_settings.use_transform_pivot_point_align`. **Clear Bone Transforms** — clears location, rotation, and scale on the selected bones (`pose.transforms_clear`), disabled when the armature is in Rest Position. |
| **Weight Utilities** | **Assign Automatic Weights** and **Assign Envelope Weights** — assign weights from the linked armature's selected bones (distance-based or bone-envelope), wrapping `paint.weight_from_bones`. **Normalize All Weights** — normalizes all vertex groups so weights sum to 1. **Split Weights Along Bone Chain** — splits one vertex group across a chain of existing bones by each vertex's position along the chain, with optional blend width and boundary smoothing. Built for Rigify-style segmented limbs (`DEF-upper_arm.L`, `DEF-upper_arm.L.001`, …). **Subdivide Bone & Split Weights** — cuts the selected bone into N segments and splits its weights across them in one step, without leaving Weight Paint (see [Splitting a bone's weights](#splitting-a-bones-weights)). |

### Bone Chain Selection (all armature modes)

Unlike the rest of the sidebar panel, **Select Bone Chain** and **Extend
Bone Chain** aren't limited to Weight Paint mode:

- **Weight Paint mode** — Bone Selection section of the Armature panel.
- **Pose Mode** — dedicated **Bone Chain** panel, same N-panel → Armature tab.
- **Edit Armature Mode** — same dedicated **Bone Chain** panel.

Both walk `use_connect` parent/child links outward from the active bone,
stopping at branches (multiple connected children) or disconnected joins —
useful for grabbing a whole limb or spine segment from a single click
without box-selecting or shift-clicking every bone in between.

### Bone Layer / Collection Popup

Press **M** in the 3D viewport while in Weight Paint mode to open a popup
showing all bone layers (Blender 3.x) or bone collections (Blender 4.0+).

- **Visibility toggles** — show or hide each layer / collection.
- **Solo** — click the radio button next to any collection to isolate it.
  Uses the native `BoneCollection.is_solo` property (Blender 4.0+).
- **Clear Solo** — restores all collections; visible in both the popup
  header and the sidebar panel while a solo is active.

The shortcut is configurable under **Edit → Preferences → Add-ons →
Weight Paint Armature Tools**.

### CloudRig Compatibility

When the active armature is detected as a CloudRig rig, the add-on:

- Hides the Bone Layers section from the panel (CloudRig provides its
  own interface).
- Returns `False` from the popup `poll()`, allowing the **M** keypress to
  fall through to CloudRig's own handler.
- Shows a *CloudRig* badge in the armature identity box so the distinction
  is visible at a glance.

Detection uses two checks in order: a structural check for the
`cloudrig` PropertyGroup registered on `bpy.types.Armature` while the
CloudRig add-on is active, and a data check for the `cloudrig` custom
property that CloudRig bakes into generated rigs.

---

## Compatibility

| Blender | Support |
|---|---|
| 3.0 – 3.6 | Bone **layers** (32-bit grid) |
| 4.0+ | Bone **collections** with native `is_solo` |

The `blender_manifest.toml` targets Blender 4.2+ for installation via the
Extensions platform. For Blender 3.x, install manually using the legacy
zip method described below.

---

## Installation

### Blender 4.2+ with updates (recommended)

1. **Edit → Preferences → Get Extensions → Repositories → + → Add Remote Repository**.
2. URL: `https://psydreamer-3d.github.io/extensions/index.json`
3. Turn on **Check for Updates on Startup** if you want Blender to check automatically.
4. Install "Weight Paint Armature Tools" from the Get Extensions list.

That's the [PsyDreamer-3D extensions repository](https://github.com/PsyDreamer-3D/extensions): it lists the other PsyDreamer-3D add-ons too, and each new release shows up there as an update.

### Blender 4.2+ (Extensions, by hand)

1. Download `wp_armature_tools.py` and `blender_manifest.toml` and place
   them in a folder named `wp_armature_tools`.
2. Zip the folder.
3. Open Blender and go to **Edit → Preferences → Get Extensions**.
4. Click **Install from Disk** and select the zip file.

### Blender 3.x (Legacy)

1. Download `wp_armature_tools.py`.
2. Open Blender and go to **Edit → Preferences → Add-ons**.
3. Click **Install**, select the `.py` file, and enable the add-on.

---

## Usage

### Typical workflow

1. Select your mesh and enter **Weight Paint** mode.
2. Open the **N-panel** and switch to the **Armature** tab.
3. Use the **Pose Position** controls to toggle the rig between Pose and
   Rest without leaving Weight Paint mode.
4. Press **M** to open the bone layer / collection popup. Click the radio
   button next to a collection to solo it while painting; click again or
   press *Clear Solo* to restore all.
5. Select bones in the viewport (Ctrl-click for multiple), or use
   **Select Bone Chain** / **Extend Bone Chain** to grab a whole connected
   run from a single active bone, then use **Clear Bone Transforms** to
   reset their pose without changing mode.
6. Use **Assign Automatic Weights** or **Assign Envelope Weights** to
   (re)generate weights from the armature's selected bones, then fine-tune
   with **Normalize All Weights** or **Split Weights Along Bone Chain**.
7. Set **Auto IK**, **X-Axis Mirror**, and **Relative Mirror** under **Pose
   Options** before switching to Pose Mode to test deformation, so bone
   grabs behave as expected without a trip through Pose Mode's own header.

### Splitting a bone's weights

Two operators, depending on whether the segments already exist. Both work on
the bone you **Ctrl+click** in Weight Paint, which also makes that bone's
vertex group the active one. Making the group active in the Vertex Groups list
does the same thing. The bone needs a vertex group of its own: if it has none,
clicking it leaves the previously active group active, and the operators would
act on that group's bone instead, so check the Vertex Groups list first.

**The bone is already segmented** (e.g. a Rigify limb, which by default
generates `DEF-upper_arm.L`, `DEF-upper_arm.L.001`, … for each arm and leg
segment), and the weights sit in the first segment's group: Ctrl+click the
first segment (`DEF-upper_arm.L`) and run **Split Weights Along Bone Chain**.
The dialog finds the rest of the chain by name: that bone's `.001`, `.002`, …
segments. If that finds fewer than two bones, it falls back to the hierarchy:
starting at the selected bone, it follows each child that carries on in a
straight line from its parent's tail, and stops at a bend, so renamed segments
are still found but the shin below a thigh isn't. The dialog shows the
armature and every bone it found, and warns before you press OK if there are
fewer than two.

**The bone is one long bone you want cut**: Ctrl+click it and run **Subdivide
Bone & Split Weights**, choose the **Number of Cuts**, and press OK. It
subdivides the bone with Blender's own Subdivide and splits its group across
the new segments, all from Weight Paint mode. Other bones' selection isn't
changed. With the armature's **X-Axis Mirror** (Edit-mode symmetry) on, which
the dialog lets you toggle, the mirrored bone is cut too and its group split
the same way.

On a generated Rigify rig, change the limb's segment count in the metarig and
regenerate instead: bones you add to the generated rig have none of Rigify's
constraints, and the next regenerate removes them.

Both have **Blend Width**, for a soft transition at each joint instead of a
hard cut, and **Smooth Iterations** to relax it further.

For **Split Weights Along Bone Chain**, bones that aren't named or parented as
a chain can be typed into the **Bone Chain** field as a comma-separated list.
Changing **Source VG** in the dialog re-detects the chain and replaces
whatever was typed there.

### Keymap

The **M** shortcut is registered in the `3D View` keymap (broader than the
`Weight Paint` keymap, which does not reliably receive general key events).
The `poll()` restricts it to Weight Paint mode on a mesh with a non-CloudRig
armature modifier, so it does not interfere with other modes.

To change the key: **Edit → Preferences → Add-ons → Weight Paint Armature
Tools → Keymap**.

---

## License

GNU General Public License v2.0 or later.
See [SPDX:GPL-2.0-or-later](https://spdx.org/licenses/GPL-2.0-or-later.html).
