import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import scene_tree


def scene(names):
    """첫 이름이 부모, 나머지가 자식."""
    parts = ["%YAML 1.1"]
    for i, name in enumerate(names):
        kids = "".join("\n  - {{fileID: {}}}".format(200 + n) for n in range(1, len(names))) if i == 0 else " []"
        parts.append("!u!1 &{}\nGameObject:\n  m_Name: {}".format(100 + i, name))
        parts.append("!u!4 &{}\nTransform:\n  m_GameObject: {{fileID: {}}}\n  m_Children:{}\n  m_Father: {{fileID: {}}}".format(200 + i, 100 + i, kids, 0 if i == 0 else 200))
    return "\n--- ".join(parts)


class SceneTreeTests(unittest.TestCase):
    def test_counts_children_under_root(self):
        roots, tree = scene_tree.read(scene(["Field", "Ground", "Sky"]))
        self.assertEqual(["Field"], [tree[r][0] for r in roots])
        self.assertEqual(3, scene_tree.count(tree, roots[0]))

    def test_finds_numbered_siblings(self):
        _, tree = scene_tree.read(scene(["Row", "Prop0", "Prop1", "Prop (2)", "Sky"]))
        self.assertEqual([("Row", "Prop", 3)], scene_tree.repeats(tree, 3))
        self.assertEqual([], scene_tree.repeats(tree, 4))


if __name__ == "__main__":
    unittest.main()
