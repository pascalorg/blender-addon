"""The Blender -> Pascal diff, without Blender.

python tests/test_changes.py
"""

import copy
import importlib.util
import math
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("pascal_changes", os.path.join(ROOT, "changes.py"))
changes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(changes)

IDENTITY = [1.0, 0.0, 0.0, 0.0]


def obj(
    name,
    pascal_id,
    kind="item",
    parent="level_ground",
    loc=(0, 0, 0),
    quat=IDENTITY,
    scale=(1, 1, 1),
    **extra,
):
    return {
        "name": name,
        "id": pascal_id,
        "kind": kind,
        "parent": parent,
        "loc": list(loc),
        "quat": list(quat),
        "scale": list(scale),
        **extra,
    }


def blender_z_turn(degrees):
    half = math.radians(degrees) / 2
    return [math.cos(half), 0.0, 0.0, math.sin(half)]


# Shaped like the fixture: two walls whose labels collide ("Wall", "Wall.001") on import,
# an item's empty with its mesh part, a zone with the add-on's own fill.
BASELINE = {
    "objects": [
        obj("Sofa", "item_sofa", loc=(1.0, -2.0, 0.0)),
        obj("Bed", "item_bed", parent="level_first", loc=(-1.0, -2.0, 0.0)),
        obj("Wall", "wall_a", kind="wall", loc=(0.0, 0.0, 1.25)),
        obj("Wall.001", "wall_b", kind="wall", parent="level_first", loc=(0.0, 0.0, 1.25)),
        obj("Living room", "zone_living", kind="zone"),
        obj("Living room floor", "zone_living", kind="zone-floor", parent="zone_living"),
        obj(
            "Lamp",
            "item_lamp",
            loc=(0.0, 1.0, 2.0),
            light={"power": 100.0, "color": [1.0, 1.0, 1.0], "spot_deg": 45.0},
        ),
    ],
    "parts": [
        {
            "name": "sofa-body",
            "owner": "item_sofa",
            "loc": [0, 0, 0.4],
            "quat": IDENTITY,
            "scale": [1, 1, 1],
        }
    ],
}


def current():
    return copy.deepcopy(BASELINE)


def find(state, name):
    return next(o for o in state["objects"] if o["name"] == name)


def ops(result, op):
    return [p for p in result["patches"] if p["op"] == op]


