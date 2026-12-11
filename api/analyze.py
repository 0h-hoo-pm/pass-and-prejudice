import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler

SOLAR_API_KEY = os.environ.get("SOLAR_API_KEY", "")
SOLAR_API_URL = os.environ.get("SOLAR_API_URL", "https://api.upstage.ai/v1/chat/completions")
SOLAR_MODEL = os.environ.get("SOLAR_MODEL", "solar-pro-4")


def _call_solar(messages, temperature=0.0):
    if not SOLAR_API_KEY:
        return {"error": "Solar API 키 없음"}
    url = SOLAR_API_URL
    payload = json.dumps({"model": SOLAR_MODEL, "messages": messages, "temperature": temperature}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Authorization": f"Bearer {SOLAR_API_KEY}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            preview = raw[:2000].decode("utf-8", errors="replace")
            try:
                result = json.loads(raw)
                if result.get("choices") and result["choices"][0].get("message", {}).get("content") is not None:
                    content = result["choices"][0]["message"]["content"]
                    if isinstance(content, str):
                        try:
                            result["parsed_content"] = json.loads(content)
                        except json.JSONDecodeError:
                            result["parsed_content_error"] = "content JSON 파싱 실패"
                    elif isinstance(content, dict):
                        result["parsed_content"] = content
                    else:
                        result["parsed_content_error"] = f"content 타입Unexpected: {type(content).__name__}"
                return result
            except json.JSONDecodeError:
                return {"error": "Solar 응답 JSON 아님", "details": preview, "status_code": resp.status}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        try:
            err_data = json.loads(body)
            return {"error": err_data.get("error", {}).get("message", str(e)), "status_code": e.code}
        except json.JSONDecodeError:
            return {"error": f"HTTP 오류 {e.code}", "details": body}
    except Exception as e:
        return {"error": f"호출 오류: {type(e).__name__}: {e}"}


def _build_step1_prompt(requirements):
    return [
        {"role": "system", "content": "당신은 요구사항 분석 전문가입니다. 요구사항만 보고 정답표(보통값·경계값)와 미정 질문을 JSON으로만 출력하세요. 코드·테스트는 보지 않습니다. 모르는 값은 추측하지 않습니다. 아래 출력 형식을 반드시 따르세요."},
        {"role": "user", "content": f"요구사항만 보고 아래 형식의 JSON을 출력하세요. 다른 설명 없이 JSON만 출력합니다.\n\n출력 형식:\n{{\n  \"정답표\": {{\n    \"보통값\": [{{\"입력\": <숫자>, \"득점\": \"<등급>\"}}],\n    \"경계값\": [{{\"입력\": <숫자>, \"득점\": \"<등급>\"}}]\n  }},\n  \"질문\": [\"<질문1>\", \"<질문2>\"]\n}}\n\n보통값에는 일반적인 입력(예: 95, 85, 75)에 대한 정답을, 경계값에는 경계 부근 입력(예: 90, 89.9, 80, 79.9)에 대한 정답을 넣습니다.\n\n요구사항:\n{requirements}\n\n위 형식에 맞춰 정답표와 질문을 JSON으로만 출력하세요."},
    ]


def _build_step2_prompt(code, tests, answer_table):
    return [
        {"role": "system", "content": "테스트 코드에서 함수명·입력·기대값·값 확인 여부만 추출하세요. 정답표는 바꾸지 않습니다. 못 읽으면 readable=false로 표시하세요."},
        {"role": "user", "content": f"""코드:
{code}

테스트:
{tests}

정답표:
{json.dumps(answer_table, ensure_ascii=False)}

위 코드에서 정보를 추출해 아래 형식의 JSON으로만 출력하세요. 다른 설명 없이 JSON만 출력합니다.

출력 형식:
{{
  "function_name": "<함수명>",
  "cases": [
    {{
      "label": "<테스트 문장>",
      "input": [<입력값1>, <입력값2>, ...],
      "expected_test": "<기대값>",
      "test_checks_value": true,
      "readable": true
    }}
  ]
}}

input은 항상 목록입니다. 코드·테스트를 못 읽었으면 readable false를 각 사례에 넣으세요. 정답표의 req_id나 내용은 출력하지 마세요."""},
    ]


def _validate_step1_result(data):
    if "error" in data:
        return data
    parsed = data.get("parsed_content", {})
    if not parsed:
        for row in data.get("answer_table", []):
            if "req_id" not in row:
                row["req_id"] = row.get("sentence", "")[:10]
        return {"answer_table": data.get("answer_table", []), "questions": data.get("questions", []), "question_count_reason": data.get("question_count_reason", ""), "parse_note": "parsed_content 없음"}
    answer_table = []
    req_counter = 1
    for v in parsed.get("정답표", {}).get("보통값", []):
        answer_table.append({"req_id": f"R{req_counter}", "normal_input": v.get("입력"), "normal_answer": v.get("득점"), "boundary_input": None, "boundary_answer": None, "source": "보통값"})
        req_counter += 1
    for v in parsed.get("정답표", {}).get("경계값", []):
        answer_table.append({"req_id": f"R{req_counter}", "normal_input": None, "normal_answer": None, "boundary_input": v.get("입력"), "boundary_answer": v.get("득점"), "source": "경계값"})
        req_counter += 1
    questions = parsed.get("질문", [])
    return {"answer_table": answer_table, "questions": questions, "question_count_reason": "미정 질문 " + str(len(questions)) + "개" if questions else "미정 질문 없음"}


def _validate_step2_result(data, answer_table):
    if "error" in data:
        return data
    parsed = data.get("parsed_content", {})
    if not parsed:
        return {"error": "Solar ② 응답 파싱 실패"}
    function_name = parsed.get("function_name", "f")
    cases = parsed.get("cases", [])
    unreadable = data.get("unreadable_tests", [])

    # 정답표 rows를 cases로 변환 (input은 항상 목록)
    answer_cases = []
    for row in answer_table:
        inp = row.get("normal_input")
        if inp is not None:
            answer_cases.append({
                "label": f"정답표 보통값 ({row.get('req_id', 'R?')})",
                "input": [inp],
                "expected_answer": row.get("normal_answer"),
                "answer_known": row.get("source") != "미정",
                "expected_test": None,
                "test_known": False,
                "test_checks_value": True,
                "req_id": row.get("req_id"),
            })
        inp = row.get("boundary_input")
        if inp is not None:
            answer_cases.append({
                "label": f"정답표 경계값 ({row.get('req_id', 'R?')})",
                "input": [inp],
                "expected_answer": row.get("boundary_answer"),
                "answer_known": row.get("source") != "미정",
                "expected_test": None,
                "test_known": False,
                "test_checks_value": True,
                "req_id": row.get("req_id"),
            })

    # 테스트 cases 중 readable=true인 것만
    test_cases = [c for c in cases if c.get("readable", True)]

    # 입력값이 같은 것(숫자 비교) 찾기 위한 인덱스
    def input_value(c):
        inp = c.get("input")
        if isinstance(inp, list) and len(inp) == 1:
            return inp[0]
        if isinstance(inp, (int, float)):
            return inp
        return None

    # 정답표 cases에 테스트 정보를 병합
    for tc in test_cases:
        tv = input_value(tc)
        if tv is None:
            continue
        for ac in answer_cases:
            av = input_value(ac)
            if av is not None and isinstance(av, (int, float)) and isinstance(tv, (int, float)):
                try:
                    if float(av) == float(tv):
                        ac["expected_test"] = tc.get("expected_test")
                        ac["test_known"] = tc.get("test_known", True)
                        ac["test_checks_value"] = tc.get("test_checks_value", True)
                        ac["label"] = tc.get("label", ac["label"])
                        break
                except (ValueError, TypeError):
                    pass

    # 정답표에 없는 입력의 테스트는 따로 추가 (answer_known=false)
    answer_inputs = set()
    for ac in answer_cases:
        v = input_value(ac)
        if v is not None:
            try:
                answer_inputs.add(float(v))
            except (ValueError, TypeError):
                pass

    for tc in test_cases:
        tv = input_value(tc)
        if tv is None:
            continue
        try:
            if float(tv) not in answer_inputs:
                # 정답표에 없는 입력 → answer_known=false로 별도 추가
                answer_cases.append({
                    "label": tc.get("label", "테스트"),
                    "input": tc.get("input", []) if isinstance(tc.get("input"), list) else [tc.get("input")] if tc.get("input") is not None else [],
                    "expected_answer": None,
                    "answer_known": False,
                    "expected_test": tc.get("expected_test"),
                    "test_known": tc.get("test_known", True),
                    "test_checks_value": tc.get("test_checks_value", True),
                    "req_id": None,
                })
        except (ValueError, TypeError):
            pass

    return {
        "function_name": function_name,
        "cases": answer_cases,
        "unreadable_tests": unreadable,
    }


class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self._send_json({}, 200)

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length else b"{}"
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            self._send_json({"error": "JSON 본문을 보내 주세요"}, 400)
            return
        action = payload.get("action")
        if not action:
            self._send_json({"error": "action 필드 필요"}, 400)
            return
        if action == "step1":
            req = payload.get("requirements", "")
            if not req:
                self._send_json({"error": "requirements 필요"}, 400)
                return
            messages = _build_step1_prompt(req)
            result = _call_solar(messages)
            self._send_json(_validate_step1_result(result), 200)
        elif action == "step2":
            code = payload.get("code", "")
            tests = payload.get("tests", "")
            answer_table = payload.get("answer_table", [])
            if not code:
                self._send_json({"error": "code 필요"}, 400)
                return
            messages = _build_step2_prompt(code, tests, answer_table)
            result = _call_solar(messages)
            self._send_json(_validate_step2_result(result, answer_table), 200)
        else:
            self._send_json({"error": "알 수 없는 action"}, 400)

    def _send_json(self, data, status=200):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
