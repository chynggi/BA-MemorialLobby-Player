"""원본 색인: 설정, 번들 색인, 패치 우선순위, PPtr 해석, 음성 zip.

원본 파일이 어디에 있는지는 이 모듈만 안다. 원본은 읽기만 한다.
색인은 assets/.build/index.json 에 캐시하고, 이름·크기·수정 시각이 같은 zip 은 다시 읽지 않는다.
"""
import argparse
import base64
import contextlib
import hashlib
import json
import lzma
import os
import re
import struct
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"
CACHE = ASSETS / ".build" / "index.json"
CACHE_VERSION = 2

# CAB 이름(과 필요하면 컨테이너 경로)을 읽을 번들
CAB_MEMBERS = re.compile(
    "spinelobbies|uilobbyelement|effectsfreezed|shaders|audio|uis|prologgroup|etceffects|npcs|characters|"
    "scenes-raid")
SPINE_MEMBER = re.compile(
    r"spinelobbies-(?P<group>.+?)-_mx(?:dependency|prolog)-(?:(?P<kind>[a-z]+)-)?\d{4}-\d\d-\d\d")
SPINE_ROOT = "assets/_mx/spinelobbies/"
VOICE_DIRS = {"jp": "media/GameData/Audio/VOC_JP", "kr": "media/Audio/VOC_KR"}


@dataclass(frozen=True)
class BundleRef:
    zip: str
    member: str


@dataclass(frozen=True)
class Lobby:
    key: str      # "CH0358_home"
    group: str    # "ch0358_home"
    prefab: str   # "LobbyCH0358" (대응하는 프리팹이 없으면 "")


@dataclass(frozen=True)
class ReadError:
    """읽지 못한 zip 또는 번들 하나."""
    zip: str
    lost: tuple[str, ...]       # 그래서 쓸 수 없는 번들. zip 을 처음 읽는 것이면 알 수 없어 비어 있다
    message: str

    def __str__(self) -> str:
        return f"{self.zip}: {self.message}"


@dataclass(frozen=True)
class Config:
    raw_dir: Path
    gl_raw_dir: Path | None
    fb_dir: Path
    ffmpeg: str
    cache: Path = CACHE
    assets: Path = ASSETS       # 변환 결과를 쓰는 곳


def load_config(argv: list[str], local_json: Path) -> Config:
    """명령행 인자 > local.json 순으로 설정을 읽는다. 모르는 인자는 무시한다(build.py 몫)."""
    local = json.loads(local_json.read_text(encoding="utf-8")) if local_json.is_file() else {}
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    for key in ("raw_dir", "gl_raw_dir", "fb_dir", "ffmpeg"):
        parser.add_argument("--" + key.replace("_", "-"), dest=key, default=local.get(key))
    args = parser.parse_known_args(argv)[0]
    if not args.raw_dir or not (Path(args.raw_dir) / "bundles").is_dir():
        raise SystemExit(f"[오류] 원본 폴더에 bundles 가 없습니다: {args.raw_dir}\n"
                         f"       --raw-dir 또는 {local_json} 의 raw_dir 로 지정하세요.")
    if not args.fb_dir or not Path(args.fb_dir).is_dir():
        raise SystemExit(f"[오류] 테이블 폴더가 없습니다: {args.fb_dir}\n"
                         f"       --fb-dir 또는 {local_json} 의 fb_dir 로 지정하세요.")
    if args.gl_raw_dir and not Path(args.gl_raw_dir).is_dir():
        raise SystemExit(f"[오류] 글로벌 원본 폴더가 없습니다: {args.gl_raw_dir}\n"
                         f"       --gl-raw-dir 또는 {local_json} 의 gl_raw_dir 를 고치거나 비우세요.")
    return Config(Path(args.raw_dir), Path(args.gl_raw_dir) if args.gl_raw_dir else None,
                  Path(args.fb_dir), args.ffmpeg or "ffmpeg")


# ─── 패치 우선순위·암호·바이트 복원 (LobbyViewer/extract_assets.py 에서 옮김) ───

