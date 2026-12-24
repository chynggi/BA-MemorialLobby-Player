"""모든 로비가 함께 쓰는 리소스: UI 스프라이트, 폰트, 로딩, 클릭 효과, 노이즈, 오프닝, 학생 아이콘, 클립 이름별 mix.

extract_shared(src, out) 는 shared_map.json 의 {출력 경로: 원본 이름} 대로 out/ 에 파일을 쓰고 경고를 돌려준다.
학생 아이콘은 대응표 없이 로비 목록과 게임 테이블에서 정하고, data/clip_intro_mix.json 은 모든 로비의 클립에서 모은다.

대응표 다시 만들기:  python tools/local_assets/shared.py --discover [--ref .reference/core/assets]
  정답지(--ref)는 무엇을 찾을지(파일 이름)와 맞게 찾았는지 확인하는 데만 쓴다. 정답지의 내용은 대응표에도
  출력에도 들어가지 않는다. 원본 번들을 모두 열어 보므로 몇 분 걸린다.

항목:
  {"type": "Texture2D"|"Font"|"AudioClip", "name", "bundle_prefix", "source": "gl"(글로벌판일 때)}
  {"type": "sprite", "atlas", "name", "bundle_prefix"}     NGUI 아틀라스에서 잘라 낸다
    이미지 항목은 "resize": [w, h], "tint": [r, g, b](게임 위젯의 mColor) 를 더 둘 수 있다
  {"type": "video", "apk", "member"}                       패키지(xapk) 안의 영상 → H.264
  {"type": "media", "name"}                                raw 폴더의 파일 그대로
  {"type": "typetree", "name", "bundle_prefix"}            MonoBehaviour 의 필드를 JSON 으로
  {"type": "mixer", "name", "bundle_prefix"}               AudioMixer 의 BGM 음량(music_bus)
  {"type": "apkfont", "apk", "name"}                       패키지 안의 글꼴(Font 이름으로 찾는다)
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "scripts"))

from copy_assets import _compute_core  # noqa: E402
import clips  # noqa: E402
import sources  # noqa: E402
from sources import Opened, load_config  # noqa: E402
from tables import _Tables  # noqa: E402

HERE = Path(__file__).resolve().parent
SHARED_MAP = HERE / "shared_map.json"
PORTRAITS = "uis-01_common-01_character-_mxload-textures-"
COLLECTIONS = "uis-01_common-14_charactercollect-_mxload-textures-"     # 배경이 있는 큰 초상
INTRO_MIX = "data/clip_intro_mix.json"
MIX_PARTIAL = "clip_mix_partial"            # INTRO_MIX 를 만들 때 읽지 못한 로비의 경고
ICON_SIZE = (120, 120)
VIDEO_ARGS = ["-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
              "-movflags", "+faststart"]
# bitexact: 같은 소리를 여러 로비가 변환해도 파일이 같다(ogg 의 일련번호가 난수가 아니다)
AUDIO_ARGS = ["-c:a", "libvorbis", "-q:a", "5", "-fflags", "+bitexact", "-flags:a", "+bitexact"]
NEEDS_FFMPEG = ("video", "AudioClip")
APK_FONT_SIZE = range(3 << 20, (30 << 20) + 1)      # 일본어 글꼴이 든 파일의 크기. 이 밖은 열지 않는다
SNAPSHOTS = ("DefaultMix", "LobbySpine")             # renderer/app.js bgmActiveGain 이 고르는 것
LENGTH_TOLERANCE = 0.01                             # 소리 길이(초)


def _run_ffmpeg(ffmpeg: str, source: Path, args: list[str], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(source), *args, str(target)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise ValueError(f"ffmpeg 변환 실패 {target.name}: {result.stderr.strip()[-500:]}")


def write_audio(ffmpeg: str, clip, target: Path) -> None:
    """AudioClip 객체 → ogg."""
    with tempfile.TemporaryDirectory() as temp:
        source = Path(temp) / "clip.wav"
        source.write_bytes(next(iter(clip.read().samples.values())))
        _run_ffmpeg(ffmpeg, source, AUDIO_ARGS, target)


def music_bus(mixer: dict) -> dict:
    """AudioMixer → 로비 BGM 이 지나는 Music Bus 의 스냅샷별 음량(dB). 이름은 0 으로 끝나는 문자열의 나열이다."""
    constant = mixer["m_MixerConstant"]
    names = lambda key: bytes(constant[key]).decode("utf-8").split("\0")
    index = constant["groups"][names("groupNameBuffer").index("Music Bus")]["volumeIndex"]
    volumes = {name: snapshot["values"][index]
               for name, snapshot in zip(names("snapshotNameBuffer"), constant["snapshots"])}
    return {"music_bus": {"volume_index": index, "snapshots_db": {n: volumes[n] for n in SNAPSHOTS}}}


# ─── 원본 읽기 ───

class _Assets:
    """대응표 항목 → 원본. 같은 번들과 아틀라스는 한 번만 연다."""

    def __init__(self, src):
        self.src, self.opened, self._atlases = src, Opened(src), {}
        self.missed = False             # find_asset 이 빈손인 적이 있다

    def object(self, type_name: str, entry: dict, name: str | None = None):
        """(번들, 객체). 없으면 None."""
        found = self.src.find_asset(type_name, name or entry["name"], entry["bundle_prefix"],
                                    entry.get("source", "jp"))
        self.missed |= not found
        return found and (found[0], self.opened.objects(found[0])[found[1]])

    def atlas(self, entry: dict) -> tuple | None:
        """(아틀라스 그림, {스프라이트 이름: 사각형}). 같은 이름의 텍스처를 _MainTex 로 쓰는 UIAtlas 다."""
        key = entry["bundle_prefix"], entry["atlas"], entry.get("source", "jp")
        if key not in self._atlases:
            self._atlases[key] = self._load_atlas(entry)
        return self._atlases[key]

    def _load_atlas(self, entry: dict):
        texture = self.object("Texture2D", entry, entry["atlas"])
        if not texture:
            return None
        ref = texture[0]
        for obj in list(self.opened.objects(ref).values()):
            if obj.type.name != "MonoBehaviour":
                continue
            tree = obj.read_typetree()
            if "mSprites" not in tree or not (material := self.opened.follow(ref, obj, tree["material"])):
                continue
            environments = dict(material[1].read_typetree()["m_SavedProperties"]["m_TexEnvs"])
            main = self.opened.follow(material[0], material[1], environments["_MainTex"]["m_Texture"])
            if main and main[1].path_id == texture[1].path_id:
                return texture[1].read().image.convert("RGBA"), {s["name"]: s for s in tree["mSprites"]}
        return None

    def image(self, entry: dict):
        """Texture2D·sprite 항목의 그림. 없으면 None."""
        from PIL import Image, ImageChops
        if entry["type"] == "sprite":
            atlas = self.atlas(entry)
            rect = atlas and atlas[1].get(entry["name"])
            if not rect:
                return None
            x, y = rect["x"], rect["y"]
            image = atlas[0].crop((x, y, x + rect["width"], y + rect["height"]))
        else:
            found = self.object("Texture2D", entry)
            if not found:
                return None
            image = found[1].read().image.convert("RGBA")
        if "resize" in entry:
            image = image.resize(tuple(entry["resize"]), Image.LANCZOS)
        if "tint" in entry:
            image = ImageChops.multiply(image, Image.new("RGBA", image.size, (*entry["tint"], 255)))
        return image


def _video(src, entry: dict, target: Path, ffmpeg: str) -> bool:
    """변환 결과는 원본 내용의 해시로 캐시에 둔다. 원본이 바뀔 때만 다시 변환한다."""
    package = src.package()
    if not package:
        return False
    with zipfile.ZipFile(package) as outer:
        with zipfile.ZipFile(io.BytesIO(outer.read(entry["apk"]))) as apk:
            if entry["member"] not in apk.namelist():
                return False
            data = apk.read(entry["member"])
    digest = hashlib.sha256(data + json.dumps(VIDEO_ARGS).encode()).hexdigest()
    cached = src.config.cache.parent / "video" / f"{digest}.mp4"
    if not cached.is_file():
        cached.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cached.parent) as temp:
            source, result = Path(temp) / "source.mp4", Path(temp) / "result.mp4"
            source.write_bytes(data)
            _run_ffmpeg(ffmpeg, source, VIDEO_ARGS, result)
            os.replace(result, cached)
    shutil.copyfile(cached, target)
    return True


def _apk_fonts(src, apk_name: str) -> dict[str, Path]:
    """패키지 안의 {Font 이름: 글꼴 파일}. 파일 이름이 해시라 열어 봐야 하므로, 패키지마다 한 번만 찾아 캐시에 둔다."""
    package = src.package()
    if not package:
        return {}
    stat = package.stat()
    identity = json.dumps([package.name, stat.st_size, stat.st_mtime_ns, apk_name, len(APK_FONT_SIZE)])
    folder = src.config.cache.parent / "apkfont" / hashlib.sha256(identity.encode()).hexdigest()
    index = folder / "index.json"
    if not index.is_file():
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
            names: dict[str, str] = {}
            with zipfile.ZipFile(package) as outer:
                with zipfile.ZipFile(io.BytesIO(outer.read(apk_name))) as apk:
                    for info in apk.infolist():
                        if not info.filename.startswith("assets/bin/Data/") or info.file_size not in APK_FONT_SIZE:
                            continue
                        for obj in sources._load_bytes(apk.read(info)).objects:
                            if obj.type.name != "Font":
                                continue
                            data = obj.read()
                            if data.m_FontData and (name := obj.peek_name()) not in names:
                                names[name] = str(len(names))
                                (Path(temp) / names[name]).write_bytes(bytes(data.m_FontData))
            (Path(temp) / "index.json").write_text(json.dumps(names), encoding="utf-8")
            shutil.rmtree(folder, ignore_errors=True)
            os.rename(temp, folder)
            os.mkdir(temp)                          # TemporaryDirectory 가 치울 빈 폴더
    return {name: folder / file for name, file in json.loads(index.read_text(encoding="utf-8")).items()}


def _write(assets: _Assets, entry: dict, target: Path, ffmpeg: str | None) -> bool:
    """항목 하나를 target 에 쓴다. 원본이 없으면 False."""
    target.parent.mkdir(parents=True, exist_ok=True)
    kind = entry["type"]
    if kind == "video":
        return _video(assets.src, entry, target, ffmpeg)
    if kind == "media":
        source = assets.src.media(entry["name"])
        if source:
            shutil.copyfile(source, target)
        return bool(source)
    if kind == "apkfont":
        font = _apk_fonts(assets.src, entry["apk"]).get(entry["name"])
        if font:
            shutil.copyfile(font, target)
        return bool(font)
    if kind == "typetree":
        found = assets.object("MonoBehaviour", entry)
        if not found:
            return False
        fields = {k: v for k, v in found[1].read_typetree().items() if not k.startswith("m_")}
        target.write_text(json.dumps(fields, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        return True
    if kind == "mixer":
        found = assets.object("AudioMixerController", entry)
        if found:
            target.write_text(json.dumps(music_bus(found[1].read_typetree())), encoding="utf-8")
        return bool(found)
    if kind in ("Texture2D", "sprite"):
        image = assets.image(entry)
        if image is None:
            return False
        image.save(target, **({"quality": 90} if target.suffix == ".webp" else {}))
        return True
    found = assets.object(kind, entry)
    if not found:
        return False
    if kind == "Font":
        target.write_bytes(bytes(found[1].read().m_FontData or b""))
    else:
        write_audio(ffmpeg, found[1], target)
    return True


# ─── 학생 아이콘 ───

def _costume_key(lobby_key: str) -> str:
    """renderer/app.js costumeIconKey: 의상 접미사는 남기고 바깥 접미사만 뗀다."""
    rest = lobby_key.lower().removeprefix("lobby")
    while found := re.search("(_home_gl|_home|_teen|_multi|_gl)$", rest):
        rest = rest[:found.start()]
    return rest


def _portrait_names(tables: _Tables, lobby) -> list[tuple[str, str]]:
    """이 로비의 초상 후보 (번들 앞부분, 이름). 도감 초상이 먼저, 없으면 작은 초상.

    테이블에 있으면 의상의 경로를, 없으면 scripts/copy_assets.py extract_portraits 의 이름 규칙을 쓴다.
    """
    core = _compute_core(lobby.key)
    stem = re.sub("_(home|multi)$", "", lobby.key, flags=re.IGNORECASE)
    memory = tables.row("MemoryLobbyExcel", "PrefabName", lobby.prefab or "Lobby" + stem)
    character = tables.row("CharacterExcel", "Id", memory.get("CharacterId"))
    group = character.get("CostumeGroupId")
    costumes = [r for r in tables.rows("CostumeExcel") if group and r["CostumeGroupId"] == group]
    costume = next((r for r in costumes if r["IsDefault"]), costumes[0] if costumes else {})
    number = re.fullmatch(r"ch(\d+)", core)
    named = f"Student_Portrait_{core.upper() if number else core.capitalize()}"
    collections = [costume.get("CollectionTexturePath", "").rsplit("/", 1)[-1], named + "_Collection"]
    names = [costume.get("TextureDir", "").rsplit("/", 1)[-1], named]
    if number:
        names.append(f"NPC_Portrait_NP{number[1]}")
    return [(COLLECTIONS, name) for name in collections if name] \
        + [(PORTRAITS, n) for name in names if name for n in (name, name + "_Small")]


def _icon(image, collection: bool):
    """도감 초상은 가운데 정사각형을 잘라 쓰고, 작은 초상은 자르지 않고 투명 여백을 둔다."""
    from PIL import Image, ImageOps
    if collection:
        return ImageOps.fit(image, ICON_SIZE, Image.LANCZOS)
    return ImageOps.pad(image, ICON_SIZE, Image.LANCZOS, color=(0, 0, 0, 0))


def _icons(src, assets: _Assets, out: Path) -> list[dict]:
    """students/<이름>.webp 와 icon_index.json. 키는 플레이어가 찾는 의상 키와 core 다."""
    tables, warnings, index, cores, made = _Tables(src), [], {}, {}, {}
    for lobby in src.lobbies():
        for prefix, name in _portrait_names(tables, lobby):
            if found := assets.object("Texture2D", {"bundle_prefix": prefix}, name):
                break
        else:
            warnings.append({"lobby": lobby.key, "code": "icon_missing", "detail": "초상 텍스처 없음"})
            continue
        texture = found[1].read()
        student = re.sub("^(student|npc)_portrait_|_collection$", "", texture.m_Name, flags=re.IGNORECASE)
        student = re.sub(r"^(ch|np)(?=\d)", lambda m: m[1].upper(), student, flags=re.IGNORECASE)
        file = student[:1].upper() + student[1:] + ".webp"
        if file not in made:
            made[file] = True
            (out / "students").mkdir(parents=True, exist_ok=True)
            _icon(texture.image.convert("RGBA"), prefix == COLLECTIONS).save(out / "students" / file, quality=90)
        key, core = _costume_key(lobby.key), _compute_core(lobby.key)
        index[key] = file
        cores.setdefault(core, file)
    index = dict(sorted((cores | index).items()))       # 의상 키가 core 와 같으면 그 로비의 것
    if index:
        (out / "students").mkdir(parents=True, exist_ok=True)
        (out / "students" / "icon_index.json").write_text(
            json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    return warnings


def extract_shared(src, out: Path) -> list[dict]:
    """공용 리소스를 out/ 에 쓴다. 원본이 없는 항목은 경고, 원본을 읽지 못한 것은 오류(ValueError)다.

    INTRO_MIX 만은 읽지 못한 로비를 빼고 만들어 MIX_PARTIAL 로 알린다. build.py 가 이전의 온전한 표를 지킨다.
    """
    entries = json.loads(SHARED_MAP.read_text(encoding="utf-8"))
    ffmpeg = shutil.which(src.ffmpeg)
    assets = _Assets(src)
    missing, skipped = [], []
    for rel, entry in entries.items():
        if not ffmpeg and entry["type"] in NEEDS_FFMPEG:
            skipped.append(rel)
        elif not _write(assets, entry, out / rel, ffmpeg):
            missing.append(rel)
    warnings = [{"lobby": "", "code": "shared_missing", "detail": rel} for rel in missing]
    if skipped:
        warnings.append({"lobby": "", "code": "ffmpeg_missing",
                         "detail": f"ffmpeg 를 찾을 수 없어 만들지 않았습니다({src.ffmpeg}): " + ", ".join(skipped)})
    icons = _icons(src, assets, out)
    missing += [w["lobby"] for w in icons]
    warnings += icons
    mix, unread = clips.intro_mix(src)
    warnings += [{"lobby": lobby, "code": MIX_PARTIAL, "detail": f"{INTRO_MIX} 에 들어가지 않음: {reason}"}
                 for lobby, reason in unread]
    if mix:
        (out / INTRO_MIX).parent.mkdir(parents=True, exist_ok=True)
        (out / INTRO_MIX).write_text(json.dumps(mix, ensure_ascii=False), encoding="utf-8")
    prefixes = tuple(name for kind, name in src.used if kind == "prefix")
    # 읽지 못한 것이 있으면, 찾지 못한 에셋은 그 안에 있을 수 있다
    if src.errors and (assets.missed or missing or any(lost.startswith(prefixes) for lost in src.lost)):
        raise ValueError("읽지 못한 원본이 있어 공용 리소스의 이전 결과를 유지합니다: "
                         + "; ".join(map(str, src.errors)))
    return warnings


# ─── 대응표 만들기 ───

# 정답지 이름이 원본 이름과 다른 것. 출처는 docs/ui-theme.md, docs/memory/ba-ui-theme-kit-v3.md
ALIASES = {
    "ui/angle_deco.png": "Image_AngleBtn_Deco", "ui/tex_dots.png": "Common_Bg_Texture_Type01",
    "ui/grad.png": "Common_Gradient", "ui/frame_story.png": "Img_Frame_Story",
}
SPRITE_ALIASES = {"loading/spinner.png": ("Common", "Common_Login_Loading"),
                  "ui/Lobby_balloon.png": ("Common", "Lobby_balloon"),
                  "ui/Lobby_balloon2.png": ("Common", "Lobby_balloon2"),
                  "ui/Common_Balloon_Type2.png": ("Common", "Common_Balloon_Type2")}
# 게임 위젯의 mColor 를 곱한 변형: (밑그림, 색)
TINTS = {"ui/btn_white_tint.png": ("ui/btn_white.png", [141, 228, 255]),
         "ui/raius10_btn.png": ("ui/raius10.png", [141, 228, 255]),
         "ui/raius10_sel.png": ("ui/raius10.png", [209, 237, 255])}
VIDEO = {"type": "video", "apk": "UnityDataAssetPack.apk", "member": "assets/Video/title.mp4"}
BGM = {"type": "media", "name": "media/Prologue/Audio/Videos/pv-a.ogg"}
# 게임의 로비 카메라 설정. 플레이어는 data/lobby_camera_config.json 을 읽는다
CAMERA = {"type": "typetree", "name": "LobbyCameraConfigPP",
          "bundle_prefix": "assets-_mx-spinelobbies-_mxcommon-_mxdependency-assets-"}
MIXER = {"type": "mixer", "name": "MasterMixer",
         "bundle_prefix": "prologgroup-assets-_mx-addressableasset-audio-audiomixer-_mxprolog-"}
# 정답지와 견주지 않고 그대로 넣는 것. 오프닝은 index.html 이 loading/ 을, main.js 의 intro-media 가 intro/ 를 읽는다
FIXED = {"loading/title_h264.mp4": VIDEO, "intro/title_h264.mp4": VIDEO,
         "loading/pv-a.ogg": BGM, "intro/pv-a.ogg": BGM, "data/lobby_camera_config.json": CAMERA,
         "data/lobby_bgm_mixer.json": MIXER}
# 한국어 인게임 글꼴(경기천년제목)은 글로벌판의 것, 일본어 인게임 글꼴(신고)은 JP 패키지의 것이다
_KR_FONT = {"type": "Font", "bundle_prefix": "prologdepengroup-assets-_mx-uis-_mxcommon-_mxprolog-",
            "source": "gl"}
FIXED |= {"fonts/BA-GyeonggiTitle-Medium.ttf": _KR_FONT | {"name": "MainFont"},
          "fonts/BA-GyeonggiTitle-Bold.ttf": _KR_FONT | {"name": "MainFont_Bold"},
          "loading/font.otf": _KR_FONT | {"name": "MainFont"}}
FIXED |= {f"fonts/BA-ShinMGoUpr-{weight}.otf": {"type": "apkfont", "apk": VIDEO["apk"],
                                                "name": f"U-OTF-ShinMGoUpr-{weight}"}
          for weight in ("Medium", "DeBold")}
# 정답지에는 없지만 플레이어가 읽는 것(renderer/app.js 의 titleLogo). 이름만으로 정한다
LOGOS = {"loading/title_logo_jp.png": "Title_Logo",
         "loading/title_logo_tw.png": "Title_Logo_tw",
         "loading/title_logo_kr.png": "Title_Logo_kr"}
# 대응표를 만들 때 열어 볼 번들
SEARCH = {
    "jp": re.compile(r"^(prolog\w*-assets-_mx-|assets-_mx-(uis|effectsfreezed|etceffects|shaders|characters|"
                     r"npcs|spinelobbies|scenes-raid|minigame)|uis-0[01]|audio-sfx_ui|effect-ui|ui-_mx)"),
    "gl": re.compile(r"^(prolog\w*-assets-_mx-|assets-_mx-uis|uis-0[01])"),
}
SOURCE_TYPES = ("Texture2D", "Font", "AudioClip")
TOLERANCE = 12          # 곱한 알파 기준 평균 차. 정답지는 Android(ASTC), 원본은 Windows(BC7) 압축이다


def _prefix(member: str) -> str:
    return re.sub(r"\d{4}-\d\d-\d\d.*$", "", member)


def _inventory_of(task: tuple[str, Path, list[str]]) -> list[tuple]:
    """(source, type, 소문자 이름, 원래 이름, 번들 앞부분). zip 하나 또는 파일 묶음 하나를 읽는다."""
    import UnityPy
    source, path, members = task
    found = []
    with zipfile.ZipFile(path) if source == "jp" else contextlib.nullcontext() as archive:
        for member in members:
            try:
                data = archive.read(member) if archive else (path / member).read_bytes()
                for obj in UnityPy.load(data).objects:
                    if obj.type.name in SOURCE_TYPES and (name := obj.peek_name()):
                        found.append((source, obj.type.name, name.lower(), name, _prefix(member)))
            except Exception as e:
                print(f"[경고] 읽기 실패 {member}: {e}", file=sys.stderr)
    return found


def _inventory(src) -> dict[tuple[str, str], set]:
    """{(타입, 소문자 이름): {(source, 원래 이름, 번들 앞부분)}}"""
    by_zip: dict[str, list[str]] = {}
    for member, zip_name in src._zip_of.items():
        if SEARCH["jp"].search(member):
            by_zip.setdefault(zip_name, []).append(member)
    tasks = [("jp", src.raw / "bundles" / z, members) for z, members in by_zip.items()]
    if src.gl_raw:
        folder = src.gl_raw / "bundles"
        names = sorted(p.name for p in folder.iterdir() if SEARCH["gl"].search(p.name))
        tasks += [("gl", folder, names[i:i + 100]) for i in range(0, len(names), 100)]
    inventory: dict[tuple[str, str], set] = {}
    with ProcessPoolExecutor(4) as pool:
        for rows in pool.map(_inventory_of, tasks):
            for source, type_name, low, name, prefix in rows:
                inventory.setdefault((type_name, low), set()).add((source, name, prefix))
    return inventory


def _difference(image, reference) -> float | None:
    """곱한 알파 기준의 평균 차. 크기가 다르면 None."""
    import numpy
    if image.size != reference.size:
        return None
    a, b = (numpy.asarray(x.convert("RGBA"), dtype=float) for x in (image, reference))
    for x in (a, b):
        x[..., :3] *= x[..., 3:] / 255
    return float(numpy.abs(a - b).mean())


def _match(entry: dict, image, reference) -> tuple[float | None, dict]:
    """(차이, 항목). 정답지보다 크고 비율이 같은 원본은 줄여서 견주고 항목에 resize 를 적는다."""
    from PIL import Image
    (width, height), (w, h) = image.size, reference.size
    if (width, height) != (w, h) and width > w and width * h == height * w:
        image, entry = image.resize((w, h), Image.LANCZOS), entry | {"resize": [w, h]}
    return _difference(image, reference), entry


def _jp_first(inventory: dict, type_name: str, name: str) -> list[tuple]:
    """(source, 원래 이름, 번들 앞부분). gl_raw_dir 은 선택 사항이라 JP 를 먼저 쓴다."""
    return sorted(inventory.get((type_name, name.lower()), ()), key=lambda c: (c[0] != "jp", c))


def _entry(type_name: str, source: str, name: str, prefix: str) -> dict:
    return {"type": type_name, "name": name, "bundle_prefix": prefix,
            **({"source": source} if source == "gl" else {})}


def _duration(path: Path, ffmpeg: str) -> float:
    """소리 파일의 길이(초)."""
    ffprobe = Path(shutil.which(ffmpeg) or ffmpeg).with_name("ffprobe.exe")
    result = subprocess.run([str(ffprobe), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                             str(path)], capture_output=True, text=True, check=True)
    return float(result.stdout)


def _image_candidates(rel: str, meta: dict, inventory: dict):
    """rel 의 그림이 될 수 있는 항목들."""
    stem = rel.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    if rel in SPRITE_ALIASES or rel.startswith("ui/") and stem in meta:
        atlas, name = SPRITE_ALIASES.get(rel) or (meta[stem]["page"], meta[stem]["src"])
        for source, _, prefix in _jp_first(inventory, "Texture2D", atlas):
            yield {"type": "sprite", "atlas": atlas, "name": name, "bundle_prefix": prefix,
                   **({"source": source} if source == "gl" else {})}
        return
    tip = re.fullmatch(r"loading_tip_(\w\w)_(\d+)", stem)
    names = [f"LoadingImage_{tip[2]}_{tip[1]}"] if tip else [ALIASES.get(rel, stem)]
    names.append(re.sub(r"_\d$", "", names[0]))          # 정답지가 겹친 이름에 붙인 번호
    for name in dict.fromkeys(n.lower() for n in names):
        for source, original, prefix in _jp_first(inventory, "Texture2D", name):
            yield _entry("Texture2D", source, original, prefix)
        if ("Texture2D", name) in inventory:
            return


def discover(src, ref_dir: Path, meta_path: Path) -> tuple[dict, list[str], dict[str, float]]:
    """(대응표, 원본을 못 찾은 정답지 파일, {파일: 차이}). 학생 아이콘은 대응표에 넣지 않는다."""
    from PIL import Image
    inventory = _inventory(src)
    assets = _Assets(src)
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    files = sorted(p.relative_to(ref_dir).as_posix() for folder in
                   ("ui", "fonts", "loading", "clickfx", "spine_noise") for p in (ref_dir / folder).iterdir())
    entries, lost, differences = {}, [], {}
    for rel in files:
        if rel.endswith((".js", ".css", ".json")) or rel in TINTS or rel in FIXED:
            continue
        path, best = ref_dir / rel, None
        if rel.endswith((".png", ".webp")):
            reference = Image.open(path).convert("RGBA")
            for entry in _image_candidates(rel, meta, inventory):
                image = assets.image(entry)
                value, entry = (None, entry) if image is None else _match(entry, image, reference)
                # 허용치 안의 JP 가 있으면 차이가 조금 더 작은 GL 이 있어도 JP 를 쓴다
                if value is not None and value <= TOLERANCE and (
                        best is None or (entry.get("source") == "gl", value)
                        < (best.get("source") == "gl", differences[rel])):
                    best, differences[rel] = entry, value
        elif rel.endswith((".ttf", ".otf")):
            names = (path.stem.removeprefix("BA-"), *(k[1] for k in inventory if k[0] == "Font"))
            candidates = [c for name in names for c in _jp_first(inventory, "Font", name)]
            for candidate in sorted(candidates, key=lambda c: c[0] != "jp"):
                entry = _entry("Font", *candidate)
                found = assets.object("Font", entry)
                if found and bytes(found[1].read().m_FontData or b"") == path.read_bytes():
                    best = entry
                    break
        else:
            length = _duration(path, src.ffmpeg)
            for candidate in _jp_first(inventory, "AudioClip", path.stem):
                entry = _entry("AudioClip", *candidate)
                found = assets.object("AudioClip", entry)
                if found and abs(found[1].read().m_Length - length) <= LENGTH_TOLERANCE:
                    best = entry
                    break
        if best:
            entries[rel] = best
        else:
            lost.append(rel)
    for rel, (base, tint) in TINTS.items():
        if base in entries:
            entries[rel] = entries[base] | {"tint": tint}
        else:
            lost.append(rel)
    entries.update(FIXED)
    for rel, name in LOGOS.items():
        for candidate in _jp_first(inventory, "Texture2D", name)[:1]:
            entries[rel] = _entry("Texture2D", *candidate)
    lost = [rel for rel in lost if rel not in entries]
    return dict(sorted(entries.items())), sorted(lost), differences


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="shared.py", description="공용 리소스의 원본 대응표를 만든다.")
    parser.add_argument("--discover", action="store_true", required=True)
    parser.add_argument("--ref", type=Path, default=ROOT / ".reference" / "core" / "assets")
    args = parser.parse_known_args(argv)[0]
    from sources import Sources
    src = Sources(load_config(argv, HERE / "local.json"))
    entries, lost, differences = discover(src, args.ref, ROOT / "assets" / "ui" / "ui_sprites_meta.json")
    SHARED_MAP.write_text(json.dumps(entries, ensure_ascii=False, indent=1) + "\n", encoding="utf-8",
                          newline="\n")
    worst = sorted(differences.items(), key=lambda x: -x[1])[:10]
    print(f"대응표 {len(entries)}개: {SHARED_MAP}")
    print("차이가 큰 것:", ", ".join(f"{rel} {value:.2f}" for rel, value in worst))
    for rel in lost:
        print(f"[원본 없음] {rel}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
