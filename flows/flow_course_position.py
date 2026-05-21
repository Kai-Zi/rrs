"""
流程一：课程定位表创建
完整链路：获取用户信息 -> 课程信息页面 -> 创建课程定位表 -> 提交 Profile -> 轮询生成状态
"""

import json
import random
import time
import requests
from config import (
    BASE_URL, DEFAULT_HEADERS, API_HEADERS,
    APIS, POLL_INTERVAL, POLL_TIMEOUT, PPT_POLL_TIMEOUT,
    WECOURSE_POLL_TIMEOUT, SPEECH_SECTION_GENERATE_FIRST_N,
    USE_EXISTING_AIPPT_SKIP_DOCMEE,
    VOICE_POLL_TIMEOUT,
    STOP_AFTER_PHASE,
    HTTP_CONNECT_TIMEOUT, HTTP_READ_TIMEOUT,
    DOCMEE_API_BASE,
    AIPPT_CO_BASE,
    AIPPT_JSAPI_DETAIL_HEADERS,
    INSTRUCTOR_WANG_PAYLOAD,
    build_random_profile_payload, build_outline_payload,
    build_speech_enter_payload,
    build_aippt_export_payload,
)


def _session_with_default_timeout(connect, read, pool_size=20):
    """未显式传入 timeout 时自动使用默认连接/读超时，并放大连接池"""
    from requests.adapters import HTTPAdapter

    class _Session(requests.Session):
        def request(self, method, url, **kwargs):
            if kwargs.get("timeout") is None:
                kwargs["timeout"] = (connect, read)
            return super().request(method, url, **kwargs)

    s = _Session()
    adapter = HTTPAdapter(
        pool_connections=pool_size,
        pool_maxsize=pool_size,
    )
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


