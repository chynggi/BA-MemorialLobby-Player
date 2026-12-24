"""테이블에서 이름·프로필·자막·BGM 을 읽고, 로비 음성 파일과 재생 일정을 만든다.

extract(lobby, src, out) 는 out/voice/{JP,KR}_<음성 이름>/, out/voice_title/, out/bgm/ 에 파일을 쓴다.

연결: MemoryLobbyExcel.PrefabName → CharacterId → CharacterExcel·LocalizeCharProfileExcel·CharacterDialogExcel,
MemoryLobbyExcel.LocalizeEtcId → LocalizeEtcExcel, Bgmid → BGMExcel. 음성 이름(CH0358, AruNewyear)은 표가
아니라 skel 의 이벤트 이름 "<음성 이름>_MemorialLobby_<묶음>_<순번>" 에서 읽는다.

경고: table_row_missing, kr_voice_missing, jp_voice_missing, bgm_missing. 표에 아직 없는 로비도 음성과 코드명은 나온다.
"""
import json
import re
import shutil
import struct
from functools import lru_cache
from itertools import accumulate, groupby
from math import inf
from pathlib import Path

from spine import home_skel, index_path, skel_animations

LINE = re.compile("_memoriallobby_", re.IGNORECASE)
LOBBY_DIALOG = 8                                # CharacterDialogExcel.DialogCategory
DIALOG_TYPES = ("Talk", "Think", "UITalk")      # CharacterDialogExcel.DialogType
LANGS = (("jp", "Jp"), ("kr", "Kr"))
PROFILE = {"introduction": "ProfileIntroduction", "statusMessage": "StatusMessage", "schoolYear": "SchoolYear",
           "age": "CharacterAge", "birthday": "Birthday", "height": "CharHeight", "hobby": "Hobby"}
STUDENT_COLUMNS = ("file_id", "student_id", "page_id", "spine_id", "full_name", "name", "skin_name", "spine_remark",
                   "name_cn", "name_jp", "name_tw", "name_en", "name_kr", "school_id", "school_name")


# ─── 순수 규칙 ───

def line_name(event: dict) -> str | None:
    """대사 이벤트의 음성 이름. 플레이어처럼 "Sound/" 같은 앞 경로를 뗀다. 대사가 아니면 None."""
    name = (event["string"] or event["name"]).rsplit("/", 1)[-1]
    return name if LINE.search(name) else None


def voice_lines(events: list[dict], files) -> list[dict]:
    """skel 이벤트 → [{t, name}]. 같은 시각에 이름이 여럿이면 음성 파일이 있는 것을 쓴다.

    한 대사가 "Sound/X" 와 "X" 두 이벤트로, 또는 옛 이름과 함께 적힌 로비가 많다.
    """
    times: dict[float, dict[str, str]] = {}
    for event in events:
        if name := line_name(event):
            times.setdefault(round(event["time"], 3), {}).setdefault(name.lower(), name)
    return [{"t": time, "name": name} for time, names in sorted(times.items())
            for name in [n for low, n in names.items() if low + ".ogg" in files] or list(names.values())[:1]]


def ogg_seconds(data: bytes) -> float | None:
    """Vorbis 파일의 길이. 읽을 수 없으면 None."""
    head = data.find(b"\x01vorbis")
    if head < 0:
        return None
    rate, = struct.unpack_from("<I", data, head + 12)
    samples, = struct.unpack_from("<q", data, data.rfind(b"OggS") + 6)
    return samples / rate


