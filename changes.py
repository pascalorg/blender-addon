"""What changed in Blender since a Pascal import, as node patches the editor can apply.

Pure Python on purpose (no `bpy`): `readback.py` snapshots the scene into plain dicts,
and this module compares two snapshots. That keeps the rules testable without Blender
(`python tests/test_changes.py`).

A snapshot holds, in Blender's frame (Z up), for every object that carries a `pascalId`:

    {"name", "id", "kind", "parent": <parent's pascalId or None>, "parent_name": <its name>,
     "loc": [x, y, z], "quat": [w, x, y, z], "scale": [x, y, z],   # parent-local
     "light": {"power", "color": [r, g, b] linear, "spot_deg"}?}     # light objects only

and for every untagged part under one (a Pascal item's mesh under its empty):

    {"name", "owner": <pascalId>, "loc", "quat", "scale"}

`diff(baseline, current)` answers patches in Pascal's frame (three.js, Y up), which is
the glTF file's own frame: the inverse of the axis swap Blender's glTF importer made.

    move   {op, id, kind, name, from: {position, quaternion}, to: {position, quaternion, scale}}
    copy   {op, id, kind, name, from: ..., to: ...}     # a new node cloned from `id`
    delete {op, id, kind, name}
    light  {op, id, kind, name, power_ratio?, color?, spot_deg?}

`from` is the placement at import, so the editor can refuse a patch whose node no longer
sits there (edited since the export, or a kind whose stored placement is not its
transform). `to.scale` is a factor on the node's scale, not an absolute: a Pascal item
keeps its scale on an inner group, so the exported node itself always has scale 1.

Noise never makes a patch: a component that moved by no more than half a millimetre, a
rotation within 0.01 degrees, a scale within 0.01 % keep the import's exact value; what
did move is rounded to the millimetre (and 1e-6 for a quaternion, 1e-4 for a factor).
"""

from __future__ import annotations

import math
import re

FORMAT = "pascal-blender-changes"
VERSION = 1
SKIPPED_KINDS = {"zone-floor"}  # the add-on's own zone fills reuse their zone's id
POSITION_NOISE = 0.0005  # metres
ROTATION_NOISE_DEG = 0.01
SCALE_NOISE = 1e-4
POWER_NOISE = 0.005  # relative
SPOT_NOISE_DEG = 0.01
DUPLICATE_SUFFIX = re.compile(r"\.\d{3}$")


# --- frames -------------------------------------------------------------------
# Blender's glTF importer maps glTF (x, y, z) to Blender (x, -z, y); these undo it.


def to_gltf_position(loc: list[float]) -> list[float]:
    x, y, z = loc
    return [x, z, -y]


def to_gltf_quaternion(quat: list[float]) -> list[float]:
    w, x, y, z = quat
    return [w, x, z, -y]


def to_gltf_scale(scale: list[float]) -> list[float]:
    x, y, z = scale
    return [x, z, y]


# --- small maths --------------------------------------------------------------


def _normalized(quat: list[float]) -> list[float]:
    length = math.sqrt(sum(c * c for c in quat)) or 1.0
    unit = [c / length for c in quat]
    return [-c for c in unit] if unit[0] < 0 else unit  # one sign for one rotation


def rotation_angle_deg(a: list[float], b: list[float]) -> float:
    dot = abs(sum(x * y for x, y in zip(_normalized(a), _normalized(b), strict=True)))
    return math.degrees(2 * math.acos(min(1.0, dot)))


def _settle_position(current: list[float], base: list[float]) -> list[float]:
    """A component that did not move keeps the import's exact value; one that moved
    is rounded to the millimetre."""
    return [
        b if abs(c - b) <= POSITION_NOISE else round(c, 3)
        for c, b in zip(current, base, strict=True)
    ]


def _settle_quaternion(current: list[float], base: list[float]) -> list[float]:
    if rotation_angle_deg(current, base) <= ROTATION_NOISE_DEG:
        return list(base)
    return [round(c, 6) for c in _normalized(current)]


def _scale_factor(current: list[float], base: list[float]) -> list[float]:
    factors = []
    for c, b in zip(current, base, strict=True):
        f = c / b if b else 1.0
        factors.append(1.0 if abs(f - 1.0) <= SCALE_NOISE else round(f, 4))
    return factors


def _srgb_hex(linear: list[float]) -> str:
    def encode(c: float) -> int:
        c = min(1.0, max(0.0, c))
        s = c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
        return round(s * 255)

    return "#" + "".join(f"{encode(c):02x}" for c in linear)


# --- the diff -----------------------------------------------------------------


def _placement(obj: dict) -> dict:
    return {
        "position": to_gltf_position(obj["loc"]),
        "quaternion": _normalized(to_gltf_quaternion(obj["quat"])),
        "scale": to_gltf_scale(obj["scale"]),
    }


def _transform(base: dict, current: dict) -> tuple[dict, dict, bool]:
    """-> (from, to, changed) in Pascal's frame."""
    was, now = _placement(base), _placement(current)
    to = {
        "position": _settle_position(now["position"], was["position"]),
        "quaternion": _settle_quaternion(now["quaternion"], was["quaternion"]),
        "scale": _scale_factor(now["scale"], was["scale"]),
    }
    changed = (
        to["position"] != was["position"]
        or to["quaternion"] != was["quaternion"]
        or to["scale"] != [1.0, 1.0, 1.0]
    )
    return {"position": was["position"], "quaternion": was["quaternion"]}, to, changed


