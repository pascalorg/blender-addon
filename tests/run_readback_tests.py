"""Headless checks for "Send changes to Pascal": baseline, edits, and GET /pascal/changes.

blender --background --factory-startup --python tests/run_readback_tests.py -- [fixture.glb]
"""

import json
import math
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_listener_tests import DEFAULT_FIXTURE, EDITOR, STRANGER, load_addon, request  # noqa: E402


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    fixture = argv[0] if argv else DEFAULT_FIXTURE
    load_addon()
    from pascal_addon import importer, listener, readback

    importer.import_pascal_file(bpy.context, fixture, setup_lighting=False, polish_materials=False)
    (scene,) = readback.imported_scenes()
    baseline = json.loads(scene[readback.BASELINE_PROPERTY])
    assert baseline["objects"], "no baseline recorded at import"

    # Fresh import: nothing to send (the door leaf's animation is not a change either).
    bpy.context.scene.frame_set(20)
    untouched = readback.scene_changes(scene)
    assert untouched["patches"] == [] and untouched["notes"] == [], untouched

    items = sorted((o for o in bpy.data.objects if o.get("kind") == "item"), key=lambda o: o.name)
    moved, deleted = items[0], items[1]
    moved_id, deleted_id = str(moved["pascalId"]), str(deleted["pascalId"])
    moved.location.x += 0.5
    moved.rotation_quaternion = (math.cos(math.pi / 4), 0, 0, math.sin(math.pi / 4))
    copy = moved.copy()  # what Shift+D makes: same custom properties, ".001" name
    for collection in moved.users_collection:
        collection.objects.link(copy)
    copy.location.y -= 1.0
    bpy.data.objects.remove(deleted)

    document = readback.scene_changes(scene)
    assert document["siteId"] == scene[importer.SITE_ID_PROPERTY]
    by_op = {}
    for patch in document["patches"]:
        by_op.setdefault(patch["op"], []).append(patch)
    assert [p["id"] for p in by_op["move"]] == [moved_id], by_op
    assert [p["id"] for p in by_op["delete"]] == [deleted_id], by_op
    assert [(p["id"], p["name"]) for p in by_op["copy"]] == [(moved_id, copy.name)], by_op
    move = by_op["move"][0]
    assert move["to"]["position"][0] == round(move["from"]["position"][0] + 0.5, 3), move
    assert abs(move["to"]["quaternion"][2] - math.sin(math.pi / 4)) < 1e-6, (
        "turn about Blender Z is about Pascal Y"
    )
    assert by_op["copy"][0]["to"]["position"][2] == round(move["from"]["position"][2] + 1.0, 3)
    assert document["counts"] == {"moved": 1, "deleted": 1, "copied": 1, "lights": 0}

    # Served to allowed origins only.
    port = listener.start(port=0)
    base = f"http://127.0.0.1:{port}"
    status, _, _ = request(base, "GET", "/pascal/changes", origin=EDITOR)
    assert status == 404, "nothing offered yet"
    assert bpy.ops.pascal.send_changes() == {"FINISHED"}
    status, headers, body = request(base, "GET", "/pascal/changes", origin=EDITOR)
    assert status == 200 and headers.get("Access-Control-Allow-Origin") == EDITOR, (status, headers)
    served = json.loads(body)
    assert served["counts"] == document["counts"] and served["batch"], served
    status, _, body = request(base, "GET", "/pascal/changes", origin=STRANGER)
    assert status == 403 and b"origin_not_allowed" in body, (status, body)
    # A new import makes the offer stale: it is withdrawn.
    importer.import_pascal_file(bpy.context, fixture, setup_lighting=False, polish_materials=False)
    status, _, _ = request(base, "GET", "/pascal/changes", origin=EDITOR)
    assert status == 404, "the offer outlived a re-import"
    listener.stop()
    print("OK readback:", ", ".join(f"{k} {v}" for k, v in served["counts"].items()))


if __name__ == "__main__":
    main()
