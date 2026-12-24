"""mesh.py(추가 메시) 단위 테스트. 게임 파일 없이 돈다."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "local_assets"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import mesh  # noqa: E402
from test_unity import FakePrefab, ptr  # noqa: E402

ORDER, ADDITIVE = "FX/FX_SHADER_Lobby_Order", "DSFX/FX_SHADER_Additive_0"


class Lobby(FakePrefab):
    """골격 노드(0, -962, ×100) 아래에 All_Layer 뼈가 있는 로비."""

    def __init__(self):
        super().__init__()
        root = self.node("LobbyX")
        self.home = self.node("X_home", root, pos=(0, -962, 0), scale=100)
        spine = self.behaviour(self.home, "SkeletonAnimation")
        character = self.behaviour(root, "SpineCharacter", SkeletonAnimation=ptr(spine))
        self.behaviour(root, "UILobbyContainer", SpineCharacter=ptr(character))
        self.background = self.node("X_BG", root, pos=(0, -962, 0))
        self.anchor = self.node("SkeletonUtility-SkeletonRoot", self.home)
        self.layer = self.node("All_Layer", self.node("root", self.anchor), pos=(1, 2, 0))

    def material(self, shader=ORDER, name="M", slot="_TextureSample0", texture="Dirt", **extra) -> int:
        shader = self.add("Shader", {"m_ParsedForm": {"m_Name": shader}})
        image = self.add("Texture2D", {"m_Name": texture})
        self.objects[-1].peek_name = lambda: texture
        env = {"m_Texture": ptr(image), "m_Scale": {"x": 1.5, "y": 1.0}, "m_Offset": {"x": 0.5, "y": 0.0}}
        return self.add("Material", {"m_Name": name, "m_Shader": ptr(shader), "m_SavedProperties": {
            "m_TexEnvs": [(slot, env), *((s, {**env, "m_Texture": ptr(image)}) for s in extra.get("slots", ()))],
            "m_Floats": [("_Multiply", 0.41)],
            "m_Colors": [("_Color", dict(zip("rgba", (4.0, 1.0, 1.0, 1.0)))),
                         ("_Color0", dict(zip("rgba", (1.0, 0.5, 0.25, 0.0))))]}})

    def quad(self, parent, name="Quad_1", mesh_id=10210, material=None, enabled=1, **place) -> int:
        node = self.node(name, parent, **place)
        self.component(node, "MeshFilter", {"m_Mesh": ptr(mesh_id, 1 if mesh_id == 10210 else 0)})
        self.component(node, "MeshRenderer", {"m_Enabled": enabled, "m_Materials": [ptr(material or self.material())]})
        return node

    def extra(self, setup=None):
        return mesh.extra(self.load(), setup or {})


class ExtraMeshTest(unittest.TestCase):
    def test_quad_is_placed_in_skeleton_pixels(self):
        """층 뼈 아래의 1 은 100px 이고, 골격 밖의 노드는 골격 원점에서 잰다."""
        lobby = Lobby()
        lobby.quad(lobby.layer, "LensDirt_01", pos=(3, 4, 0), scale=(22, 21, 1), z_deg=30)
        lobby.quad(lobby.background, pos=(-1404, 841, 0), scale=(1827, 3160, 30))
        dirt, light = lobby.extra()["meshes"]
        self.assertEqual((dirt["pos"], dirt["size"], dirt["rot"]), ([400.0, 600.0], [2200.0, 2100.0], 30.0))
        self.assertEqual((light["pos"], light["size"], light["rot"]), ([-1404.0, 841.0], [1827.0, 3160.0], 0.0))
        self.assertEqual([m["chain"][0][0] for m in (dirt, light)], ["All_Layer", "X_BG"])
        self.assertEqual([m["category"] for m in (dirt, light)], ["B", "A"])
        self.assertTrue(dirt["quad"])

    def test_layer_bone_uses_the_setup_pose(self):
        lobby = Lobby()
        lobby.quad(lobby.layer)
        found = lobby.extra({"All_Layer": ((5.0, 6.0, 0.0), 90.0, (2.0, 2.0, 1.0))})["meshes"][0]
        self.assertEqual((found["pos"], found["size"], found["rot"]), ([500.0, 600.0], [200.0, 200.0], 90.0))

    def test_material(self):
        lobby = Lobby()
        lobby.quad(lobby.layer, material=lobby.material(ADDITIVE, "Fx", "_Texture", "Ex_fx", slots=("_Tex_Mask",)))
        result = lobby.extra()
        row = result["meshes"][0]["materials"][0]
        self.assertEqual({k: row[k] for k in ("formula", "texture_name", "texture_file", "texture_available", "color0")},
                         {"formula": "additive_0", "texture_name": "Ex_fx", "texture_available": True,
                          "texture_file": "assets/particles/common/Ex_fx.png", "color0": [1.0, 0.5, 0.25, 0.0]})
        full = result["materials"]["Quad_1"][0]
        self.assertEqual((full["path_id"], full["shader"], full["color"]), (row["path_id"], ADDITIVE, [4.0, 1.0, 1.0, 1.0]))
        self.assertEqual(full["main_tex_st"], {"scale": [1.5, 1.0, 0.0], "offset": [0.5, 0.0, 0.0]})
        self.assertEqual((full["mask"]["name"], full["distort"]), ("Ex_fx", None))
        self.assertEqual(full["all_floats"], {"_Multiply": 0.41})
        self.assertEqual(list(result["images"]), ["Ex_fx"])

    def test_same_name_keeps_every_material(self):
        lobby = Lobby()
        for name in "ab":
            lobby.quad(lobby.layer, material=lobby.material(name=name))
        self.assertEqual(len(lobby.extra()["materials"]["Quad_1"]), 2)

    def test_skips_what_is_not_an_extra_mesh(self):
        """꺼진 것, 골격이 그리는 메시, 물결은 넣지 않는다."""
        lobby = Lobby()
        lobby.quad(lobby.layer, active=False)
        lobby.quad(lobby.layer, enabled=0)
        lobby.quad(lobby.layer, material=lobby.material(name=mesh.WATER_MATERIAL))
        lobby.behaviour(lobby.quad(lobby.background), "SkeletonAnimation")
        self.assertEqual(lobby.extra(), {"meshes": [], "materials": {}, "images": {}, "unsupported": []})

    def test_reports_what_the_player_cannot_draw(self):
        lobby = Lobby()
        lobby.quad(lobby.layer, "Odd", material=lobby.material("New/Shader"))
        lobby.quad(lobby.layer, "Shape", mesh_id=lobby.add("Mesh", {}))
        result = lobby.extra()
        self.assertEqual((result["meshes"], result["unsupported"]), ([], ["Odd: New/Shader", "Shape: 사각형이 아닌 메시"]))


class GeometryTest(unittest.TestCase):
    def helper(self, vertices, uvs, triangles):
        return mock.patch.object(mesh, "MeshHandler", lambda m: SimpleNamespace(
            process=lambda: None, m_Vertices=vertices, m_UV0=uvs, get_triangles=lambda: triangles))

    def test_reads_plane_coordinates(self):
        with self.helper([(1, 2, 9), (3, 4, 9), (5, 6, 9)], [(0, 1), (0.5, 0), (1, 1)], [[(0, 1, 2)], [(2, 1, 0)]]):
            self.assertEqual(mesh.geometry(SimpleNamespace(m_Name="M")), {
                "name": "M", "positions": [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]],
                "uvs": [[0.0, 1.0], [0.5, 0.0], [1.0, 1.0]], "indices": [0, 1, 2, 2, 1, 0]})

    def test_broken_vertex_is_removed_with_its_triangles(self):
        bad = [(0, 0, 0), (4e31, 0, 0), (1, 0, 0), (1, 1, 0)]
        with self.helper(bad, None, [[(0, 1, 2), (0, 2, 3)]]):
            found = mesh.geometry(SimpleNamespace(m_Name="M"))
        self.assertEqual((found["positions"], found["uvs"], found["indices"]),
                         ([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]], [], [0, 1, 2]))


if __name__ == "__main__":
    unittest.main()
