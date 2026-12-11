"""이 저장소는 공개다. 개인 정보·비밀키가 든 파일은 올리지 않는다."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {
    "개인 이메일": re.compile(r"[\w.+-]+@(?:naver|gmail|daum|hanmail|kakao)\.\w+"),
    "내 컴퓨터 사용자 폴더": re.compile(r"[A-Za-z]:[\\/]Users[\\/](?!<)\w+"),
    "비밀키": re.compile(r"ghp_\w{20}|sk-[\w-]{20}|AIza[\w-]{30}|BEGIN [A-Z ]*PRIVATE KEY"),
}


class PublicSafeTests(unittest.TestCase):
    def test_no_private_information(self):
        names = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT
        ).decode("utf-8").split("\0")
        for name in filter(None, names):
            text = (ROOT / name).read_text(encoding="utf-8", errors="ignore") if (ROOT / name).is_file() else ""
            for label, pattern in FORBIDDEN.items():
                self.assertIsNone(pattern.search(text), f"{name}: {label}")


if __name__ == "__main__":
    unittest.main()
