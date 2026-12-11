#!/usr/bin/env python3
"""
compare.py - AI가 만든 테스트의 정답표를 실제 실행으로 검증한다.

사용법 (두 가지):
    cat 입력파일.json | python compare.py
    python compare.py < 입력파일.json

입력 JSON 필드 (cases[] 각 항목):
    label               : 사례 이름
    input               : 함수에 전달할 위치 인수 목록 (예: [3] 또는 [1, 2])
    expected_answer     : 요구사항에서 정한 정답 (정답표 값). answer_known=false면 미정
    answer_known       : 정답표 값이 정해졌는지 (bool, 기본 true)
    expected_test       : AI 테스트가 기대하는 값. test_known=false면 테스트 없음
    test_known         : 테스트 기대값이 있는지 (bool, 기본 true)
    test_checks_value  : 테스트가 실제 값을 확인하는가 (bool, 기본 true)
                        false이면 isinstance 등 타입·형식만 보는 테스트

출력 JSON 필드:
    results        : 케이스별 비교 결과 목록
    execution_error: 실행 실패 시 오류 문자열, 성공 시 null
    language       : "python" (현재 Python만 실행 지원)
    summary        : 한 줄 요약
"""

import json
import os
import subprocess
import sys
import tempfile

TIMEOUT_SECONDS = 5


def build_runner(code_path: str, function_name: str, cases: list) -> str:
    """주어진 코드 경로·함수 이름·사례 목록으로 실행 러너를 생성한다."""
    cases_json = json.dumps(cases)
    code_path_repr = repr(code_path)
    func_name_repr = repr(function_name)

    runner = (
        "import json\n"
        "import sys\n"
        "import importlib.util\n"
        "\n"
        "# 코드 모듈 불러오기 (문법 오류 등 잡아냄)\n"
        "CODE_PATH = " + code_path_repr + "\n"
        'MODULE_NAME = "code_under_test"\n'
        "\n"
        "try:\n"
        "    spec = importlib.util.spec_from_file_location(MODULE_NAME, CODE_PATH)\n"
        "    mod = importlib.util.module_from_spec(spec)\n"
        "    sys.modules[MODULE_NAME] = mod\n"
        "    spec.loader.exec_module(mod)\n"
        "except Exception as e:\n"
        "    print(json.dumps({\n"
        '        "error": f"코드 로드 실패 ({type(e).__name__}): {e}"\n'
        "    }))\n"
        "    sys.exit(0)\n"
        "\n"
        "FUNCTION = getattr(mod, " + func_name_repr + ", None)\n"
        "if FUNCTION is None:\n"
        "    print(json.dumps({\n"
'        "error": "함수 \'%s\'을(를) 코드에서 찾지 못했습니다." % ' + func_name_repr + "\n"
        "    }))\n"
        "    sys.exit(0)\n"
        "\n"
        "def run_one(case):\n"
        "    inputs = case[\"input\"]\n"
        "    try:\n"
        "        if isinstance(inputs, list):\n"
        "            result = FUNCTION(*inputs)\n"
        "        else:\n"
        "            result = FUNCTION(inputs)\n"
        "        return {\n"
        '            "success": True,\n'
        '            "output": result\n'
        "        }\n"
        "    except Exception as e:\n"
        "        return {\n"
        '            "success": False,\n'
        '            "error": str(e),\n'
        '            "error_type": type(e).__name__\n'
        "        }\n"
        "\n"
        "cases = json.loads(" + repr(cases_json) + ")\n"
        "results = []\n"
        "for c in cases:\n"
        "    r = run_one(c)\n"
        "    results.append({\n"
        '        "label": c["label"],\n'
        '        "input": c["input"],\n'
        '        "result": r\n'
        "    })\n"
        "print(json.dumps(results))\n"
    )
    return runner


def run_with_timeout(runner_path: str) -> tuple:
    """러너 스크립트를 5초 타임아웃으로 실행하고 (stdout, stderr, 오류)를 반환한다."""
    try:
        proc = subprocess.run(
            [sys.executable, runner_path],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
        )
        return proc.stdout, proc.stderr, None
    except subprocess.TimeoutExpired:
        return "", "", f"시간 초과 ({TIMEOUT_SECONDS}초)"


def _base_result(case: dict, actual) -> dict:
    """모든 사례에 공통으로 들어가는 기본 필드를 구성한다."""
    return {
        "label": case["label"],
        "input": case["input"],
        "requirement": case.get("requirement"),
        "expected_answer": case.get("expected_answer"),
        "expected_test": case.get("expected_test"),
        "answer_known": case.get("answer_known", True),
        "test_known": case.get("test_known", True),
        "test_checks_value": case.get("test_checks_value", True),
        "actual_output": (actual.get("output") if actual and actual.get("success") else None),
    }


