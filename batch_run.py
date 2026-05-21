"""
批量单次并发执行入口
按指定任务数并发执行课程定位表流程，每个任务只执行一次，完成后自动结束。

命令行参数：
  -n / --tasks   必填，任务总数（即并发数量）
  --ramp         选填，所有任务在多少秒内均匀发出，默认 2 秒；
                 设为 0 则所有任务瞬间同时发出

运行示例：
  # 激活虚拟环境
  cd "/Users/9jian/Desktop/人人师内训师接口测试"
  source venv/bin/activate

  # 3 个任务，在 2 秒内均匀发出（默认）
  python batch_run.py -n 3

  # 100 个任务，在 5 秒内均匀发出
  python batch_run.py -n 100 --ramp 5

  # 10 个任务，全部同时发出
  python batch_run.py -n 10 --ramp 0

执行阶段控制：
  在 config.py 中修改 STOP_AFTER_PHASE 来控制每个任务执行到哪个阶段停止。
  例如 STOP_AFTER_PHASE = 2 表示只执行"课程定位表 + 课程大纲"就结束。

整体执行逻辑（以 -n 100 --ramp 5 为例）：
  1. 解析命令行参数：total_tasks=100, ramp_seconds=5
  2. 计算任务间隔：interval = 5 / (100-1) ≈ 50.5ms
  3. 创建线程池（max_workers=100，最多同时跑 100 个线程）
  4. 【发送阶段】循环 100 次：
     - 每次 pool.submit() 提交一个任务到线程池
     - 提交后线程立即开始执行 run_full_flow()
     - 主线程 sleep(50.5ms) 后再提交下一个
     - 所以任务 #1 在第 0ms 开始，#2 在第 50ms 开始，...#100 在第 5000ms 开始
  5. 【等待阶段】所有任务都已提交，等待完成
     - 每 10 秒打印一次实时进度（已完成/总数、成功/失败）
     - 哪个任务先跑完就先打印结果
  6. 【汇总阶段】全部任务完成后，打印成功/失败统计和总耗时
"""

import argparse
import concurrent.futures as futures
import threading
import time

from flows.flow_course_position import CoursePositionFlow

PROGRESS_INTERVAL = 10


class _ProgressTracker:
    """线程安全的进度计数器，定时向终端输出当前状态"""

    def __init__(self, total, start_time):
        self._total = total
        self._start_time = start_time
        self._lock = threading.Lock()
        self._submitted = 0
        self._done = 0
        self._success = 0
        self._fail = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=2)

    def on_submit(self):
        with self._lock:
            self._submitted += 1

    def on_done(self, success):
        with self._lock:
            self._done += 1
            if success:
                self._success += 1
            else:
                self._fail += 1

    def _loop(self):
        while not self._stop.wait(PROGRESS_INTERVAL):
            with self._lock:
                elapsed = time.time() - self._start_time
                mins, secs = divmod(int(elapsed), 60)
                print(
                    f"  [进度 {mins:02d}:{secs:02d}] "
                    f"已提交 {self._submitted}/{self._total} | "
                    f"已完成 {self._done}/{self._total} "
                    f"(成功 {self._success}, 失败 {self._fail}) | "
                    f"运行中 {self._submitted - self._done}",
                    flush=True,
                )


def _run_one(task_no, tracker):
    tracker.on_submit()
    flow = CoursePositionFlow(task_label=f"任务#{task_no}")
    result = flow.run_full_flow()
    result["task_no"] = task_no
    tracker.on_done(bool(result.get("all_success")))
    return result


def main():
    # ---- 1. 解析命令行参数 ----
    parser = argparse.ArgumentParser(description="批量单次并发执行课程定位表流程")
    parser.add_argument("-n", "--tasks", type=int, required=True, help="任务总数（每个任务只执行一次）")
    parser.add_argument(
        "--ramp", type=float, default=2.0,
        help="所有任务在多少秒内发出（默认 2 秒，0 = 全部瞬间发出）",
    )
    args = parser.parse_args()

    total_tasks = max(1, args.tasks)
    ramp_seconds = max(0.0, args.ramp)

    # ---- 2. 计算每个任务之间的发送间隔 ----
    if total_tasks > 1 and ramp_seconds > 0:
        interval = ramp_seconds / (total_tasks - 1)
    else:
        interval = 0.0

    print(f"开始执行：总任务 {total_tasks}，发送窗口 {ramp_seconds}s（间隔 {interval*1000:.1f}ms）")

    start = time.time()
    results = []
    success_count = 0
    tracker = _ProgressTracker(total_tasks, start)
    tracker.start()

    # ---- 3. 创建线程池 ----
    with futures.ThreadPoolExecutor(max_workers=total_tasks) as pool:
        job_map = {}

        # ---- 4.【发送阶段】按间隔逐个提交任务 ----
        for i in range(1, total_tasks + 1):
            job = pool.submit(_run_one, i, tracker)
            job_map[job] = i
            if interval > 0 and i < total_tasks:
                time.sleep(interval)

        actual_ramp = (time.time() - start) * 1000
        print(f"全部 {total_tasks} 个任务已发出（实际耗时 {actual_ramp:.0f}ms），等待完成...")

        # ---- 5.【等待阶段】哪个任务先完成就先打印 ----
        for job in futures.as_completed(job_map):
            task_no = job_map[job]
            try:
                result = job.result()
                ok = bool(result.get("all_success"))
                success_count += 1 if ok else 0
                results.append(result)
                status = "PASS" if ok else "FAIL"
                print(
                    f"[{status}] 任务#{task_no} | 耗时 {result.get('total_elapsed_ms', 0)} ms"
                    f" | course_id={result.get('course_id', '-')}"
                )
            except Exception as exc:
                print(f"[FAIL] 任务#{task_no} 执行异常: {exc}")

    # ---- 6.【汇总阶段】 ----
    tracker.stop()
    elapsed_ms = round((time.time() - start) * 1000, 2)
    fail_count = total_tasks - success_count
    print("\n" + "=" * 70)
    print(f"完成：总任务 {total_tasks} | 成功 {success_count} | 失败 {fail_count}")
    print(f"总耗时：{elapsed_ms} ms")
    print("=" * 70)


if __name__ == "__main__":
    main()
