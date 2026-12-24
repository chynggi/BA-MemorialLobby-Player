"""후처리 값과 빛 분류.

후처리는 프리팹의 Volume 이 가리키는 프로필에서 읽는다. 노드 이름이 역할을 정한다:
  PPV    늘 켜져 있는 색수차·리프트 감마 게인·파니니
  PPV_C  오프닝의 노출 번쩍임. 세기(weight)가 0 이 아니면 idle 에도 그만큼 섞인다
  PPV_D  오프닝의 흐림 (값은 timeline.py 의 flash_curves 에 있다)
  PPV_L  렌즈 왜곡
게임이 덮어쓰지 않는 값(m_OverrideState 0)과 꺼진 컴포넌트는 화면을 바꾸지 않으므로 싣지 않는다.
lobby_post_components 만 원래 값과 덮어쓰기 여부를 함께 적는다.

빛 분류(T1~T3)는 저장소의 scripts/light_census.mjs 와 light_score.py 를 그대로 쓴다. skel 을 idle 까지 재생해
가장 큰 가산 슬롯 하나가 화면을 얼마나 덮는지 잰다. 로비마다 node 를 한 번 띄운다.
"""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from sources import ROOT
from spine import _Bundles, pair_skeletons      # scripts/ 를 sys.path 에 더한다
from timeline import flash_curves, read_timeline
from unity import load_prefab

from light_score import coverage, tier

CENSUS = ROOT / "scripts" / "light_census.mjs"
CHROMA_SCALE = 0.05         # ChromaticAberration.intensity → 플레이어의 ch
LUMINANCE = (0.2126729, 0.7151522, 0.072175)
APPLIED = {"PPV": {"ChromaticAberration", "LiftGammaGain", "PaniniProjection"}, "PPV_C": {"ColorAdjustments"},
           "PPV_D": {"DepthOfField"}, "PPV_L": {"LensDistortion"}}      # 플레이어가 그릴 줄 아는 것
VARIANTS = ("_gl", "_home", "_teen", "_multi")      # renderer/app.js baPostCfgFor 가 벗기는 순서


# ─── 볼륨 읽기 ───

def read_volumes(prefab) -> dict[str, tuple[float, dict | None]]:
    """{노드 이름: (세기, {컴포넌트 이름: 값})}. 프로필이 빈 볼륨은 값이 None 이다."""
    volumes = {}
    for volume in prefab.components("Volume"):
        profile = prefab.follow(volume, volume.tree["sharedProfile"])
        found = None
        if profile:
            targets = [prefab.bundles.require(*profile, pptr, volume.node.name)
                       for pptr in profile[1].read_typetree()["components"]]
            found = {prefab.bundles.class_name(*t): t[1].read_typetree() for t in targets if t}
        volumes[volume.node.name] = volume.tree["weight"], found
    return volumes


def unknown(volumes: dict) -> list[str]:
    """플레이어가 그릴 줄 모르는 볼륨과 컴포넌트."""
    found = [name for name in volumes if name not in APPLIED]
    for name, (_, components) in volumes.items():
        found += [f"{name} {cls}" for cls, tree in (components or {}).items()
                  if name in APPLIED and tree["active"] and cls not in APPLIED[name]]
    return sorted(found)


def _override(component: dict, field: str) -> float:
    """덮어쓰는 값. 덮어쓰지 않으면 0 (여기서 읽는 숫자 항목은 모두 0 이 효과 없음이다)."""
    parameter = component[field]
    return parameter["m_Value"] if parameter["m_OverrideState"] else 0


def prepare_lgg(value: dict, kind: str) -> list[float]:
    """URP ColorUtils.PrepareLiftGammaGain. kind 는 lift, gamma, gain."""
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (value[a] for a in "xyz")]
    scaled = [c * (0.15 if kind == "lift" else 0.8) for c in linear]
    offset = value["w"] + (kind != "lift") - sum(c * k for c, k in zip(scaled, LUMINANCE))
    if kind == "gamma":
        return [1 / max(c + offset, 1e-3) for c in scaled]
    return [c + offset for c in scaled]