def patch_key(zip_name: str) -> tuple:
    """클수록 새 패치. UpdatePatch 가 FullPatch 보다 앞서고, 번호는 숫자로 비교한다."""
    version = re.search(r"_v(\d+)", zip_name)
    number = re.search(r"_(\d+)\.zip$", zip_name)
    return (zip_name.startswith("UpdatePatch"), int(version[1]) if version else -1,
            int(number[1]) if number else -1, zip_name)


def _ref_key(zip_name: str, member: str) -> tuple:
    """번들의 새 순서: 패치 버전 → 번들 날짜 → zip 분할 번호."""
    update, version, number, name = patch_key(zip_name)
    date = re.search(r"-(\d{4}-\d\d-\d\d)", member)
    return (update, version, date[1] if date else "", number, name, member)


def _xxh32(data: bytes, seed: int = 0) -> int:
    P1, P2, P3, P4, P5 = 2654435761, 2246822519, 3266489917, 668265263, 374761393
    M32 = 0xFFFFFFFF

    def rol(x: int, r: int) -> int:
        return ((x << r) | (x >> (32 - r))) & M32

    n, i = len(data), 0
    if n >= 16:
        v = [(seed + P1 + P2) & M32, (seed + P2) & M32, seed & M32, (seed - P1) & M32]
        while i <= n - 16:
            for j in range(4):
                k = int.from_bytes(data[i + 4 * j:i + 4 * j + 4], "little")
                v[j] = (rol((v[j] + k * P2) & M32, 13) * P1) & M32
            i += 16
        h = (rol(v[0], 1) + rol(v[1], 7) + rol(v[2], 12) + rol(v[3], 18)) & M32
    else:
        h = (seed + P5) & M32
    h = (h + n) & M32
    while i <= n - 4:
        k = int.from_bytes(data[i:i + 4], "little")
        h = (rol((h + k * P3) & M32, 17) * P4) & M32
        i += 4
    while i < n:
        h = (rol((h + data[i] * P5) & M32, 11) * P1) & M32
        i += 1
    h ^= h >> 15
    h = (h * P2) & M32
    h ^= h >> 13
    h = (h * P3) & M32
    h ^= h >> 16
    return h


