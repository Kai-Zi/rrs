#!/bin/bash
# ============================================================
# 人人师内训师 - 并发接口自动化测试启动脚本
# ============================================================

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

if [ -f venv/bin/activate ]; then
  # shellcheck source=/dev/null
  source venv/bin/activate
fi

LOCUST_HOST=$(python -c "from config import BASE_URL; print(BASE_URL)" 2>/dev/null || echo "https://rrs-dev.9jian.xyz")
LOCUST_USERS=$(python -c "from config import DEFAULT_USERS; print(DEFAULT_USERS)" 2>/dev/null || echo "3")
LOCUST_SPAWN=$(python -c "from config import DEFAULT_SPAWN_RATE; print(DEFAULT_SPAWN_RATE)" 2>/dev/null || echo "3")
LOCUST_RUNTIME=$(python -c "from config import DEFAULT_RUN_TIME; print(DEFAULT_RUN_TIME)" 2>/dev/null || echo "60s")

case "$1" in
  dashboard)
    echo ">>> 启动性能看板 (http://127.0.0.1:5050)"
    python dashboard/app.py
    ;;
  locust)
    USERS="${2:-$LOCUST_USERS}"
    SPAWN="${3:-$LOCUST_SPAWN}"
    echo ">>> 启动 Locust Web UI（手动点击 Start 才会执行）"
    echo ">>> 预设并发用户数: ${USERS}，每秒启动: ${SPAWN}"
    echo ">>> 地址: http://127.0.0.1:8089"
    echo ">>> 请先确保性能看板已启动: ./run.sh dashboard"
    locust -f locustfile.py \
      -H "$LOCUST_HOST" \
      -u "$USERS" \
      -r "$SPAWN"
    ;;
  locust-headless)
    USERS="${2:-$LOCUST_USERS}"
    SPAWN="${3:-$LOCUST_SPAWN}"
    RUNTIME="${4:-$LOCUST_RUNTIME}"
    echo ">>> 无界面压测: ${USERS} 用户, 每秒 ${SPAWN}, 持续 ${RUNTIME}"
    locust -f locustfile.py \
      -H "$LOCUST_HOST" \
      -u "$USERS" \
      -r "$SPAWN" \
      -t "$RUNTIME" \
      --headless
    ;;
  flow)
    echo ">>> 单次执行：课程定位表创建流程"
    python -m flows.flow_course_position
    ;;
  batch)
    TASKS="${2:-3}"
    echo ">>> 单次全并发执行：任务数 ${TASKS}（并发=${TASKS}，不分批）"
    python batch_run.py -n "$TASKS"
    ;;
  all)
    USERS="${2:-$LOCUST_USERS}"
    SPAWN="${3:-$LOCUST_SPAWN}"
    RUNTIME="${4:-$LOCUST_RUNTIME}"
    echo ">>> 同时启动看板 + Locust（${USERS} 并发，${RUNTIME} 自动结束）"
    python dashboard/app.py &
    DASH_PID=$!
    sleep 2
    locust -f locustfile.py \
      -H "$LOCUST_HOST" \
      -u "$USERS" \
      -r "$SPAWN" \
      -t "$RUNTIME" \
      --headless
    kill $DASH_PID 2>/dev/null
    ;;
  *)
    echo "用法:"
    echo "  ./run.sh dashboard       启动性能看板"
    echo "  ./run.sh locust [users] [spawn]                Web UI，手动点 Start 才执行"
    echo "  ./run.sh locust-headless [users] [spawn] [time] 无界面压测，到时自动结束"
    echo "  ./run.sh flow            单次流程测试"
    echo "  ./run.sh batch [tasks]                          单次全并发执行固定任务数（不分批）"
    echo "  ./run.sh all [users] [spawn] [time]            看板 + 无界面压测（自动结束）"
    echo ""
    echo "示例:"
    echo "  ./run.sh locust 3 3"
    echo "  ./run.sh locust-headless 3 3 90s"
    echo "  ./run.sh batch 3"
    echo "修改默认值: 编辑 config.py 中 DEFAULT_USERS / DEFAULT_SPAWN_RATE / DEFAULT_RUN_TIME"
    ;;
esac
