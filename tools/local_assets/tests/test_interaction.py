"""interaction.py(터치·말풍선·변환값·화면비) 단위 테스트. 게임 파일 없이 돈다."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "local_assets"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from interaction import _ik_zones, aspect_key, aspect_keys, aspect_scale, box, padding_entry, padding_keys, skeleton_node, transform_entry, zone_name  # noqa: E402
from test_unity import NULL, FakePrefab, ptr  # noqa: E402


class ZoneTest(unittest.TestCase):
    def test_object_names_map_to_zones(self):
        names = ["EyeIK", "HairPatIK", "Pinch_L", "PinchIK", "HandFollowIK", "Touch_IK", "HairPatIK_2", "BodyTouch"]
        self.assertEqual([zone_name(n) for n in names],
                         ["eye", "hairpat", "pinch", "pinch", "hand", "touch", "pat2", None])

    def test_box_center_and_size_go_through_the_world_transform(self):
        fake = FakePrefab()
        root = fake.node("LobbyX")
        parent = fake.node("P", root, pos=(100, 50, 0), scale=2)
        fake.node("Z", parent, pos=(10, 20, 0))
        prefab = fake.load()
        collider = {"m_Center": {"x": 5, "y": -5, "z": 0}, "m_Size": {"x": 30, "y": 40, "z": 0}}
        # 중심 (100+2*15, 50+2*15) = (130, 80), 골격 좌표는 y 를 뒤집고 962 를 뺀다
        self.assertEqual(box(prefab, prefab.find("Z")[0], collider),
                         {"cx": 130.0, "cy": -1042.0, "w": 60.0, "h": 80.0})

    def test_box_rotation_is_stored_with_flipped_sign(self):
        fake = FakePrefab()
        root = fake.node("LobbyX")
        fake.node("Z", root, z_deg=90)
        prefab = fake.load()
        collider = {"m_Center": {"x": 1, "y": 0, "z": 0}, "m_Size": {"x": 2, "y": 4, "z": 0}}
        self.assertEqual(box(prefab, prefab.find("Z")[0], collider),
                         {"cx": 0.0, "cy": -963.0, "w": 2.0, "h": 4.0, "rot": -1.5708})

    def test_box_size_uses_the_x_scale_for_both_axes(self):
        fake = FakePrefab()
        root = fake.node("LobbyX")
        parent = fake.node("P", root, scale=(2, 3, 1))
        fake.node("Z", parent)
        prefab = fake.load()
        collider = {"m_Center": {"x": 0, "y": 0, "z": 0}, "m_Size": {"x": 10, "y": 10, "z": 0}}
        record = box(prefab, prefab.find("Z")[0], collider)
        self.assertEqual((record["w"], record["h"]), (20.0, 20.0))

    def test_rotation_keeps_the_quaternion_sign(self):
        # (z, w) 와 (-z, -w) 는 같은 회전이지만 정답지는 쿼터니언 그대로 -2*atan2(z, w) 를 저장한다
        fake = FakePrefab()
        root = fake.node("LobbyX")
        fake.node("Z", root, z_deg=330)
        prefab = fake.load()
        collider = {"m_Center": {"x": 0, "y": 0, "z": 0}, "m_Size": {"x": 1, "y": 1, "z": 0}}
        self.assertEqual(box(prefab, prefab.find("Z")[0], collider)["rot"], -5.7596)


class DragTest(unittest.TestCase):
    def test_drag_values_are_in_the_bone_parent_space(self):
        # 플레이어는 drag 값을 bone.x/y 에 그대로 넣는다. 조상 뼈의 배율(1.5)을 곱하면 누를 때 뼈가 튄다
        fake = FakePrefab()
        root = fake.node("LobbyX")
        character = fake.node("Character", root)
        skeleton = fake.node("X_home", character, scale=100)
        layer = fake.node("PC_Layer", skeleton, scale=1.5)
        bone = fake.node("Touch_Eye", layer)
        zone = fake.node("EyeIK", root)
        asset = fake.add("MonoBehaviour", {"scale": 0.009999999776482582})
        animation = fake.behaviour(skeleton, "SkeletonAnimation", skeletonDataAsset=ptr(asset))
        controller = fake.behaviour(character, "SpineCharacter", SkeletonAnimation=ptr(animation))
        fake.component(zone, "BoxCollider", {"m_Center": {"x": 0, "y": 0, "z": 0}, "m_Size": {"x": 1, "y": 1, "z": 0}})
        xyz = lambda x, y: {"x": x, "y": y, "z": 0}
        fake.behaviour(zone, "SpineDragIK", SpineController=ptr(controller), Bone=ptr(bone), TriggerDelay=0.1,
                       FollowDragSpeed01=0.2, FollowReleaseSpeed01=0.1, IngClip=NULL, EndClip=NULL,
                       OrigLocalPos=xyz(-0.28, 0.12), MinLocalPos=xyz(-0.7, -0.15), MaxLocalPos=xyz(0.06, 0.5),
                       BoneCenterOffset=xyz(0.01, 0.02))
        prefab = fake.load()
        self.assertEqual(_ik_zones(prefab, prefab.find("Character")[0])["eye"]["drag"], {
            "ox": -28.0, "oy": -12.0, "x0": -70.0, "y0": -50.0, "x1": 6.0, "y1": 15.0,
            "offx": 1.0, "offy": -2.0, "scale": 100.0})


def sprite(width, height):
    return {"mSpriteName": "Lobby_balloon", "mWidth": width, "mHeight": height,
            "leftAnchor": {"absolute": -79, "target": {"m_FileID": 0, "m_PathID": 7}},
            "rightAnchor": {"absolute": 59}, "topAnchor": {"absolute": 45},
            "bottomAnchor": {"absolute": -44}}


class PaddingTest(unittest.TestCase):
    def test_padding_is_stored_as_absolute_values(self):
        entry = padding_entry(sprite(234, 207), {"mWidth": 96, "mHeight": 118})
        self.assertEqual(entry, {"L": 79, "R": 59, "T": 45, "B": 44, "sprite": "Lobby_balloon",
                                 "verified": True, "raw": {"L": -79, "R": 59, "T": 45, "B": -44},
                                 "target": 7})

    def test_stale_size_snapshot_is_marked_anchor_only(self):
        entry = padding_entry(sprite(224, 207), {"mWidth": 96, "mHeight": 118})
        self.assertEqual(entry["verify_mode"], "anchor_only")
        self.assertEqual((entry["geom_detail"]["sprite_w"], entry["geom_detail"]["expected_w"]), (224, 234))


class NamingTest(unittest.TestCase):
    def test_aspect_key_follows_the_prefab_name(self):
        self.assertEqual(aspect_key("LobbyAiri"), "airi_home")
        self.assertEqual(aspect_key("LobbyShiroko_multi"), "shiroko_multi_home")
        self.assertEqual(aspect_key("LobbyCH0060"), "ch0060_home")


class PlayerKeyTest(unittest.TestCase):
    """플레이어는 로비 키로도 찾으므로, 정답지 키와 다르면 로비 키로도 싣는다."""

    def test_padding_is_stored_under_prefab_name_and_lobby_key(self):
        lobby = SimpleNamespace(key="Airi0_home", prefab="LobbyAiri")
        self.assertEqual(padding_keys(lobby), ["LobbyAiri", "Airi0_home"])
        multi = SimpleNamespace(key="LobbyAyane_multi", prefab="LobbyAyane_multi")
        self.assertEqual(padding_keys(multi), ["LobbyAyane_multi"])

    def test_aspect_adds_the_lobby_key_only_when_case_insensitive_match_fails(self):
        keys = lambda key, prefab: aspect_keys(SimpleNamespace(key=key, prefab=prefab))
        self.assertEqual(keys("Hanako_home", "LobbyHanako"), ["hanako_home"])
        self.assertEqual(keys("Airi0_home", "LobbyAiri"), ["airi_home", "Airi0_home"])
        self.assertEqual(keys("LobbyShiroko_multi", "LobbyShiroko_multi"),
                         ["shiroko_multi_home", "LobbyShiroko_multi"])


class AspectTest(unittest.TestCase):
    def test_nodes_that_never_move_are_dropped(self):
        fake = FakePrefab()
        root = fake.node("LobbyX")
        talk, think = fake.node("Talk", root), fake.node("Think", root)
        zero, moved = {"x": 0.0, "y": -0.0, "z": 0.0}, {"x": -2.84999942779541, "y": 45.9, "z": 0.0}
        setting = lambda node, narrow: {"Transform": {"m_FileID": 0, "m_PathID": node},
                                        "MostNarrowAdd": narrow, "MostWideAdd": zero}
        fake.behaviour(root, "UIManualScaleByAspect", mostNarrowScale=1.149999976158142,
                       mostWideScale=1.0, offsetSettings=[setting(talk, moved), setting(think, zero)])
        self.assertEqual(aspect_scale(fake.load()), {
            "narrow": 1.15, "wide": 1.0,
            "nodes": [{"name": "Talk", "narrowAdd": [-2.85, 45.9, 0.0], "wideAdd": [0.0, -0.0, 0.0]}]})


class TransformTest(unittest.TestCase):
    def test_local_position_scale_and_father(self):
        fake = FakePrefab()
        root = fake.node("LobbyX")
        parent = fake.node("P", root, pos=(5, 5, 0))
        fake.node("X_home", parent, pos=(0, -962, 0), scale=100)
        node = fake.load().find("x_home")[0]
        self.assertEqual(transform_entry(node), {"pos": [0, -962], "scale": 100, "father": parent})

    def test_multi_lobby_skeleton_is_not_the_same_named_root(self):
        fake = FakePrefab()
        root = fake.node("LobbyX")
        parent = fake.node("LobbyXSpine", root)
        skeleton = fake.node("LobbyX", parent)
        fake.behaviour(skeleton, "SkeletonAnimation")
        self.assertEqual(skeleton_node(fake.load(), "LobbyX").path_id, skeleton)


if __name__ == "__main__":
    unittest.main()