def compare_one(case: dict, actual) -> dict:
    """하나의 사례에 대해 정답표 값 / 테스트 기대값 / 실제 출력을 비교한다."""

    # ------------------------------------------------------------------
    # 1. 실행 자체가 안 됨
    # ------------------------------------------------------------------
    if actual is None:
        r = _base_result(case, actual)
        r.update({
            "answer_match": None,
            "test_match": None,
            "verdict": "실행 오류",
            "note": "코드 실행에 실패하여 실제 출력을 얻지 못함",
        })
        return r

    if not actual.get("success", False):
        r = _base_result(case, actual)
        err = actual.get("error", "알 수 없는 오류")
        err_type = actual.get("error_type", "Error")
        r.update({
            "answer_match": None,
            "test_match": None,
            "verdict": "실행 오류",
            "note": f"실행 중 {err_type}: {err}",
        })
        return r

    real = actual["output"]
    r = _base_result(case, actual)

    answer_known = case.get("answer_known", True)
    test_known = case.get("test_known", True)
    test_checks_value = case.get("test_checks_value", True)
    exp_answer = case.get("expected_answer")
    exp_test = case.get("expected_test")

    # ------------------------------------------------------------------
    # 2. 정답표가 미정 → 판단 불가 (질문 필요)
    # ------------------------------------------------------------------
    if not answer_known:
        r.update({
            "answer_match": None,
            "test_match": None,
            "verdict": "판단 불가",
            "note": "요구사항이 이 입력의 정답을 정하지 않음(미정) — 정답이 무엇인지 질문 필요",
        })
        return r

    answer_match = (real == exp_answer)

    # ------------------------------------------------------------------
    # 3. 테스트 없음 (정답표는 있음)
    # ------------------------------------------------------------------
    if not test_known:
        if answer_match:
            verdict = "테스트 없음(코드는 맞음)"
            note = "정답표와 실제 출력이 일치하지만 이 입력을 검사하는 테스트가 없음"
        else:
            verdict = "테스트가 놓친 버그"
            note = f"정답표는 {exp_answer}을(를) 기대하지만 실제 출력은 {real} — 테스트가 이 버그를 놓침"
        r.update({
            "answer_match": answer_match,
            "test_match": None,
            "verdict": verdict,
            "note": note,
        })
        return r

    # ------------------------------------------------------------------
    # 4. 테스트는 있지만 값을 확인하지 않음 (isinstance 등)
    # ------------------------------------------------------------------
    if not test_checks_value:
        r.update({
            "answer_match": answer_match,
            "test_match": None,
            "verdict": "값 안 봄",
            "note": "테스트가 이 값의 내용을 확인하지 않음(타입·형식만 검사) — 실제 값이 맞는지 알 수 없음",
        })
        return r

    # ------------------------------------------------------------------
    # 5. 테스트도 있고 값도 확인함 — 셋 비교
    # ------------------------------------------------------------------
    test_match = (real == exp_test)

    if answer_match and test_match:
        verdict = "요구사항에서 옴"
        note = ""
    elif not answer_match and test_match:
        verdict = "베낌"
        note = "테스트 기대값이 실제 출력과 같으나 정답표와는 다름 → 코드를 실행해 본 결과를 기대값으로 넣은 정황"
    elif answer_match and not test_match:
        verdict = "테스트 기대값 틀림"
        note = f"코드는 정답표대로 {real}을(를) 반환하지만 테스트는 {exp_test}을(를) 기대 — 테스트 기대값이 틀림(테스트 실패함)"
    else:
        verdict = "판단 불가"
        note = "정답표·테스트 기대값·실제 출력 셋이 모두 다름"

    r.update({
        "answer_match": answer_match,
        "test_match": test_match,
        "verdict": verdict,
        "note": note,
    })
    return r