def match_lines(durations: list[float], voices: list[tuple[float, float]]) -> list[list[int]]:
    """음성마다 자막으로 쓸 대사 번호. durations 는 대사가 떠 있는 시간, voices 는 음성의 (시작, 끝).

    개수가 같으면 순서대로 짝짓는다. 다르면 게임이 대사를 차례로 띄우는 시간과 음성이 가장 오래 겹치는 쪽에
    붙인다. 겹치는 대사가 없는 음성은 그때 떠 있던 대사를 되풀이한다.
    """
    if len(durations) == len(voices):
        return [[i] for i in range(len(voices))]
    starts = [0, *accumulate(durations)]
    lines = list(zip(starts, starts[1:]))

    def closest(span, others) -> int:
        return max(range(len(others)), key=lambda i: min(span[1], others[i][1]) - max(span[0], others[i][0]))

    owner = [closest(line, voices) for line in lines]
    return [[i for i, o in enumerate(owner) if o == v] or [closest(voice, lines)] for v, voice in enumerate(voices)]


def dialog_lines(dialogs: list[dict], schedule: dict[str, dict], seconds: dict[str, float | None]
                 ) -> dict[str, list[dict]]:
    """{"<묶음>_<순번>": 그 음성에 띄울 대사 행들}. 음성이 없는 순번도 넣는다.

    seconds 는 {소문자 음성 이름: 길이}. 길이를 모르는 음성은 다음 음성까지 이어진다고 본다.
    """
    found = {}
    order = sorted(dialogs, key=lambda row: (row["GroupId"], row["DisplayOrder"]))
    for group, rows in groupby(order, key=lambda row: row["GroupId"]):
        rows = list(rows)
        found |= {f"{group}_{i}": [row] for i, row in enumerate(rows, 1)}
        if len(rows) == 1:
            found[str(group)] = rows
        voices = [(line["t"], seconds.get(line["name"].lower()), suffix) for line in schedule.get(rows[0]["AnimationName"], {}).get("voice", ())
                  if re.fullmatch(rf"{group}(_\d+)?", suffix := LINE.split(line["name"])[1])]
        spans = [(start, start + length if length else following) for (start, length, _), following
                 in zip(voices, [*(start for start, *_ in voices[1:]), inf])]
        matches = match_lines([row["Duration"] / 1000 for row in rows], spans) if spans else []
        found |= {suffix: [rows[i] for i in match] for (*_, suffix), match in zip(voices, matches)}
    return found


def aliases(names) -> set[str]:
    """플레이어가 찾을 수 있는 소문자 이름: "Airi_default" → airi_default, airidefault, airi."""
    return {alias for name in map(str.lower, names)
            for alias in (name, name.replace("_", ""), name.removesuffix("_default"))}


# ─── 테이블 ───

@lru_cache(maxsize=None)
def _load(path: Path, _mtime: int) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class _Tables:
    """로비 하나가 쓰는 표. 찾지 못한 행은 missing 에 쌓고 빈 행으로 이어 간다."""

    def __init__(self, src):
        self.src, self.missing = src, []

    def rows(self, name: str) -> list[dict]:
        path = self.src.table(name + ".jsonl")
        return _load(path, path.stat().st_mtime_ns)

    def row(self, name: str, column: str, value) -> dict:
        if value is None:       # 앞 행을 못 찾았으면 그것만 알린다
            return {}
        for row in self.rows(name):
            if str(row[column]).lower() == str(value).lower():
                return row
        self.missing.append(f"{name} {column}={value}")
        return {}


def _texts(row: dict, column: str) -> dict[str, str]:
    """{언어: 값}. 빈 값은 뺀다."""
    return {lang: text for lang, suffix in LANGS if (text := row[column + suffix].strip())}


def _costume(name: str) -> str:
    """"하나코(수영복)" → "(수영복)". 의상 표기가 없으면 ""."""
    found = re.search(r"[（(].+[）)]$", name.strip())
    return found[0] if found else ""


# ─── 추출 ───

def _copy_voices(src, out: Path, names: list[str], stem: str) -> tuple[str, dict | None]:
    """(음성 이름, JP 파일들). JP zip 이 없으면 None 이고 이름은 이벤트에 적힌 것이다."""
    names = list(dict.fromkeys([*(LINE.split(name)[0] for name in names), stem]))
    for name in names:
        files = src.voices(f"JP_{name}.zip", "jp", "memoriallobby")
        if files is not None:
            _write(out / "voice" / f"JP_{name}", files)
            return name, files
    return names[0], None