# ─── 출력 항목 ───

def _base(components: dict) -> tuple[dict, dict]:
    """PPV 의 (lobby_post_config 항목, lobby_post_components 항목)."""
    config, raw = {}, {}
    if (chroma := components.get("ChromaticAberration")) and chroma["active"]:
        raw["ca"] = round(chroma["intensity"]["m_Value"], 4)
        if intensity := _override(chroma, "intensity"):
            config["ch"] = round(intensity * CHROMA_SCALE, 6)
    if panini := components.get("PaniniProjection"):
        distance, crop = panini["distance"]["m_Value"], panini["cropToFit"]["m_Value"]
        raw["panini"] = {"active": bool(panini["active"]), "d": distance, "crop": crop}
        if panini["active"]:
            config["p"] = [distance, crop]
    if (lgg := components.get("LiftGammaGain")) and lgg["active"]:
        raw["lg"] = {}
        for kind, name, digits in (("gain", "g", 5), ("gamma", "gm", 5), ("lift", "l", 6)):
            value, override = lgg[kind]["m_Value"], lgg[kind]["m_OverrideState"]
            raw["lg"][kind] = [*(round(value[a], 4) for a in "xyzw"), override]
            prepared = prepare_lgg(value, kind)
            if override and any(abs(c - (kind != "lift")) > 1e-4 for c in prepared):
                config[name] = [round(c, digits) for c in prepared]
    return config, raw


def _color(color: dict) -> tuple[dict, dict]:
    """PPV_C 의 (lobby_post_config 항목, 세기를 곱하기 전의 원래 값)."""
    config, raw = {}, {}
    if exposure := _override(color, "postExposure"):
        config["e"], raw["eEV"] = 2 ** exposure, round(exposure, 4)
    for field, name, short in (("contrast", "c", "con"), ("saturation", "s", "sat")):
        if color[field]["m_OverrideState"]:
            raw[short] = round(color[field]["m_Value"], 4)
        if percent := _override(color, field):
            config[name] = round(1 + percent / 100, 6)
    if hue := _override(color, "hueShift"):
        raw["hue"] = round(hue, 4)
    tint = [round(color["colorFilter"]["m_Value"][c], 5) for c in "rgb"]
    if color["colorFilter"]["m_OverrideState"] and tint != [1, 1, 1]:
        raw["cf"] = tint
    return config, raw


def _lens(lens: dict) -> dict:
    center = lens["center"]["m_Value"]
    entry = {"m_Name": lens["m_Name"], "cx": center["x"], "cy": center["y"],
             "center_ov": lens["center"]["m_OverrideState"]}
    for field, name in (("intensity", "intensity"), ("scale", "scale"), ("xMultiplier", "sx"), ("yMultiplier", "sy")):
        entry[name], entry[name + "_ov"] = lens[field]["m_Value"], lens[field]["m_OverrideState"]
    return entry


def settings(volumes: dict, exposure: list | None) -> tuple[dict, dict, dict]:
    """(lobby_post_config, lobby_post_components, lobby_post_slots) 항목. exposure 는 플래시의 PPV_C 세기 곡선."""
    weight, components = volumes.get("PPV", (1, None))
    config, raw = _base(components or {})
    slot = {"baseW": round(weight, 3)} if weight != 1 else {}
    weight, components = volumes.get("PPV_C", (0, None))
    if (color := (components or {}).get("ColorAdjustments")) and color["active"]:
        graded, values = _color(color)
        config |= graded
        if values:
            keys = {"keys": [[key[0], key[4]] for key in exposure]} if exposure else {}
            slot["C"] = {"w": round(weight, 3), **keys, **values}
    if "PPV_D" in volumes and volumes["PPV_D"][1] is None:
        slot["noD"] = True
    if (lens := (volumes.get("PPV_L", (0, None))[1] or {}).get("LensDistortion")) and lens["active"]:
        raw["lens"] = _lens(lens)
    return config, raw, slot


