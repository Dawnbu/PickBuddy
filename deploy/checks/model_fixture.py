"""Loopback-only OpenAI protocol fixture. Test actions, never product data or real keys."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def response(data):
    role = data.get("role")
    if not role:
        if "历史" in data:
            return {"keep": list(range(len(data["历史"])))}
        return {}
    past = data["已执行"]
    if role == "Coordinator":
        if not data["调查轮数"]:
            if data["需求"].strip() == "帮我选一个" and not data["跳过澄清"]:
                return dict(action="ASK_USER", text="需要什么品类？")
            jobs = {"Review Search": "核对授权文章"}
            if not data["只查知识"]:
                jobs["Product Search"] = "核对到手价"
            return dict(action="DELEGATE", jobs=jobs)
        return dict(
            action="FINISH",
            text="测试证据 "
            + (
                " ".join(p["title"] for p in data["已核验资料"])
                if data["只查知识"]
                else "已核对"
            ),
            recommend=[p["id"] for p in data["已核价商品"]],
            refs=[s["id"] for s in data["已核验资料"]],
        )
    steps = {
        "Review Search": ["search_reviews", "get_review_detail"],
        "Product Search": ["search_products", "get_product_detail", "calculate_offers"],
    }[role]
    if len(past) < len(steps):
        return dict(action="CALL_TOOL", tool=steps[len(past)])
    return dict(action="FINISH", text="测试完成")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if msg["model"] != "test-fixture" or self.headers.get("Authorization"):
            self.send_error(400)
            return
        action = response(json.loads(msg["messages"][-1]["content"]))
        payload = dict(
            choices=[dict(message=dict(content=json.dumps(action)))],
            usage=dict(prompt_tokens=2, completion_tokens=3, total_tokens=5),
        )
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 18438), Handler).serve_forever()
