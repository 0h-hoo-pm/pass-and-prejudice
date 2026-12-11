import json
import os
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler

# compare.py 경로: 같은 프로젝트 루트의 compare.py
COMPARE_SCRIPT = os.path.join(os.path.dirname(__file__), "compare.py")


def run_compare(payload: dict) -> dict:
    """compare.py 원본을 subprocess로 실행하고 결과를 반환한다."""
    compare_exists = os.path.isfile(COMPARE_SCRIPT)

    if not compare_exists:
        return {
            "error": f"compare.py 없음: {COMPARE_SCRIPT}",
        }

    # 입력 JSON을 임시 파일로 작성
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as tf:
        json.dump(payload, tf, ensure_ascii=False)
        input_path = tf.name

    try:
        env = os.environ.copy()
        for key in list(env.keys()):
            if "SOLAR" in key.upper() or "OPENAI" in key.upper():
                del env[key]

        proc = subprocess.run(
            [sys.executable, COMPARE_SCRIPT],
            stdin=open(input_path, "r"),
            capture_output=True,
            text=True,
            timeout=10,
            env=env,
        )

        stdout = proc.stdout
        stderr = proc.stderr

        if proc.returncode != 0:
            return {
                "error": f"compare.py 종료코드 {proc.returncode}",
                "stdout": stdout,
                "stderr": stderr,
            }

        if not stdout.strip():
            return {
                "error": "compare.py 빈 출력",
                "stdout": stdout,
                "stderr": stderr,
            }

        try:
            result = json.loads(stdout)
        except json.JSONDecodeError:
            return {
                "error": "compare.py 출력 파싱 실패",
                "stdout": stdout[:500],
                "stderr": stderr[:500],
            }

        return result

    except subprocess.TimeoutExpired:
        return {
            "error": "compare.py 시간 초과 (10초)",
        }
    finally:
        try:
            os.unlink(input_path)
        except OSError:
            pass


class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length else b"{}"

        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            self._send_json({"error": "JSON 파싱 실패"}, 400)
            return

        if not payload.get("code"):
            self._send_json({"error": "code 필드 필요"}, 400)
            return
        if not payload.get("function_name"):
            self._send_json({"error": "function_name 필드 필요"}, 400)
            return
        if not payload.get("cases"):
            self._send_json({"error": "cases 필드 필요"}, 400)
            return

        try:
            result = run_compare(payload)
            self._send_json(result, 200)
        except Exception as e:
            self._send_json({
                "error": f"handler 오류: {type(e).__name__}: {e}",
            }, 500)

    def _send_json(self, data, status=200):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
