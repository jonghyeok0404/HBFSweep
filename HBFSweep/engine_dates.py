"""FlashLab이 엔진 커밋을 올린 날짜 (0.8.19). 화면과 내보내기에서 엔진 버전 옆에 붙인다.

새 엔진을 추가할 때 여기에 한 줄을 넣는다: git show -s --format=%cs <커밋> (FlashLab 커밋에 적힌 시간대의 날짜).
버전 값 자체는 바꾸지 않는다: 이어서 하기와 구동 시간 기록이 그 값을 비교한다.
공식판과 연구판이 같은 파일을 쓴다.
"""
DATES = {"2f76b46": "2026-12-02", "1d0d196": "2026-12-22",      # FlashLabAE/HBFSim
         "7d5d7a4": "2026-10-31"}                               # FlashLabAE/ServeLoop


def date(version):
    """커밋(짧은 것, 긴 것, 수정판 "7d5d7a4-mod1") → 날짜, 모르면 None. 수정판은 바탕이 된 원본의 날짜."""
    return DATES.get(str(version or "")[:7])


def dated(version):
    """화면과 설명에 쓰는 글자: "1d0d196 (2026-12-22)". 수정판은 "(원본 2026-10-31)"."""
    if not version:
        return "모름"
    d = date(version)
    return f"{version} ({'원본 ' if '-' in str(version) else ''}{d})" if d else f"{version} (날짜 모름)"
