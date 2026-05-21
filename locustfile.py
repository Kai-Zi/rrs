"""
Locust 并发压测入口
流程一：课程定位表创建 — 完整业务链路并发测试
支持实时上报性能数据至看板服务
"""

import json
import random
import time
import requests as req
from locust import HttpUser, task, between, events
from config import (
    BASE_URL, DEFAULT_HEADERS, API_HEADERS,
    APIS, POLL_INTERVAL, POLL_TIMEOUT, PPT_POLL_TIMEOUT, DASHBOARD_PORT,
    WECOURSE_POLL_TIMEOUT, SPEECH_SECTION_GENERATE_FIRST_N,
    USE_EXISTING_AIPPT_SKIP_DOCMEE,
    VOICE_POLL_TIMEOUT,
    STOP_AFTER_PHASE,
    DOCMEE_API_BASE,
    AIPPT_CO_BASE,
    AIPPT_JSAPI_DETAIL_HEADERS,
    INSTRUCTOR_WANG_PAYLOAD,
    build_random_profile_payload, build_outline_payload,
    build_speech_enter_payload,
    build_aippt_export_payload,
)
DASHBOARD_URL = f"http://127.0.0.1:{DASHBOARD_PORT}"

_LOCUST_FLOW_LABELS = {
    1: "课程定位表",
    2: "课程定位表 + 大纲",
    3: "课程定位表 + 大纲 + PPT",
    4: "课程定位表 + 大纲 + PPT + 教学策略",
}


def _extract_user_design_id_from_row(row):
    if not isinstance(row, dict):
        return None
    for key in (
        "user_design_id",
        "userDesignId",
        "user_design_Id",
        "userDesignID",
        "ppt_user_design_id",
        "user_ppt_design_id",
    ):
        val = row.get(key)
        if val is not None and str(val).strip():
            return val
    ud = row.get("userDesign") or row.get("user_design")
    if isinstance(ud, dict):
        for k in ("id", "user_design_id", "userDesignId"):
            v = ud.get(k)
            if v is not None and str(v).strip():
                return v
    for nest in ("design", "ppt", "ppt_info", "aippt", "meta", "extra", "detail"):
        sub = row.get(nest)
        if isinstance(sub, dict):
            v = _extract_user_design_id_from_row(sub)
            if v is not None:
                return v
    return None


def _pick_random_design_fields(body):
    """返回 (design_id, user_design_id, row)；design_id 优先 id，与 save_ppt_info 参考脚本一致"""
    if not body or not isinstance(body, dict):
        return None, None, None
    data = body.get("data", body)
    items = None
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = (
            data.get("list")
            or data.get("designs")
            or data.get("records")
            or data.get("items")
        )
    if not items or not isinstance(items, list):
        return None, None, None
    candidates = [x for x in items if x]
    if not candidates:
        return None, None, None
    row = random.choice(candidates)
    if not isinstance(row, dict):
        return None, None, None
    did = row.get("id") or row.get("design_id") or row.get("designId")
    uid = _extract_user_design_id_from_row(row)
    if uid is None and did is not None:
        uid = did
    return did, uid, row


def _coalesce_detail_user_design_id(user_design_id, design_id):
    if user_design_id is not None:
        if isinstance(user_design_id, str) and not user_design_id.strip():
            pass
        else:
            return user_design_id
    return design_id


def _extract_sections_for_update(body):
    """从课程响应体中提取 sections 数组，用于 PUT speech/update"""
    if not body or not isinstance(body, dict):
        return None
    data = body.get("data", body)
    if isinstance(data, dict):
        for key in ("speech_sections", "speechSections", "sections"):
            arr = data.get(key)
            if isinstance(arr, list) and arr:
                return arr
    if isinstance(data, dict):
        for v in data.values():
            if isinstance(v, dict):
                for key in ("speech_sections", "speechSections", "sections"):
                    arr = v.get(key)
                    if isinstance(arr, list) and arr:
                        return arr
    return None