def _light_patch(base: dict, current: dict) -> tuple[dict, list[str]]:
    """Relative where Blender's units are not Pascal's: power travels as a ratio."""
    was, now = base.get("light"), current.get("light")
    if not was or not now:
        return {}, []
    patch, notes = {}, []
    if was["power"]:
        ratio = now["power"] / was["power"]
        if abs(ratio - 1.0) > POWER_NOISE:
            patch["power_ratio"] = round(ratio, 3)
    elif now["power"]:
        notes.append(
            f"{current['name']}: its light had no power at import, "
            "so a ratio cannot say how much it gained; not sent"
        )
    if _srgb_hex(now["color"]) != _srgb_hex(was["color"]):
        patch["color"] = _srgb_hex(now["color"])
    if was.get("spot_deg") is not None and now.get("spot_deg") is not None:
        if abs(now["spot_deg"] - was["spot_deg"]) > SPOT_NOISE_DEG:
            patch["spot_deg"] = round(now["spot_deg"], 2)
    return patch, notes


def _differs(base: dict, current: dict) -> bool:
    _, to, changed = _transform(base, current)
    return changed


def _pick_primary(base: dict, candidates: list[dict]) -> tuple[dict, list[dict]]:
    """The object still named as at import is the node; any other carrying the same id
    is a copy (Shift+D). If that name is gone (renamed, or the original deleted and a
    copy kept), the first un-suffixed name wins, then the first by name."""
    ordered = sorted(candidates, key=lambda o: o["name"])
    named = [o for o in ordered if o["name"] == base["name"]]
    if not named:
        named = [o for o in ordered if not DUPLICATE_SUFFIX.search(o["name"])] or ordered[:1]
    primary = named[0]
    return primary, [o for o in ordered if o is not primary]


def diff(baseline: dict, current: dict) -> dict:
    """-> {"patches": [...], "notes": [...], "counts": {...}}; see the module docstring."""
    patches: list[dict] = []
    notes: list[str] = []
    by_id: dict[str, list[dict]] = {}
    for obj in current.get("objects", []):
        if obj["kind"] not in SKIPPED_KINDS:
            by_id.setdefault(obj["id"], []).append(obj)

    # Which object is each node now: a copy whose parent is a copy came along with it
    # (Shift+D on a hierarchy), and the parent's copy already brings its subtree.
    primary_names: dict[str, str] = {}
    for base in baseline.get("objects", []):
        if base["kind"] not in SKIPPED_KINDS and by_id.get(base["id"]):
            primary_names.setdefault(base["id"], _pick_primary(base, by_id[base["id"]])[0]["name"])

    seen: set[str] = set()
    for base in baseline.get("objects", []):
        if base["kind"] in SKIPPED_KINDS or base["id"] in seen:
            continue
        seen.add(base["id"])
        head = {"id": base["id"], "kind": base["kind"], "name": base["name"]}
        candidates = by_id.get(base["id"], [])
        if not candidates:
            patches.append({"op": "delete", **head})
            continue
        primary, copies = _pick_primary(base, candidates)
        if any(o["parent"] != base["parent"] for o in candidates):
            notes.append(
                f"{base['name']} was parented to another object in Blender; "
                "Pascal keeps its host, so nothing about it was sent"
            )
            continue
        was, to, changed = _transform(base, primary)
        if changed:
            patches.append({"op": "move", **head, "name": primary["name"], "from": was, "to": to})
        light, light_notes = _light_patch(base, primary)
        notes.extend(light_notes)
        if light:
            patches.append({"op": "light", **head, "name": primary["name"], **light})
        for copy in copies:
            parent_now = primary_names.get(copy["parent"]) if copy["parent"] else None
            if parent_now is not None and copy.get("parent_name") not in (None, parent_now):
                notes.append(
                    f"{copy['name']} was copied along with {copy['parent_name']}; Pascal copies "
                    "what a node hosts with it, at the place it had (moves of it not sent)"
                )
                continue
            _, copy_to, _ = _transform(base, copy)
            patches.append({"op": "copy", **head, "name": copy["name"], "from": was, "to": copy_to})

    strangers = sorted(set(by_id) - seen)
    if strangers:
        notes.append(
            "objects carry Pascal ids this import did not have "
            f"({', '.join(strangers[:5])}); not sent"
        )

    owners_gone = {p["id"] for p in patches if p["op"] == "delete"}
    current_parts = {p["name"]: p for p in current.get("parts", [])}
    for part in baseline.get("parts", []):
        if part["owner"] in owners_gone:
            continue
        now = current_parts.get(part["name"])
        if now is None:
            notes.append(
                f"{part['name']} (a part of {part['owner']}) was deleted on its own; "
                "Pascal parts go with their node; not sent"
            )
        elif _differs(part, now):
            notes.append(
                f"{part['name']} (a part of {part['owner']}) was moved on its own; "
                "move its parent instead; not sent"
            )

    counts = {"moved": 0, "deleted": 0, "copied": 0, "lights": 0}
    for patch in patches:
        counts[
            {"move": "moved", "delete": "deleted", "copy": "copied", "light": "lights"}[patch["op"]]
        ] += 1
    return {"patches": patches, "notes": notes, "counts": counts}


def payload(site_id: str, scene: str, batch: str, result: dict) -> dict:
    """The document served at GET /pascal/changes."""
    return {
        "format": FORMAT,
        "version": VERSION,
        "siteId": site_id,
        "scene": scene,
        "batch": batch,
        **result,
    }


def describe(counts: dict) -> str:
    parts = [f"{counts[key]} {key}" for key in ("moved", "deleted", "copied") if counts.get(key)]
    if counts.get("lights"):
        parts.append(f"{counts['lights']} light{'s' if counts['lights'] != 1 else ''}")
    return ", ".join(parts) or "no changes"
