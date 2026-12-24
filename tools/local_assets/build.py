"""JP 원본에서 로비를 변환해 플레이어가 읽는 assets/ 를 만든다.

사용법: python tools/local_assets/build.py [--only KEY[,KEY]] [--force]
        (원본 위치는 --raw-dir, --gl-raw-dir, --fb-dir, --ffmpeg 또는 local.json)

로비마다 작업 프로세스가 assets/.build/tmp/<키>/ 에 파일을 쓰고 조각을 돌려주면,
부모 프로세스가 결과를 제자리에 바꿔 넣고 조각을 모아 assets/data/*.json 과 *.csv 를 만든다.

모든 로비가 함께 쓰는 리소스(shared.py)는 로비 다음에 부모 프로세스가 한 번 만든다. --only 와 무관하고,
대응표·로비 목록·쓴 원본·CONVERTER_VERSION·ffmpeg 유무가 그대로면 건너뛴다. 실패하면 이전 결과가 남는다.
로비를 읽지 못한 것은 공용 단계의 실패가 아니다: clip_intro_mix.json 만 이전 것을 두거나 그 로비 없이 만든다.

조각은 {이름: {키: 값}} 이고 이름은 LAYOUT 에 있어야 한다. .csv 조각의 값은 {열: 문자열} 인 한 행이다.
경고는 {"_warnings": {코드: 설명}} 으로 돌려준다(실패가 아니다).

assets/.build/
  state.json       owned: 변환기가 쓴 파일 전부. 여기 없는 파일은 지우거나 덮어쓰지 않는다.
                   지우면 이전 결과 가운데 내용이 달라질 파일은 남의 파일로 보여 덮어쓰지 않는다.
                   lobbies: {키: {hash, used, files, swap}}. hash 가 비면 교체가 끝나지 않은 것이다.
                   shared: 공용 리소스의 같은 기록과 warnings.
  fragments/       로비별 조각. 변환하지 않은 로비도 여기서 읽어 합친다.
  tmp/             쓰는 중인 파일 (시작할 때 비운다)
  lock             실행 중인 변환이 잡고 있는 파일. 파일이 남아 있어도 다음 실행을 막지 않는다.

종료 코드: 실패한 로비, 읽지 못한 zip, 바꾸지 못한 파일이 있으면 1. 경고만 있으면 0.
"""
import argparse
import contextlib
import csv
import filecmp
import hashlib
import io
import json
import os
import shutil
import signal
import sys
import time
import traceback
import uuid
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import astuple, dataclass, field
from datetime import datetime
from pathlib import Path

import audio
import clips
import compare
import interaction
import mesh
import particles
import post
import shared
import spine
import tables
import timeline
from sources import Config, Lobby, Sources, load_config, replace_file

HERE = Path(__file__).resolve().parent
CURATED = HERE / "curated.json"
CONVERTER_VERSION = 11      # 추출 규칙을 바꾸거나 추출기를 더하면 올린다: 모든 로비를 다시 변환한다
JOBS = 4
WARNINGS = "_warnings"
MIX_KEPT = "clip_mix_kept"  # 읽지 못한 로비가 있어 이전 clip_intro_mix.json 을 그대로 둔 경고
RUN_FILES = {".local.json", "local_report.json"}    # 실행마다 새로 쓰는 변환기 전용 이름. 늘 내 파일로 본다
EXTRACTORS = (spine.extract, spine.water_queue, interaction.extract, tables.extract, clips.extract, timeline.extract,
              post.extract, particles.extract, mesh.extract, audio.extract)

