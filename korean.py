# korean.py
# "레이드"/"학원팟"처럼 사용자가 패널마다 다른 단어를 쓸 수 있게 되면서, 그 단어 뒤에
# 붙는 조사(을/를, 이/가, 이라/라, 이에요/예요 등)도 받침 유무에 따라 자동으로 골라줘야
# 문장이 어색해지지 않습니다. 여기 있는 아주 작은 헬퍼가 그 역할을 합니다.

from __future__ import annotations

HANGUL_BASE = 0xAC00
HANGUL_LAST = 0xD7A3
HANGUL_JAMO_COUNT = 28  # 받침 종류 수 (받침 없음 포함)


def has_batchim(word: str) -> bool:
    """word의 마지막 글자에 받침이 있는지 여부. 한글이 아니면(영문/숫자 등) 받침 없음으로 취급합니다."""
    if not word:
        return False
    code = ord(word[-1])
    if HANGUL_BASE <= code <= HANGUL_LAST:
        return (code - HANGUL_BASE) % HANGUL_JAMO_COUNT != 0
    return False


def josa(word: str, with_batchim: str, without_batchim: str) -> str:
    """word 뒤에 붙일 조사를 받침 유무에 맞게 골라줍니다.
    예: josa("레이드", "이라", "라") -> "라" / josa("학원팟", "이라", "라") -> "이라"
    """
    return with_batchim if has_batchim(word) else without_batchim