def _speech_section_ids_from_course(course_body, limit):
    """从课程响应中提取可用于 speech generate 的 section ID（跳过 directory/chapter）"""
    sections = _extract_sections_for_update(course_body)
    if not sections:
        return []
    out = []
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        if sec.get("type") in ("directory", "chapter"):
            continue
        sid = sec.get("id")
        if sid and str(sid) not in out:
            out.append(str(sid))
        if len(out) >= limit:
            break
    return out


def _section_ids_from_deck_body(body, limit):
    if not body or not isinstance(body, dict):
        return []
    data = body.get("data", body)
    pages = data.get("pages")
    if not isinstance(pages, list):
        return []
    out = []
    for p in pages[:limit]:
        if not isinstance(p, dict):
            continue
        sid = (
            p.get("section_id")
            or p.get("speech_section_id")
            or p.get("sectionId")
            or p.get("id")
        )
        if sid is not None:
            out.append(str(sid))
    return out[:limit]


def _section_ids_from_course_body(body, limit):
    found = []

    def walk(o, depth=0):
        if depth > 15 or len(found) >= limit:
            return
        if isinstance(o, dict):
            for key in ("speech_sections", "speechSections", "sections"):
                arr = o.get(key)
                if isinstance(arr, list):
                    for item in arr:
                        if len(found) >= limit:
                            return
                        if isinstance(item, dict):
                            sid = (
                                item.get("id")
                                or item.get("section_id")
                                or item.get("sectionId")
                            )
                            if sid is not None and str(sid) not in found:
                                found.append(str(sid))
            for v in o.values():
                walk(v, depth + 1)
        elif isinstance(o, list):
            for x in o[:80]:
                walk(x, depth + 1)

    walk(body)
    return found[:limit]


def _collect_section_ids(course_body, deck_body, limit):
    ids = _section_ids_from_deck_body(deck_body, limit)
    if len(ids) < limit:
        for e in _section_ids_from_course_body(course_body, limit):
            if e not in ids:
                ids.append(e)
            if len(ids) >= limit:
                break
    return ids[:limit]


def report(data):
    """上报单次执行结果到性能看板"""
    try:
        req.post(f"{DASHBOARD_URL}/api/report", json=data, timeout=2)
    except Exception:
        pass


def _locust_early_exit_report(flow_start, default_flow_name, steps, course_id):
    """与 flow_course_position.STOP_AFTER_PHASE 对齐，提前结束 Locust 主流程并上报"""
    total_elapsed = (time.time() - flow_start) * 1000
    label = _LOCUST_FLOW_LABELS.get(STOP_AFTER_PHASE, default_flow_name)
    report({
        "flow": label,
        "timestamp": time.time(),
        "total_elapsed_ms": round(total_elapsed, 2),
        "steps": steps,
        "all_success": all(s["success"] for s in steps),
        "course_id": course_id,
    })


def _fire_step(client, method, url, *, name, headers=None, params=None, json_body=None):
    """统一执行单个步骤并返回结构化结果"""
    kwargs = {"name": name, "catch_response": True}
    if headers:
        kwargs["headers"] = headers
    if params:
        kwargs["params"] = params

    start = time.time()
    if method == "POST":
        ctx = client.post(url, json=json_body, **kwargs)
    elif method == "PUT":
        ctx = client.put(url, json=json_body, **kwargs)
    else:
        ctx = client.get(url, **kwargs)

    with ctx as resp:
        elapsed = (time.time() - start) * 1000
        success = 200 <= resp.status_code < 300
        if success:
            resp.success()
        else:
            resp.failure(f"HTTP {resp.status_code}")

        result = {
            "step": name,
            "api": url,
            "status_code": resp.status_code,
            "elapsed_ms": round(elapsed, 2),
            "response_size": len(resp.content),
            "success": success,
        }

        if success:
            try:
                result["body"] = resp.json()
            except (json.JSONDecodeError, ValueError):
                pass

        return result