class CoursePositionFlow:
    """课程定位表创建 — 完整业务流程"""

    def __init__(self, session=None, task_label=None):
        if session is None:
            self.session = _session_with_default_timeout(
                HTTP_CONNECT_TIMEOUT, HTTP_READ_TIMEOUT,
            )
        else:
            self.session = session
        self.base_url = BASE_URL
        self.page_headers = {**DEFAULT_HEADERS}
        self.api_headers = {**API_HEADERS}
        self.course_id = None
        self._task_label = task_label

    def _log(self, msg):
        if self._task_label:
            print(f"  [{self._task_label}] {msg}", flush=True)

    # ------------------------------------------------------------------
    # 步骤 1：获取用户信息
    # ------------------------------------------------------------------
    def step_get_user_info(self):
        api = APIS["user_info"]
        url = f"{self.base_url}{api['path']}"
        start = time.time()
        resp = self.session.get(url, headers=self.api_headers)
        elapsed = (time.time() - start) * 1000
        return self._build_result("获取用户信息", api["path"], resp, elapsed)

    # ------------------------------------------------------------------
    # 步骤 2：获取课程信息页面
    # ------------------------------------------------------------------
    def step_get_course_info(self):
        api = APIS["course_info"]
        url = f"{self.base_url}{api['path']}"
        start = time.time()
        resp = self.session.get(url, headers=self.page_headers, params=api["params"])
        elapsed = (time.time() - start) * 1000
        return self._build_result("获取课程信息页面", api["path"], resp, elapsed)

    # ------------------------------------------------------------------
    # 步骤 3：创建课程定位表（进入创建页）
    # ------------------------------------------------------------------
    def step_create_position_table(self):
        api = APIS["create_course_position_table"]
        url = f"{self.base_url}{api['path']}"
        start = time.time()
        resp = self.session.get(url, headers=self.page_headers, params=api["params"])
        elapsed = (time.time() - start) * 1000
        return self._build_result("创建课程定位表页面", api["path"], resp, elapsed)

    # ------------------------------------------------------------------
    # 步骤 4：提交课程定位表 Profile
    # ------------------------------------------------------------------
    def step_submit_profile(self, course_id=None, payload_override=None):
        api = APIS["course_profile"]
        url = f"{self.base_url}{api['path']}"

        payload = payload_override or build_random_profile_payload()
        if course_id:
            payload["course_id"] = course_id

        start = time.time()
        resp = self.session.post(url, headers=self.api_headers, json=payload)
        elapsed = (time.time() - start) * 1000

        result = self._build_result("提交课程定位表参数", api["path"], resp, elapsed)

        if resp.status_code == 200:
            try:
                body = resp.json()
                cid = (
                    body.get("course_id")
                    or body.get("meta", {}).get("course_id")
                    or body.get("data", {}).get("course_id")
                )
                if cid:
                    self.course_id = cid
                    result["course_id"] = cid
            except (json.JSONDecodeError, AttributeError):
                pass

        return result

    # ------------------------------------------------------------------
    # 步骤 5：轮询课程生成状态
    # ------------------------------------------------------------------
    def step_poll_state(self, course_id=None):
        cid = course_id or self.course_id
        if not cid:
            return {
                "step": "轮询课程生成状态",
                "api": APIS["course_state"]["path"],
                "status_code": 0,
                "elapsed_ms": 0,
                "success": False,
                "error": "缺少 course_id",
                "poll_count": 0,
                "final_state": None,
            }

        api = APIS["course_state"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": cid}

        poll_start = time.time()
        poll_count = 0
        final_state = None

        while True:
            poll_count += 1
            resp = self.session.get(url, headers=self.api_headers, params=params)

            if resp.status_code == 200:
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
                            "step": "轮询课程生成状态",
                            "api": api["path"],
                            "status_code": 200,
                            "elapsed_ms": round(elapsed, 2),
                            "success": True,
                            "poll_count": poll_count,
                            "final_state": "SUCCESS",
                        }

                    if state not in ("GENERATING", "PENDING", "INIT", None):
                        elapsed = (time.time() - poll_start) * 1000
                        return {
                            "step": "轮询课程生成状态",
                            "api": api["path"],
                            "status_code": 200,
                            "elapsed_ms": round(elapsed, 2),
                            "success": False,
                            "poll_count": poll_count,
                            "final_state": state,
                            "error": f"异常状态: {state}",
                        }

                except (json.JSONDecodeError, AttributeError):
                    pass

            if (time.time() - poll_start) > POLL_TIMEOUT:
                elapsed = (time.time() - poll_start) * 1000
                return {
                    "step": "轮询课程生成状态",
                    "api": api["path"],
                    "status_code": resp.status_code,
                    "elapsed_ms": round(elapsed, 2),
                    "success": False,
                    "poll_count": poll_count,
                    "final_state": final_state,
                    "error": f"轮询超时 ({POLL_TIMEOUT}s)",
                }

            time.sleep(POLL_INTERVAL)

    # ------------------------------------------------------------------
    # 步骤 9a：GET profile 获取生成的真实内容
    # ------------------------------------------------------------------
    def step_fetch_generated_profile(self, course_id):
        api = APIS["get_course_profile"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": course_id}
        start = time.time()
        resp = self.session.get(url, headers=self.api_headers, params=params)
        elapsed = (time.time() - start) * 1000
        result = self._build_result("获取生成的定位内容", api["path"], resp, elapsed)

        profile_data = None
        if resp.status_code == 200:
            try:
                body = resp.json()
                profile_data = body if isinstance(body, dict) else None
            except (json.JSONDecodeError, AttributeError):
                pass
        result["profile_data"] = profile_data
        return result

    # ------------------------------------------------------------------
    # 步骤 9b：用真实生成内容 POST profile/update
    # ------------------------------------------------------------------
    def step_profile_update(self, course_id, profile_data=None):
        api = APIS["course_profile_update"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": course_id}

        if profile_data:
            payload = {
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
        else:
            payload = {"course_id": course_id}

        start = time.time()
        resp = self.session.post(
            url, headers=self.api_headers, params=params, json=payload,
        )
        elapsed = (time.time() - start) * 1000
        return self._build_result("更新课程定位详情", api["path"], resp, elapsed)

    # ==================================================================
    # 阶段二：课程大纲生成
    # ==================================================================

    # 步骤 10：进入课程大纲创建页（RSC，可选）
    def step_create_structure_page(self, course_id):
        api = APIS["create_course_structure_table"]
        url = f"{self.base_url}{api['path']}"
        params = {
            "type": "course_structure_table",
            "courseId": course_id,
            "_rsc": "",
        }
        start = time.time()
        resp = self.session.get(url, headers=self.page_headers, params=params)
        elapsed = (time.time() - start) * 1000
        return self._build_result("进入课程大纲创建页", api["path"], resp, elapsed)

    # 步骤 11：获取课程定位详情
    def step_get_profile(self, course_id):
        api = APIS["get_course_profile"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": course_id}
        start = time.time()
        resp = self.session.get(url, headers=self.api_headers, params=params)
        elapsed = (time.time() - start) * 1000
        return self._build_result("获取课程定位详情", api["path"], resp, elapsed)

    # 步骤 12：提交课程大纲生成（POST）
    def step_submit_outline(self, course_id):
        api = APIS["submit_outline"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": course_id}
        payload = build_outline_payload(course_id)
        start = time.time()
        resp = self.session.post(
            url, headers=self.api_headers, params=params, json=payload,
        )
        elapsed = (time.time() - start) * 1000
        return self._build_result("提交课程大纲生成", api["path"], resp, elapsed)

    # 步骤 13：轮询 outline_generation_state 直到 SUCCESS
    def step_poll_outline_state(self, course_id):
        api = APIS["course_state"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": course_id}

        poll_start = time.time()
        poll_count = 0
        final_state = None

        while True:
            poll_count += 1
            resp = self.session.get(url, headers=self.api_headers, params=params)

            if resp.status_code == 200:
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
                            "step": "轮询大纲生成状态",
                            "api": api["path"],
                            "status_code": 200,
                            "elapsed_ms": round(elapsed, 2),
                            "success": True,
                            "poll_count": poll_count,
                            "final_state": "SUCCESS",
                        }

                    if state not in ("GENERATING", "PENDING", "INIT", None):
                        elapsed = (time.time() - poll_start) * 1000
                        return {
                            "step": "轮询大纲生成状态",
                            "api": api["path"],
                            "status_code": 200,
                            "elapsed_ms": round(elapsed, 2),
                            "success": False,
                            "poll_count": poll_count,
                            "final_state": state,
                            "error": f"异常状态: {state}",
                        }
                except (json.JSONDecodeError, AttributeError):
                    pass

            if (time.time() - poll_start) > POLL_TIMEOUT:
                elapsed = (time.time() - poll_start) * 1000
                return {
                    "step": "轮询大纲生成状态",
                    "api": api["path"],
                    "status_code": resp.status_code,
                    "elapsed_ms": round(elapsed, 2),
                    "success": False,
                    "poll_count": poll_count,
                    "final_state": final_state,
                    "error": f"轮询超时 ({POLL_TIMEOUT}s)",
                }

            time.sleep(POLL_INTERVAL)

    # 步骤 14：获取课程大纲详情（GET）
    def step_get_outline(self, course_id):
        api = APIS["get_outline"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": course_id}
        start = time.time()
        resp = self.session.get(url, headers=self.api_headers, params=params)
        elapsed = (time.time() - start) * 1000
        result = self._build_result("获取课程大纲详情", api["path"], resp, elapsed)
        if resp.status_code == 200:
            try:
                result["body"] = resp.json()
            except (json.JSONDecodeError, AttributeError):
                pass
        return result

    # ==================================================================
    # 阶段三：授课PPT（创建 + Docmee 渲染）
    # ==================================================================

    def step_create_ppt_page(self, course_id):
        api = APIS["create_ppt_page"]
        url = f"{self.base_url}{api['path']}"
        params = {"type": "ppt", "courseId": course_id, "_rsc": ""}
        start = time.time()
        resp = self.session.get(url, headers=self.page_headers, params=params)
        elapsed = (time.time() - start) * 1000
        return self._build_result("进入PPT创建页", api["path"], resp, elapsed)

    def step_submit_deck(self, course_id):
        api = APIS["submit_deck"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": course_id}
        payload = {"course_id": course_id}
        start = time.time()
        resp = self.session.post(url, headers=self.api_headers, params=params, json=payload)
        elapsed = (time.time() - start) * 1000
        result = self._build_result("提交PPT内容生成", api["path"], resp, elapsed)
        if resp.status_code == 200:
            try:
                body = resp.json()
                result["task_id"] = body.get("meta", {}).get("task_id")
            except (json.JSONDecodeError, AttributeError):
                pass
        return result

    def step_poll_deck_state(self, course_id):
        api = APIS["course_state"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": course_id}
        poll_start = time.time()
        poll_count = 0
        final_state = None

        while True:
            poll_count += 1
            resp = self.session.get(url, headers=self.api_headers, params=params)
            if resp.status_code == 200:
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
                            "step": "轮询PPT生成状态",
                            "api": api["path"],
                            "status_code": 200,
                            "elapsed_ms": round(elapsed, 2),
                            "success": True,
                            "poll_count": poll_count,
                            "final_state": "SUCCESS",
                        }
                    if state not in ("GENERATING", "PENDING", "INIT", None):
                        elapsed = (time.time() - poll_start) * 1000
                        return {
                            "step": "轮询PPT生成状态",
                            "api": api["path"],
                            "status_code": 200,
                            "elapsed_ms": round(elapsed, 2),
                            "success": False,
                            "poll_count": poll_count,
                            "final_state": state,
                            "error": f"异常状态: {state}",
                        }
                except (json.JSONDecodeError, AttributeError):
                    pass

            if (time.time() - poll_start) > PPT_POLL_TIMEOUT:
                elapsed = (time.time() - poll_start) * 1000
                return {
                    "step": "轮询PPT生成状态",
                    "api": api["path"],
                    "status_code": resp.status_code,
                    "elapsed_ms": round(elapsed, 2),
                    "success": False,
                    "poll_count": poll_count,
                    "final_state": final_state,
                    "error": f"轮询超时 ({PPT_POLL_TIMEOUT}s)",
                }
            time.sleep(POLL_INTERVAL)

    def step_huashi_is_exported_for_it(self, course_id):
        """GET：PPT deck 的 course/state 轮询成功后，查询 newest_aippt 是否已对 IT 导出"""
        api = APIS["huashi_is_exported_for_it"]
        path = api["path"].replace("{course_id}", course_id)
        url = f"{self.base_url}{path}"
        start = time.time()
        resp = self.session.get(url, headers=self.api_headers)
        elapsed = (time.time() - start) * 1000
        return self._build_result("huashi is_exported_for_it", path, resp, elapsed)

    def step_get_deck_content(self, course_id):
        """GET deck 内容（用于生成与课程匹配的 PPT）"""
        api = APIS["get_deck"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": course_id}
        start = time.time()
        resp = self.session.get(url, headers=self.api_headers, params=params)
        elapsed = (time.time() - start) * 1000
        result = self._build_result("获取Deck内容", api["path"], resp, elapsed)
        deck_markdown = None
        if resp.status_code == 200:
            try:
                body = resp.json()
                result["body"] = body
                data = body.get("data", body)
                deck_markdown = self._extract_deck_markdown(data)
            except (json.JSONDecodeError, AttributeError):
                pass
        result["deck_markdown"] = deck_markdown
        return result

    @staticmethod
    def _extract_deck_markdown(data):
        """从 deck 响应中提取或构造 Docmee 兼容的 markdown"""
        for key in ("markdown", "outline_content_markdown"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return val

        pages = data.get("pages", [])
        if not isinstance(pages, list) or not pages:
            return None

        lines = []
        course_title = data.get("course_title", "")
        if course_title:
            lines.append(f"# {course_title}")
        for pg in pages:
            if not isinstance(pg, dict):
                continue
            content = pg.get("content", "")
            if content:
                lines.append(content)
        return "\n\n".join(lines) if lines else None

    def step_get_docmee_token(self, course_id):
        """优先通过 docmee_ppt_info 获取新鲜 token"""
        url = f"{self.base_url}/textbookly_api/v1/course/{course_id}/docmee_ppt_info"
        start = time.time()
        resp = self.session.post(
            url,
            headers=self.api_headers,
            json={"type": "aippt", "id": "", "taskId": "", "title": "", "thumbnail": ""},
        )
        elapsed = (time.time() - start) * 1000
        result = self._build_result("获取Docmee Token", "docmee/token", resp, elapsed)
        token = None
        if resp.status_code == 200:
            try:
                token = resp.json().get("data", {}).get("token")
            except (json.JSONDecodeError, AttributeError):
                pass
        result["token"] = token
        return result

    def step_docmee_random_templates(self, token):
        """Docmee 随机模板"""
        url = f"{DOCMEE_API_BASE}/api/ppt/randomTemplates"
        headers = {"Content-Type": "application/json", "token": token}
        start = time.time()
        resp = self.session.post(url, headers=headers, json={"size": 10})
        elapsed = (time.time() - start) * 1000
        result = self._build_result("获取Docmee随机模板", "docmee/randomTemplates", resp, elapsed)
        template = None
        if resp.status_code == 200:
            try:
                templates = resp.json().get("data", [])
                if isinstance(templates, list) and templates:
                    template = random.choice(templates)
            except (json.JSONDecodeError, AttributeError):
                pass
        result["template"] = template
        return result

    def step_docmee_generate_pptx(self, token, markdown_content, template_id=None):
        """Docmee 生成 PPT"""
        url = f"{DOCMEE_API_BASE}/api/ppt/generatePptx"
        headers = {"Content-Type": "application/json", "token": token}
        payload = {"outlineContentMarkdown": markdown_content}
        if template_id:
            payload["templateId"] = template_id
        start = time.time()
        resp = self.session.post(url, headers=headers, json=payload, timeout=120)
        elapsed = (time.time() - start) * 1000
        result = self._build_result("Docmee生成PPT", "docmee/generatePptx", resp, elapsed)
        ppt_data = None
        if resp.status_code == 200:
            try:
                body = resp.json()
                if body.get("code") == 0:
                    ppt_data = body.get("data", {}).get("pptInfo", body.get("data", {}))
            except (json.JSONDecodeError, AttributeError):
                pass
        result["ppt_data"] = ppt_data
        return result

    def step_save_docmee_ppt_info(self, course_id, ppt_data):
        """POST docmee_ppt_info — 保存 Docmee 生成结果到课程"""
        url = f"{self.base_url}/textbookly_api/v1/course/{course_id}/docmee_ppt_info"
        payload = {
            "type": "aippt",
            "id": ppt_data.get("id", ""),
            "taskId": ppt_data.get("id", ""),
            "title": ppt_data.get("subject") or ppt_data.get("title", ""),
            "thumbnail": ppt_data.get("coverUrl") or ppt_data.get("cover", ""),
        }
        start = time.time()
        resp = self.session.post(url, headers=self.api_headers, json=payload)
        elapsed = (time.time() - start) * 1000
        return self._build_result(
            "保存PPT信息到课程",
            f"/textbookly_api/v1/course/{{id}}/docmee_ppt_info",
            resp, elapsed,
        )

    def step_save_existing_aippt_to_course(
        self, course_id, design_id, title="", cover_url="",
    ):
        """POST docmee_ppt_info — 仅关联已有 AIPPT 设计（不经过 Docmee 渲染），与并发脚本 save_ppt_info 一致"""
        url = f"{self.base_url}/textbookly_api/v1/course/{course_id}/docmee_ppt_info"
        payload = {
            "id": design_id,
            "type": "aippt",
            "title": title or "",
            "taskId": design_id,
            "thumbnail": cover_url or "",
        }
        start = time.time()
        resp = self.session.post(url, headers=self.api_headers, json=payload)
        elapsed = (time.time() - start) * 1000
        return self._build_result(
            "关联已有AIPPT设计",
            f"/textbookly_api/v1/course/{{id}}/docmee_ppt_info",
            resp, elapsed,
        )

    # ==================================================================
    # 阶段四：教学策略（speech）+ AIPPT 导出 + 逐节 generate
    # ==================================================================

    @staticmethod
    def _extract_user_design_id_from_row(row):
        """从 design/list 单行解析 user_design_id（支持嵌套与多种命名）"""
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
                v = CoursePositionFlow._extract_user_design_id_from_row(sub)
                if v is not None:
                    return v
        return None

    @staticmethod
    def _pick_random_design_fields(body):
        """
        从 design/list 随机一行。与参考脚本 save_ppt_info 一致：
        export 用 design_id 优先取行内 id；jsapi/detail 的 user_design_id 同条数据上
        优先专用字段，否则回落为与关联 PPT 相同的 id。
        """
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
        # 参考 concurrent：design_id = picked.get("id")
        did = row.get("id") or row.get("design_id") or row.get("designId")
        uid = CoursePositionFlow._extract_user_design_id_from_row(row)
        if uid is None and did is not None:
            uid = did
        return did, uid, row

    @staticmethod
    def _coalesce_detail_user_design_id(user_design_id, design_id):
        """detail 入参：优先 user_design_id，缺省或空串时用已有作品的 design_id（勿用 not x 以免误判）"""
        if user_design_id is not None:
            if isinstance(user_design_id, str) and not user_design_id.strip():
                pass
            else:
                return user_design_id
        return design_id

    def step_get_aippt_design_list(self):
        """GET AIPPT 设计列表（page/size），并随机选定 design_id / user_design_id"""
        api = APIS["aippt_design_list"]
        url = f"{self.base_url}{api['path']}"
        list_params = api.get("params") or {"page": 1, "size": 50}
        start = time.time()
        resp = self.session.get(
            url, headers=self.api_headers, params=list_params,
        )
        elapsed = (time.time() - start) * 1000
        result = self._build_result("获取AIPPT设计列表", api["path"], resp, elapsed)
        picked_did = None
        picked_uid = None
        picked_row = None
        if resp.status_code == 200:
            try:
                body = resp.json()
                result["body"] = body
                picked_did, picked_uid, picked_row = (
                    self._pick_random_design_fields(body)
                )
            except (json.JSONDecodeError, AttributeError, TypeError):
                picked_did, picked_uid, picked_row = None, None, None
        result["picked_design_id"] = picked_did
        result["picked_design_row"] = picked_row or {}
        result["picked_user_design_id"] = self._coalesce_detail_user_design_id(
            picked_uid, picked_did,
        )
        result["success"] = bool(result.get("success") and picked_did is not None)
        return result

    def step_aippt_design_detail(self, user_design_id):
        """
        GET https://co.aippt.cn/jsapi/design/detail?user_design_id=
        仅查询字符串参数，无请求体（与浏览器 Network 一致）。
        """
        api = APIS["aippt_design_detail"]
        path = api["path"]
        missing = user_design_id is None or (
            isinstance(user_design_id, str) and not str(user_design_id).strip()
        )
        if missing:
            return {
                "step": "AIPPT设计detail",
                "api": path,
                "status_code": 0,
                "elapsed_ms": 0.0,
                "success": False,
                "response_size": 0,
                "error": "缺少 user_design_id（请检查 design/list 是否返回该字段）",
            }
        url = f"{AIPPT_CO_BASE.rstrip('/')}{path}"
        params = {"user_design_id": user_design_id}
        start = time.time()
        resp = self.session.get(
            url,
            headers={**AIPPT_JSAPI_DETAIL_HEADERS},
            params=params,
        )
        elapsed = (time.time() - start) * 1000
        result = self._build_result(
            "AIPPT设计detail",
            f"{AIPPT_CO_BASE}{path}",
            resp, elapsed,
        )
        if resp.status_code == 200:
            try:
                body = resp.json()
                result["body"] = body
                msg = (body.get("msg") or body.get("message") or "").strip()
                if msg == "作品不存在":
                    result["success"] = False
            except (json.JSONDecodeError, AttributeError, TypeError):
                pass
        return result

    def step_internal_course_info_page(self, course_id):
        """GET /internal/course-info?id=&_rsc=（RSC 页面，与浏览器教学策略链路一致）"""
        api = APIS["course_info_page"]
        url = f"{self.base_url}{api['path']}"
        params = {"id": course_id, "_rsc": ""}
        start = time.time()
        resp = self.session.get(url, headers=self.page_headers, params=params)
        elapsed = (time.time() - start) * 1000
        return self._build_result("课程信息页course-info", api["path"], resp, elapsed)

    def step_get_internal_trainer_user_course(self, course_id):
        """GET .../internal_trainer/user/course?course_id=（单次拉课程，与轮询为同一接口）"""
        api = APIS["internal_trainer_course"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": course_id}
        start = time.time()
        resp = self.session.get(url, headers=self.api_headers, params=params)
        elapsed = (time.time() - start) * 1000
        result = self._build_result(
            "获取内训师课程(单次)",
            api["path"],
            resp, elapsed,
        )
        if resp.status_code == 200:
            try:
                result["body"] = resp.json()
            except (json.JSONDecodeError, AttributeError, TypeError):
                pass
        return result

    def step_create_speech_page(self, course_id):
        api = APIS["create_speech_page"]
        url = f"{self.base_url}{api['path']}"
        params = {"type": "speech", "courseId": course_id, "_rsc": ""}
        start = time.time()
        resp = self.session.get(url, headers=self.page_headers, params=params)
        elapsed = (time.time() - start) * 1000
        return self._build_result("进入教学策略创建页", api["path"], resp, elapsed)

    def step_poll_wecourse_state(self, course_id):
        api = APIS["internal_trainer_course"]
        url = f"{self.base_url}{api['path']}"
        params = {"course_id": course_id}
        poll_start = time.time()
        poll_count = 0
        final_state = None
        last_body = None

        while True:
            poll_count += 1
            resp = self.session.get(url, headers=self.api_headers, params=params)
            if resp.status_code == 200:
                try:
                    body = resp.json()
                    last_body = body
                    state = (
                        body.get("wecourse_generation_state")
                        or body.get("data", {}).get("wecourse_generation_state")
                    )
                    final_state = state
                    if state == "SUCCESS":
                        elapsed = (time.time() - poll_start) * 1000
                        return {
                            "step": "轮询教学策略生成状态",
                            "api": api["path"],
                            "status_code": 200,
                            "elapsed_ms": round(elapsed, 2),
                            "success": True,
                            "poll_count": poll_count,
                            "final_state": "SUCCESS",
                            "course_body": body,
                        }
                    if state not in (
                        "INIT", "GENERATING", "PENDING", None,
                    ):
                        elapsed = (time.time() - poll_start) * 1000
                        return {
                            "step": "轮询教学策略生成状态",
                            "api": api["path"],
                            "status_code": 200,
                            "elapsed_ms": round(elapsed, 2),
                            "success": False,
                            "poll_count": poll_count,
                            "final_state": state,
                            "error": f"异常状态: {state}",
                            "course_body": body,
                        }
                except (json.JSONDecodeError, AttributeError, TypeError):
                    pass

            if (time.time() - poll_start) > WECOURSE_POLL_TIMEOUT:
                elapsed = (time.time() - poll_start) * 1000
                return {
                    "step": "轮询教学策略生成状态",
                    "api": api["path"],
                    "status_code": resp.status_code,
                    "elapsed_ms": round(elapsed, 2),
                    "success": False,
                    "poll_count": poll_count,
                    "final_state": final_state,
                    "error": f"轮询超时 ({WECOURSE_POLL_TIMEOUT}s)",
                    "course_body": last_body,
                }
            time.sleep(POLL_INTERVAL)

    def step_huashi_speech_enter(self, course_id):
        api = APIS["huashi_speech_enter"]
        path = api["path"].replace("{course_id}", course_id)
        url = f"{self.base_url}{path}"
        payload = build_speech_enter_payload(course_id)
        start = time.time()
        resp = self.session.post(url, headers=self.api_headers, json=payload)
        elapsed = (time.time() - start) * 1000
        return self._build_result("口播speech enter", path, resp, elapsed)

    def step_aippt_design_export(self, course_id, design_id):
        api = APIS["aippt_design_export"]
        url = f"{self.base_url}{api['path']}"
        payload = build_aippt_export_payload(course_id, design_id)
        start = time.time()
        resp = self.session.post(url, headers=self.api_headers, json=payload)
        elapsed = (time.time() - start) * 1000
        return self._build_result("AIPPT设计导出", api["path"], resp, elapsed)

    @staticmethod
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

    @staticmethod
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

    @staticmethod
    def _speech_section_ids_from_course(course_body, limit):
        """从课程响应中提取可用于 speech generate 的 section ID（跳过 directory/chapter）"""
        sections = _find_sections_recursive(course_body)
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

    def _collect_section_ids(self, course_body, deck_body, limit):
        ids = self._section_ids_from_deck_body(deck_body, limit)
        if len(ids) < limit:
            extra = self._section_ids_from_course_body(course_body, limit)
            for e in extra:
                if e not in ids:
                    ids.append(e)
                if len(ids) >= limit:
                    break
        return ids[:limit]

    def step_speech_section_teaching_logic_generate(self, course_id, section_id):
        path = (
            f"/textbookly_api/v1/huashi/course/{course_id}/speech/section/"
            f"{section_id}/teaching_logic/generate"
        )
        url = f"{self.base_url}{path}"
        start = time.time()
        resp = self.session.post(
            url, headers=self.api_headers,
            json={"teaching_strategy": "knowledge"},
        )
        elapsed = (time.time() - start) * 1000
        result = self._build_result(
            f"口播节教学策略generate[{section_id}]",
            path,
            resp, elapsed,
        )
        if resp.status_code == 200:
            try:
                result["body"] = resp.json()
            except (json.JSONDecodeError, ValueError):
                pass
        return result

    def step_speech_update(self, course_id, sections_data):
        """PUT .../speech/update — 保存教学策略 + 口播内容"""
        path = (
            f"/textbookly_api/v1/huashi/course/{course_id}/speech/update"
        )
        url = f"{self.base_url}{path}"
        payload = {"sections": sections_data}
        start = time.time()
        resp = self.session.put(url, headers=self.api_headers, json=payload)
        elapsed = (time.time() - start) * 1000
        return self._build_result("保存口播speech update", path, resp, elapsed)

    # ------------------------------------------------------------------
    # 阶段五：视频课生成
    # ------------------------------------------------------------------
    def step_create_supporting_materials_page(self, course_id):
        """GET /internal/create?type=supporting_materials&courseId=&_rsc"""
        api = APIS["create_supporting_materials_page"]
        url = f"{self.base_url}{api['path']}"
        params = {
            "type": "supporting_materials",
            "courseId": course_id,
            "_rsc": "1ltpi",
        }
        start = time.time()
        resp = self.session.get(url, headers=self.page_headers, params=params)
        elapsed = (time.time() - start) * 1000
        return self._build_result(
            "辅助材料页(视频课)", api["path"], resp, elapsed,
        )

    def step_huashi_speech_get(self, course_id):
        """GET .../huashi/course/{course_id}/speech"""
        path = f"/textbookly_api/v1/huashi/course/{course_id}/speech"
        url = f"{self.base_url}{path}"
        start = time.time()
        resp = self.session.get(url, headers=self.api_headers)
        elapsed = (time.time() - start) * 1000
        result = self._build_result("获取speech数据", path, resp, elapsed)
        if resp.status_code == 200:
            try:
                result["body"] = resp.json()
            except (json.JSONDecodeError, ValueError):
                pass
        return result

    def step_set_instructor(self, course_id, instructor=None):
        """PUT .../course/{course_id}/instructor — 设置课程讲师"""
        path = f"/textbookly_api/v1/course/{course_id}/instructor"
        url = f"{self.base_url}{path}"
        payload = instructor or INSTRUCTOR_WANG_PAYLOAD
        start = time.time()
        resp = self.session.put(url, headers=self.api_headers, json=payload)
        elapsed = (time.time() - start) * 1000
        return self._build_result("设置讲师(王老师)", path, resp, elapsed)

    def step_voice_generation(self, course_id):
        """POST .../internal_trainer/course/{course_id}/voice/generation"""
        path = (
            f"/textbookly_api/v1/internal_trainer/course/"
            f"{course_id}/voice/generation"
        )
        url = f"{self.base_url}{path}"
        start = time.time()
        resp = self.session.post(url, headers=self.api_headers, json={})
        elapsed = (time.time() - start) * 1000
        return self._build_result("触发视频课生成", path, resp, elapsed)

    def step_poll_voice_state(self, course_id):
        """轮询 GET /textbookly_api/v1/course/{course_id} 的 voice_state 直到 generated"""
        path = f"/textbookly_api/v1/course/{course_id}"
        url = f"{self.base_url}{path}"
        params = {}
        poll_start = time.time()
        poll_count = 0
        final_state = None

        while True:
            poll_count += 1
            resp = self.session.get(url, headers=self.api_headers)
            if resp.status_code == 200:
                try:
                    body = resp.json()
                    data = body.get("data", body)
                    uc = (
                        data.get("user_course")
                        if isinstance(data, dict) else None
                    )
                    state = (
                        uc.get("voice_state")
                        if isinstance(uc, dict) else None
                    )
                    final_state = state
                    if state == "generated":
                        elapsed = (time.time() - poll_start) * 1000
                        return {
                            "step": "轮询视频课voice_state",
                            "api": path,
                            "status_code": 200,
                            "elapsed_ms": round(elapsed, 2),
                            "success": True,
                            "poll_count": poll_count,
                            "final_state": "generated",
                            "response_size": len(resp.content),
                        }
                    if state not in (
                        "generating", "pending", "init", None,
                    ):
                        elapsed = (time.time() - poll_start) * 1000
                        return {
                            "step": "轮询视频课voice_state",
                            "api": path,
                            "status_code": 200,
                            "elapsed_ms": round(elapsed, 2),
                            "success": False,
                            "poll_count": poll_count,
                            "final_state": state,
                            "error": f"异常状态: {state}",
                            "response_size": len(resp.content),
                        }
                except (json.JSONDecodeError, AttributeError, TypeError):
                    pass

            if (time.time() - poll_start) > VOICE_POLL_TIMEOUT:
                elapsed = (time.time() - poll_start) * 1000
                return {
                    "step": "轮询视频课voice_state",
                    "api": path,
                    "status_code": resp.status_code,
                    "elapsed_ms": round(elapsed, 2),
                    "success": False,
                    "poll_count": poll_count,
                    "final_state": final_state,
                    "error": f"轮询超时 ({VOICE_POLL_TIMEOUT}s)",
                    "response_size": len(resp.content),
                }
            time.sleep(POLL_INTERVAL)

    @staticmethod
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
                    for key in (
                        "speech_sections", "speechSections", "sections",
                    ):
                        arr = v.get(key)
                        if isinstance(arr, list) and arr:
                            return arr
        return None

    def step_speech_section_generate(self, course_id, section_id):
        path = (
            f"/textbookly_api/v1/huashi/course/{course_id}/speech/section/"
            f"{section_id}/generate"
        )
        url = f"{self.base_url}{path}"
        start = time.time()
        resp = self.session.post(url, headers=self.api_headers, json={})
        elapsed = (time.time() - start) * 1000
        result = self._build_result(
            f"口播节generate[{section_id}]",
            path,
            resp, elapsed,
        )
        if resp.status_code == 200:
            try:
                result["body"] = resp.json()
            except (json.JSONDecodeError, ValueError):
                pass
        return result

    # ------------------------------------------------------------------
    # 完整流程
    # ------------------------------------------------------------------
    def run_full_flow(self, course_id=None):
        results = []
        key_results = []
        flow_start = time.time()

        self._log("开始 → 获取用户信息")
        r1 = self.step_get_user_info()
        results.append(r1)
        key_results.append(r1)

        # 步骤 2、3 为 Next.js RSC 页面，纯 API 测试时可能 500，标为可选
        r2 = self.step_get_course_info()
        r2["optional"] = True
        results.append(r2)

        r3 = self.step_create_position_table()
        r3["optional"] = True
        results.append(r3)

        self._log("阶段一 → 提交课程定位表")
        r4 = self.step_submit_profile(course_id=course_id)
        results.append(r4)
        key_results.append(r4)

        target_id = course_id or self.course_id
        self._log("阶段一 → 轮询定位表生成状态...")
        r5 = self.step_poll_state(course_id=target_id)
        results.append(r5)
        key_results.append(r5)

        if r5.get("success") and target_id:
            self._log("阶段一 → 获取定位内容")
            r9a = self.step_fetch_generated_profile(target_id)
            results.append(r9a)
            key_results.append(r9a)

            profile_data = r9a.get("profile_data")
            r9b = self.step_profile_update(target_id, profile_data=profile_data)
            results.append(r9b)
            key_results.append(r9b)

            # ==== 阶段一结束，检查是否需要提前停止 ====
            if STOP_AFTER_PHASE == 1:
                return self._build_flow_result(
                    results, key_results, target_id, flow_start,
                )

            # ==== 阶段二：课程大纲生成 ====
            self._log("阶段二 → 提交课程大纲")
            r10 = self.step_create_structure_page(target_id)
            r10["optional"] = True
            results.append(r10)

            r11 = self.step_get_profile(target_id)
            results.append(r11)
            key_results.append(r11)

            r12 = self.step_submit_outline(target_id)
            results.append(r12)
            key_results.append(r12)

            self._log("阶段二 → 轮询大纲生成状态...")
            r13 = self.step_poll_outline_state(target_id)
            results.append(r13)
            key_results.append(r13)

            if r13.get("success"):
                r14 = self.step_get_outline(target_id)
                results.append(r14)
                key_results.append(r14)

                outline_data = None
                if r14.get("success"):
                    try:
                        outline_data = r14.get("body")
                    except Exception:
                        pass

                # ==== 阶段二结束，检查是否需要提前停止 ====
                if STOP_AFTER_PHASE == 2:
                    return self._build_flow_result(
                        results, key_results, target_id, flow_start,
                    )

                # ==== 阶段三：授课PPT ====
                self._log("阶段三 → 提交PPT生成")
                r_ppt_page = self.step_create_ppt_page(target_id)
                r_ppt_page["optional"] = True
                results.append(r_ppt_page)

                r_deck = self.step_submit_deck(target_id)
                results.append(r_deck)
                key_results.append(r_deck)

                self._log("阶段三 → 轮询PPT生成状态...")
                r_deck_poll = self.step_poll_deck_state(target_id)
                results.append(r_deck_poll)
                key_results.append(r_deck_poll)

                # 步骤二：随机关联 AIPPT 设计 + Docmee 生成 PPT
                if r_deck_poll.get("success"):
                    r_is_exp = self.step_huashi_is_exported_for_it(target_id)
                    results.append(r_is_exp)
                    key_results.append(r_is_exp)

                    r_designs = self.step_get_aippt_design_list()
                    results.append(r_designs)
                    key_results.append(r_designs)
                    chosen_design_id = r_designs.get("picked_design_id")
                    chosen_user_design_id = r_designs.get("picked_user_design_id")

                    if r_designs.get("success") and chosen_design_id:
                        row = r_designs.get("picked_design_row") or {}
                        r_save = None

                        if USE_EXISTING_AIPPT_SKIP_DOCMEE:
                            title = (
                                row.get("name")
                                or row.get("title")
                                or row.get("subject")
                                or ""
                            )
                            cover = (
                                row.get("cover_url")
                                or row.get("coverUrl")
                                or row.get("thumbnail")
                                or row.get("cover")
                                or ""
                            )
                            r_save = self.step_save_existing_aippt_to_course(
                                target_id,
                                chosen_design_id,
                                title,
                                cover,
                            )
                            results.append(r_save)
                            key_results.append(r_save)
                        else:
                            r_deck_content = self.step_get_deck_content(target_id)
                            results.append(r_deck_content)
                            key_results.append(r_deck_content)

                            deck_md = r_deck_content.get("deck_markdown", "")
                            r_token = self.step_get_docmee_token(target_id)
                            results.append(r_token)
                            key_results.append(r_token)

                            docmee_token = r_token.get("token")
                            if docmee_token and deck_md:
                                r_tmpl = self.step_docmee_random_templates(
                                    docmee_token,
                                )
                                results.append(r_tmpl)
                                key_results.append(r_tmpl)
                                template_id = (
                                    (r_tmpl.get("template") or {}).get("id")
                                )

                                r_pptx = self.step_docmee_generate_pptx(
                                    docmee_token, deck_md, template_id,
                                )
                                results.append(r_pptx)
                                key_results.append(r_pptx)

                                ppt_data = r_pptx.get("ppt_data")
                                if ppt_data:
                                    r_save = self.step_save_docmee_ppt_info(
                                        target_id, ppt_data,
                                    )
                                    results.append(r_save)
                                    key_results.append(r_save)

                        # ==== 阶段三结束，检查是否需要提前停止 ====
                        if STOP_AFTER_PHASE == 3:
                            return self._build_flow_result(
                                results, key_results, target_id,
                                flow_start,
                            )

                        # ==== 阶段四：教学策略 + 导出 + 口播逐节 generate ====
                        self._log("阶段四 → 教学策略生成")
                        if r_save and r_save.get("success"):
                            uid_detail = self._coalesce_detail_user_design_id(
                                chosen_user_design_id,
                                chosen_design_id,
                            )
                            r_design_detail = self.step_aippt_design_detail(
                                uid_detail,
                            )
                            results.append(r_design_detail)
                            key_results.append(r_design_detail)

                            r_course_info = self.step_internal_course_info_page(
                                target_id,
                            )
                            r_course_info["optional"] = True
                            results.append(r_course_info)

                            r_it_course_once = (
                                self.step_get_internal_trainer_user_course(
                                    target_id,
                                )
                            )
                            results.append(r_it_course_once)
                            key_results.append(r_it_course_once)

                            # enter 必须在 poll 前（初始化口播）
                            r_speech_enter = self.step_huashi_speech_enter(
                                target_id,
                            )
                            results.append(r_speech_enter)
                            key_results.append(r_speech_enter)

                            # export 必须在 poll 前（触发 PPT 图片渲染，
                            # 后端据此把 wecourse_generation_state → SUCCESS）
                            r_export = None
                            if r_speech_enter.get("success"):
                                r_export = self.step_aippt_design_export(
                                    target_id, chosen_design_id,
                                )
                                results.append(r_export)
                                key_results.append(r_export)

                            r_speech_page = self.step_create_speech_page(
                                target_id,
                            )
                            r_speech_page["optional"] = True
                            results.append(r_speech_page)

                            # export 后直接拉 deck + 课程获取 sections，
                            # wecourse_generation_state 与口播生成无关，不再阻塞
                            if r_export and r_export.get("success"):
                                r_course_for_secs = (
                                    self.step_get_internal_trainer_user_course(
                                        target_id,
                                    )
                                )
                                r_course_for_secs["step"] = (
                                    "获取内训师课程(取sections)"
                                )
                                results.append(r_course_for_secs)
                                key_results.append(r_course_for_secs)

                                course_b = r_course_for_secs.get("body")
                                section_ids = self._speech_section_ids_from_course(
                                    course_b,
                                    SPEECH_SECTION_GENERATE_FIRST_N,
                                )

                                for sid in section_ids:
                                    r_tl = (
                                        self.step_speech_section_teaching_logic_generate(
                                            target_id, sid,
                                        )
                                    )
                                    results.append(r_tl)
                                    key_results.append(r_tl)
                                    r_sg = (
                                        self.step_speech_section_generate(
                                            target_id, sid,
                                        )
                                    )
                                    results.append(r_sg)
                                    key_results.append(r_sg)

                                # 生成完毕后再拉课程获取 sections，PUT 保存
                                r_course_final = (
                                    self.step_get_internal_trainer_user_course(
                                        target_id,
                                    )
                                )
                                r_course_final["step"] = (
                                    "获取内训师课程(生成后)"
                                )
                                results.append(r_course_final)

                                sections_data = (
                                    self._extract_sections_for_update(
                                        r_course_final.get("body"),
                                    )
                                )
                                if sections_data:
                                    r_update = self.step_speech_update(
                                        target_id, sections_data,
                                    )
                                    results.append(r_update)
                                    key_results.append(r_update)

                                # ==== 阶段四结束，检查是否需要提前停止 ====
                                if STOP_AFTER_PHASE == 4:
                                    return self._build_flow_result(
                                        results, key_results,
                                        target_id, flow_start,
                                    )

                                # ==== 阶段五：视频课生成 ====
                                self._log("阶段五 → 视频课生成")
                                r_sm_page = (
                                    self.step_create_supporting_materials_page(
                                        target_id,
                                    )
                                )
                                r_sm_page["optional"] = True
                                results.append(r_sm_page)

                                r_speech_get = self.step_huashi_speech_get(
                                    target_id,
                                )
                                results.append(r_speech_get)
                                key_results.append(r_speech_get)

                                r_instructor = self.step_set_instructor(
                                    target_id,
                                )
                                results.append(r_instructor)
                                key_results.append(r_instructor)

                                r_voice = self.step_voice_generation(
                                    target_id,
                                )
                                results.append(r_voice)
                                key_results.append(r_voice)

                                if r_voice.get("success"):
                                    self._log(
                                        "阶段五 → 轮询voice_state..."
                                    )
                                    r_voice_poll = (
                                        self.step_poll_voice_state(
                                            target_id,
                                        )
                                    )
                                    results.append(r_voice_poll)
                                    key_results.append(r_voice_poll)

        self._log("流程结束")
        return self._build_flow_result(
            results, key_results, target_id, flow_start,
        )

    def _build_flow_result(
        self, results, key_results, target_id, flow_start,
    ):
        phase_names = {
            1: "课程定位表",
            2: "课程定位表 + 大纲",
            3: "课程定位表 + 大纲 + PPT",
            4: "课程定位表 + 大纲 + PPT + 教学策略",
        }
        if STOP_AFTER_PHASE in phase_names:
            flow_label = phase_names[STOP_AFTER_PHASE]
        else:
            flow_label = "课程定位表 + 大纲 + PPT + 教学策略 + 口播节"
        total_elapsed = (time.time() - flow_start) * 1000
        return {
            "flow": flow_label,
            "total_elapsed_ms": round(total_elapsed, 2),
            "steps": results,
            "all_success": all(r["success"] for r in key_results),
            "course_id": self.course_id or target_id,
        }

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------
    @staticmethod
    def _build_result(step_name, api_path, resp, elapsed_ms):
        return {
            "step": step_name,
            "api": api_path,
            "status_code": resp.status_code,
            "elapsed_ms": round(elapsed_ms, 2),
            "success": 200 <= resp.status_code < 300,
            "response_size": len(resp.content),
        }


# ------------------------------------------------------------------
# 独立运行入口
# ------------------------------------------------------------------
def _find_sections_recursive(obj, depth=0):
    """递归查找响应体中第一个包含 sections 列表的位置"""
    if depth > 10 or not isinstance(obj, dict):
        return None
    for key in ("speech_sections", "speechSections", "sections"):
        arr = obj.get(key)
        if isinstance(arr, list) and arr and isinstance(arr[0], dict):
            return arr
    for v in obj.values():
        if isinstance(v, dict):
            found = _find_sections_recursive(v, depth + 1)
            if found:
                return found
        elif isinstance(v, list):
            for item in v[:5]:
                if isinstance(item, dict):
                    found = _find_sections_recursive(item, depth + 1)
                    if found:
                        return found
    return None


def _print_sections_speech(result):
    """打印前 N 节的授课逻辑与演讲稿内容"""
    sections_body = None
    for s in reversed(result.get("steps", [])):
        if s.get("step") == "获取内训师课程(生成后)" and s.get("body"):
            sections_body = s["body"]
            break
    if not sections_body:
        return

    sections = _find_sections_recursive(sections_body)
    if not sections:
        return

    print(f"\n{'=' * 70}")
    print(f"  演讲稿前五页内容（共找到 {len(sections)} 个 section 条目）")
    print(f"{'=' * 70}")
    page_num = 0
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        sec_type = sec.get("type", "")
        if sec_type in ("directory", "chapter"):
            continue
        page_num += 1
        if page_num > SPEECH_SECTION_GENERATE_FIRST_N:
            break
        title = sec.get("title") or sec.get("name") or "(无标题)"
        speech = sec.get("speech") or ""
        teaching_logic = (
            sec.get("teaching_logic")
            or sec.get("teachingLogic")
            or sec.get("teaching_strategy_content")
            or ""
        )
        print(f"\n  --- 第 {page_num} 页: {title} ---")
        if teaching_logic:
            preview = teaching_logic[:200]
            if len(teaching_logic) > 200:
                preview += "..."
            print(f"  [授课逻辑] {preview}")
        else:
            print("  [授课逻辑] (空)")
        if speech:
            preview = speech[:300]
            if len(speech) > 300:
                preview += "..."
            print(f"  [演讲稿]   {preview}")
        else:
            print("  [演讲稿]   (空)")
    if page_num == 0:
        sample = sections[0] if sections else {}
        print(f"  (未匹配到内容节) 第一条 keys: {list(sample.keys())[:10]}")
        print(f"  第一条 type={sample.get('type')!r}")


if __name__ == "__main__":
    flow = CoursePositionFlow()
    result = flow.run_full_flow()

    print(f"\n{'=' * 70}")
    print(f"  流程: {result['flow']}")
    print(f"  课程 ID: {result.get('course_id', '-')}")
    print(f"  总耗时: {result['total_elapsed_ms']} ms")
    print(f"  全部成功: {result['all_success']}")
    print(f"{'=' * 70}")
    for s in result["steps"]:
        tag = "PASS" if s["success"] else "FAIL"
        extra = ""
        if "poll_count" in s:
            extra = f" | 轮询 {s['poll_count']} 次 | 最终状态: {s.get('final_state', '-')}"
        if "error" in s:
            extra += f" | 错误: {s['error']}"
        print(f"  [{tag}] {s['step']:20s} | {s['elapsed_ms']:>10.2f} ms | HTTP {s['status_code']}{extra}")

    _print_sections_speech(result)
    print()
