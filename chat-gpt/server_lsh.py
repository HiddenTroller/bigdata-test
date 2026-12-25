"""본페로니 + MinHash · LSH 유사 화재 사례 결합 버전 단독 실행기.

원본(server.py + index.html)을 그대로 유지한 채, 실행 시 index_lsh.html 화면으로 바로 열어준다.
"""

from __future__ import annotations

import threading

import server
from scripts import similar_fire_lsh


def main() -> None:
    from scripts.dataset import dataset
    try:
        dataset()
    except (OSError, ValueError) as exc:
        print("사례 원본 확인 실패", exc)
        return server.main(default_path="/index_lsh.html")
    # 백그라운드에서 6개년 화재 LSH 인덱스를 미리 워밍업
    def warm():
        try:
            similar_fire_lsh.get_lsh_index()
        except (OSError, ValueError, KeyError) as exc:
            print("사례 색인 준비 실패", exc)
    threading.Thread(target=warm, daemon=True).start()
    server.main(default_path="/index_lsh.html")


if __name__ == "__main__":
    main()