# 조각 이름 → 그 항목들이 놓일 바깥 경로. 한 파일에 항목 묶음이 둘이면 "파일:묶음" 으로 나눈다.
LAYOUT: dict[str, tuple[str, ...]] = {
    "lobby_index.json": (),
    "spine_mix.json": (),
    "spine_page_family.json": ("lobbies",),
    "lobby_mat_family.json": (),
    "lobby_page_queues.json": ("lobbies",),
    "lobby_page_queues.json:water_queues": ("_meta", "water_queues"),
    "spine_noise.json": (),
    "lobby_ikzones.json": (),
    "lobby_bodytouch.json": (),
    "lobby_chat_anchors.json": (),
    "lobby_balloon_padding.json": (),
    "lobby_transforms.json": (),
    "lobby_aspect_scale.json": (),
    "lobby_idle_cov.json": (),
    "lobby_render_mode_override.json": (),
    "lobby_subtitle.json": (),
    "lobby_dialog_types.json": (),
    "char_profiles.json": ("profiles",),
    "char_profiles.json:byAlias": ("byAlias",),
    "char_profiles.json:schema": (),
    "students_data.csv": (),
    "lobby_display_names.json": (),
    "lobby_bgm_mapping.csv": (),
    "voice_index.json": (),
    "lobby_voice_schedule.json": ("lobbies",),
    "title_voices.json": (),
    "clip_graph.json": (),
    "lobby_spine_pools.json": (),
    "lobby_soundkeys.json": ("clips",),
    "lobby_timelines.json": (),
    "activation_windows.json": (),
    "control_windows.json": (),
    "lobby_toggles.json": (),
    "flash_curves.json": (),
    "lobby_post_config.json": (),
    "lobby_post_components.json": (),
    "lobby_post_slots.json": ("halls",),
    "lobby_light_tier.json": (),
    "lobby_particles.json": (),
    "custom_data_curves.json": (),
    "alignment_roll.json": (),
    "orbital_offsets.json": (),
    "mesh_geom.json": (),
    "lobby_extra_mesh.json": ("lobbies",),
    "lobby_extra_mesh_geom.json": ("meshes",),
    "lobby_extra_mesh_mats.json": ("lobbies",),
    "lobby_timeline_audio.json": ("lobbies",),
    "lobby_ambient.json": ("lobbies",),
    "lobby_ambient.json:events": ("events",),
    "lobby_sfx_manifest.json": (),
}


TRACKED_FOLDERS = ("ui", "clickfx")     # git 이 관리하는 파일이 함께 있는 출력 폴더


# ─── 병합 ───

def _table(files: dict, name: str) -> dict:
    """조각 이름에 해당하는 안쪽 표. 없으면 바깥 구조와 함께 만든다."""
    table = files.setdefault(name.split(":")[0], {})
    for step in LAYOUT[name]:
        table = table.setdefault(step, {})
    return table


def merge(fragments: dict[str, dict], warnings: list[dict] | None = None) -> dict[str, object]:
    """{로비 키: 조각} → {파일 이름: 내용}.

    한 프리팹을 나눠 쓰는 로비는 같은 키를 낸다. 값이 다르면(한쪽만 다시 변환한 때 등)
    로비 이름순으로 먼저인 값을 두고 warnings 에 남긴다.
    """
    files: dict[str, object] = {}
    for lobby in sorted(fragments):
        for name, entries in fragments[lobby].items():
            if name == WARNINGS:
                continue
            table = _table(files, name)
            for key, value in entries.items():
                if table.setdefault(key, value) != value and warnings is not None:
                    warnings.append({"lobby": lobby, "code": "key_conflict", "detail": f"{name} {key}"})
    for name, step in compare.ROW_LIST.items():     # {로비: 행 목록} → 플레이어가 읽는 목록 하나
        if name in files:
            files[name][step] = [row for rows in files[name][step].values() for row in rows]
    return files


def apply_curated(files: dict[str, object], path: Path | None = None) -> None:
    """번들에서 구할 수 없는 값을 얹는다. 적힌 키만 바꾼다."""
    for entry in json.loads((path or CURATED).read_text(encoding="utf-8")):
        if not entry.get("source"):
            raise ValueError(f"curated 항목에 source 가 필요합니다: {entry}")
        _table(files, entry["file"]).update(entry["values"])


# ─── 폴더 교체 ───

def old_path(dst: Path) -> Path:
    return dst.with_name(dst.name + ".old")


def remove(path: Path) -> None:
    """파일이나 폴더를 지운다. 못 지우면 남겨 두고 다음 실행에서 다시 지운다."""
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


def replace_trees(pairs: list[tuple[Path, Path]], commit, committed=lambda: False) -> None:
    """(tmp, dst) 를 모두 바꾼 뒤 commit() 을 부른다. 도중에 실패하면 전부 되돌린다.

    되돌리기 하나가 막혀도 나머지는 되돌리고, 못 되돌린 것은 처음 오류의 note 에 적는다. 남은 .old 는
    다음 시작 때 되살린다.

    다만 committed() 가 참이면 기록이 이미 디스크에 있으므로 되돌리지 않는다. commit 이 기록을 남긴
    직후에 끊겨도 기록과 파일이 어긋나지 않는다. 남은 .old 는 다음 시작 때 지운다.

    dst→dst.old, tmp→dst 순서이고, .old 는 commit 뒤에만 지운다. 그래서 commit 전에 꺼지면
    .old 가 온전한 이전 결과다.
    """
    try:
        for tmp, dst in pairs:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                replace_file(dst, old_path(dst))
            replace_file(tmp, dst)
        commit()
    except BaseException as error:
        if committed():
            raise
        for tmp, dst in reversed(pairs):
            try:
                if not tmp.exists() and dst.exists():
                    replace_file(dst, tmp)
                if old_path(dst).exists():
                    replace_file(old_path(dst), dst)
            except OSError as e:
                error.add_note(f"되돌리지 못해 다음 실행 때 복구합니다: {dst} ({e})")
        raise
    for _, dst in pairs:
        remove(old_path(dst))


