"""Blender -> Pascal: what was moved, copied, deleted or relit since the import.

At import, `store_baseline` records every Pascal object's parent-local transform (and a
light's power, colour and spot size) on the scene's collection. *Send changes to Pascal*
snapshots the same objects again, lets `changes.diff` compare the two, and hands the
patches to the listener, which serves them at `GET /pascal/changes` for the editor's
*Pull from Blender*. The baseline lives in the .blend, so a saved file can still be sent
back later; it goes away with the collection when the scene is imported again.
"""

from __future__ import annotations

import json
import math
import uuid

import bpy

from . import changes

BASELINE_PROPERTY = "pascal_baseline"


def _parent_id(obj: bpy.types.Object) -> str | None:
    parent = obj.parent
    return str(parent["pascalId"]) if parent is not None and parent.get("pascalId") else None


def _transform(obj: bpy.types.Object) -> dict:
    # Not `matrix_local`: that one waits for a depsgraph update; these read the live values.
    loc, quat, scale = (obj.matrix_parent_inverse @ obj.matrix_basis).decompose()
    return {"loc": list(loc), "quat": list(quat), "scale": list(scale)}


def _light(obj: bpy.types.Object) -> dict | None:
    if obj.type != "LIGHT":
        return None
    data = obj.data
    return {
        "power": float(data.energy),
        "color": list(data.color),
        "spot_deg": math.degrees(data.spot_size) if data.type == "SPOT" else None,
    }


def _owner(obj: bpy.types.Object) -> bpy.types.Object | None:
    current = obj.parent
    while current is not None:
        if current.get("pascalId"):
            return current
        current = current.parent
    return None


def snapshot(objects) -> dict:
    """Plain dicts for `changes.diff`. Animated parts (door leaves) are left out: their
    transform is whatever frame the timeline is on."""
    tagged, parts = [], []
    for obj in objects:
        if obj.get("pascalId"):
            entry = {
                "name": obj.name,
                "id": str(obj["pascalId"]),
                "kind": str(obj.get("kind") or ""),
                "parent": _parent_id(obj),
                "parent_name": obj.parent.name if obj.parent is not None else None,
                **_transform(obj),
            }
            light = _light(obj)
            if light is not None:
                entry["light"] = light
            tagged.append(entry)
            continue
        owner = _owner(obj)
        if owner is not None and obj.animation_data is None:
            parts.append({"name": obj.name, "owner": str(owner["pascalId"]), **_transform(obj)})
    return {"objects": tagged, "parts": parts}


def _scene_objects(scene_collection: bpy.types.Collection) -> list[bpy.types.Object]:
    seen, out = set(), []
    for collection in [scene_collection, *scene_collection.children_recursive]:
        for obj in collection.objects:
            if obj.as_pointer() not in seen:
                seen.add(obj.as_pointer())
                out.append(obj)
    return out


def store_baseline(scene_collection: bpy.types.Collection) -> None:
    from . import listener

    scene_collection[BASELINE_PROPERTY] = json.dumps(snapshot(_scene_objects(scene_collection)))
    # An offer made against the previous import no longer matches what Pascal sent.
    listener.withdraw_changes()


def imported_scenes() -> list[bpy.types.Collection]:
    from .importer import ROOT_COLLECTION, SITE_ID_PROPERTY

    root = bpy.data.collections.get(ROOT_COLLECTION)
    if root is None:
        return []
    return [c for c in root.children if c.get(SITE_ID_PROPERTY) and c.get(BASELINE_PROPERTY)]


def scene_changes(scene_collection: bpy.types.Collection) -> dict:
    from .importer import SITE_ID_PROPERTY

    baseline = json.loads(scene_collection[BASELINE_PROPERTY])
    result = changes.diff(baseline, snapshot(_scene_objects(scene_collection)))
    return changes.payload(
        str(scene_collection[SITE_ID_PROPERTY]), scene_collection.name, uuid.uuid4().hex, result
    )


class PASCAL_OT_send_changes(bpy.types.Operator):
    """Offer what you moved, copied, deleted or relit to the Pascal editor (Pull from Blender)"""

    bl_idname = "pascal.send_changes"
    bl_label = "Send changes to Pascal"

    def execute(self, context):
        from . import listener

        scenes = imported_scenes()
        if not scenes:
            self.report(
                {"ERROR"},
                "No Pascal scene to compare with: import one first "
                "(an import made before Send changes existed has no record)",
            )
            return {"CANCELLED"}
        if len(scenes) > 1:
            names = ", ".join(c.name for c in scenes)
            self.report(
                {"ERROR"}, f"Several Pascal scenes are open ({names}); keep the one to send back"
            )
            return {"CANCELLED"}
        document = scene_changes(scenes[0])
        summary = changes.describe(document["counts"])
        if not listener.running():
            self.report({"ERROR"}, f"{summary}, but the listener is off: start it, then send again")
            return {"CANCELLED"}
        listener.publish_changes(document)
        context.window_manager.pascal_last_changes = summary
        for note in document["notes"]:
            self.report({"WARNING"}, note)
        self.report({"INFO"}, f"Ready for Pull from Blender in the editor: {summary}")
        return {"FINISHED"}


def register() -> None:
    bpy.utils.register_class(PASCAL_OT_send_changes)
    bpy.types.WindowManager.pascal_last_changes = bpy.props.StringProperty(default="")


def unregister() -> None:
    del bpy.types.WindowManager.pascal_last_changes
    bpy.utils.unregister_class(PASCAL_OT_send_changes)