class DiffTests(unittest.TestCase):
    def test_untouched_scene_sends_nothing(self):
        result = changes.diff(BASELINE, current())
        self.assertEqual(result["patches"], [])
        self.assertEqual(result["notes"], [])
        self.assertEqual(changes.describe(result["counts"]), "no changes")

    def test_noise_is_snapped_away(self):
        now = current()
        sofa = find(now, "Sofa")
        sofa["loc"] = [1.0004, -2.0003, 0.0002]  # under half a millimetre
        sofa["quat"] = blender_z_turn(0.005)  # under 0.01 degrees
        sofa["scale"] = [1.00005, 0.99996, 1.0]
        find(now, "Lamp")["light"]["power"] = 100.2
        self.assertEqual(changes.diff(BASELINE, now)["patches"], [])

    def test_a_move_is_in_pascals_frame_and_keeps_untouched_components(self):
        now = current()
        find(now, "Sofa")["loc"] = [1.5, -2.0002, 0.0]
        (move,) = ops(changes.diff(BASELINE, now), "move")
        self.assertEqual(move["id"], "item_sofa")
        # Blender (x, y, z) -> Pascal (x, z, -y): the sofa sat at Pascal [1, 0, 2].
        self.assertEqual(move["from"]["position"], [1.0, 0.0, 2.0])
        self.assertEqual(move["to"]["position"], [1.5, 0.0, 2.0])
        self.assertEqual(move["to"]["quaternion"], IDENTITY)
        self.assertEqual(move["to"]["scale"], [1.0, 1.0, 1.0])

    def test_moved_components_round_to_the_millimetre(self):
        now = current()
        find(now, "Sofa")["loc"] = [1.23456, -2.0, 0.0]
        (move,) = ops(changes.diff(BASELINE, now), "move")
        self.assertEqual(move["to"]["position"], [1.235, 0.0, 2.0])

    def test_a_turn_about_blenders_z_is_a_turn_about_pascals_y(self):
        now = current()
        find(now, "Sofa")["quat"] = blender_z_turn(90)
        (move,) = ops(changes.diff(BASELINE, now), "move")
        w, x, y, z = move["to"]["quaternion"]
        self.assertAlmostEqual(w, math.cos(math.pi / 4), places=6)
        self.assertAlmostEqual(y, math.sin(math.pi / 4), places=6)
        self.assertEqual((x, z), (0.0, 0.0))
        self.assertEqual(move["to"]["position"], move["from"]["position"])

    def test_scale_travels_as_a_factor_on_pascals_axes(self):
        now = current()
        find(now, "Sofa")["scale"] = [2.0, 3.0, 1.0]  # Blender's Y is Pascal's Z
        (move,) = ops(changes.diff(BASELINE, now), "move")
        self.assertEqual(move["to"]["scale"], [2.0, 1.0, 3.0])

    def test_a_deleted_object_deletes_its_node(self):
        now = current()
        now["objects"] = [o for o in now["objects"] if o["name"] != "Bed"]
        result = changes.diff(BASELINE, now)
        self.assertEqual([(p["op"], p["id"]) for p in result["patches"]], [("delete", "item_bed")])
        self.assertEqual(result["counts"]["deleted"], 1)

    def test_a_duplicate_with_the_same_id_is_a_copy_at_its_own_place(self):
        now = current()
        now["objects"].append(obj("Sofa.001", "item_sofa", loc=(3.0, -2.0, 0.0)))
        result = changes.diff(BASELINE, now)
        (copied,) = ops(result, "copy")
        self.assertEqual((copied["id"], copied["name"]), ("item_sofa", "Sofa.001"))
        self.assertEqual(copied["to"]["position"], [3.0, 0.0, 2.0])
        self.assertEqual(copied["from"]["position"], [1.0, 0.0, 2.0])
        self.assertEqual(ops(result, "move"), [], "the original did not move")

    def test_a_hierarchy_copied_together_is_one_copy(self):
        # Shift+D on the sofa with a tray standing on it: Pascal's copy of the sofa brings
        # the tray along, so the tray's own copy must not be cloned a second time.
        base = current()
        base["objects"].append(obj("Tray", "item_tray", parent="item_sofa", parent_name="Sofa"))
        now = copy.deepcopy(base)
        now["objects"].append(obj("Sofa.001", "item_sofa", loc=(3.0, -2.0, 0.0)))
        now["objects"].append(
            obj("Tray.001", "item_tray", parent="item_sofa", parent_name="Sofa.001")
        )
        result = changes.diff(base, now)
        self.assertEqual([(p["op"], p["id"]) for p in result["patches"]], [("copy", "item_sofa")])
        self.assertIn("Tray.001 was copied along with Sofa.001", result["notes"][0])

    def test_a_child_copied_on_its_own_is_a_copy(self):
        base = current()
        base["objects"].append(obj("Tray", "item_tray", parent="item_sofa", parent_name="Sofa"))
        now = copy.deepcopy(base)
        now["objects"].append(obj("Tray.001", "item_tray", parent="item_sofa", parent_name="Sofa"))
        result = changes.diff(base, now)
        self.assertEqual([(p["op"], p["id"]) for p in result["patches"]], [("copy", "item_tray")])

    def test_suffixed_names_from_the_import_are_not_copies(self):
        # "Wall.001" is the second wall's label after Blender de-duplicated it: another id.
        self.assertEqual(ops(changes.diff(BASELINE, current()), "copy"), [])

    def test_zone_fills_are_not_copies_of_their_zone(self):
        result = changes.diff(BASELINE, current())
        self.assertEqual(result["patches"], [])

    def test_deleting_the_original_and_keeping_a_copy_is_a_move(self):
        now = current()
        now["objects"] = [o for o in now["objects"] if o["name"] != "Sofa"]
        now["objects"].append(obj("Sofa.001", "item_sofa", loc=(3.0, -2.0, 0.0)))
        result = changes.diff(BASELINE, now)
        self.assertEqual([p["op"] for p in result["patches"]], ["move"])
        self.assertEqual(result["patches"][0]["to"]["position"], [3.0, 0.0, 2.0])

    def test_a_renamed_object_still_is_its_node(self):
        now = current()
        find(now, "Sofa")["name"] = "Couch"
        self.assertEqual(changes.diff(BASELINE, now)["patches"], [])

    def test_light_edits_are_relative(self):
        now = current()
        light = find(now, "Lamp")["light"]
        light.update(power=250.0, color=[1.0, 0.5, 0.25], spot_deg=60.0)
        (patch,) = ops(changes.diff(BASELINE, now), "light")
        self.assertEqual(patch["power_ratio"], 2.5)
        self.assertEqual(patch["color"], "#ffbc89")
        self.assertEqual(patch["spot_deg"], 60.0)

    def test_a_part_moved_on_its_own_is_reported_not_sent(self):
        now = current()
        now["parts"][0]["loc"] = [0.5, 0.0, 0.4]
        result = changes.diff(BASELINE, now)
        self.assertEqual(result["patches"], [])
        self.assertIn("sofa-body", result["notes"][0])

    def test_reparenting_is_reported_not_sent(self):
        now = current()
        sofa = find(now, "Sofa")
        sofa.update(parent="level_first", loc=[5.0, 5.0, 0.0])
        result = changes.diff(BASELINE, now)
        self.assertEqual(result["patches"], [])
        self.assertIn("parented", result["notes"][0])

    def test_ids_from_elsewhere_are_reported(self):
        now = current()
        now["objects"].append(obj("Chair", "item_stranger"))
        self.assertIn("item_stranger", changes.diff(BASELINE, now)["notes"][0])

    def test_payload_and_summary(self):
        now = current()
        find(now, "Sofa")["loc"] = [2.0, -2.0, 0.0]
        now["objects"] = [o for o in now["objects"] if o["name"] != "Bed"]
        now["objects"].append(obj("Sofa.001", "item_sofa", loc=(3.0, -2.0, 0.0)))
        result = changes.diff(BASELINE, now)
        document = changes.payload("site_x", "Demo", "batch1", result)
        self.assertEqual(document["format"], "pascal-blender-changes")
        self.assertEqual(document["siteId"], "site_x")
        self.assertEqual(changes.describe(result["counts"]), "1 moved, 1 deleted, 1 copied")


if __name__ == "__main__":
    unittest.main()
