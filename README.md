# Pascal for Blender

![A Pascal house imported into Blender: collections per level and kind in the outliner, the Pascal sidebar tab, daylight lighting](docs/images/blender-import.webp)

Import the GLB files [Pascal](https://pascal.app) produces and get a structured, editable Blender
scene instead of a flat pile of meshes:

- one collection per level (`Ground Floor`, `First Floor`, …) with sub-collections per kind
  (`Walls`, `Doors`, `Windows`, `Items`, `Zones`, `Slabs`, `Ceilings`, …)
- objects named after their Pascal labels, with `pascalId` / `kind` / `label` kept as custom properties
- zones rebuilt as coloured floor polygons (viewport only, excluded from renders)
- the door and window `open` clips as NLA tracks on the moving parts
- metric units, 1 unit = 1 m
- re-importing the same project replaces the previous import instead of stacking `.001` copies
- a loopback listener so the editor's *Send to Blender* lands the live scene in the open Blender
- optional material polish on import (on by default): see-through surfaces become real glass with
  transmission, leaf textures get their cutout alpha wired up, and the site ground gets a calmer
  albedo so it stops blowing out the frame
- optional lighting on import (on by default): a physical sky with a matching sun, a camera framing
  the building, EEVEE with shadows and ray tracing, and the viewport switched to rendered shading

Pascal is a tool that produces files you own. The GLB it exports is plain glTF with a small,
documented set of `extras`; this add-on just reads them.

## Install

Blender 4.2 or newer.

1. Download `pascal-<version>.zip` from the [releases](https://github.com/pascalorg/blender-addon/releases)
   (or build one, see below).
2. Blender → Edit → Preferences → Get Extensions → ▾ → *Install from Disk…* → pick the zip.

## Use

- **File → Import → Pascal scene (.glb)**, or the **Pascal** tab in the 3D viewport sidebar (`N`).
- In Pascal: Settings → Export → *Export GLB* (the "Include in file" switches choose which
  procedural content is baked into the file).

Untick *Replace previous import* in the file dialog to keep an earlier import of the same project.
*Polish materials* fixes what glTF cannot express: windows arrive as a 30% alpha blend and read as
blue plastic, so they become Principled glass (files exported with transmission are left alone);
textures whose alpha channel really cuts something out get that alpha wired to the shader; the
site's ground plane gets a mid-grey albedo. *Set up lighting* (file dialog, Pascal tab, and the
add-on preferences for scenes sent from the editor) adds a `Pascal sky` world, a `Pascal sun`, a
`Pascal ground` and a `Pascal camera` — press Numpad 0 to look through it. The look comes from a
preset you pick in the Pascal tab (*Daylight*, *Golden hour*, *Overcast*, *Night*, *Physical
sky*); the refresh button next to it re-lights the current scene. *Night* adds a warm bulb in
every room (one per zone) and a porch light at the spawn point, in a `Pascal lights` collection
that the other presets remove again. Lighting uses one of Blender's bundled
world HDRIs (neutral, no colour cast) with a sun lamp for crisp shadows, while the camera sees a
physical-sky backdrop. Your render engine is left alone (EEVEE gets shadows, ray tracing and fast
GI switched on; Cycles gets denoising); the add-on preferences can make it switch to EEVEE or
Cycles on import instead. They are a starting point: tweak or delete them, a re-import reuses the
same ones.

## Send changes back to Pascal

Move, rotate, scale, copy (Shift+D) or delete Pascal objects in Blender, then click **Send
changes to Pascal** in the Pascal tab and **Pull from Blender** in the editor (Settings → Export).
The editor applies them as one undoable change and says what it did (*3 moved, 1 deleted, 2
copied*).

At import the add-on records every Pascal object's placement, and a light's power, colour and
spot size, on the scene's collection (so it survives saving the `.blend`). *Send changes*
compares the scene with that record and offers node patches in Pascal's frame:

- **moved, turned or scaled**: the object with the `pascalId`, relative to its parent. Scale
  travels as a factor on the node's own scale.
- **deleted**: no object carries the id any more.
- **copied**: another object carries the same id (Shift+D makes `Sofa.001`). The editor clones
  the node, with what it hosts, at the copy's place.
- **lights**: power as a ratio, colour, spot size. Pascal's export carries no lights yet, so
  today nothing produces these.

Changes under half a millimetre, 0.01° or 0.01 % are noise and send nothing. What Pascal cannot
take is listed instead of sent: a part moved inside its item (move the item, the empty that
carries its name), an object parented elsewhere, the child of a hierarchy copied together (the
editor's copy of the parent brings it). The editor refuses the whole pull if any node no longer
sits where the export put it, is placed some other way (walls by their ends), or is tied to a
host (doors and windows in their wall, items on a wall or ceiling, columns on grid axes): edit
those in Pascal.

## What the file contains

Every Pascal scene node is a glTF node named by its `pascalId` with `extras`:

| extra | meaning |
|---|---|
| `pascalId` | stable id, also the node name |
| `kind` | `site`, `building`, `level`, `wall`, `door`, `window`, `item`, `zone`, `slab`, `ceiling`, `roof`, … |
| `label` | the user-facing name |
| `openable`, `clips` | doors and windows that actually bake an open clip (`"<id>: open"`, 1 s) |
| `polygon`, `color` | zones: `[x, z]` pairs (three.js Y-up) and a hex colour; the fill mesh is left out of the file |

Anything else in the file is ordinary glTF 2.0 that Blender's own importer handles.

## Development

```sh
# headless checks against the committed fixture (or any Pascal export)
./scripts/test.sh
./scripts/test.sh path/to/export.glb

# build and validate the extension zip (Blender's own tool; file list is [build].paths
# in blender_manifest.toml, so only those files can ever end up in the package)
./scripts/build.sh
```

Set `BLENDER` to point at another binary. Real exports for local testing go in
`tests/fixtures/local/` (git-ignored).

## Send to Blender (from the editor)

<p align="center">
  <img src="docs/images/pascal-editor.webp" alt="The same house in the Pascal editor" width="66%">
  <img src="docs/images/send-to-blender-button.webp" alt="Settings → Export → Send to Blender in the Pascal editor" width="30%">
</p>

The add-on listens on `127.0.0.1:27412` (next few ports if taken) so the Pascal editor can hand
the live scene to the open Blender without a download step. Blender itself opens no socket and
starts no thread: `server.py` runs as a helper process (Blender's bundled Python, started with
`subprocess`) and hands received scenes over through a temporary spool folder, which a
`bpy.app.timers` callback drains on Blender's main thread. The helper stops with Blender — and
lets itself out if Blender goes away without stopping it. Only web origins you allow can send:
`https://editor.pascal.app` by default; any other origin that tries shows up in the Pascal
sidebar tab with an *Allow* button (useful for a local editor on `http://localhost:3001`).
Port, origins and auto-start live in the add-on preferences.

Protocol, for anyone building another sender:

| Route | Purpose |
|---|---|
| `OPTIONS *` | CORS preflight, answers `Access-Control-Allow-Private-Network: true` (Chrome private-network access) |
| `GET /pascal/health` | `{ app: "blender", version, addon, port, allowed }` — `allowed` tells the caller whether its origin may send |
| `POST /pascal/import` | body `model/gltf-binary`; optional `X-Pascal-Project-Name` (percent-encoded UTF-8), `X-Pascal-Project-Id`, `X-Pascal-Version`; `202 { id, state: "queued" }`, `403 origin_not_allowed`, `400 not_glb` |
| `GET /pascal/import/<id>` | `{ id, state: queued | done | failed, summary?, error? }` |
| `GET /pascal/changes` | the latest *Send changes to Pascal*: `{ format: "pascal-blender-changes", version: 1, siteId, scene, batch, patches, notes, counts }`; `404 no_changes`, `403 origin_not_allowed` (unlike `health`, allowed origins only: it reads the scene) |

Requests without an `Origin` header (curl, scripts on the same machine) are accepted: the
allowlist gates browsers, which are the only callers acting with ambient authority.

## Roadmap

- **Send to Blender** button in the Pascal editor (the listener side above is in).
- Pull a project straight from your Pascal account.

## License

GPL-3.0-or-later, as required for Blender add-ons.
