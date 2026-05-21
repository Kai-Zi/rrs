"""
性能看板后端服务
接收 Locust / 独立流程上报的实时数据，提供 REST API 给前端展示
"""

import time
import threading
from collections import defaultdict, deque
from flask import Flask, jsonify, request, render_template
from flask_cors import CORS

app = Flask(__name__, template_folder="templates", static_folder="static")
CORS(app)

MAX_RECORDS = 10000
MAX_TIMELINE = 1200

lock = threading.Lock()

store = {
    "flow_records": deque(maxlen=MAX_RECORDS),
    "step_stats": defaultdict(lambda: {
        "total": 0, "success": 0, "fail": 0,
        "min_ms": float("inf"), "max_ms": 0,
        "sum_ms": 0, "recent_ms": deque(maxlen=200),
    }),
    "flow_stats": defaultdict(lambda: {
        "total": 0, "success": 0, "fail": 0,
        "min_ms": float("inf"), "max_ms": 0,
        "sum_ms": 0, "recent_ms": deque(maxlen=200),
    }),
    "timeline": deque(maxlen=MAX_TIMELINE),
    "start_time": None,
}


# ==================================================================
# 页面
# ==================================================================

@app.route("/")
def index():
    return render_template("index.html")


# ==================================================================
# 数据上报
# ==================================================================

@app.route("/api/report", methods=["POST"])
def report():
    data = request.get_json(force=True)
    with lock:
        if store["start_time"] is None:
            store["start_time"] = time.time()

        store["flow_records"].appendleft(data)

        flow_name = data.get("flow", "unknown")
        fs = store["flow_stats"][flow_name]
        fs["total"] += 1
        elapsed = data.get("total_elapsed_ms", 0)
        fs["sum_ms"] += elapsed
        fs["min_ms"] = min(fs["min_ms"], elapsed)
        fs["max_ms"] = max(fs["max_ms"], elapsed)
        fs["recent_ms"].append(elapsed)
        if data.get("all_success"):
            fs["success"] += 1
        else:
            fs["fail"] += 1

        for step in data.get("steps", []):
            key = f"{flow_name} / {step.get('step', 'unknown')}"
            ss = store["step_stats"][key]
            ss["total"] += 1
            ms = step.get("elapsed_ms", 0)
            ss["sum_ms"] += ms
            ss["min_ms"] = min(ss["min_ms"], ms)
            ss["max_ms"] = max(ss["max_ms"], ms)
            ss["recent_ms"].append(ms)
            if step.get("success"):
                ss["success"] += 1
            else:
                ss["fail"] += 1

        bucket = int(time.time())
        if store["timeline"] and store["timeline"][-1]["ts"] == bucket:
            store["timeline"][-1]["count"] += 1
            store["timeline"][-1]["sum_ms"] += elapsed
        else:
            store["timeline"].append({"ts": bucket, "count": 1, "sum_ms": elapsed})

    return jsonify({"ok": True})


# ==================================================================
# 查询接口
# ==================================================================

@app.route("/api/overview")
def overview():
    with lock:
        total_flows = sum(f["total"] for f in store["flow_stats"].values())
        total_success = sum(f["success"] for f in store["flow_stats"].values())
        total_fail = sum(f["fail"] for f in store["flow_stats"].values())
        running_sec = round(time.time() - store["start_time"], 1) if store["start_time"] else 0
        rps = round(total_flows / running_sec, 2) if running_sec > 0 else 0

    return jsonify({
        "total_flows": total_flows,
        "total_success": total_success,
        "total_fail": total_fail,
        "running_seconds": running_sec,
        "flows_per_second": rps,
    })


@app.route("/api/flow-stats")
def flow_stats():
    with lock:
        result = {}
        for name, fs in store["flow_stats"].items():
            avg = round(fs["sum_ms"] / fs["total"], 2) if fs["total"] > 0 else 0
            recent = sorted(fs["recent_ms"])
            p90 = recent[int(len(recent) * 0.9)] if recent else 0
            p95 = recent[min(int(len(recent) * 0.95), len(recent) - 1)] if recent else 0
            p99 = recent[min(int(len(recent) * 0.99), len(recent) - 1)] if recent else 0
            result[name] = {
                "total": fs["total"],
                "success": fs["success"],
                "fail": fs["fail"],
                "success_rate": round(fs["success"] / fs["total"] * 100, 1) if fs["total"] > 0 else 0,
                "avg_ms": avg,
                "min_ms": round(fs["min_ms"], 2) if fs["min_ms"] != float("inf") else 0,
                "max_ms": round(fs["max_ms"], 2),
                "p90_ms": round(p90, 2),
                "p95_ms": round(p95, 2),
                "p99_ms": round(p99, 2),
            }
    return jsonify(result)


@app.route("/api/step-stats")
def step_stats():
    with lock:
        result = {}
        for name, ss in store["step_stats"].items():
            avg = round(ss["sum_ms"] / ss["total"], 2) if ss["total"] > 0 else 0
            recent = sorted(ss["recent_ms"])
            p90 = recent[int(len(recent) * 0.9)] if recent else 0
            p95 = recent[min(int(len(recent) * 0.95), len(recent) - 1)] if recent else 0
            p99 = recent[min(int(len(recent) * 0.99), len(recent) - 1)] if recent else 0
            result[name] = {
                "total": ss["total"],
                "success": ss["success"],
                "fail": ss["fail"],
                "success_rate": round(ss["success"] / ss["total"] * 100, 1) if ss["total"] > 0 else 0,
                "avg_ms": avg,
                "min_ms": round(ss["min_ms"], 2) if ss["min_ms"] != float("inf") else 0,
                "max_ms": round(ss["max_ms"], 2),
                "p90_ms": round(p90, 2),
                "p95_ms": round(p95, 2),
                "p99_ms": round(p99, 2),
            }
    return jsonify(result)


@app.route("/api/timeline")
def timeline():
    with lock:
        data = list(store["timeline"])
    return jsonify(data)


@app.route("/api/recent")
def recent():
    limit = int(request.args.get("limit", 30))
    with lock:
        records = list(store["flow_records"])[:limit]
    return jsonify(records)


@app.route("/api/reset", methods=["POST"])
def reset():
    with lock:
        store["flow_records"].clear()
        store["step_stats"].clear()
        store["flow_stats"].clear()
        store["timeline"].clear()
        store["start_time"] = None
    return jsonify({"ok": True})


if __name__ == "__main__":
    from config import DASHBOARD_HOST, DASHBOARD_PORT
    print(f"\n  性能看板已启动: http://127.0.0.1:{DASHBOARD_PORT}\n")
    app.run(host=DASHBOARD_HOST, port=DASHBOARD_PORT, debug=False)
