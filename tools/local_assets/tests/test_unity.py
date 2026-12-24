"""unity.py(프리팹 노드 트리·월드 변환·컴포넌트 조회) 단위 테스트. 게임 파일 없이 돈다."""
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "local_assets"))

from sources import BundleRef, Lobby  # noqa: E402
from unity import load_prefab  # noqa: E402

REF = BundleRef("a.zip", "prefab.bundle")
EXTERNALS = [SimpleNamespace(path="archive:/CAB-gone/CAB-gone")]
NULL = {"m_FileID": 0, "m_PathID": 0}


def ptr(path_id, file_id=0):
    return {"m_FileID": file_id, "m_PathID": path_id}


class FakePrefab:
    """UnityPy 객체 모양만 흉내 낸 프리팹 번들."""

    def __init__(self):
        self.objects, self.trees, self._id = [], {}, 0

    def add(self, type_name, tree) -> int:
        self._id += 1
        path_id = self._id
        self.trees[path_id] = tree
        self.objects.append(SimpleNamespace(
            path_id=path_id, type=SimpleNamespace(name=type_name),
            assets_file=SimpleNamespace(externals=EXTERNALS),
            read_typetree=lambda: self.trees[path_id]))
        return path_id

    def node(self, name, parent=0, pos=(0, 0, 0), scale=1, z_deg=0, active=True) -> int:
        """Transform 의 path_id."""
        go = self.add("GameObject", {"m_Name": name, "m_IsActive": active, "m_Component": []})
        half = math.radians(z_deg) / 2
        transform = self.add("Transform", {
            "m_GameObject": ptr(go), "m_Father": ptr(parent), "m_Children": [],
            "m_LocalPosition": dict(zip("xyz", pos)),
            "m_LocalScale": dict(zip("xyz", scale if isinstance(scale, tuple) else (scale,) * 3)),
            "m_LocalRotation": {"x": 0.0, "y": 0.0, "z": math.sin(half), "w": math.cos(half)}})
        self.trees[go]["m_Component"].append({"component": ptr(transform)})
        if parent:
            self.trees[parent]["m_Children"].append(ptr(transform))
        return transform

    def component(self, transform, type_name, tree) -> int:
        go = self.trees[transform]["m_GameObject"]["m_PathID"]
        path_id = self.add(type_name, {"m_GameObject": ptr(go), **tree})
        self.trees[go]["m_Component"].append({"component": ptr(path_id)})
        return path_id

    def behaviour(self, transform, cls, **tree) -> int:
        script = self.add("MonoScript", {"m_ClassName": cls})
        return self.component(transform, "MonoBehaviour", {"m_Script": ptr(script), **tree})

    def load(self, key="X_home", prefab="LobbyX"):
        src = SimpleNamespace(
            prefab_bundle=lambda name: REF,
            load=lambda ref: SimpleNamespace(objects=self.objects),
            resolve=lambda ref, sf, p: (ref, p["m_PathID"]) if p["m_PathID"] and not p["m_FileID"] else None)
        return load_prefab(Lobby(key, key.lower(), prefab), src)


def translation(matrix):
    return tuple(round(matrix[i][3], 6) for i in range(3))


class WorldTest(unittest.TestCase):
    def test_parent_translation_scale_and_rotation(self):
        fake = FakePrefab()
        root = fake.node("LobbyX")
        parent = fake.node("P", root, pos=(10, 0, 0), scale=2, z_deg=90)
        fake.node("C", parent, pos=(1, 0, 0))
        prefab = fake.load()
        self.assertEqual(translation(prefab.world(prefab.find("C")[0])), (10, 2, 0))

    def test_chain_deeper_than_32_levels(self):
        fake = FakePrefab()
        last = fake.node("LobbyX")
        for _ in range(40):
            last = fake.node("N", last, pos=(1, 0, 0))
        fake.node("leaf", last, pos=(1, 0, 0))
        prefab = fake.load()
        self.assertEqual(translation(prefab.world(prefab.find("leaf")[0])), (41, 0, 0))

    def test_inactive_ancestor(self):
        fake = FakePrefab()
        root = fake.node("LobbyX")
        off = fake.node("off", root, active=False)
        fake.node("child", off)
        fake.node("on", root)
        prefab = fake.load()
        child = prefab.find("child")[0]
        self.assertTrue(child.active)
        self.assertFalse(child.active_in_hierarchy)
        self.assertTrue(prefab.find("on")[0].active_in_hierarchy)


class ComponentTest(unittest.TestCase):
    def test_class_name_comes_from_mono_script_and_only_this_root(self):
        fake = FakePrefab()
        root = fake.node("LobbyX")
        other = fake.node("LobbyY")
        fake.behaviour(root, "SpineDragIK", TriggerDelay=0.1)
        fake.behaviour(other, "SpineDragIK", TriggerDelay=9)
        fake.component(root, "BoxCollider", {"m_Size": {}})
        prefab = fake.load()
        self.assertEqual(prefab.root.name, "LobbyX")
        (drag,) = prefab.components("SpineDragIK")
        self.assertEqual((drag.node, drag.tree["TriggerDelay"]), (prefab.root, 0.1))
        self.assertEqual(len(prefab.components("BoxCollider")), 1)

    def test_null_pptr_is_empty_and_unresolved_pptr_raises(self):
        fake = FakePrefab()
        root = fake.node("LobbyX")
        fake.behaviour(root, "SpineDragIK")
        prefab = fake.load()
        (drag,) = prefab.components("SpineDragIK")
        self.assertIsNone(prefab.follow(drag, NULL))
        self.assertIsNone(prefab.node_of(drag, NULL))
        with self.assertRaisesRegex(ValueError, "X_home .*LobbyX.*CAB-gone.*77"):
            prefab.follow(drag, ptr(77, 1))
        with self.assertRaisesRegex(ValueError, "X_home .*LobbyX.*999"):
            prefab.node_of(drag, ptr(999))

    def test_unresolved_script_raises(self):
        fake = FakePrefab()
        root = fake.node("LobbyX")
        fake.component(root, "MonoBehaviour", {"m_Script": ptr(5, 1)})
        with self.assertRaisesRegex(ValueError, "X_home .*LobbyX.*CAB-gone"):
            fake.load().components("SpineDragIK")


if __name__ == "__main__":
    unittest.main()
