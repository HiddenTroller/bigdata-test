"""본페로니 + MinHash · LSH 유사 화재 사례 결합 버전 단독 실행기.

원본(server.py + index.html)을 그대로 유지한 채, 실행 시 index_lsh.html 화면으로 바로 열어준다.
"""

from __future__ import annotations

import sys
import threading
import time
import webbrowser

import server
from scripts import similar_fire_lsh


def main() -> None:
    # 백그라운드에서 6개년 화재 LSH 인덱스를 미리 워밍업
    threading.Thread(target=similar_fire_lsh.get_lsh_index, daemon=True).start()
    server.main(default_path="/index_lsh.html")


if __name__ == "__main__":
    main()
