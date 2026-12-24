"""스파인(skel·atlas·이미지)과 로비 목록, 재질 분류를 번들에서 뽑는다.

extract(lobby, src, out) 는 out/spine/<로비>/ 와 out/scene/<로비>/ 에 파일을 쓰고,
{파일명: {키: 값}} 조각을 돌려준다. 키의 대소문자는 정답지를 따른다:
lobby_index·lobby_mat_family 는 로비 키 그대로, 나머지는 소문자
(spine_mix 는 로비가 아니라 skel 파일 이름이 키다).

페이지와 재질의 짝은 SkeletonData → SpineAtlasAsset.materials → _MainTex 를 따라간다
(재질 번들에는 Screen 블렌드용처럼 페이지 재질이 아닌 것도 있다).
날짜가 여러 개인 번들은 서로 덧붙는 조각이라, 새 것부터 읽고 같은 이름은 먼저 나온 것을 쓴다.
"""
import os
import re
import shutil
import sys
import tempfile
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path += [str(ROOT / "scripts"), str(ROOT / "scripts" / "spine_ref")]

from copy_assets import _merge_scene_into_home, _region_names, _split_atlas  # noqa: E402
from skel_parser import parse_skel  # noqa: E402
from sources import SPINE_ROOT, Opened, text_bytes  # noqa: E402
from unity import load_prefab  # noqa: E402

SKEL, ATLAS = ".skel.bytes", ".atlas.txt"
BG_NAME = re.compile(r"_bg|_background|\dbg_")
DEFAULT_MIX = 0.2                       # renderer 가 항목이 없을 때 쓰는 값
NOISE_PARAMS = (                        # renderer/spine_noise.js 가 읽는 속성
    "_CenterX", "_CenterY", "_ColorIntensity", "_GlitchFreq", "_GlitchOffset", "_GlitchThickness",
    "_NoiseTexTillingX", "_NoiseTexTillingY", "_PixelNoisePower", "_PixelNoiseSpeedX",
    "_PixelNoiseSpeedY", "_Rotate", "_ScanLineSpeed", "_SkewedX", "_SkewedY",
    "_SlopeForward", "_SlopeSide")
NOISE_COLORS = ("_Black", "_Color", "_PortraitNoiseTint")
NOISE_TEXTURES = ("_NoiseTex", "_PortraitNoiseTex")
WATER_MATERIAL = "FX_TEX_Waterwave_01"  # 플레이어가 물결 메시로 그리는 재질


# ─── 순수 규칙 ───

def atlas_pages(text: str) -> list[str]:
    return [page for page, _ in _split_atlas(text)]


def _stem(path: str) -> str:
    """'A/B.skel.bytes' → 'B'."""
    return path.rsplit("/", 1)[-1].split(".", 1)[0]


def pair_skeletons(files: list[str]) -> list[tuple[str, str]]:
    """(skel, atlas) 짝. atlas 마다 같은 폴더에서 이름이 같은 skel 을 고른다(하나뿐이면 그것)."""
    pairs = []
    for atlas in sorted(f for f in files if f.endswith(ATLAS)):
        folder = atlas.rpartition("/")[0]
        skels = [f for f in files if f.endswith(SKEL) and f.rpartition("/")[0] == folder]
        named = [f for f in skels if _stem(f).lower() == _stem(atlas).lower()]
        if named or len(skels) == 1:
            pairs.append(((named or skels)[0], atlas))
    return pairs


def _overlay(path: str) -> str | None:
    """배경 겹 종류: 'bg', 'scene', 본체면 None."""
    low = path.lower()
    return "bg" if BG_NAME.search(low) else "scene" if "scene" in low else None


def pick_home(skels: list[str], key: str) -> str:
    """본체 skel: 겹이 아닌 것 가운데 로비 이름과 같은 것, 그다음 얕은 것."""
    return min((s for s in skels if not _overlay(s)),
               key=lambda s: (_stem(s).lower() != key.lower(), s.count("/"), s))


def index_path(path: str) -> str:
    """lobby_index 표기: 하위 폴더는 유지하고, 맨 위 파일은 './' 를 붙인다."""
    path = path.removesuffix(".bytes").removesuffix(".txt")
    return path if "/" in path else "./" + path


