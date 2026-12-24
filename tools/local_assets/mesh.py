"""로비에 놓인 추가 메시(렌즈 얼룩, 빛줄기)와 파티클 모양 메시.

좌표는 particles.py 와 같은 골격의 px 이고, 층 뼈는 기본 자세로 계산한다.
플레이어가 그릴 수 있는 것은 Unity 내장 사각형이다. 골격이 그리는 메시는 플레이어가 골격으로 그리므로 넣지 않는다.
"""
import math

from UnityPy.helpers.MeshHelper import MeshHandler

from interaction import _character, _skeleton_units
from particles import CLASHING, PX, _chain, _file_name, _save, frames, num, rgba, setup_pose
from spine import WATER_MATERIAL, _parse, read_skel
from unity import load_prefab

QUAD = 10210                # Unity 내장 Quad 의 path_id
MESH_MODE = 4               # ParticleSystemRenderer 의 m_RenderMode
LAYER = "All_Layer"         # 플레이어가 층 뼈를 따라 움직일 메시를 chain 의 첫 이름으로 가른다
# 셰이더 → (플레이어의 그리기 방식, 주 텍스처 슬롯, 혼합)
SHADERS = {
    "FX/FX_SHADER_Lobby_Order": ("lobby_order", "_TextureSample0", ["One", "One"]),
    "DSFX/FX_SHADER_Additive_0": ("additive_0", "_Texture", ["One", "One"]),
    "DSFX/FX_SHADER_AlphaBlend_Add_Distort_0": ("alpha_blend_distort", "_Tex_Main", ["One", "OneMinusSrcAlpha"]),
}


# ─── 정점 ───

def geometry(mesh) -> dict:
    """화면 평면의 정점과 삼각형. 값이 깨진 정점은 그 삼각형과 함께 뺀다."""
    helper = MeshHandler(mesh)
    helper.process()
    good = [i for i, v in enumerate(helper.m_Vertices) if all(math.isfinite(c) and abs(c) <= 1e6 for c in v[:2])]
    index = {old: new for new, old in enumerate(good)}
    uvs = helper.m_UV0 or []
    return {"name": mesh.m_Name, "positions": [[num(c) for c in helper.m_Vertices[i][:2]] for i in good],
            "uvs": [[num(c) for c in uvs[i][:2]] for i in good] if uvs else [],
            "indices": [index[i] for part in helper.get_triangles() for triangle in part
                        if all(i in index for i in triangle) for i in triangle]}


def particle_meshes(prefab) -> dict[str, dict]:
    """{메시 path_id: 정점} — 메시 모양으로 그리는 파티클이 쓰는 것."""
    found = {}
    for renderer in prefab.components("ParticleSystemRenderer"):
        if renderer.tree["m_RenderMode"] != MESH_MODE:
            continue
        for slot in ("m_Mesh", "m_Mesh1", "m_Mesh2", "m_Mesh3"):
            target = prefab.follow(renderer, renderer.tree[slot])
            if target and str(target[1].path_id) not in found:
                found[str(target[1].path_id)] = geometry(target[1].read())
    return found


# ─── 추가 메시 ───

def _slot(slots: dict, name: str) -> dict | None:
    if name not in slots:
        return None
    entry = slots[name]
    return {"name": entry["name"], **{n: [num(entry[f][a]) for a in "xy"] + [0.0]
                                      for n, f in (("scale", "m_Scale"), ("offset", "m_Offset"))}}


def _material(prefab, target, images: dict) -> tuple[dict, dict] | str:
    """(lobby_extra_mesh 의 재질, lobby_extra_mesh_mats 의 재질). 그릴 수 없는 셰이더면 그 이름."""
    tree = target[1].read_typetree()
    saved, owner = tree["m_SavedProperties"], f"재질 {tree['m_Name']}"
    shader = prefab.bundles.require(*target, tree["m_Shader"], owner)[1].read_typetree()["m_ParsedForm"]["m_Name"]
    if shader not in SHADERS:
        return shader
    formula, main, blend = SHADERS[shader]
    slots = {}
    for slot, entry in saved["m_TexEnvs"]:
        if texture := prefab.bundles.require(*target, entry["m_Texture"], owner):
            slots[slot] = {**entry, "name": texture[1].peek_name()}
            if slot in (main, "_Tex_Mask", "_Tex_Distort"):
                images[_file_name(slots[slot]["name"])] = texture[1]
    colors = {n: rgba(v) for n, v in saved["m_Colors"]}
    texture, path_id = _slot(slots, main), str(target[1].path_id)
    name = texture and texture["name"]
    if name in CLASHING:
        raise ValueError(f"{owner}: 로비마다 그림이 다른 텍스처 {name}")   # 플레이어가 공용 폴더에서만 읽는다
    color = colors.get("_Color")
    return ({"name": tree["m_Name"], "path_id": path_id, "resolved": True, "shader": shader, "formula": formula,
             "blend": blend, "color": color, "color0": colors.get("_Color0"), "texture_slot": main,
             "texture_name": name, "texture_available": bool(name),
             "texture_file": name and f"assets/particles/common/{_file_name(name)}.png"},
            {"path_id": path_id, "shader": shader, "color": color, "color0": colors.get("_Color0"),
             "main_tex_st": texture and {n: texture[n] for n in ("scale", "offset")},
             "mask": _slot(slots, "_Tex_Mask"), "distort": _slot(slots, "_Tex_Distort"),
             "all_floats": {n: num(v) for n, v in saved["m_Floats"]}, "all_colors": colors})