def replace_tree(tmp: Path, dst: Path) -> None:
    replace_trees([(tmp, dst)], lambda: None)


def _locked_files(paths) -> list[str]:
    """제자리 이름 바꾸기가 막히는 파일. 폴더 교체 오류에는 폴더 이름만 나온다."""
    locked = []
    for path in paths:
        for file in [p for p in path.rglob("*") if p.is_file()] if path.is_dir() else [path]:
            try:
                os.replace(file, file)
            except PermissionError:
                locked.append(str(file))
            except OSError:
                pass
    return locked


def _same(a: Path, b: Path) -> bool:
    return b.is_file() and filecmp.cmp(a, b, shallow=False)


def _sync(path: Path) -> None:
    """내용을 디스크까지 내린다. 이름만 바뀌고 내용이 빈 파일이 정전 뒤에 남지 않게 한다."""
    with open(path, "rb+") as f:
        os.fsync(f.fileno())


# ─── 출력 폴더 ───

@contextlib.contextmanager
def only_build(work: Path):
    """변환을 한 번에 하나만 돌린다. 운영체제의 잠금이라, 강제 종료된 실행의 것은 저절로 풀린다."""
    import msvcrt
    work.mkdir(parents=True, exist_ok=True)
    with open(work / "lock", "wb") as f:
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise SystemExit(f"[오류] 다른 변환이 돌고 있습니다. 끝난 뒤 다시 실행하세요: {f.name}") from None
        try:
            yield
        finally:
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def _locked_message(what: str, files) -> str:
    return f"다른 프로그램이 쓰고 있어 {what}: {', '.join(files)}\n       플레이어를 끄고 다시 실행하세요."