def _write(folder: Path, files: dict[str, bytes]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)


def _copy_kr(src, out: Path, voice: str, jp) -> tuple[list[str], str | None]:
    """한국어 음성을 복사한다. (일본어로만 있는 파일, 경고). 원본 자체가 없다는 경고는 build.py 가 한다."""
    files = src.voices(f"KR_{voice}.zip", "kr", "memoriallobby")
    if files is None:
        if not src.gl_raw:
            return list(jp or ()), None
        japanese = src.media(f"media/Audio/VOC_JP/JP_{voice}.zip", "kr")     # 콜라보 캐릭터
        reason = "일본어 음성만 제공" if japanese else "아직 글로벌 서버 데이터에 없음"
        return list(jp or ()), f"KR_{voice}.zip 없음: {reason}"
    _write(out / "voice" / f"KR_{voice}", files)
    missing = sorted(set(jp or ()) - files.keys())
    return missing, ", ".join(missing) or None


def _copy_titles(src, out: Path, voice: str) -> list[str]:
    folder = src.media(f"media/Prologue/Audio/VOC_JP/JP_{voice}")
    titles = sorted(folder.glob("*_Title.ogg")) if folder else []
    _write(out / "voice_title" / f"JP_{voice}", {path.name: path.read_bytes() for path in titles})
    return [path.name for path in titles]


def _copy_bgm(src, out: Path, path: str) -> bool:
    """타이틀에서도 쓰는 곡은 Prologue 폴더에만 있다."""
    for root in ("media/GameData", "media/Prologue"):
        if found := src.media(f"{root}/{path}"):
            (out / "bgm").mkdir(exist_ok=True)
            shutil.copyfile(found, out / "bgm" / found.name)
            return True
    return False