def _mt_next_bytes(seed: int, length: int) -> bytes:
    """MT19937 genrand_int31 을 4바이트(little)씩 이어 붙인다 (게임 .NET 구현과 동일)."""
    N, M = 624, 397
    mt = [seed & 0xFFFFFFFF]
    for i in range(1, N):
        mt.append((1812433253 * (mt[i - 1] ^ (mt[i - 1] >> 30)) + i) & 0xFFFFFFFF)
    for i in range(N):
        y = (mt[i] & 0x80000000) | (mt[(i + 1) % N] & 0x7FFFFFFF)
        mt[i] = mt[(i + M) % N] ^ (y >> 1) ^ (0x9908B0DF if y & 1 else 0)
    out = b""
    for y in mt[:(length + 3) // 4]:
        y ^= y >> 11
        y ^= (y << 7) & 0x9D2C5680
        y ^= (y << 15) & 0xEFC60000
        y ^= y >> 18
        out += ((y & 0xFFFFFFFF) >> 1).to_bytes(4, "little")
    return out[:length]


def zip_password(zip_name: str) -> bytes:
    """JP 음성 zip 암호. 확장자를 포함한 파일명('JP_Aru.zip')의 소문자를 해시한다."""
    return base64.b64encode(_mt_next_bytes(_xxh32(zip_name.lower().encode("utf-8")), 15))


def text_bytes(text_asset) -> bytes:
    """TextAsset.m_Script 를 원래 바이트로 되돌린다 (skel 처럼 UTF-8 이 아닌 내용)."""
    return text_asset.m_Script.encode("utf-8", "surrogateescape")


# ─── 번들 읽기 ───

def _cab_names(stream) -> list[str]:
    """UnityFS 헤더의 블록 정보만 풀어 안에 든 CAB 이름을 읽는다."""
    buffer = bytearray()

    def take(n: int) -> bytes:
        if len(buffer) < n:
            buffer.extend(stream.read(n - len(buffer)))
        if len(buffer) < n:
            raise ValueError("번들이 잘렸습니다")
        out = bytes(buffer[:n])
        del buffer[:n]
        return out

    position = 0

    def read(n: int) -> bytes:
        nonlocal position
        position += n
        return take(n)

    def cstring() -> bytes:
        out = bytearray()
        while (c := read(1)) != b"\0":
            out += c
        return bytes(out)

    if cstring() != b"UnityFS":
        raise ValueError("UnityFS 번들이 아닙니다")
    version = struct.unpack(">I", read(4))[0]
    cstring(), cstring()
    _, packed, unpacked, flags = struct.unpack(">qIII", read(20))
    if version >= 7:
        read(-position % 16)
    if flags & 0x80:                       # 블록 정보가 파일 끝에 있다
        data = take(len(buffer)) + stream.read()
        info = data[-packed:]
    else:
        info = read(packed)
    compression = flags & 0x3F
    if compression in (2, 3):
        import lz4.block
        info = lz4.block.decompress(info, uncompressed_size=unpacked)
    elif compression == 1:
        props, dict_size = info[0], int.from_bytes(info[1:5], "little")
        filters = [{"id": lzma.FILTER_LZMA1, "dict_size": dict_size, "lc": props % 9,
                    "lp": props // 9 % 5, "pb": props // 45}]
        info = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=filters).decompress(info[5:], unpacked)
    elif compression:
        raise ValueError(f"모르는 압축 방식: {compression}")

    offset = 16
    blocks = struct.unpack_from(">i", info, offset)[0]
    offset += 4 + blocks * 10
    nodes = struct.unpack_from(">i", info, offset)[0]
    offset += 4
    names = []
    for _ in range(nodes):
        end = info.index(b"\0", offset + 20)
        name = info[offset + 20:end].decode("utf-8")
        offset = end + 1
        if not name.endswith((".resS", ".resource")):
            names.append(name)
    return names


def _load_bytes(data: bytes):
    import UnityPy
    return UnityPy.load(data)


def _container_paths(data: bytes) -> list[str]:
    for obj in _load_bytes(data).objects:
        if obj.type.name == "AssetBundle":
            return sorted({path for path, _ in obj.read_typetree()["m_Container"]})
    return []


def _member_info(zf: zipfile.ZipFile, member: str) -> dict | None:
    """색인에 남길 번들 정보. 대상이 아니면 None."""
    if not CAB_MEMBERS.search(member):
        return None
    with zf.open(member) as stream:
        info = {"cabs": _cab_names(stream)}
    # 컨테이너 경로는 프리팹 찾기와 로비 키의 대소문자에만 쓴다
    spine = SPINE_MEMBER.search(member)
    if "uilobbyelement" in member or (spine and spine["kind"] == "textassets"):
        info["paths"] = _container_paths(zf.read(member))
    return info


def replace_file(src, dst) -> None:
    """os.replace. 백신이나 다른 프로세스가 잠깐 잡은 파일은 조금 기다려 다시 시도한다."""
    for delay in (0.1, 0.3, 0.6, None):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)


class Sources:
    """원본 색인. 작업 프로세스로 pickle 해 보내면 캐시에서 다시 만든다.

    used 에는 조회한 원본이 (종류, 이름)으로 쌓인다. build.py 가 로비마다 비우고 읽어,
    fingerprint() 로 "같은 조회가 지금도 같은 원본에 닿는지" 를 확인한다.
      member 연 번들 · cab PPtr 이 가리킨 CAB · group 로비 그룹 · prefab 프리팹 이름
      prefix find_asset 이 뒤진 번들 이름의 앞부분(glprefix 는 글로벌판) · table 테이블 파일
      media 음성·BGM 파일이나 폴더 · package 안드로이드 패키지(xapk)
    """

    def __init__(self, config: Config):
        self.config = config
        self.raw = config.raw_dir
        self.gl_raw = config.gl_raw_dir
        self.tables = config.fb_dir
        self.ffmpeg = config.ffmpeg
        self.errors: list[ReadError] = []    # 읽지 못한 zip·번들 (다음 실행에서 다시 읽는다)
        self.used: set[tuple[str, str]] = set()
        self._hashes: dict[str, str | None] = {}     # 테이블 이름 → 내용 해시
        self._names: dict[BundleRef, dict] = {}     # 번들별 {(타입, 소문자 이름): path_id}
        self._build_index()

    def __getstate__(self):
        return self.config

    def __setstate__(self, config):
        self.__init__(config)

    # ─── 색인 ───

    def _read_cache(self) -> dict:
        try:
            cache = json.loads(self.config.cache.read_text(encoding="utf-8"))
            return cache["zips"] if cache["version"] == CACHE_VERSION else {}
        except (OSError, ValueError, KeyError):
            return {}

    def _write_cache(self, zips: dict) -> None:
        """고유한 임시 파일에 쓰고 os.replace 로 바꾼다 (작업 프로세스가 동시에 써도 안전)."""
        self.config.cache.parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=self.config.cache.parent, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as f:
                json.dump({"version": CACHE_VERSION, "zips": zips}, f, separators=(",", ":"))
            try:
                replace_file(temp, self.config.cache)
            except PermissionError as e:         # 다른 프로세스가 읽는 중
                print(f"[경고] 색인 캐시를 바꾸지 못했습니다: {self.config.cache} ({e})", file=sys.stderr)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    def _report(self, zip_name: str, lost, message: str) -> None:
        self.errors.append(ReadError(zip_name, tuple(sorted(lost)), message))
        print(f"[경고] 읽기 실패 {self.errors[-1]}", file=sys.stderr)

    def _scan_zip(self, path: Path, known: dict, before: set[str]) -> dict:
        """번들별 정보. 같은 이름의 번들은 내용이 같으므로 known 을 재사용한다.

        before 는 지난번에 이 zip 에 있던 번들이다. zip 을 통째로 못 읽으면 무엇을 잃었는지 여기서 안다.
        """
        members = {}
        try:
            with zipfile.ZipFile(path) as zf:
                for member in zf.namelist():
                    try:
                        if member not in known:
                            known[member] = _member_info(zf, member)
                        members[member] = known[member]
                    except ImportError:        # 라이브러리가 없는 것은 번들 손상이 아니다
                        raise
                    except Exception as e:     # 손상된 번들 하나 때문에 전체를 멈추지 않는다
                        self._report(path.name, [member], f"{member}: {e}")
        except (OSError, zipfile.BadZipFile) as e:
            self._report(path.name, before - members.keys(), str(e))
        return members

    def _build_index(self) -> None:
        cached = self._read_cache()
        known = {m: info for entry in cached.values() for m, info in entry["members"].items()}
        zips, changed = {}, False
        for path in sorted((self.raw / "bundles").glob("*.zip"), key=lambda p: p.name):
            stat = path.stat()
            entry = cached.get(path.name)
            if not entry or (entry["size"], entry["mtime"]) != (stat.st_size, stat.st_mtime_ns):
                before = set(entry["members"]) | set(entry.get("lost", ())) if entry else set()
                errors = len(self.errors)
                members = self._scan_zip(path, known, before)
                lost = [m for e in self.errors[errors:] for m in e.lost]
                entry = {"size": stat.st_size, "members": members, "lost": lost,
                         "mtime": stat.st_mtime_ns if len(self.errors) == errors else None}
                changed = True
            zips[path.name] = entry
        if changed or zips.keys() != cached.keys():
            self._write_cache(zips)

        self._zip_of: dict[str, str] = {}    # 번들 이름 → 가장 새 패치의 zip
        self._info: dict[str, dict] = {}
        for name in sorted(zips, key=patch_key):
            for member, info in zips[name]["members"].items():
                self._zip_of[member] = name
                if info:
                    self._info[member] = info
        # 지금 어느 zip 에서도 읽을 수 없는 번들
        self.lost = {m for e in self.errors for m in e.lost} - self._zip_of.keys()
        self._spine: dict[tuple[str, str], list[str]] = {}   # (그룹, 종류) → 번들
        for member in self._zip_of:
            if m := SPINE_MEMBER.search(member):
                self._spine.setdefault((m["group"], m["kind"] or ""), []).append(member)
        self._cabs: dict[str, str] = {}      # CAB 이름(소문자) → 가장 새 번들
        self._prefabs: dict[str, tuple[str, str]] = {}   # 프리팹 이름(소문자) → (이름, 번들)
        for member in sorted(self._info, key=self._order):
            info = self._info[member]
            for cab in info["cabs"]:
                self._cabs[cab.lower()] = member
            if "uilobbyelement" in member:
                for path in info.get("paths", ()):
                    stem, ext = os.path.splitext(path.rsplit("/", 1)[-1])
                    if ext.lower() == ".prefab":
                        self._prefabs[stem.lower()] = (stem, member)

    def _order(self, member: str) -> tuple:
        return _ref_key(self._zip_of[member], member)

    def _ref(self, member: str) -> BundleRef:
        return BundleRef(self._zip_of[member], member)

    # ─── 조회 ───

    def lobbies(self) -> list[Lobby]:
        """읽지 못한 번들에만 있는 로비도 (소문자 그룹 이름을 키로) 넣는다. damage() 로 걸러 쓴다."""
        lost = {m["group"] for name in self.lost if (m := SPINE_MEMBER.search(name))}
        groups = ({group for group, _ in self._spine} | lost) - {"_mxcommon"}
        return sorted((self._lobby(group) for group in groups), key=lambda x: x.key)

    def _folders(self, group: str) -> tuple[list[str], list[str]]:
        """textassets 의 컨테이너 경로에 적힌 (로비 폴더 이름, skel 이름)."""
        folders, stems = [], []
        for ref in self.bundles(group, "textassets"):
            for path in self._info.get(ref.member, {}).get("paths", ()):
                if not path.lower().startswith(SPINE_ROOT):
                    continue
                folder, _, file = path[len(SPINE_ROOT):].partition("/")
                if folder.lower() == group:
                    folders.append(folder)
                    if file.lower().endswith(".skel.bytes"):
                        stems.append(file[:-len(".skel.bytes")])
        return folders, stems

    def _lobby(self, group: str) -> Lobby:
        """키의 대소문자는 textassets 의 컨테이너 경로를 따른다."""
        folders, stems = self._folders(group)
        key = folders[0] if folders else group
        # 키 이름의 프리팹이 없으면 skel 이름으로 찾는다 (Airi0_home 은 Airi_home.skel 을 쓴다)
        for stem in (key, *stems):
            stem = re.sub("_home$", "", stem, flags=re.IGNORECASE)
            name = stem if stem.lower().startswith("lobby") else "Lobby" + stem
            if found := self._prefabs.get(name.lower()):
                return Lobby(key, group, found[0])
        return Lobby(key, group, "")

    def bundles(self, group: str, kind: str) -> list[BundleRef]:
        """로비 그룹의 kind 번들. 새 것부터이며, 날짜까지 같은 것은 가장 새 패치만 남긴다."""
        self.used.add(("group", group.lower()))
        latest: dict[str, str] = {}
        for member in self._spine.get((group.lower(), kind), ()):
            logical = re.sub(r"_[0-9a-f]{32}\.bundle$", "", member)
            if logical not in latest or self._order(member) > self._order(latest[logical]):
                latest[logical] = member
        return [self._ref(m) for m in sorted(latest.values(), key=self._order, reverse=True)]

    def prefab_bundle(self, prefab: str) -> BundleRef:
        self.used.add(("prefab", prefab.lower()))
        if prefab.lower() not in self._prefabs:
            raise KeyError(f"프리팹 번들이 없습니다: {prefab!r}")
        return self._ref(self._prefabs[prefab.lower()][1])

    def load(self, ref: BundleRef):
        if not ref.zip:                 # 글로벌판은 번들이 zip 이 아니라 파일 그대로다
            return _load_bytes((self.gl_raw / "bundles" / ref.member).read_bytes())
        self.used.add(("member", ref.member))
        with zipfile.ZipFile(self.raw / "bundles" / ref.zip) as zf:
            return _load_bytes(zf.read(ref.member))

    def resolve(self, ref: BundleRef, sf, pptr: dict) -> tuple[BundleRef, int] | None:
        """ref 번들의 직렬화 파일 sf 안에 있는 PPtr 이 가리키는 (번들, path_id)."""
        file_id, path_id = pptr["m_FileID"], pptr["m_PathID"]
        if not path_id:
            return None
        if not file_id:
            return ref, path_id
        cab = sf.externals[file_id - 1].path.rsplit("/", 1)[-1].lower()
        self.used.add(("cab", cab))
        member = self._cabs.get(cab)
        return (self._ref(member), path_id) if member else None

    def find_asset(self, type_name: str, name: str, bundle_prefix: str,
                   lang: str = "jp") -> tuple[BundleRef, int] | None:
        """이름이 bundle_prefix 로 시작하는 번들에서 새 것부터 에셋을 찾는다. 에셋 이름의 대소문자는 가리지 않는다.

        lang 이 "gl" 이면 글로벌판 원본에서 찾는다.
        """
        if lang == "jp":
            self.used.add(("prefix", bundle_prefix))
            members = [m for m in self._zip_of if m.startswith(bundle_prefix)]
            refs = [self._ref(m) for m in sorted(members, key=self._order, reverse=True)]
        else:
            self.used.add(("glprefix", bundle_prefix))
            refs = [BundleRef("", m) for m in reversed(self._gl_members(bundle_prefix))]
        for ref in refs:
            names = self._names.get(ref)
            if names is None:
                names = self._names[ref] = {}
                for obj in self.load(ref).objects:
                    names.setdefault((obj.type.name, (obj.peek_name() or "").lower()), obj.path_id)
            if (type_name, name.lower()) in names:
                return ref, names[(type_name, name.lower())]
        return None

    def _gl_members(self, prefix: str) -> list[str]:
        """앞부분 바로 뒤가 날짜라서 이름순이 곧 날짜순이다."""
        folder = self.gl_raw / "bundles" if self.gl_raw else None
        return sorted(p.name for p in folder.glob(prefix + "*")) if folder else []

    def package(self) -> Path | None:
        """다운로더가 받아 둔 안드로이드 패키지 가운데 가장 새 버전. 없으면 None."""
        self.used.add(("package", ""))
        return self._package()

    def _package(self) -> Path | None:
        found = self.raw.parent.glob(".state/runtime/*/Package/*.xapk")
        return max(found, default=None,
                   key=lambda p: ([int(n) for n in re.findall(r"\d+", p.parent.parent.name)], p.name))

    def table(self, name: str) -> Path:
        """테이블 파일의 경로. 내용을 여러 로비가 나눠 쓰더라도 로비마다 불러야 변경을 알아챈다."""
        self.used.add(("table", name))
        return self.tables / name

    def media(self, name: str, lang: str = "jp") -> Path | None:
        """raw 폴더 기준 경로의 음성·BGM 파일이나 폴더. 없으면 None. kr 은 글로벌판 원본에서 찾는다."""
        self.used.add(("media", f"{lang}/{name}"))
        path = self._media_path(f"{lang}/{name}")
        return path if path and path.exists() else None

    def _media_path(self, name: str) -> Path | None:
        lang, _, name = name.partition("/")
        base = self.raw if lang == "jp" else self.gl_raw
        return base / name if base else None

    def voices(self, zip_name: str, lang: str, part: str) -> dict[str, bytes] | None:
        """음성 zip 에서 이름에 part 가 든 파일들. zip 이 없으면 None. JP 만 암호가 있다."""
        path = self.media(f"{VOICE_DIRS[lang]}/{zip_name}", lang)
        if not path:
            return None
        try:
            with zipfile.ZipFile(path) as zf:
                return {name: zf.read(name, pwd=zip_password(zip_name) if lang == "jp" else None)
                        for name in sorted(zf.namelist()) if part in name}
        except Exception as e:      # 덜 받은 zip: 오류에 파일 이름이 없다
            raise ValueError(f"음성 zip 을 읽을 수 없습니다: {path} ({e})") from e

    # ─── 변경·손상 확인 ───

    def fingerprint(self, used) -> str:
        """used 의 조회가 지금 닿는 번들 이름, 테이블 내용, 음성·BGM 파일의 크기와 시각의 해시."""
        return hashlib.sha256(json.dumps([[kind, name, self._current(kind, name)]
                                          for kind, name in sorted(map(tuple, used))]).encode()).hexdigest()

    def _current(self, kind: str, name: str):
        if kind == "member":
            return name in self._zip_of
        if kind == "cab":
            return self._cabs.get(name)
        if kind == "group":
            return sorted(m for (group, _), members in self._spine.items() if group == name for m in members)
        if kind == "prefab":
            return self._prefabs.get(name)
        if kind == "prefix":
            return sorted(m for m in self._zip_of if m.startswith(name))
        if kind == "glprefix":
            return self._gl_members(name)
        if kind == "package":
            path = self._package()
            return path and [path.name, path.stat().st_size, path.stat().st_mtime_ns]
        if kind == "media":
            path = self._media_path(name)
            if not path:
                return "원본 폴더 없음"     # 폴더를 지정하면 파일이 없더라도 경고가 달라진다
            if not path.exists():
                return None
            return [[p.name, p.stat().st_size, p.stat().st_mtime_ns]
                    for p in (sorted(path.iterdir()) if path.is_dir() else [path])]
        if name not in self._hashes:
            path = self.tables / name
            with contextlib.suppress(FileNotFoundError), open(path, "rb") as f:
                self._hashes[name] = hashlib.file_digest(f, "sha256").hexdigest()
        return self._hashes.get(name)

    def damage(self, lobby: Lobby, used) -> set[str]:
        """읽지 못한 번들 가운데 이 로비의 것과 used 가 닿은 것.

        읽기 오류가 있는 동안에는 used 가운데 지금 없는 번들과 풀리지 않는 CAB 도 넣는다.
        zip 을 처음 읽는 것이면 무엇을 잃었는지 몰라, 없어진 것이 손상 때문인지 가릴 수 없다.
        """
        def touches(kind: str, name: str, lost: str) -> bool:
            return kind == "member" and lost == name or kind == "prefix" and lost.startswith(name)
        found = {lost for lost in self.lost
                 if (m := SPINE_MEMBER.search(lost)) and m["group"] == lobby.group
                 or any(touches(kind, name, lost) for kind, name in used)}
        if self.errors:
            # 'cab-' 가 아닌 이름은 엔진 내장 파일이라 번들에 없는 것이 정상이다
            found |= {name for kind, name in used if kind == "member" and name not in self._zip_of
                      or kind == "cab" and name.startswith("cab-") and name not in self._cabs}
        return found

    def has_name(self, lobby: Lobby) -> bool:
        """textassets 에서 폴더 이름을 읽어 키의 대소문자를 아는지."""
        return bool(self._folders(lobby.group)[0])


class Opened:
    """연 번들을 다시 읽지 않고, 객체 안의 PPtr 을 따라간다."""

    def __init__(self, src):
        self.src, self._open = src, {}

    def objects(self, ref) -> dict:
        if ref not in self._open:
            self._open[ref] = {o.path_id: o for o in self.src.load(ref).objects}
        return self._open[ref]

    def follow(self, ref, obj, pptr: dict):
        """obj 안의 PPtr → (번들, 객체). 비었거나 못 찾으면 None."""
        target = self.src.resolve(ref, obj.assets_file, pptr)
        if not target or target[1] not in self.objects(target[0]):
            return None
        return target[0], self.objects(target[0])[target[1]]

    def require(self, ref, obj, pptr: dict, owner: str):
        """follow 와 같지만, 비어 있지 않은 PPtr 을 못 찾으면 오류다. owner 는 오류에 적을 이름."""
        target = self.follow(ref, obj, pptr)
        if not target and pptr["m_PathID"]:
            file_id = pptr["m_FileID"]
            external = obj.assets_file.externals[file_id - 1].path if file_id else "(같은 파일)"
            raise ValueError(f"참조를 찾을 수 없습니다: {owner}, 파일 {external}, path_id {pptr['m_PathID']}")
        return target

    def class_name(self, ref, obj) -> str:
        """MonoBehaviour 의 클래스 이름."""
        script = self.require(ref, obj, obj.read_typetree()["m_Script"], f"스크립트 {obj.path_id}")
        return script[1].read_typetree()["m_ClassName"]