class Output:
    """assets 폴더와 state.json. 쓰는 일은 모두 부모 프로세스가 이 클래스를 거쳐 한다."""

    def __init__(self, assets: Path):
        self.assets, self.work = assets, assets / ".build"
        self.tmp, self.fragments = self.work / "tmp", self.work / "fragments"
        self.state = self.work / "state.json"
        self.lobbies: dict[str, dict] = {}
        self.shared: dict = {}
        self.owned: set[str] = set()
        if self.state.exists():
            try:
                saved = json.loads(self.state.read_text(encoding="utf-8"))
                self.lobbies, self.owned = saved["lobbies"], set(saved["owned"])
                self.shared = saved.get("shared", {})
            except (ValueError, KeyError) as e:
                print(f"[경고] 상태 파일을 읽을 수 없어 전부 다시 변환합니다: {self.state} ({e})",
                      file=sys.stderr)
        self.owned |= RUN_FILES
        self.tmp.mkdir(parents=True, exist_ok=True)
        self._recover()
        for leftover in self.tmp.iterdir():
            remove(leftover)

    def _recover(self) -> None:
        """지난 실행이 교체 도중 꺼졌으면 .old 를 되살리고, 교체를 마쳤으면 .old 를 지운다."""
        for entry in (*self.lobbies.values(), self.shared):
            for rel in entry.get("swap", ()):
                dst = self.assets / rel
                if not old_path(dst).exists():
                    continue
                if entry["hash"]:
                    remove(old_path(dst))
                else:
                    try:
                        if dst.exists():
                            replace_file(dst, self.tmp / uuid.uuid4().hex)
                        replace_file(old_path(dst), dst)
                    except PermissionError as e:
                        locked = _locked_files(p for p in (dst, old_path(dst)) if p.exists())
                        raise SystemExit("[오류] " + _locked_message(
                            "지난 실행을 복구하지 못했습니다", locked or [str(e.filename)])) from e

    # ─── 파일 쓰기 ───

    def _temp_csv(self, rows: dict[str, dict]) -> Path:
        temp = self.tmp / f"{uuid.uuid4().hex}.csv"
        with open(temp, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, next(iter(rows.values()), {}))
            writer.writeheader()
            writer.writerows(rows.values())
        _sync(temp)
        return temp

    def _temp_json(self, value) -> Path:
        """임시 파일에 쓰고, 다시 읽어 확인한다."""
        temp = self.tmp / f"{uuid.uuid4().hex}.json"
        temp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                        encoding="utf-8")
        _sync(temp)
        json.loads(temp.read_text(encoding="utf-8"))
        return temp

    def save_state(self) -> None:
        replace_file(self._temp_json({"owned": sorted(self.owned), "lobbies": self.lobbies,
                                      "shared": self.shared}), self.state)

    def _refuse_foreign(self, temp: Path, dst: Path) -> None:
        rel = dst.relative_to(self.assets)
        if dst.exists() and rel.as_posix() not in self.owned and not _same(temp, dst) \
                and rel.as_posix().lower() not in map(str.lower, self.owned):   # NTFS 는 대소문자가 같다
            if rel.parts[0] in TRACKED_FOLDERS:
                raise FileExistsError(
                    f"변환기가 만든 기록이 없는 파일이라 덮어쓰지 않았습니다: {dst}\n"
                    f"       {self.assets / rel.parts[0]} 에는 git 이 관리하는 파일이 있으니 폴더를 지우지 마세요. "
                    "git 이 관리하지 않는 파일만 다른 곳으로 옮긴 뒤 다시 실행하세요.")
            raise FileExistsError(
                f"변환기가 만든 기록이 없는 파일이라 덮어쓰지 않았습니다: {dst}\n"
                "       직접 넣은 파일이면 다른 곳으로 옮기세요. "
                f"변환 기록({self.state})을 잃었다면 이전 변환 결과도 이렇게 보입니다. "
                f"그때는 {self.assets / rel.parts[0]} 에 직접 넣은 파일이 없는지 보고 "
                "그 폴더를 지운 뒤 다시 실행하세요.")

    def publish(self, values: dict[str, object]) -> list[str]:
        """{assets 기준 경로: JSON 값이나 CSV 행들} 을 쓴다. 바꾸지 못한 파일의 오류를 돌려준다."""
        errors, ready = [], []
        for rel, value in values.items():
            temp = self._temp_csv(value) if rel.endswith(".csv") else self._temp_json(value)
            dst = self.assets / rel
            try:
                self._refuse_foreign(temp, dst)
            except FileExistsError as e:
                errors.append(str(e))
                remove(temp)
                continue
            self.owned.add(rel)
            if _same(temp, dst):
                remove(temp)
            else:
                ready.append((temp, dst))
        try:
            self.save_state()       # 쓰기 전에 적어 두어야, 도중에 꺼져도 다음 실행이 내 파일로 안다
        except PermissionError:
            for temp, _ in ready:
                remove(temp)
            return [*errors, _locked_message("변환 기록을 바꾸지 못했습니다(이전 내용 유지)", [str(self.state)])]
        for temp, dst in ready:
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                replace_file(temp, dst)
            except PermissionError:
                errors.append(_locked_message("바꾸지 못했습니다(이전 내용 유지)", [str(dst)]))
        return errors

    # ─── 공용 리소스 ───

    def shared_is_current(self, fingerprint: str) -> bool:
        return self.shared.get("hash") == fingerprint \
            and all((self.assets / rel).exists() for rel in self.shared["files"])

    def install_shared(self, tree: Path, warnings: list[dict], used: list, fingerprint: str) -> None:
        """tree 의 파일을 하나씩 바꿔 넣는다. 도중에 실패하면 전부 이전 내용으로 되돌린다.

        ui/ 와 clickfx/ 에는 git 이 관리하는 파일이 있어 폴더째 바꾸지 않는다.
        """
        files = {p.relative_to(tree).as_posix(): p for p in sorted(tree.rglob("*")) if p.is_file()}
        for rel, temp in files.items():
            self._refuse_foreign(temp, self.assets / rel)
        swap = [rel for rel, temp in files.items() if not _same(temp, self.assets / rel)]
        for rel in swap:
            if (old := old_path(self.assets / rel)).exists():
                raise FileExistsError(f"정리되지 않은 이전 파일이 있습니다: {old}")
            _sync(files[rel])

        pending = {"used": used, "files": [], "warnings": [], **self.shared, "hash": "", "swap": swap}
        self.owned |= files.keys()
        self.shared = pending
        self.save_state()

        def commit():
            self.shared = {"hash": fingerprint, "used": used, "files": list(files), "swap": swap,
                           "warnings": warnings}
            self.save_state()

        def committed() -> bool:
            return bool(json.loads(self.state.read_text(encoding="utf-8"))["shared"]["hash"])

        try:
            replace_trees([(files[rel], self.assets / rel) for rel in swap], commit, committed)
        except BaseException:
            if not committed():
                self.shared = pending
            raise
        if not any(old_path(self.assets / rel).exists() for rel in swap):
            self.shared["swap"] = []

    # ─── 로비 ───

    def fragment_path(self, key: str) -> Path:
        return self.fragments / f"{key}.json"

    def is_current(self, key: str, fingerprint: str) -> bool:
        entry = self.lobbies.get(key)
        return bool(entry) and entry["hash"] == fingerprint and self.fragment_path(key).exists() \
            and all((self.assets / rel).exists() for rel in entry["files"])

    def install(self, key: str, tree: Path, fragment: dict, used: list, fingerprint: str) -> None:
        """tree 의 파일과 조각을 제자리에 넣는다. 실패하면 이전 결과가 그대로 남는다.

        <종류>/<로비>/ 는 폴더째 바꾸고, 여러 로비가 함께 쓰는 나머지 파일은 하나씩 바꾼다.
        """
        files = {p.relative_to(tree).as_posix(): p for p in tree.rglob("*") if p.is_file()}
        folders = {"/".join(parts[:2]) for rel in files
                   if len(parts := rel.split("/")) > 2 and parts[1].lower() == key.lower()}
        for rel, temp in files.items():
            self._refuse_foreign(temp, self.assets / rel)
        swap = [*sorted(folders), self.fragment_path(key).relative_to(self.assets).as_posix()]
        for rel in swap:
            if (old := old_path(self.assets / rel)).exists():
                raise FileExistsError(f"정리되지 않은 이전 폴더가 있습니다: {old}")
        for folder in folders:      # 사용자가 넣어 둔 파일은 새 폴더로 옮겨 담는다
            for path in (self.assets / folder).rglob("*"):
                rel = path.relative_to(self.assets).as_posix()
                if path.is_file() and rel not in self.owned and rel not in files:
                    (tree / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, tree / rel)
        for path in tree.rglob("*"):
            if path.is_file():
                _sync(path)

        pending = {"used": used, "files": [], **self.lobbies.get(key, {}), "hash": "", "swap": swap}
        self.owned |= files.keys()
        self.lobbies[key] = pending
        self.save_state()

        for rel, temp in files.items():
            if not any(rel.startswith(folder + "/") for folder in folders):
                dst = self.assets / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not _same(temp, dst):
                    replace_file(temp, dst)

        def commit():
            self.lobbies[key] = {"hash": fingerprint, "used": used, "files": sorted(files), "swap": swap}
            self.save_state()

        def committed() -> bool:        # 교체 전에 hash 를 비워 저장했으므로, 차 있으면 commit 이 끝났다
            saved = json.loads(self.state.read_text(encoding="utf-8"))
            return bool(saved["lobbies"][key]["hash"])

        try:
            replace_trees([*((tree / f, self.assets / f) for f in sorted(folders)),
                           (self._temp_json(fragment), self.fragment_path(key))], commit, committed)
        except BaseException:
            if not committed():
                self.lobbies[key] = pending
            raise
        if not any(old_path(self.assets / rel).exists() for rel in swap):
            self.lobbies[key]["swap"] = []      # 다음 저장 때 적힌다

    def locked(self, key: str) -> list[str]:
        """로비의 결과 가운데 다른 프로그램이 잡고 있는 파일."""
        entry = self.lobbies.get(key, {})
        return _locked_files({self.assets / rel for rel in (*entry.get("swap", ()), *entry.get("files", ()))
                              if (self.assets / rel).exists()})