def extra(prefab, setup: dict) -> dict:
    """{meshes, materials: {노드 이름: 재질 목록}, images, unsupported: 그리지 못하는 것}."""
    result = {"meshes": [], "materials": {}, "images": {}, "unsupported": []}
    frame_of, anchor, _ = frames(prefab, setup)
    skeletons = {c.node for c in prefab.components("SkeletonAnimation")}
    filters = {c.node: c for c in prefab.components("MeshFilter")}
    for renderer in prefab.components("MeshRenderer"):
        node = renderer.node
        targets = [t for p in renderer.tree["m_Materials"] if (t := prefab.follow(renderer, p))]
        if node in skeletons or not targets or not renderer.tree["m_Enabled"] or not node.active_in_hierarchy \
                or any(t[1].read_typetree()["m_Name"] == WATER_MATERIAL for t in targets):
            continue
        if filters[node].tree["m_Mesh"]["m_PathID"] != QUAD:
            result["unsupported"].append(f"{node.name}: 사각형이 아닌 메시")
            continue
        images: dict = {}
        materials = [_material(prefab, t, images) for t in targets]
        if unknown := [m for m in materials if isinstance(m, str)]:
            result["unsupported"].append(f"{node.name}: {', '.join(unknown)}")
            continue
        frame, names = frame_of(node), [n.name for n in reversed(_chain(node))]
        position = anchor.local([a - b for a, b in zip(frame.pos, anchor.pos)])
        x, y = ([v * PX for v in anchor.local(axis)] for axis in frame.axes()[:2])
        chain = list(reversed(_chain(node)))[names.index(LAYER) if LAYER in names else 1:]
        result["meshes"].append({
            "go": node.name, "category": "B" if "LensDirt" in node.name else "A", "quad": True,
            "renderable": True, "mesh_path_id": QUAD, "pos": [num(v * PX, 2) for v in position[:2]],
            "size": [num(math.hypot(*axis[:2]), 2) for axis in (x, y)],
            "rot": num(math.degrees(math.atan2(x[1], x[0])), 3),
            "chain": [[n.name, [num(v, 4) for v in n.pos], [num(v, 4) for v in n.scale]] for n in chain],
            "materials": [m[0] for m in materials]})
        kept = result["materials"].setdefault(node.name, [])
        kept += [m[1] for m in materials if m[1] not in kept]
        result["images"].update(images)
    return result


def extract(lobby, src, out) -> dict[str, dict]:
    if not lobby.prefab:
        return {}
    prefab = load_prefab(lobby, src)
    bones = _parse(read_skel(lobby, src))["bones"]
    found = extra(prefab, setup_pose(bones, _skeleton_units(prefab, _character(prefab))))
    _save(found["images"], out / "particles", lobby.key.lower())
    fragment = {"mesh_geom.json": particle_meshes(prefab), "lobby_extra_mesh.json": {},
                "lobby_extra_mesh_geom.json": {},       # 사각형뿐이라 비어 있지만, 플레이어가 파일을 읽는다
                "lobby_extra_mesh_mats.json": {}}
    if found["meshes"]:
        fragment["lobby_extra_mesh.json"] = {lobby.key.lower(): {"meshes": found["meshes"]}}
        # 플레이어는 이 표만 로비 키 그대로 찾는다
        fragment["lobby_extra_mesh_mats.json"] = dict.fromkeys((lobby.key.lower(), lobby.key), found["materials"])
    if found["unsupported"]:
        fragment["_warnings"] = {"extra_mesh_unsupported": "; ".join(found["unsupported"])}
    return fragment