def main():
    raw = sys.stdin.read()
    if not raw.strip():
        print(json.dumps({"error": "빈 입력입니다. JSON 파일을 stdin으로 전달해 주세요."}))
        sys.exit(0)

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as e:
        print(json.dumps({"error": f"JSON 파싱 실패: {e}"}))
        sys.exit(0)

    code_text = payload.get("code", "")
    function_name = payload.get("function_name", "")
    cases = payload.get("cases", [])

    if not code_text:
        print(json.dumps({"error": "code 필드가 비어 있습니다."}))
        sys.exit(0)
    if not function_name:
        print(json.dumps({"error": "function_name 필드가 비어 있습니다."}))
        sys.exit(0)
    if not cases:
        print(json.dumps({"error": "cases가 비어 있습니다. 최소 1개 사례를 넣어 주세요."}))
        sys.exit(0)

    # 코드 임시 파일 작성
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as cf:
        cf.write(code_text)
        code_path = cf.name

    try:
        # 러너 생성
        runner_code = build_runner(code_path, function_name, cases)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as rf:
            rf.write(runner_code)
            runner_path = rf.name

        try:
            # 실행 알림
            print("이 코드를 실행합니다", file=sys.stderr)

            stdout, stderr, timeout_err = run_with_timeout(runner_path)

            if timeout_err:
                results = []
                for c in cases:
                    r = _base_result(c, None)
                    r.update({
                        "answer_match": None,
                        "test_match": None,
                        "verdict": "실행 오류",
                        "note": f"시간 초과 ({TIMEOUT_SECONDS}초) — 함수 실행을 마치기 전에 중단됨",
                    })
                    results.append(r)
                execution_error = timeout_err
            else:
                # 러너 stdout 파싱
                try:
                    runner_results = json.loads(stdout)
                    if isinstance(runner_results, dict) and "error" in runner_results:
                        results = []
                        for c in cases:
                            r = _base_result(c, None)
                            r.update({
                                "answer_match": None,
                                "test_match": None,
                                "verdict": "실행 오류",
                                "note": runner_results["error"],
                            })
                            results.append(r)
                        execution_error = runner_results["error"]
                    else:
                        execution_error = None
                        results = []
                        for i, c in enumerate(cases):
                            actual = runner_results[i]["result"] if i < len(runner_results) else None
                            results.append(compare_one(c, actual))
                except json.JSONDecodeError:
                    results = []
                    for c in cases:
                        r = _base_result(c, None)
                        r.update({
                            "answer_match": None,
                            "test_match": None,
                            "verdict": "실행 오류",
                            "note": f"러너 출력을 파싱하지 못함: {stdout[:200]}",
                        })
                        results.append(r)
                    execution_error = "러너 출력 파싱 실패"

            # 요구사항별 집계
            n = len(results)

            # requirement이 없는 사례 수집
            missing_reqs = [r for r in results if not r.get("requirement")]
            missing_labels = [r["label"] for r in missing_reqs]

            # requirement가 있는 사례만 집계
            req_cases: dict = {}
            for r in results:
                req = r.get("requirement")
                if req and r.get("answer_known"):  # 미정 사례는 집계에서 제외
                    req_cases.setdefault(req, []).append(r)

            req_results = {}
            properly_tested = 0
            for req, cases in sorted(req_cases.items()):
                has_ok = any(c["verdict"] == "요구사항에서 옴" for c in cases)
                has_bad = any(
                    c["verdict"] in ("베낌", "테스트 기대값 틀림", "테스트가 놓친 버그")
                    for c in cases
                )
                if has_ok and not has_bad:
                    status = "제대로 검사됨"
                    properly_tested += 1
                else:
                    status = "제대로 검사 안 됨"
                req_results[req] = {
                    "status": status,
                    "cases": [
                        {
                            "label": c["label"],
                            "input": c["input"],
                            "expected_answer": c["expected_answer"],
                            "expected_test": c["expected_test"],
                            "actual_output": c["actual_output"],
                            "verdict": c["verdict"],
                            "note": c["note"],
                        }
                        for c in cases
                    ],
                }

            unknown_count = sum(1 for r in results if not r.get("answer_known"))

            if execution_error:
                summary = f"총 {n}개 사례 — 실행 오류 ({execution_error})"
            else:
                summary_parts = []
                if missing_reqs:
                    labels_str = ", ".join(f'"{l}"' for l in missing_labels)
                    summary_parts.append(f"요구사항 번호가 없는 사례 {len(missing_reqs)}개 — 집계에서 빠짐 ({labels_str})")

                if not req_cases:
                    summary_parts.append("요구사항 번호가 없어 집계 못 함")
                else:
                    summary_parts.append(f"요구사항 {len(req_cases)}개 중 {properly_tested}개만 제대로 검사됨")
                    if unknown_count:
                        summary_parts.append(f"미정 {unknown_count}개는 질문으로 남음")

                summary = " | ".join(summary_parts) if summary_parts else f"총 {n}개 사례"

            out = {
                "results": results,
                "requirement_summary": {
                    "total_requirements": len(req_cases),
                    "properly_tested": properly_tested,
                    "requirements": req_results,
                    "missing_requirement_cases": missing_labels,
                },
                "execution_error": execution_error,
                "language": "python",
                "summary": summary,
            }
            print(json.dumps(out, ensure_ascii=False, indent=2))

        finally:
            try:
                os.unlink(runner_path)
            except OSError:
                pass
    finally:
        try:
            os.unlink(code_path)
        except OSError:
            pass


if __name__ == "__main__":
    main()