# ─── 작업 프로세스 ───

_source: Sources | None = None


def _start_worker(cfg: Config) -> None:
    global _source
    signal.signal(signal.SIGINT, signal.SIG_IGN)        # Ctrl+C 는 부모가 처리한다
    with contextlib.redirect_stderr(io.StringIO()):     # 읽기 실패 경고는 부모가 이미 찍었다
        _source = Sources(cfg)


def _convert(lobby: Lobby, extractors, tree: Path) -> dict:
    """한 로비를 tree 에 변환한다. 실패는 traceback 문자열로 돌려준다."""
    start = time.perf_counter()
    try:
        tree.mkdir(parents=True)
        _source.used.clear()
        fragment: dict[str, dict] = {}
        for extract in extractors:
            for name, entries in extract(lobby, _source, tree).items():
                if name not in LAYOUT and name != WARNINGS:
                    raise ValueError(f"LAYOUT 에 없는 조각입니다: {name}")
                fragment.setdefault(name, {}).update(entries)
        json.dumps(fragment, allow_nan=False)           # JS 가 못 읽는 NaN 은 여기서 이 로비만 실패시킨다
        return {"fragment": fragment, "used": sorted(_source.used), "seconds": time.perf_counter() - start}
    except Exception:
        return {"error": traceback.format_exc()}


# ─── 실행 ───

