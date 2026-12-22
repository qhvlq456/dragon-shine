"""브랜치 병합 충돌 도구(dragon-shine-merge 스킬).

  merge.py preview <브랜치...>   지금 분기에 차례로 합치면 어디서 충돌하는지 미리 본다(작업 트리를 건드리지 않음)
  merge.py run <브랜치...>       차례로 병합한다. 생성물·엑셀·상태 문서는 규칙대로 자동으로 풀고, 코드는 멈춘다
  merge.py md <파일...>          상태 문서의 충돌 표시를 진행이 앞선 줄로 푼다
  merge.py xlsx <파일>           병합 중인 엑셀을 시트 단위 3방향으로 합친다(openpyxl 필요)

브랜치 이름은 origin/ 없이 써도 되고(origin/<이름>을 먼저 찾음), 저장소는 --repo(기본 현재 폴더).
"""
import argparse, fnmatch, io, re, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gitcmd  # noqa: E402

GENERATED = ['*.unity', '*.prefab', '*.asset', '*.controller', '*.anim', '*.meta', '*.mat', '*.spriteatlas*']
STATUS_MD = ['docs/milestones/*.md', 'docs/status/*.md', 'docs/USER_REVIEW.md', 'HANDOFF.md', 'docs/ROADMAP.md']
CONFLICT = re.compile(r'<<<<<<< [^\n]*\n(.*?)(?:\|\|\|\|\|\|\| [^\n]*\n.*?)?=======\n(.*?)>>>>>>> [^\n]*\n', re.S)


def kind(path):
    """파일 종류 = 푸는 규칙. generated(우리 쪽 + 빌더로 다시 만들기) · xlsx(시트 병합) · status(진행 앞선 줄) · manual(사람·AI가 의도를 읽고 품)."""
    if any(fnmatch.fnmatch(path, g) for g in GENERATED):
        return 'generated'
    if path.endswith('.xlsx'):
        return 'xlsx'
    if any(fnmatch.fnmatch(path, g) for g in STATUS_MD):
        return 'status'
    return 'manual'


def rank(line):
    head = line.lstrip()[:4]
    state = 3 if '✅' in head else 2 if '🟡' in head else 1 if '⬜' in head else 0
    return state, len(line)


def merge_lines(ours, theirs):
    """같은 자리 줄끼리는 진행이 앞선 쪽(✅>🟡>⬜, 같으면 긴 쪽), 줄 수가 다르면 우리 쪽 뒤에 없는 줄을 붙인다."""
    if len(ours) == len(theirs):
        return [max(a, b, key=rank) for a, b in zip(ours, theirs)]
    out = list(ours)
    out.extend(line for line in theirs if line not in out)
    return out


def merge_status_text(text):
    return CONFLICT.sub(lambda m: ''.join(merge_lines(m.group(1).splitlines(True), m.group(2).splitlines(True))), text)


def git(repo, *args, data=None, check=True):
    """바이트 그대로 주고받는다(엑셀·LFS). check면 실패할 때 CalledProcessError."""
    done = gitcmd.git(None, '-C', str(repo), *args, stdin=data, binary=True)
    if check and done.returncode != 0:
        raise subprocess.CalledProcessError(done.returncode, done.args, done.stdout, done.stderr)
    return done


def ref(repo, name):
    for cand in (f'origin/{name}', name):
        if git(repo, 'rev-parse', '--verify', '-q', cand, check=False).returncode == 0:
            return cand
    sys.exit(f'브랜치 없음: {name}')


def stage_bytes(repo, path, stage):
    raw = git(repo, 'show', f':{stage}:{path}', check=False).stdout
    if raw.startswith(b'version https://git-lfs'):
        raw = git(repo, 'lfs', 'smudge', data=raw).stdout
    return raw


def merge_xlsx(repo, path):
    """시트 단위 3방향 병합. 한쪽만 고친 시트는 그쪽을 쓰고, 같은 시트를 양쪽이 다르게 고쳤으면 그 시트 이름을 돌려준다."""
    import openpyxl
    books = [openpyxl.load_workbook(io.BytesIO(stage_bytes(repo, path, s))) if stage_bytes(repo, path, s) else None for s in (1, 2, 3)]
    base, ours, theirs = books
    rows = lambda wb, n: [list(r) for r in wb[n].iter_rows(values_only=True)] if wb and n in wb.sheetnames else None
    clash = []
    for name in theirs.sheetnames:
        b, o, t = rows(base, name), rows(ours, name), rows(theirs, name)
        if t == b or t == o:
            continue
        if o != b:
            clash.append(name)
            continue
        ws = ours[name] if name in ours.sheetnames else ours.create_sheet(name)
        ws.delete_rows(1, ws.max_row)
        for r in theirs[name].iter_rows(values_only=True):
            ws.append(list(r))
    if not clash:
        ours.save(f'{repo}/{path}')
    return clash


