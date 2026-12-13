import os, subprocess, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))
import merge  # noqa: E402


class KindTests(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(merge.kind('Assets/Scenes/Game.unity'), 'generated')
        self.assertEqual(merge.kind('Assets/Prefabs/a.prefab.meta'), 'generated')
        self.assertEqual(merge.kind('Data/Excel/balance.xlsx'), 'xlsx')
        self.assertEqual(merge.kind('docs/milestones/M2-growth.md'), 'status')
        self.assertEqual(merge.kind('Assets/Scripts/A.cs'), 'manual')
        self.assertEqual(merge.kind('Assets/Data/Balance/jobs.csv'), 'manual')


class StatusMergeTests(unittest.TestCase):
    def test_same_rows_take_further_progress(self):
        text = '# M\n<<<<<<< HEAD\n- 🟡 가 — 왜: 끝 대기\n- ⬜ 나\n=======\n- ⬜ 가\n- ✅ 나\n>>>>>>> other\n끝\n'
        self.assertEqual(merge.merge_status_text(text), '# M\n- 🟡 가 — 왜: 끝 대기\n- ✅ 나\n끝\n')

    def test_different_row_counts_keep_both(self):
        text = '<<<<<<< HEAD\n- ⬜ 가\n=======\n- ⬜ 가\n- ⬜ 다\n>>>>>>> other\n'
        self.assertEqual(merge.merge_status_text(text), '- ⬜ 가\n- ⬜ 다\n')


class RunTests(unittest.TestCase):
    def git(self, *a):
        subprocess.run(['git', '-C', self.repo, *a], check=True, capture_output=True)

    def write(self, path, text):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        open(full, 'w', encoding='utf-8', newline='').write(text)

    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.email', 't@t')
        self.git('config', 'user.name', 't')
        self.write('docs/milestones/M1.md', '- ⬜ 가\n')
        self.write('A.prefab', 'x: 0\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')
        self.git('checkout', '-qb', 'other')
        self.write('docs/milestones/M1.md', '- ✅ 가\n')
        self.write('A.prefab', 'x: 2\n')
        self.git('commit', '-qam', 'other')
        self.git('checkout', '-q', 'main')
        self.write('docs/milestones/M1.md', '- 🟡 가\n')
        self.write('A.prefab', 'x: 1\n')
        self.git('commit', '-qam', 'main')

    def test_preview_lists_conflicts_without_touching_tree(self):
        import io, contextlib
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            merge.preview(self.repo, ['other'])
        self.assertIn('[충돌 2] other', out.getvalue())
        self.assertIn('generated', out.getvalue())
        self.assertEqual(open(os.path.join(self.repo, 'A.prefab'), encoding='utf-8').read(), 'x: 1\n')

    def test_run_auto_resolves_status_and_generated(self):
        merge.run(self.repo, ['other'])
        self.assertEqual(open(os.path.join(self.repo, 'docs/milestones/M1.md'), encoding='utf-8').read(), '- ✅ 가\n')
        self.assertEqual(open(os.path.join(self.repo, 'A.prefab'), encoding='utf-8').read(), 'x: 1\n')


if __name__ == '__main__':
    unittest.main()