class CoursePositionUser(HttpUser):
    """流程一：课程定位表创建 — 并发用户"""

    host = BASE_URL
    wait_time = between(1, 3)

    def on_start(self):
        self.page_headers = {**DEFAULT_HEADERS}
        self.api_headers = {**API_HEADERS}

    # ==================================================================
    # 核心任务：课程定位表完整流程
    # ==================================================================
    @task(3)
    def flow_create_course_position(self):
        flow_start = time.time()
        flow_name = "课程定位表+PPT+教学策略+口播节"
        steps = []

        # ---- 步骤 1：获取用户信息 ----
        r1 = _fire_step(
            self.client, "GET",
            APIS["user_info"]["path"],
            name="[步骤1] 获取用户信息",
            headers=self.api_headers,
        )
        steps.append(r1)

        # ---- 步骤 2：获取课程信息页面 ----
        r2 = _fire_step(
            self.client, "GET",
            APIS["course_info"]["path"],
            name="[步骤2] 获取课程信息页面",
            headers=self.page_headers,
            params=APIS["course_info"]["params"],
        )
        steps.append(r2)

        # ---- 步骤 3：创建课程定位表页面 ----
        r3 = _fire_step(
            self.client, "GET",
            APIS["create_course_position_table"]["path"],
            name="[步骤3] 创建课程定位表页面",
            headers=self.page_headers,
            params=APIS["create_course_position_table"]["params"],
        )
        steps.append(r3)

        # ---- 步骤 4：提交课程定位表 Profile ----
        payload = build_random_profile_payload()
        r4 = _fire_step(
            self.client, "POST",
            APIS["course_profile"]["path"],
            name="[步骤4] 提交课程定位表",
            headers=self.api_headers,
            json_body=payload,
        )
        steps.append(r4)

        course_id = None
        if r4.get("body"):
            course_id = (
                r4["body"].get("course_id")
                or r4["body"].get("meta", {}).get("course_id")
                or r4["body"].get("data", {}).get("course_id")
            )

        # ---- 步骤 5：轮询课程生成状态 ----
        poll_result = self._poll_course_state(course_id)
        steps.append(poll_result)

        if poll_result.get("success") and course_id:
            r9a = _fire_step(
                self.client, "GET",
                APIS["get_course_profile"]["path"],
                name="[步骤9a] 获取生成的定位内容",
                headers=self.api_headers,
                params={"course_id": course_id},
            )
            steps.append(r9a)

            profile_data = r9a.get("body") if r9a.get("body") else {}
            update_payload = {
                "course_id": course_id,
                "course_title": profile_data.get("course_title", ""),
                "audience_characteristics": profile_data.get("audience_characteristics", ""),
                "challenges": profile_data.get("challenges", ""),
                "existing_problem": profile_data.get("existing_problem", ""),
                "expectations": profile_data.get("expectations", ""),
                "learning_objectives": profile_data.get("learning_objectives", []),
                "required_audience": profile_data.get("required_audience", ""),
                "target_audience": profile_data.get("target_audience", ""),
            }
            steps.append(_fire_step(
                self.client, "POST",
                APIS["course_profile_update"]["path"],
                name="[步骤9b] profile/update",
                headers=self.api_headers,
                params={"course_id": course_id},
                json_body=update_payload,
            ))

            if STOP_AFTER_PHASE == 1:
                _locust_early_exit_report(
                    flow_start, flow_name, steps, course_id,
                )
                return

            # ==== 阶段二：课程大纲生成 ====
            _fire_step(
                self.client, "GET",
                APIS["create_course_structure_table"]["path"],
                name="[步骤10] 大纲创建页(可选)",
                headers=self.page_headers,
                params={"type": "course_structure_table", "courseId": course_id, "_rsc": ""},
            )

            steps.append(_fire_step(
                self.client, "GET",
                APIS["get_course_profile"]["path"],
                name="[步骤11] 获取课程定位详情",
                headers=self.api_headers,
                params={"course_id": course_id},
            ))

            outline_payload = build_outline_payload(course_id)
            steps.append(_fire_step(
                self.client, "POST",
                APIS["submit_outline"]["path"],
                name="[步骤12] 提交课程大纲生成",
                headers=self.api_headers,
                params={"course_id": course_id},
                json_body=outline_payload,
            ))

            outline_poll = self._poll_outline_state(course_id)
            steps.append(outline_poll)

            if outline_poll.get("success"):
                r14 = _fire_step(
                    self.client, "GET",
                    APIS["get_outline"]["path"],
                    name="[步骤14] 获取课程大纲详情",
                    headers=self.api_headers,
                    params={"course_id": course_id},
                )
                steps.append(r14)

                outline_data = r14.get("body") if r14.get("success") else None

                if STOP_AFTER_PHASE == 2:
                    _locust_early_exit_report(
                        flow_start, flow_name, steps, course_id,
                    )
                    return

                # ==== 阶段三：授课PPT ====
                # 步骤一：PPT 内容生成
                _fire_step(
                    self.client, "GET",
                    APIS["create_ppt_page"]["path"],
                    name="[步骤15] PPT创建页(可选)",
                    headers=self.page_headers,
                    params={"type": "ppt", "courseId": course_id, "_rsc": ""},
                )

                r_deck = _fire_step(
                    self.client, "POST",
                    APIS["submit_deck"]["path"],
                    name="[步骤16] 提交PPT内容生成",
                    headers=self.api_headers,
                    params={"course_id": course_id},
                    json_body={"course_id": course_id},
                )
                steps.append(r_deck)

                deck_poll = self._poll_deck_state(course_id)
                steps.append(deck_poll)

                # 步骤二：AIPPT 随机关联设计 + Docmee 生成 PPT + 教学策略 + 导出 + 口播节
                if deck_poll.get("success"):
                    exp_path = APIS["huashi_is_exported_for_it"]["path"].replace(
                        "{course_id}", course_id,
                    )
                    steps.append(_fire_step(
                        self.client, "GET",
                        exp_path,
                        name="[步骤17a] huashi is_exported_for_it",
                        headers=self.api_headers,
                    ))
                    r_designs = _fire_step(
                        self.client, "GET",
                        APIS["aippt_design_list"]["path"],
                        name="[步骤17b] 获取AIPPT设计列表",
                        headers=self.api_headers,
                        params=APIS["aippt_design_list"].get("params")
                        or {"page": 1, "size": 50},
                    )
                    picked_did, picked_uid, picked_row = None, None, None
                    if r_designs.get("body"):
                        picked_did, picked_uid, picked_row = (
                            _pick_random_design_fields(r_designs["body"])
                        )
                    r_designs["picked_design_id"] = picked_did
                    r_designs["picked_design_row"] = picked_row or {}
                    r_designs["picked_user_design_id"] = (
                        _coalesce_detail_user_design_id(picked_uid, picked_did)
                    )
                    r_designs["success"] = bool(
                        r_designs.get("success") and picked_did is not None,
                    )
                    steps.append(r_designs)

                    design = None
                    if r_designs.get("body"):
                        designs = r_designs["body"].get("data", {}).get("list", [])
                        if designs:
                            design = random.choice(designs)

                    if design:
                        save_payload = {
                            "type": "aippt",
                            "id": design.get("id", ""),
                            "taskId": design.get("id", ""),
                            "title": design.get("name") or design.get("title", ""),
                            "thumbnail": design.get("cover_url") or design.get("coverUrl", ""),
                        }
                        steps.append(_fire_step(
                            self.client, "POST",
                            f"/textbookly_api/v1/course/{course_id}/docmee_ppt_info",
                            name="[步骤19] 关联AIPPT设计",
                            headers=self.api_headers,
                            json_body=save_payload,
                        ))

        total_elapsed = (time.time() - flow_start) * 1000
        report({
            "flow": flow_name,
            "timestamp": time.time(),
            "total_elapsed_ms": round(total_elapsed, 2),
            "steps": steps,
            "all_success": all(s["success"] for s in steps),
            "course_id": course_id,
        })

    # ==================================================================
    # 单接口压测：获取课程信息
    # ==================================================================
    @task(1)
    def single_course_info(self):
        _fire_step(
            self.client, "GET",
            APIS["course_info"]["path"],
            name="[单接口] 课程信息页面",
            headers=self.page_headers,
            params=APIS["course_info"]["params"],
        )

    # ==================================================================
    # 轮询课程状态
    # ==================================================================
    def _poll_course_state(self, course_id):
        if not course_id:
            return {
                "step": "[步骤5] 轮询课程生成状态",
                "api": APIS["course_state"]["path"],
                "status_code": 0,
                "elapsed_ms": 0,
                "success": False,
                "poll_count": 0,
                "final_state": None,
                "error": "缺少 course_id",
                "response_size": 0,
            }

        url = APIS["course_state"]["path"]
        params = {"course_id": course_id}
        poll_start = time.time()
        poll_count = 0
        final_state = None

        while True:
            poll_count += 1
            with self.client.get(
                url,
                params=params,
                headers=self.api_headers,
                name="[步骤5] 轮询课程生成状态",
                catch_response=True,
            ) as resp:
                if resp.status_code == 200:
                    resp.success()
                    try:
                        body = resp.json()
                        state = (
                            body.get("profile_generation_state")
                            or body.get("data", {}).get("profile_generation_state")
                        )
                        final_state = state

                        if state == "SUCCESS":
                            elapsed = (time.time() - poll_start) * 1000
                            return {
                                "step": "[步骤5] 轮询课程生成状态",
                                "api": url,
                                "status_code": 200,
                                "elapsed_ms": round(elapsed, 2),
                                "success": True,
                                "poll_count": poll_count,
                                "final_state": "SUCCESS",
                                "response_size": len(resp.content),
                            }

                        if state not in ("GENERATING", "PENDING", "INIT", None):
                            elapsed = (time.time() - poll_start) * 1000
                            resp.failure(f"异常状态: {state}")
                            return {
                                "step": "[步骤5] 轮询课程生成状态",
                                "api": url,
                                "status_code": 200,
                                "elapsed_ms": round(elapsed, 2),
                                "success": False,
                                "poll_count": poll_count,
                                "final_state": state,
                                "response_size": len(resp.content),
                            }
                    except (json.JSONDecodeError, ValueError):
                        pass
                else:
                    resp.failure(f"HTTP {resp.status_code}")

            if (time.time() - poll_start) > POLL_TIMEOUT:
                elapsed = (time.time() - poll_start) * 1000
                return {
                    "step": "[步骤5] 轮询课程生成状态",
                    "api": url,
                    "status_code": 0,
                    "elapsed_ms": round(elapsed, 2),
                    "success": False,
                    "poll_count": poll_count,
                    "final_state": final_state,
                    "error": f"轮询超时 ({POLL_TIMEOUT}s)",
                    "response_size": 0,
                }

            time.sleep(POLL_INTERVAL)

    # ==================================================================
    # 轮询PPT生成状态
    # ==================================================================
    def _poll_deck_state(self, course_id):
        url = APIS["course_state"]["path"]
        params = {"course_id": course_id}
        poll_start = time.time()
        poll_count = 0
        final_state = None

        while True:
            poll_count += 1
            with self.client.get(
                url,
                params=params,
                headers=self.api_headers,
                name="[步骤17] 轮询PPT生成状态",
                catch_response=True,
            ) as resp:
                if resp.status_code == 200:
                    resp.success()
                    try:
                        body = resp.json()
                        state = (
                            body.get("deck_generation_state")
                            or body.get("data", {}).get("deck_generation_state")
                        )
                        final_state = state

                        if state == "SUCCESS":
                            elapsed = (time.time() - poll_start) * 1000
                            return {
                                "step": "[步骤17] 轮询PPT生成状态",
                                "api": url,
                                "status_code": 200,
                                "elapsed_ms": round(elapsed, 2),
                                "success": True,
                                "poll_count": poll_count,
                                "final_state": "SUCCESS",
                                "response_size": len(resp.content),
                            }

                        if state not in ("GENERATING", "PENDING", "INIT", None):
                            elapsed = (time.time() - poll_start) * 1000
                            resp.failure(f"异常状态: {state}")
                            return {
                                "step": "[步骤17] 轮询PPT生成状态",
                                "api": url,
                                "status_code": 200,
                                "elapsed_ms": round(elapsed, 2),
                                "success": False,
                                "poll_count": poll_count,
                                "final_state": state,
                                "response_size": len(resp.content),
                            }
                    except (json.JSONDecodeError, ValueError):
                        pass
                else:
                    resp.failure(f"HTTP {resp.status_code}")

            if (time.time() - poll_start) > PPT_POLL_TIMEOUT:
                elapsed = (time.time() - poll_start) * 1000
                return {
                    "step": "[步骤17] 轮询PPT生成状态",
                    "api": url,
                    "status_code": 0,
                    "elapsed_ms": round(elapsed, 2),
                    "success": False,
                    "poll_count": poll_count,
                    "final_state": final_state,
                    "error": f"轮询超时 ({PPT_POLL_TIMEOUT}s)",
                    "response_size": 0,
                }

            time.sleep(POLL_INTERVAL)

    # ==================================================================
    # 轮询大纲生成状态（步骤13）
    # ==================================================================
    def _poll_outline_state(self, course_id):
        url = APIS["course_state"]["path"]
        params = {"course_id": course_id}
        poll_start = time.time()
        poll_count = 0
        final_state = None

        while True:
            poll_count += 1
            with self.client.get(
                url,
                params=params,
                headers=self.api_headers,
                name="[步骤13] 轮询大纲生成状态",
                catch_response=True,
            ) as resp:
                if resp.status_code == 200:
                    resp.success()
                    try:
                        body = resp.json()
                        state = (
                            body.get("outline_generation_state")
                            or body.get("data", {}).get("outline_generation_state")
                        )
                        final_state = state

                        if state == "SUCCESS":
                            elapsed = (time.time() - poll_start) * 1000
                            return {
                                "step": "[步骤13] 轮询大纲生成状态",
                                "api": url,
                                "status_code": 200,
                                "elapsed_ms": round(elapsed, 2),
                                "success": True,
                                "poll_count": poll_count,
                                "final_state": "SUCCESS",
                                "response_size": len(resp.content),
                            }

                        if state not in ("GENERATING", "PENDING", "INIT", None):
                            elapsed = (time.time() - poll_start) * 1000
                            resp.failure(f"异常状态: {state}")
                            return {
                                "step": "[步骤13] 轮询大纲生成状态",
                                "api": url,
                                "status_code": 200,
                                "elapsed_ms": round(elapsed, 2),
                                "success": False,
                                "poll_count": poll_count,
                                "final_state": state,
                                "response_size": len(resp.content),
                            }
                    except (json.JSONDecodeError, ValueError):
                        pass
                else:
                    resp.failure(f"HTTP {resp.status_code}")

            if (time.time() - poll_start) > POLL_TIMEOUT:
                elapsed = (time.time() - poll_start) * 1000
                return {
                    "step": "[步骤13] 轮询大纲生成状态",
                    "api": url,
                    "status_code": 0,
                    "elapsed_ms": round(elapsed, 2),
                    "success": False,
                    "poll_count": poll_count,
                    "final_state": final_state,
                    "error": f"轮询超时 ({POLL_TIMEOUT}s)",
                    "response_size": 0,
                }

            time.sleep(POLL_INTERVAL)