def conflicted(repo):
    return [p for p in git(repo, 'diff', '--name-only', '--diff-filter=U').stdout.decode('utf-8').splitlines() if p]


def resolve(repo):
    """자동으로 풀 수 있는 것을 풀고, 남은 파일 목록(종류 포함)을 돌려준다."""
    left = []
    for path in conflicted(repo):
        k = kind(path)
        if k == 'generated':
            git(repo, 'checkout', '--ours', '--', path)
        elif k == 'status':
            full = f'{repo}/{path}'
            text = open(full, encoding='utf-8').read()
            open(full, 'w', encoding='utf-8', newline='').write(merge_status_text(text))
        elif k == 'xlsx':
            clash = merge_xlsx(repo, path)
            if clash:
                left.append(f'{path} (양쪽이 고친 시트: {", ".join(clash)})')
                continue
        else:
            left.append(path)
            continue
        git(repo, 'add', '--', path)
    return left


def preview(repo, branches):
    """임시 워크트리(HEAD에서 떼어 냄)에서 차례로 합쳐 본다. 충돌한 브랜치는 되돌리고 다음으로 간다. git 2.38 미만에서도 돈다."""
    import shutil
    tmp = tempfile.mkdtemp(prefix='merge-preview-')
    git(repo, 'worktree', 'add', '-q', '--detach', tmp, 'HEAD')
    try:
        git(tmp, 'config', 'merge.unityyamlmerge.driver', 'false')
        for b in branches:
            r = ref(repo, b)
            if git(tmp, 'merge-base', '--is-ancestor', r, 'HEAD', check=False).returncode == 0:
                print(f'[이미 있음] {b}')
                continue
            env_ok = git(tmp, '-c', 'user.name=preview', '-c', 'user.email=preview@local', 'merge', '--no-edit', '-q', r, check=False).returncode == 0
            if env_ok:
                print(f'[깨끗] {b}')
                continue
            files = conflicted(tmp)
            print(f'[충돌 {len(files)}] {b}')
            for f in files:
                print(f'   {kind(f):9} {f}')
            git(tmp, 'merge', '--abort', check=False)
    finally:
        git(repo, 'worktree', 'remove', '--force', tmp, check=False)
        shutil.rmtree(tmp, ignore_errors=True)


def run(repo, branches):
    for b in branches:
        r = ref(repo, b)
        if git(repo, 'merge-base', '--is-ancestor', r, 'HEAD', check=False).returncode == 0:
            print(f'[이미 있음] {b}')
            continue
        if git(repo, 'merge', '--no-edit', '-q', r, check=False).returncode == 0:
            print(f'[병합] {b}')
            continue
        left = resolve(repo)
        if left:
            print(f'[멈춤] {b} — 의도를 읽고 풀 파일:')
            for f in left:
                print(f'   {f}')
            print('푼 뒤 git add → git commit --no-edit → 같은 명령을 다시 실행(이미 합친 것은 건너뜀)')
            sys.exit(1)
        git(repo, 'commit', '--no-edit', '-q')
        print(f'[병합·자동 해결] {b}')
    print('다음: 생성물(씬·프리팹)은 빌더로 다시 만들고, 컴파일 → 지운 이름 검색 → 테스트(스킬 4장)')


def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--repo', default='.')
    ap.add_argument('cmd', choices=['preview', 'run', 'md', 'xlsx'])
    ap.add_argument('args', nargs='+')
    a = ap.parse_args()
    if a.cmd == 'preview':
        preview(a.repo, a.args)
    elif a.cmd == 'run':
        run(a.repo, a.args)
    elif a.cmd == 'md':
        for p in a.args:
            text = open(p, encoding='utf-8').read()
            open(p, 'w', encoding='utf-8', newline='').write(merge_status_text(text))
    else:
        clash = merge_xlsx(a.repo, a.args[0])
        print('양쪽이 고친 시트: ' + ', '.join(clash) if clash else '시트 병합 끝')
        sys.exit(1 if clash else 0)


if __name__ == '__main__':
    main()