def shader_family(shader: str) -> str | None:
    if shader == "Spine/Blend Modes/Skeleton PMA Multiply":
        return "multiply"
    if shader == "Spine/Skeleton":
        return "official"
    return "mx" if shader.startswith("Spine/Skeleton MX") else None


def material_tables(pages: dict[str, dict], screen: bool) -> tuple[dict, dict, str | None]:
    """{페이지: 재질} → (page_family 항목, page_queues 항목, mat_family 값)."""
    families = {page: f for page, m in pages.items() if (f := shader_family(m["shader"]))}
    kinds = set(families.values())
    page_family = {"default_family": next(iter(kinds)) if len(kinds) == 1 else "official",
                   "mixed": len(kinds) > 1, "pages": families, "screen_material": screen}
    queues = {page: m["queue"] for page, m in pages.items()}
    straight = {bool(m["floats"]["_StraightAlphaInput"])
                for m in pages.values() if "_StraightAlphaInput" in m["floats"]}
    mat = None if not straight else "mixed" if len(straight) > 1 else \
        "straight" if straight.pop() else "PMA"
    return page_family, queues, mat


def mix_entry(data: dict) -> dict | None:
    """SkeletonData 의 mix 설정. 기본값뿐이면 None."""
    entry = {}
    if abs(data["defaultMix"] - DEFAULT_MIX) > 1e-4:
        entry["mix"] = round(data["defaultMix"], 4)
    custom = [[a, b, round(d, 4)] for a, b, d in
              zip(data["fromAnimation"], data["toAnimation"], data["duration"])]
    if custom:
        entry["custom"] = custom
    return entry or None


def noise_entry(page: str, material: dict) -> dict | None:
    """시간 애니메이션 노이즈 재질이면 spine_noise 항목. 노이즈 텍스처를 못 찾으면 오류."""
    if "Noise" not in material["shader"]:
        return None
    noise = next((material["textures"][n] for n in NOISE_TEXTURES if n in material["textures"]), None)
    if noise is None:
        raise ValueError(f"노이즈 텍스처를 찾을 수 없습니다: {material['name']}")
    return {"colors": {n: material["colors"][n] for n in NOISE_COLORS if n in material["colors"]},
            "noise_tex": noise + ".png", "page_tex": page,
            "params": {n: material["floats"][n] for n in NOISE_PARAMS if n in material["floats"]},
            "shader": material["shader"]}


def needs_merge(skel: dict, home: set[str], overlay: set[str]) -> bool:
    """본체 skel 의 첨부가 본체 atlas 에 없고 배경 겹 atlas 에는 있는 영역을 쓰는지."""
    used = {a.get("path") or name
            for skin in skel["skins"] for slot in skin["attachments"].values()
            for name, a in slot.items() if a["type"] in ("region", "mesh", "linkedmesh")}
    return bool((used - home) & overlay)


# ─── skel ───

def _parse(data: bytes) -> dict:
    """skel_parser 는 파일 경로만 받는다."""
    handle, temp = tempfile.mkstemp(suffix=".skel")
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(data)
        with warnings.catch_warnings():      # skel_parser 는 파일을 닫지 않는다
            warnings.simplefilter("ignore", ResourceWarning)
            return parse_skel(temp)
    finally:
        os.unlink(temp)


def skel_animations(data: bytes) -> dict[str, dict]:
    """{애니메이션 이름: {duration, timelines: 개수, events: [{time, name, int, float, string}, ...]}}."""
    skel = _parse(data)
    names = [e["name"] for e in skel["events"]]
    return {anim: {"duration": body["duration"], "timelines": body["timeline_count"],
                   "events": [{"time": f["time"], "name": names[f["event"]], "int": f["intValue"],
                               "float": f["floatValue"], "string": f["stringValue"]}
                              for t in body["timelines"] if t["kind"] == "event" for f in t["frames"]]}
            for anim, body in skel["animations"].items()}


def skel_events(data: bytes) -> dict[str, list]:
    """{애니메이션 이름: 이벤트 목록} (이벤트가 없으면 빈 목록)."""
    return {anim: body["events"] for anim, body in skel_animations(data).items()}