@dataclass
class Report:
    converted: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)             # 로비에 돌릴 수 없는 실패
    warnings: list[dict] = field(default_factory=list)
    details: dict[str, str] = field(default_factory=dict)       # 실패한 로비 → 이유·traceback
    seconds: dict[str, float] = field(default_factory=dict)     # 변환한 로비 → 걸린 시간
    shared: str = ""                                            # converted · unchanged · failed

    @property
    def exit_code(self) -> int:
        return int(bool(self.failed or self.errors))

    def fail(self, key: str, detail: str) -> None:
        self.failed.append(key)
        self.details[key] = detail
        print(f"[실패] {key}: {detail.rstrip()}", file=sys.stderr)

    def summary(self) -> str:
        shared_text = {"converted": " · 공용 변환", "unchanged": " · 공용 그대로", "failed": " · 공용 실패"}
        return (f"변환 {len(self.converted)} · 그대로 {len(self.unchanged)} · 실패 {len(self.failed)} · "
                f"오류 {len(self.errors)} · 경고 {len(self.warnings)}" + shared_text.get(self.shared, ""))


def raw_version(raw_dir: Path) -> str | None:
    """다운로더가 raw 옆에 적어 둔 버전 가운데 가장 새 것."""
    versions = {}
    for path in raw_dir.parent.glob(".state/runtime/*/version.json"):
        try:
            version = json.loads(path.read_text(encoding="utf-8"))["release_version"]
            versions[tuple(int(n) for n in version.split("."))] = version
        except (ValueError, KeyError) as e:
            raise SystemExit(f"[오류] 원본 버전을 읽을 수 없습니다: {path} ({e!r})") from e
    return versions[max(versions)] if versions else None


def _fingerprint(src: Sources, lobby: Lobby, used) -> str:
    """변환기 버전, ffmpeg 유무, 로비, 로비가 쓴 원본. 아직 안 쓴 번들이라도 로비 그룹에 새로 생기면 달라진다."""
    group = ("group", lobby.group)
    value = [CONVERTER_VERSION, bool(shutil.which(src.ffmpeg)), astuple(lobby), src.fingerprint({group, *map(tuple, used)})]
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()


def _blocked(src: Sources, lobby: Lobby, used) -> str | None:
    """원본을 다 읽지 못해 이 로비를 변환하면 안 되는 이유."""
    if lost := src.damage(lobby, used):
        zips = [str(e) for e in src.errors if lost & set(e.lost)] or map(str, src.errors)
        return "읽지 못한 원본이 있어 이전 결과를 유지합니다: " + "; ".join(zips)
    if not src.has_name(lobby):
        return "textassets 번들이 없어 로비 이름을 알 수 없습니다"
    if src.errors and not lobby.prefab:
        return "프리팹이 없습니다. 읽지 못한 zip 에 있을 수 있습니다: " + "; ".join(map(str, src.errors))
    return None


def _plan(src: Sources, out: Output, only: list[str] | None, force: bool, report: Report) -> dict[str, Lobby]:
    """변환할 {키: 로비}. 나머지는 그대로·실패로 report 에 적는다."""
    known = {key.lower(): key for key in out.lobbies}
    available = {lobby.key.lower(): lobby for lobby in src.lobbies()}
    wanted = {key.lower() for key in only} if only is not None else available.keys() | known.keys()
    if unknown := [key for key in only or () if key.lower() not in available.keys() | known.keys()]:
        raise SystemExit(f"[오류] 원본에 없는 로비: {', '.join(unknown)}"
                         + "".join(f"\n       읽지 못한 원본: {e}" for e in src.errors))
    todo, touched = {}, set()
    for low in sorted(available.keys() | known.keys()):
        lobby = available.get(low)
        key = known.get(low) or lobby.key
        used = out.lobbies.get(key, {}).get("used", ())
        reason = None
        if lobby:
            touched |= src.damage(lobby, used)
            reason = _blocked(src, lobby, used)
        elif src.errors:
            reason = "원본 목록에서 사라졌습니다. 이전 결과를 유지합니다: " + "; ".join(map(str, src.errors))
        if low not in wanted:
            if reason:
                report.warnings.append({"lobby": key, "code": "source_damaged", "detail": reason})
        elif reason:
            report.fail(key, reason)
        elif not lobby:
            report.warnings.append({"lobby": key, "code": "source_missing", "detail": "원본에 더는 없는 로비"})
        elif not force and out.is_current(lobby.key, _fingerprint(src, lobby, used)):
            report.unchanged.append(key)
        else:
            todo[lobby.key] = lobby
    report.errors += [f"읽지 못한 원본: {e}" for e in src.errors if not touched & set(e.lost)]
    return todo


