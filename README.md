# 통과와편견

AI가 만든 테스트가 요구사항을 제대로 검사했는지 판정합니다. 코드를 고치지 않고, 확인할 곳만 보여줍니다.

**참고:** 이 서비스는 **작은 파이썬 함수** 하나를 검사합니다.
명함 인식·영상처리 프로그램 전체를 검증하는 도구가 아닙니다.
AI가 "테스트 전부 통과"라고 한 뒤, 그 말이 맞는지 확인하고 싶을 때 씁니다.

## 배포 URL

- **Solar 연동 (index.html + api/analyze.py):** <https://pass-and-prejudice.vercel.app>
- **코드 실행 (execute/ — compare.py 원본):** <https://pass-and-prejudice-execute.vercel.app>

## 폴더 구조

```
pass-and-prejudice-web/
├── index.html          # 메인 화면 — Solar Pro 4 호출(step1, step2)
├── api/
│   └── analyze.py      # Solar Pro 4 호출 처리 (step1: 정답표, step2: 테스트 추출)
├── execute/            # 예선 compare.py 원본 그대로 실행
│   ├── api/
│   │   └── run_compare.py   # compare.py를 subprocess로 실행하고 결과 반환
│   └── compare.py      # AI가 만든 테스트 vs 요구사항 정답표 비교 (원본)
└── requirements/
    └── choices.json    # 카테고리·요구사항 선택지
```

## 환경변수

| 이름 | 설명 |
|------|------|
| `SOLAR_API_KEY` | Solar Pro 4 API 키 (Vercel 환경변수에 설정) |

## 문서

- [PRD](docs/PRD.md)