def extract(lobby, src, out: Path) -> dict[str, dict]:
    stem = re.sub("_(home|multi)$", "", lobby.key, flags=re.IGNORECASE)
    warnings = {}

    # 음성과 일정: 표가 없어도 skel 만으로 만든다
    skel, data = home_skel(lobby, src)
    animations = skel_animations(data)
    said = [name for a in animations.values() for event in a["events"] if (name := line_name(event))]
    voice, files = _copy_voices(src, out, said, stem)
    schedule = {}
    for name, animation in animations.items():
        lines = voice_lines(animation["events"], files or ())
        schedule[name] = {"duration": round(animation["duration"], 3), "timelines": animation["timelines"],
                          **({"voice": lines} if lines else {})}
    spoken = [line["name"].lower() + ".ogg" for a in schedule.values() for line in a.get("voice", ())]
    voiced = bool(spoken or files)
    titles = _copy_titles(src, out, voice) if voiced else []
    if voiced and files is None:
        warnings["jp_voice_missing"] = f"JP_{voice}.zip 없음"
    kr_missing, detail = _copy_kr(src, out, voice, files) if voiced else ([], None)
    if detail:
        warnings["kr_voice_missing"] = detail

    # 표
    tables = _Tables(src)
    memory = tables.row("MemoryLobbyExcel", "PrefabName", lobby.prefab or "Lobby" + stem)
    character_id = memory.get("CharacterId")
    character = tables.row("CharacterExcel", "Id", character_id)
    profile = tables.row("LocalizeCharProfileExcel", "CharacterId", character_id)
    title = tables.row("LocalizeEtcExcel", "Key", memory.get("LocalizeEtcId"))
    nickname = tables.row("LocalizeEtcExcel", "Key", character.get("LocalizeEtcId"))
    bgm = tables.row("BGMExcel", "Id", memory.get("Bgmid"))

    display = {"prefab": memory.get("PrefabName", lobby.prefab), "jp": stem, "kr": stem}
    if title:
        key = memory["LocalizeEtcId"]
        display |= {"characterId": character_id, "localizeEtcId": key, "jp": title["NameJp"], "kr": title["NameKr"],
                    "src": {"jp": f"ExcelDB.db(JP) LocalizeEtcExcel Key={key}"}}

    students, profiles, alias, bgms = {}, {}, {}, {}
    if profile:
        file_id = stem.lower().removeprefix("lobby")
        students[file_id] = dict.fromkeys(STUDENT_COLUMNS, "") | {
            "file_id": file_id, **{
                f"name_{lang}": profile["FullName" + suffix].strip() + _costume(nickname.get("Name" + suffix, ""))
                for lang, suffix in LANGS}}
        entry = {name: _texts(profile, column) for name, column in PROFILE.items()}
        # CharacterVoiceKr 에는 일본 성우가 그대로 들어 있어 한국 성우로 쓰지 않는다
        if actor := profile["CharacterVoiceJp"].strip():
            entry["characterVoice"] = {"jp": actor}
        profiles[str(character_id)] = entry
        alias = dict.fromkeys(aliases([*([voice] if voiced else []),
                                       *([character["DevName"]] if character else [])]), character_id)
    if bgm:
        path = bgm["Path"][0] + ".ogg"
        prefab = memory["PrefabName"]
        bgms[prefab] = {"prefab": prefab, "name": re.sub("^lobby", "", prefab, flags=re.IGNORECASE),
                        "char_id": str(character_id), "bgm_id": str(bgm["Id"]),
                        "bgm_filename": path.rsplit("/", 1)[-1]}
        if not _copy_bgm(src, out, path):
            warnings["bgm_missing"] = path

    subtitles, types = {}, {}
    if voiced and character_id is not None:
        dialogs = [row for row in tables.rows("CharacterDialogExcel")
                   if row["CharacterId"] == character_id and row["DialogCategory"] == LOBBY_DIALOG]
        names = aliases([voice, *([character["DevName"]] if character else [])])
        seconds = {name.removesuffix(".ogg"): ogg_seconds(data) for name, data in (files or {}).items()}
        type_names = [f"{character_id}_MemorialLobby_"]
        if voice.lower() != memory["PrefabName"].lower().removeprefix("lobby"):
            type_names.append(f"{voice.lower()}_memoriallobby_")    # 플레이어가 번호로 바꾸지 못하는 이름
        for suffix, rows in dialog_lines(dialogs, schedule, seconds).items():
            text = {lang: "\n".join(row["Localize" + column].strip() for row in rows) for lang, column in LANGS}
            subtitles |= {f"{name}_memoriallobby_{suffix}": text for name in names}
            types |= {name + suffix: DIALOG_TYPES[rows[0]["DialogType"]] for name in type_names}

    if tables.missing:
        warnings["table_row_missing"] = ", ".join(tables.missing)
    return {
        "lobby_subtitle.json": subtitles,
        "lobby_dialog_types.json": types,
        "char_profiles.json": profiles,
        "char_profiles.json:byAlias": alias,
        "char_profiles.json:schema": {"schema": 1},
        "students_data.csv": students,
        "lobby_display_names.json": {lobby.key: display},
        "lobby_bgm_mapping.csv": bgms,
        "voice_index.json": {voice: list(files)} if files else {},
        "title_voices.json": {f"JP_{voice}": titles} if titles else {},
        "lobby_voice_schedule.json": {lobby.key: {
            "skel": f"{lobby.key}/{index_path(skel).removeprefix('./')}", "characterId": voice,
            "voiceFolder": f"JP_{voice}" if voiced else None, "voiceFolderExists": files is not None,
            "voiceAnimations": sum("voice" in a for a in schedule.values()),
            "missingMedia": sorted(set(spoken) - set(files or ())), "animations": schedule,
            # 플레이어가 없는 한국어 파일을 먼저 찾느라 대사가 늦어지지 않게 한다
            **({"krMissing": [name.removesuffix(".ogg") for name in kr_missing]} if kr_missing else {})}},
        **({"_warnings": warnings} if warnings else {}),
    }