def _install(out: Output, src: Sources, lobby: Lobby, tree: Path, result: dict, report: Report) -> None:
    if "error" in result:
        return report.fail(lobby.key, result["error"])
    if reason := _blocked(src, lobby, result["used"]):      # 이번에 처음 한 조회까지 넣어 다시 본다
        return report.fail(lobby.key, reason)
    try:
        out.install(lobby.key, tree, result["fragment"], result["used"],
                    _fingerprint(src, lobby, result["used"]))
    except PermissionError as e:
        locked = out.locked(lobby.key) or [f"{e.filename} → {e.filename2}"]
        report.fail(lobby.key, "\n".join([_locked_message("바꾸지 못했습니다(이전 결과 유지)", locked),
                                          *getattr(e, "__notes__", ())]))
    except OSError as e:
        report.fail(lobby.key, "\n".join([str(e), *getattr(e, "__notes__", ())]))
    else:
        report.converted.append(lobby.key)
        report.seconds[lobby.key] = round(result["seconds"], 2)


def _shared_fingerprint(src: Sources, used) -> str:
    """변환기 버전, 대응표, ffmpeg 유무, 로비 목록(아이콘), 쓴 원본."""
    value = [CONVERTER_VERSION, shared.SHARED_MAP.read_text(encoding="utf-8"), bool(shutil.which(src.ffmpeg)),
             [astuple(lobby) for lobby in src.lobbies()], src.fingerprint({*map(tuple, used)})]
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()


def _keep_intro_mix(out: Output, tree: Path, warnings: list[dict]) -> None:
    """읽지 못한 로비가 있으면, 모든 로비로 만들어 둔 이전 표를 그대로 다시 넣는다."""
    partial = [w for w in warnings if w["code"] == shared.MIX_PARTIAL]
    old = out.assets / shared.INTRO_MIX
    if partial and shared.INTRO_MIX in out.shared.get("files", ()) and old.exists():
        (tree / shared.INTRO_MIX).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(old, tree / shared.INTRO_MIX)
        for warning in partial:
            warning["code"] = MIX_KEPT


def _shared(out: Output, src: Sources, step, force: bool, report: Report) -> None:
    """공용 리소스 단계 step(src, 임시 폴더) -> 경고. 실패하면 이전 결과를 두고 오류로 남긴다."""
    start, tree = time.perf_counter(), out.tmp / "_shared"
    try:
        used = out.shared.get("used", [])
        before = {w["code"] for w in out.shared.get("warnings", ())}
        # 읽지 못한 로비가 있었으면 매번 다시 읽어 본다(실패한 로비를 다시 변환하는 것과 같다)
        if not force and not before & {shared.MIX_PARTIAL, MIX_KEPT} and out.shared_is_current(_shared_fingerprint(src, used)):
            report.shared = "unchanged"
            return
        print("공용 리소스를 만드는 중...", flush=True)
        tree.mkdir(parents=True)
        src.used.clear()
        warnings = step(src, tree)
        if shared.MIX_PARTIAL not in before:
            _keep_intro_mix(out, tree, warnings)
        used = sorted(src.used)
        out.install_shared(tree, warnings, used, _shared_fingerprint(src, used))
    except PermissionError as e:
        locked = _locked_files(out.assets / rel for rel in out.shared.get("swap", ())
                               if (out.assets / rel).exists())
        report.errors.append("공용 리소스: " + "\n".join(
            [_locked_message("바꾸지 못했습니다(이전 결과 유지)", locked or [f"{e.filename} → {e.filename2}"]),
             *getattr(e, "__notes__", ())]))
        report.shared = "failed"
    except (ValueError, OSError) as e:
        report.errors.append("\n".join([f"공용 리소스: {e}", *getattr(e, "__notes__", ())]))
        report.shared = "failed"
    except Exception:
        report.errors.append(f"공용 리소스: {traceback.format_exc()}")
        report.shared = "failed"
    else:
        report.shared = "converted"
        report.seconds["_shared"] = round(time.perf_counter() - start, 2)
    finally:
        remove(tree)


def _missing_noise(assets: Path, files: dict) -> list[dict]:
    """spine_noise.json 이 가리키는데 공용 출력에 없는 텍스처."""
    names = {page["noise_tex"] for pages in files.get("spine_noise.json", {}).values()
             for page in pages.values() if isinstance(page, dict) and "noise_tex" in page}
    return [{"lobby": "", "code": "shared_missing", "detail": f"spine_noise/{name}"}
            for name in sorted(names) if not (assets / "spine_noise" / name).is_file()]


def run(cfg: Config, lobbies: list[str] | None = None, extractors=EXTRACTORS, jobs: int = JOBS,
        force: bool = False, shared_step=None) -> Report:
    """lobbies(키 목록, None 이면 전부)를 변환하고 모든 로비의 조각을 합친다.

    shared_step 을 주면 공용 리소스도 만든다(명령줄은 shared.extract_shared).
    """
    with only_build(cfg.assets / ".build"):
        return _run(cfg, lobbies, extractors, jobs, force, shared_step)


