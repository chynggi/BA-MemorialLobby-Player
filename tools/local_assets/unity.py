"""로비 프리팹의 노드 트리, 월드 변환, 컴포넌트 조회.

MonoBehaviour 의 클래스 이름은 m_Script 가 가리키는 MonoScript 의 m_ClassName 이고,
그 밖의 컴포넌트(BoxCollider 등)는 Unity 타입 이름이 클래스 이름이다.
비어 있지 않은 PPtr 을 찾지 못하면 기본값을 만들지 않고 ValueError 를 낸다.
번들 하나에 다른 프리팹이 섞여 있을 수 있어, 프리팹 이름의 루트 아래만 본다.
"""
from dataclasses import dataclass, field

from sources import BundleRef, Lobby, Opened, Sources

Matrix = list[list[float]]      # 4x4, 행 우선
_IDENTITY = [[float(i == j) for j in range(4)] for i in range(4)]


@dataclass(eq=False)
class Node:
    path_id: int                # Transform 의 path_id
    name: str
    parent: "Node | None"
    pos: tuple[float, float, float]
    rot: tuple[float, float, float, float]      # 쿼터니언 xyzw
    scale: tuple[float, float, float]
    active: bool                # 자기 자신의 m_IsActive
    children: list = field(default_factory=list)

    @property
    def active_in_hierarchy(self) -> bool:
        node = self
        while node and node.active:
            node = node.parent
        return node is None


@dataclass(eq=False)
class Component:
    path_id: int
    node: Node
    tree: dict
    obj: object                 # UnityPy ObjectReader (tree 안의 PPtr 을 따라갈 때 쓴다)


# ─── 행렬 ───

def _multiply(a: Matrix, b: Matrix) -> Matrix:
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _trs(node: Node) -> Matrix:
    x, y, z, w = node.rot
    rotation = ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
                (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
                (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))
    return [[rotation[i][j] * node.scale[j] for j in range(3)] + [node.pos[i]] for i in range(3)] \
        + [[0.0, 0.0, 0.0, 1.0]]


def apply(matrix: Matrix, point) -> tuple[float, float, float]:
    """점 (x, y, z) 를 행렬로 옮긴다."""
    return tuple(sum(matrix[i][j] * point[j] for j in range(3)) + matrix[i][3] for i in range(3))


# ─── 프리팹 ───

class Prefab:
    def __init__(self, lobby: Lobby, src: Sources, ref: BundleRef):
        self.lobby, self.ref = lobby, ref
        self._bundles = Opened(src)
        self._by_id: dict[int, Node] = {}       # Transform·GameObject·컴포넌트 path_id → 노드
        self._components: dict[str, list[Component]] | None = None
        self._pending: list[tuple[Node, list[int]]] = []    # (노드, 컴포넌트 path_id) 계층 순서
        self.root = self._build()

    def _build(self) -> Node:
        objects = self._bundles.objects(self.ref)
        transforms = {i: o.read_typetree() for i, o in objects.items()
                      if o.type.name in ("Transform", "RectTransform")}
        roots = [i for i, t in transforms.items() if not t["m_Father"]["m_PathID"]
                 and self._name(t).lower() == self.lobby.prefab.lower()]
        if len(roots) != 1:
            raise ValueError(f"{self.lobby.key} 프리팹 루트를 하나로 정할 수 없습니다: "
                             f"{self.lobby.prefab} {len(roots)}개 ({self.ref.member})")
        stack, root = [(roots[0], None)], None
        while stack:
            path_id, parent = stack.pop()
            tree = transforms[path_id]
            game_object = objects[tree["m_GameObject"]["m_PathID"]].read_typetree()
            node = Node(path_id, game_object["m_Name"], parent,
                        tuple(tree["m_LocalPosition"][a] for a in "xyz"),
                        tuple(tree["m_LocalRotation"][a] for a in "xyzw"),
                        tuple(tree["m_LocalScale"][a] for a in "xyz"),
                        bool(game_object["m_IsActive"]))
            if parent:
                parent.children.append(node)
            root = root or node
            ids = [c["component"]["m_PathID"] for c in game_object["m_Component"]]
            for i in (path_id, tree["m_GameObject"]["m_PathID"], *ids):
                self._by_id[i] = node
            self._pending.append((node, ids))
            stack += [(c["m_PathID"], node) for c in reversed(tree["m_Children"])]
        return root

    def _name(self, transform: dict) -> str:
        objects = self._bundles.objects(self.ref)
        return objects[transform["m_GameObject"]["m_PathID"]].read_typetree()["m_Name"]

    def _fail(self, node: Node, what: str):
        raise ValueError(f"{self.lobby.key} 참조를 찾을 수 없습니다: 객체 {node.name}, {what}")

    def _strict(self, ref, obj, node: Node, pptr: dict):
        if not pptr["m_PathID"]:
            return None
        if target := self._bundles.follow(ref, obj, pptr):
            return target
        file_id = pptr["m_FileID"]
        external = obj.assets_file.externals[file_id - 1].path if file_id else "(같은 파일)"
        self._fail(node, f"파일 {external}, path_id {pptr['m_PathID']}")

    def follow(self, component: Component, pptr: dict):
        """component 안의 PPtr → (번들, 객체). 빈 PPtr 은 None."""
        return self._strict(self.ref, component.obj, component.node, pptr)

    def node_of(self, component: Component, pptr: dict) -> Node | None:
        """프리팹 안의 Transform·GameObject·컴포넌트를 가리키는 PPtr → 그 노드. 빈 PPtr 은 None."""
        if not pptr["m_PathID"]:
            return None
        if not pptr["m_FileID"] and pptr["m_PathID"] in self._by_id:
            return self._by_id[pptr["m_PathID"]]
        self._fail(component.node, f"프리팹 밖의 노드 (file_id {pptr['m_FileID']}, "
                                   f"path_id {pptr['m_PathID']})")

    def components(self, cls: str) -> list[Component]:
        """클래스 이름이 cls 인 컴포넌트를 계층 순서로."""
        if self._components is None:
            objects = self._bundles.objects(self.ref)
            found: dict[str, list[Component]] = {}
            names: dict[tuple, str] = {}        # (file_id, path_id) → 클래스 이름
            for node, ids in self._pending:
                for path_id in ids:
                    obj = objects[path_id]
                    name, tree = obj.type.name, obj.read_typetree()
                    if name == "MonoBehaviour":
                        script = tree["m_Script"]
                        key = (script["m_FileID"], script["m_PathID"])
                        if key not in names:
                            target = self._strict(self.ref, obj, node, script)
                            names[key] = target[1].read_typetree()["m_ClassName"] if target else ""
                        name = names[key]
                    found.setdefault(name, []).append(Component(path_id, node, tree, obj))
            self._components = found
        return self._components.get(cls, [])

    def world(self, node: Node) -> Matrix:
        """프리팹 루트까지의 TRS 합성."""
        matrix = _IDENTITY
        while node:
            matrix = _multiply(_trs(node), matrix)
            node = node.parent
        return matrix

    def find(self, name: str) -> list[Node]:
        """이름이 name 인 노드(대소문자 무시)를 계층 순서로."""
        return [node for node, _ in self._pending if node.name.lower() == name.lower()]


def load_prefab(lobby: Lobby, src: Sources) -> Prefab:
    return Prefab(lobby, src, src.prefab_bundle(lobby.prefab))