# ─── 번들 읽기 ───

class _Bundles(Opened):
    """로비의 spine 번들 읽기."""

    def __init__(self, lobby, src):
        super().__init__(src)
        self.lobby = lobby

    def kind(self, kind: str):
        """(번들, 객체) — 새 번들부터."""
        for ref in self.src.bundles(self.lobby.group, kind):
            for obj in self.objects(ref).values():
                yield ref, obj

    def texts(self) -> dict[str, bytes]:
        """{로비 폴더 기준 경로: 내용} — skel 과 atlas."""
        files: dict[str, bytes] = {}
        prefix = f"{SPINE_ROOT}{self.lobby.group}/"
        for ref, obj in self.kind("textassets"):
            if obj.type.name != "AssetBundle":
                continue
            for path, info in obj.read_typetree()["m_Container"]:
                if path.lower().startswith(prefix):
                    text = self.objects(ref)[info["asset"]["m_PathID"]]
                    files.setdefault(path[len(prefix):], text_bytes(text.read()))
        return files

    def skeleton_data(self) -> dict[str, dict]:
        """{skel 이름(소문자): {data, pages: {텍스처 이름(소문자): (재질, 텍스처 객체)}}}."""
        found: dict[str, dict] = {}
        for ref, obj in self.kind("assets"):
            if obj.type.name != "MonoBehaviour":
                continue
            data = obj.read_typetree()
            if "skeletonJSON" not in data:
                continue
            skel = self.follow(ref, obj, data["skeletonJSON"])
            if not skel:
                continue
            name = _stem(skel[1].peek_name()).lower()
            if name in found:
                continue
            pages = {}
            for pointer in data["atlasAssets"]:
                if not (atlas := self.follow(ref, obj, pointer)):
                    continue
                for material_pointer in atlas[1].read_typetree()["materials"]:
                    if material := self.follow(*atlas, material_pointer):
                        info, texture = self.material(*material)
                        if texture:
                            pages[info["textures"]["_MainTex"].lower()] = (info, texture)
            found[name] = {"data": data, "pages": pages}
        return found

    def material(self, ref, obj) -> tuple[dict, object]:
        """(재질 정보, _MainTex 객체)."""
        tree = obj.read_typetree()
        pointer = tree["m_Shader"]
        if not (shader := self.follow(ref, obj, pointer)):
            # 셰이더 이름을 모르면 가족·노이즈 분류가 조용히 틀린다
            file_id = pointer["m_FileID"]
            external = obj.assets_file.externals[file_id - 1].path if file_id else "(같은 파일)"
            raise ValueError(f"{self.lobby.key} 셰이더를 찾을 수 없습니다: 재질 {tree['m_Name']}, "
                             f"파일 {external}, path_id {pointer['m_PathID']}")
        props = tree["m_SavedProperties"]
        textures, main = {}, None
        for name, env in props["m_TexEnvs"]:
            if name != "_MainTex" and name not in NOISE_TEXTURES:
                continue
            if target := self.follow(ref, obj, env["m_Texture"]):
                textures[name] = target[1].peek_name()
                main = target[1] if name == "_MainTex" else main
        return {"name": tree["m_Name"],
                "shader": shader[1].read_typetree()["m_ParsedForm"]["m_Name"],
                "queue": tree["m_CustomRenderQueue"], "floats": dict(props["m_Floats"]),
                "colors": {n: [c["r"], c["g"], c["b"], c["a"]] for n, c in props["m_Colors"]},
                "textures": textures}, main


def home_skel(lobby, src) -> tuple[str, bytes]:
    """본체 skel 의 (로비 폴더 기준 경로, 바이트)."""
    files = _Bundles(lobby, src).texts()
    home = pick_home([skel for skel, _ in pair_skeletons(list(files))], lobby.key)
    return home, files[home]


def read_skel(lobby, src) -> bytes:
    return home_skel(lobby, src)[1]


# ─── 추출 ───

def _regions(atlas: Path) -> set[str]:
    return {name for _, lines in _split_atlas(atlas.read_text(encoding="utf-8"))
            for name in _region_names(lines)}