def _run(cfg: Config, lobbies: list[str] | None, extractors, jobs: int, force: bool, shared_step) -> Report:
    report = Report()
    version = raw_version(cfg.raw_dir)
    try:                        # 끝에 가서야 틀린 것을 알지 않도록 먼저 확인한다
        apply_curated({})
    except (ValueError, KeyError) as e:
        raise SystemExit(f"[오류] {CURATED}: {e!r}") from e
    src = Sources(cfg)          # 작업 프로세스는 여기서 만든 색인 캐시를 읽는다
    out = Output(cfg.assets)
    todo = _plan(src, out, lobbies, force, report)
    if todo and not (cfg.assets / ".local.json").exists():
        # 첫 변환이 끊긴 채 플레이어를 열어도 로컬 모드여야 한다. 클라우드 모드는 변환한 파일을 덮어쓴다
        report.errors += out.publish({".local.json": {"schema": 1}})
    if todo:
        with ProcessPoolExecutor(min(jobs, len(todo)), initializer=_start_worker, initargs=(cfg,)) as pool:
            pending = {pool.submit(_convert, lobby, extractors, out.tmp / key): lobby
                       for key, lobby in todo.items()}
            try:
                for done, future in enumerate(as_completed(pending), 1):
                    lobby = pending[future]
                    tree = out.tmp / lobby.key
                    crash = future.exception()      # 작업 프로세스가 메모리 부족 등으로 죽은 때
                    result = {"error": f"작업 프로세스가 죽었습니다: {crash}"} if crash else future.result()
                    _install(out, src, lobby, tree, result, report)
                    remove(tree)
                    print(f"[{done}/{len(todo)}] {lobby.key} {report.seconds.get(lobby.key, '실패')}",
                          flush=True)
            except BaseException:
                pool.shutdown(cancel_futures=True)
                raise
    for keys in (report.converted, report.failed):
        keys.sort()
    if shared_step:
        _shared(out, src, shared_step, force, report)
    _finish(cfg, out, report, version)
    return report


def _finish(cfg: Config, out: Output, report: Report, version: str | None) -> None:
    """모든 로비의 조각을 합쳐 쓰고 보고서를 남긴다."""
    fragments = {key: json.loads(out.fragment_path(key).read_text(encoding="utf-8"))
                 for key in sorted(out.lobbies) if out.fragment_path(key).exists()}
    for key, fragment in fragments.items():
        report.warnings += [{"lobby": key, "code": code, "detail": detail}
                            for code, detail in fragment.get(WARNINGS, {}).items()]
    if not cfg.gl_raw_dir:      # 로비마다 되풀이하지 않고 한 번만 알린다
        report.warnings.append({"lobby": "", "code": "kr_voice_missing",
                                "detail": "글로벌판 원본(gl_raw_dir)을 지정하지 않아 한국어 음성이 없습니다"})
    files = merge(fragments, report.warnings)
    apply_curated(files)
    report.warnings += out.shared.get("warnings", [])
    if report.shared:
        report.warnings += _missing_noise(out.assets, files)
    stamp = {"rawVersion": version,
             "convertedAt": datetime.now().astimezone().isoformat(timespec="seconds")}
    report.errors += out.publish({f"data/{name}": value for name, value in files.items()})
    report.errors += out.publish({".local.json": {"schema": 1, **stamp, "lobbies": list(fragments),
                                                  "warnings": report.warnings}})
    report.errors += out.publish({"local_report.json": {
        **stamp, "exitCode": report.exit_code, "converted": report.converted, "unchanged": report.unchanged,
        "failed": report.details, "errors": report.errors, "warnings": report.warnings,
        "seconds": report.seconds, "shared": report.shared}})


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="build.py", description="로비를 변환해 assets/ 를 만든다.")
    parser.add_argument("--only", metavar="KEY[,KEY]", help="이 로비만 변환한다 (다른 로비의 결과는 유지)")
    parser.add_argument("--force", action="store_true", help="바뀌지 않은 로비도 다시 변환한다")
    for name in ("--raw-dir", "--gl-raw-dir", "--fb-dir", "--ffmpeg"):
        parser.add_argument(name, help="local.json 의 값 대신 쓴다")
    args = parser.parse_args(argv)
    only = [key.strip() for key in args.only.split(",") if key.strip()] if args.only is not None else None
    try:
        report = run(load_config(argv, HERE / "local.json"), only, force=args.force,
                     shared_step=shared.extract_shared)
    except KeyboardInterrupt:
        print("중단했습니다. 끝난 로비는 남아 있고, 다시 실행하면 이어서 변환합니다.", file=sys.stderr)
        return 1
    for error in report.errors:
        print(f"[오류] {error}", file=sys.stderr)
    print(report.summary())
    return report.exit_code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