# ─── 빛 분류 ───

def light_tier(key: str, skels: dict) -> str:
    """skels 는 {이름: 바이트}. 배경 골격의 빛도 화면을 덮으므로 함께 잰다."""
    node = shutil.which("node")
    if not node:
        raise ValueError(f"{key} 빛 분류에 Node.js 가 필요한데 node 명령을 찾을 수 없습니다. "
                         "https://nodejs.org 에서 설치한 뒤 다시 실행하세요.")
    with tempfile.TemporaryDirectory() as temp:
        folder, result = Path(temp) / "skel" / key, Path(temp) / "census.json"
        folder.mkdir(parents=True)
        for index, data in enumerate(skels.values()):
            (folder / f"{index}.skel").write_bytes(data)
        run = subprocess.run([node, str(CENSUS), str(folder.parent), str(result)], capture_output=True,
                             encoding="utf-8", errors="replace", timeout=120)
        if "ERR_MODULE_NOT_FOUND" in run.stderr:
            raise ValueError(f"{key} 빛 분류에 필요한 Node 패키지가 없습니다. {ROOT} 에서 npm install 을 실행하세요.")
        if run.returncode:
            raise ValueError(f"{key} 빛 분류 실패: {run.stderr.strip()[-500:]}")
        census = json.loads(result.read_text(encoding="utf-8"))
    if errors := [entry["err"] for entry in census if "err" in entry]:
        raise ValueError(f"{key} 빛 분류에서 skel 을 읽지 못했습니다: {'; '.join(errors)}")
    return tier(coverage(census))


# ─── 플레이어의 판정 ───

def _graded(key: str, post: dict) -> dict | None:
    """로비의 lobby_post_config 항목. 없으면 이름 끝을 하나씩 벗겨 본체의 것을 찾는다."""
    name = key.lower()
    while name not in post:
        suffix = next((s for s in VARIANTS if name.endswith(s) and name != s), None)
        if not suffix:
            return None
        name = name.removesuffix(suffix)
    return post[name]


def render_mode(key: str, tiers: dict, post: dict, overrides: dict, cov: dict) -> str:
    """renderer/app.js loadLobby 가 고르는 그리기 방식(plain, v2). 인자는 각 데이터 파일 전체다."""
    low = key.lower()
    if low in overrides:
        return overrides[low]
    if "T3" in (tiers.get(key), tiers.get(low)):
        return "plain"
    config = _graded(key, post) or {}
    if "g" in config or "gm" in config:
        return "plain"
    covered = cov.get(key, cov.get(low))
    return "plain" if covered is not None and covered < 0.8 else "v2"


# ─── 추출 ───

def extract(lobby, src, out: Path) -> dict[str, dict]:
    low, config, raw, slot, unread = lobby.key.lower(), {}, {}, {}, []
    if lobby.prefab:
        prefab = load_prefab(lobby, src)
        timeline = read_timeline(prefab)
        flash = timeline and flash_curves(prefab, timeline) or {}
        volumes = read_volumes(prefab)
        config, raw, slot = settings(volumes, flash.get("exposure"))
        unread = unknown(volumes)
    files = _Bundles(lobby, src).texts()
    skels = {skel: files[skel] for skel, _ in pair_skeletons(list(files))}
    values = {"lobby_post_config.json": config, "lobby_post_components.json": raw, "lobby_post_slots.json": slot}
    return {**{name: {low: value} if value else {} for name, value in values.items()},
            "lobby_light_tier.json": {lobby.key: light_tier(lobby.key, skels)},
            **({"_warnings": {"post_unknown": ", ".join(unread)}} if unread else {})}