def _merge_overlays(home_skel: bytes, home_atlas: Path, scene_dir: Path,
                    scene_atlases: list[str]) -> None:
    """본체가 배경 겹의 영역을 쓰는 로비는 그 영역과 페이지를 본체 쪽에 합친다."""
    overlay = set().union(*(_regions(scene_dir / a) for a in scene_atlases))
    if needs_merge(_parse(home_skel), _regions(home_atlas), overlay):
        for page in _merge_scene_into_home(str(home_atlas), str(scene_dir), scene_atlases):
            shutil.copy2(scene_dir / page, home_atlas.parent / page)


def extract(lobby, src, out: Path) -> dict[str, dict]:
    bundles = _Bundles(lobby, src)
    files = bundles.texts()
    skeletons = bundles.skeleton_data()
    pairs = dict(pair_skeletons(list(files)))
    home = pick_home(list(pairs), lobby.key)
    spine_dir, scene_dir = out / "spine" / lobby.key, out / "scene" / lobby.key

    index = {"skel": index_path(home), "atlas": index_path(pairs[home])}
    materials: dict[str, dict] = {}     # 페이지 png → 재질
    mixes, screen, scene_atlases = {}, False, []
    for skel, atlas in sorted(pairs.items()):
        overlay = _overlay(skel)
        # 배경 겹은 assets/scene/<로비>/ 에 파일 이름만으로 놓는다
        names = [(f.rsplit("/", 1)[-1] if overlay else f).removesuffix(".bytes").removesuffix(".txt")
                 for f in (skel, atlas)]
        base = scene_dir if overlay else spine_dir
        for name, source in zip(names, (skel, atlas)):
            (base / name).parent.mkdir(parents=True, exist_ok=True)
            (base / name).write_bytes(files[source])
        found = skeletons.get(_stem(skel).lower())
        if not found:
            raise ValueError(f"SkeletonData 가 없습니다: {skel}")
        pages = atlas_pages(files[atlas].decode("utf-8"))
        for page in pages:
            stem = page.rsplit(".", 1)[0].lower()
            if stem not in found["pages"]:
                raise ValueError(f"atlas 페이지의 재질·텍스처가 없습니다: {atlas} {page}")
            material, texture = found["pages"][stem]
            texture.read().image.save((base / names[1]).parent / page)
            materials[page] = material
        screen |= bool(found["data"]["blendModeMaterials"]["screenMaterials"])
        if mix := mix_entry(found["data"]):
            mixes[_stem(skel).lower()] = mix
        if overlay:
            scene_atlases.append(names[1])
            index.setdefault(overlay, {"skel": names[0], "atlas": names[1], "png": pages})

    home_atlas = spine_dir / pairs[home].removesuffix(".txt")
    if scene_atlases:
        _merge_overlays(files[home], home_atlas, scene_dir, scene_atlases)
    index["png"] = atlas_pages(home_atlas.read_text(encoding="utf-8"))

    page_family, queues, mat = material_tables(materials, screen)
    noise = {m["name"]: entry for page, m in materials.items() if (entry := noise_entry(page, m))}
    low = lobby.key.lower()
    return {
        "lobby_index.json": {lobby.key: index},
        "spine_mix.json": mixes,
        "spine_page_family.json": {low: page_family},
        "lobby_mat_family.json": {lobby.key: mat} if mat else {},
        "lobby_page_queues.json": {low: queues},
        "spine_noise.json": {low: noise} if noise else {},
    }


def water_queue(lobby, src, out: Path) -> dict[str, dict]:
    """물결 메시의 재질 큐. 플레이어는 이 값으로 물이 놓일 슬롯을 정한다. 프리팹이 필요해 따로 둔다."""
    queues = {}
    prefab = load_prefab(lobby, src) if lobby.prefab else None
    for renderer in prefab.components("MeshRenderer") if prefab else ():
        for pointer in renderer.tree["m_Materials"]:
            if target := prefab.follow(renderer, pointer):
                material = target[1].read_typetree()
                if material["m_Name"] == WATER_MATERIAL:
                    queues[lobby.key.lower()] = {"queue": material["m_CustomRenderQueue"]}
    return {"lobby_page_queues.json:water_queues": queues}
