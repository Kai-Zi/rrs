"""全局配置"""

import random

BASE_URL = "https://renrenshiai.com"

# 鉴权 Token
AUTH_TOKEN = (
    "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    ".eyJzdWIiOiJhN2FlZTU0Ni0yMDA2LTQ5YzUtYjI3Mi1jZTFhMDA3ZWViMmQiLCJleHAiOjE3ODAzOTczNzl9"
    ".nqDgBENdQ5jrx9tIeXexqULw67ivrDu67hcKWITYojE"
)

# 通用请求头
DEFAULT_HEADERS = {
    "User-Agent": "RRS-PerfTest/1.0",
    "Accept": "text/x-component",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "RSC": "1",
    "Next-Router-State-Tree": "",
    "Next-URL": "/internal/course-info",
}

# API 请求头（用于后端 API 接口）
API_HEADERS = {
    "User-Agent": "RRS-PerfTest/1.0",
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Authorization": AUTH_TOKEN,
}

# 并发测试默认参数（Locust 虚拟用户数 = 并发任务数）
DEFAULT_USERS = 1
DEFAULT_SPAWN_RATE = 2
DEFAULT_RUN_TIME = "60s"

# 轮询配置
POLL_INTERVAL = 2          # 状态轮询间隔（秒）
POLL_TIMEOUT = 1800         # 状态轮询超时（秒）
PPT_POLL_TIMEOUT = 2400     # PPT生成轮询超时（秒），PPT生成较慢
WECOURSE_POLL_TIMEOUT = 300  # 教学策略 wecourse_generation_state 轮询超时（秒）
VOICE_POLL_TIMEOUT = 600     # 视频课 voice_state 轮询超时（秒），视频合成较慢
SPEECH_SECTION_GENERATE_FIRST_N = 5  # 口播逐节 generate：前 N 页（节）

# True：design/list 随机选一条已有 AIPPT，直接 docmee_ppt_info 关联，跳过 Deck→Docmee 渲染（便于用已有图走教学策略）
# False：仍按原流程拉 Deck Markdown → Docmee generatePptx → 再保存
USE_EXISTING_AIPPT_SKIP_DOCMEE = True

# 流程执行到指定阶段后停止
# 生效入口：python -m flows.flow_course_position、batch_run、以及下方 Locust 主流程任务
# 可选值：
#   0 或 None — 不限制，执行全部阶段
#   1 — 仅 课程定位表
#   2 — 课程定位表 + 课程大纲
#   3 — 课程定位表 + 课程大纲 + 授课PPT
#   4 — 课程定位表 + 课程大纲 + 授课PPT + 教学策略
#   5 — 全部（含视频课生成）
STOP_AFTER_PHASE = 3

# 普通 HTTP（除 stream / 已单独指定 timeout 的请求）默认超时，避免无限挂起
HTTP_CONNECT_TIMEOUT = 30
HTTP_READ_TIMEOUT = 120

# Stream 接口读超时（秒，连接建立后等待每块数据的超时）
STREAM_CONNECT_TIMEOUT = 30
STREAM_READ_TIMEOUT = 600

# Docmee（文多多）外部 API
DOCMEE_API_BASE = "https://api.docmee.cn"

# AIPPT 协同站 jsapi（浏览器里 detail 实际域名，与人人师主站不同）
AIPPT_CO_BASE = "https://co.aippt.cn"

# GET /jsapi/design/detail 专用请求头（仅 query，无 body）
AIPPT_JSAPI_DETAIL_HEADERS = {
    "User-Agent": "RRS-PerfTest/1.0",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

# 性能看板服务配置
DASHBOARD_HOST = "0.0.0.0"
DASHBOARD_PORT = 5050

# ============================================================
# 接口定义
# ============================================================

APIS = {
    "user_info": {
        "name": "获取用户信息",
        "method": "GET",
        "path": "/textbookly_api/users",
    },
    "course_info": {
        "name": "获取课程信息页面",
        "method": "GET",
        "path": "/internal/course-info",
        "params": {"_rsc": ""},
    },
    "create_course_position_table": {
        "name": "创建课程定位表",
        "method": "GET",
        "path": "/internal/create",
        "params": {"type": "course_position_table", "_rsc": ""},
    },
    "course_state": {
        "name": "查询课程生成状态",
        "method": "GET",
        "path": "/textbookly_api/v1/internal_trainer/user/course/state",
    },
    "course_profile": {
        "name": "提交课程定位表参数",
        "method": "POST",
        "path": "/textbookly_api/v1/internal_trainer/user/course/profile",
    },
    "profile_background_stream": {
        "name": "课程背景流式生成",
        "method": "POST",
        "path": "/textbookly_api/v1/internal_trainer/user/course/profile/background/stream",
    },
    "profile_audience_analysis_stream": {
        "name": "受众分析流式生成",
        "method": "POST",
        "path": "/textbookly_api/v1/internal_trainer/user/course/profile/audience_analysis/stream",
    },
    "profile_learning_objectives_stream": {
        "name": "学习目标流式生成",
        "method": "POST",
        "path": "/textbookly_api/v1/internal_trainer/user/course/profile/learning_objectives/stream",
    },
    "course_profile_update": {
        "name": "更新课程定位详情",
        "method": "POST",
        "path": "/textbookly_api/v1/internal_trainer/user/course/profile/update",
    },
    "get_course_profile": {
        "name": "获取课程定位详情",
        "method": "GET",
        "path": "/textbookly_api/v1/internal_trainer/user/course/profile",
    },
    # ---- 课程大纲阶段 ----
    "create_course_structure_table": {
        "name": "进入课程大纲创建页",
        "method": "GET",
        "path": "/internal/create",
    },
    "submit_outline": {
        "name": "提交课程大纲生成",
        "method": "POST",
        "path": "/textbookly_api/v1/internal_trainer/user/course/outline",
    },
    "get_outline": {
        "name": "获取课程大纲详情",
        "method": "GET",
        "path": "/textbookly_api/v1/internal_trainer/user/course/outline",
    },
    # ---- 授课PPT阶段 ----
    "submit_deck": {
        "name": "提交PPT内容生成",
        "method": "POST",
        "path": "/textbookly_api/v1/internal_trainer/user/course/deck",
    },
    "get_deck": {
        "name": "获取PPT页面内容",
        "method": "GET",
        "path": "/textbookly_api/v1/internal_trainer/user/course/deck",
    },
    "create_ppt_page": {
        "name": "进入PPT创建页",
        "method": "GET",
        "path": "/internal/create",
    },
    "aippt_design_list": {
        "name": "获取已有AIPPT设计列表",
        "method": "GET",
        "path": "/textbookly_api/third_party/aippt/design/list",
        # 与并发测试脚本一致：分页拉取，data.list 为设计行
        "params": {"page": 1, "size": 50},
    },
    "generating_page": {
        "name": "PPT生成中页面",
        "method": "GET",
        "path": "/internal/generating",
    },
    # ---- 教学策略 / 口播（speech）----
    "course_info_page": {
        "name": "课程信息 RSC 页（教学策略链路前置）",
        "method": "GET",
        # 查询参数：id=course_id、_rsc=（与浏览器一致，无 JSON 请求体）
        "path": "/internal/course-info",
    },
    "create_speech_page": {
        "name": "进入教学策略创建页",
        "method": "GET",
        "path": "/internal/create",
    },
    "internal_trainer_course": {
        "name": "内训师课程详情",
        "method": "GET",
        "path": "/textbookly_api/v1/internal_trainer/user/course",
    },
    "huashi_is_exported_for_it": {
        "name": "newest_aippt 是否已对 IT 导出",
        "method": "GET",
        "path": (
            "/textbookly_api/v1/huashi/course/{course_id}/"
            "newest_aippt/resource/is_exported_for_it"
        ),
    },
    "huashi_speech_enter": {
        "name": "口播 speech enter（export 前）",
        "method": "POST",
        # 实际 URL：/textbookly_api/v1/huashi/course/{course_id}/speech/enter
        "path": "/textbookly_api/v1/huashi/course/{course_id}/speech/enter",
    },
    "aippt_design_export": {
        "name": "AIPPT设计导出",
        "method": "POST",
        "path": "/textbookly_api/third_party/aippt/design/export",
    },
    "aippt_design_detail": {
        "name": "AIPPT co.aippt.cn 设计详情",
        "method": "GET",
        # 完整 URL = AIPPT_CO_BASE + path（勿拼到人人师 BASE_URL）
        "path": "/jsapi/design/detail",
    },
    "huashi_speech_update": {
        "name": "保存口播/教学策略内容",
        "method": "PUT",
        "path": "/textbookly_api/v1/huashi/course/{course_id}/speech/update",
    },
    # ---- 视频课生成 ----
    "create_supporting_materials_page": {
        "name": "辅助材料创建页（视频课前置）",
        "method": "GET",
        "path": "/internal/create",
    },
    "huashi_speech_get": {
        "name": "获取 speech 数据",
        "method": "GET",
        "path": "/textbookly_api/v1/huashi/course/{course_id}/speech",
    },
    "course_instructor": {
        "name": "设置课程讲师",
        "method": "PUT",
        "path": "/textbookly_api/v1/course/{course_id}/instructor",
    },
    "voice_generation": {
        "name": "触发视频课语音生成",
        "method": "POST",
        "path": "/textbookly_api/v1/internal_trainer/course/{course_id}/voice/generation",
    },
    "course_detail": {
        "name": "课程详情（含 voice_state）",
        "method": "GET",
        "path": "/textbookly_api/v1/course/{course_id}",
    },
}

# ============================================================
# 课程定位表 Profile 请求体模板
# ============================================================

PROFILE_PAYLOAD_TEMPLATE = {
    "class_id": "6259b944-7f24-4866-8b37-2bdb47af15fd",
    "organization_id": "21e8ef0b-fcdc-477f-adcb-4c879f1c579e",
    "profile_params": {
        "company_introduction": "",
        "course_topic": "",
        "course_duration": 0,
        "course_language": "Chinese",
        "profile_generation_enable_network_search": True,
        "profile_generation_reference_file_ids": [],
    },
}

# ============================================================
# 随机课程数据池（company_introduction + course_topic 配对）
# ============================================================

COURSE_DATA_POOL = [
    ("致力于培养儿童对古诗词的兴趣", "古代诗歌辞赋"),
    ("专注于中小学语文素养提升的教育机构", "现代散文鉴赏与写作"),
    ("以经典阅读为核心的少儿文学教育品牌", "唐宋诗词精读"),
    ("面向青少年的创意写作培训中心", "故事创作与叙事技巧"),
    ("培养儿童学数学的兴趣", "数学启蒙"),
    ("专注于青少年逻辑思维训练的教育平台", "趣味数学与逻辑推理"),
    ("以STEM教育为核心的科技创新学院", "少儿编程与算法思维"),
    ("面向K12的理科综合辅导机构", "初中物理实验探究"),
    ("为中小企业提供一站式管理咨询服务", "团队管理与领导力提升"),
    ("深耕企业人才发展的专业培训公司", "新员工入职培训体系设计"),
    ("专注于企业数字化转型的咨询机构", "数字化转型战略与实施"),
    ("为制造业企业提供精益管理解决方案", "精益生产与流程优化"),
    ("国内领先的IT职业技能培训平台", "Python数据分析实战"),
    ("专注于设计师职业发展的在线学习社区", "UI/UX设计方法论"),
    ("面向新媒体从业者的运营培训机构", "短视频运营与内容策划"),
    ("致力于提升职场人士沟通能力的培训品牌", "高效沟通与商务演讲"),
    ("服务于金融行业的专业培训学院", "金融风控与合规管理"),
    ("面向医疗健康行业的继续教育平台", "临床护理质量管理"),
    ("专注于餐饮行业人才培养的职业学校", "中式烹饪技法与菜品研发"),
    ("为物流行业提供供应链管理培训", "仓储管理与物流效率提升"),
    ("倡导快乐教育的少儿艺术培训中心", "儿童创意美术"),
    ("以音乐启蒙为特色的少儿教育品牌", "钢琴启蒙与乐理基础"),
    ("专注于青少年体适能训练的体育机构", "青少年篮球技术提升"),
    ("面向亲子家庭的自然教育探索营地", "自然观察与生态科普"),
    ("为企业提供安全生产培训的专业机构", "生产安全与应急管理"),
    ("面向建筑行业的安全管理培训中心", "建筑施工安全规范"),
    ("致力于食品安全培训的第三方服务商", "食品安全管理体系"),
    ("专注于网络安全人才培养的教育平台", "网络安全攻防实战"),
    ("帮助企业提升营销能力的商业培训机构", "社群营销与私域运营"),
    ("专注于B2B销售技能提升的培训品牌", "大客户销售策略"),
    ("为电商从业者提供实战培训的教育公司", "直播电商运营实战"),
    ("面向零售行业的门店管理培训机构", "门店运营与客户体验管理"),
]


def build_random_profile_payload():
    """生成随机的课程定位表 Profile 请求体"""
    intro, topic = random.choice(COURSE_DATA_POOL)
    return {
        "class_id": PROFILE_PAYLOAD_TEMPLATE["class_id"],
        "organization_id": PROFILE_PAYLOAD_TEMPLATE["organization_id"],
        "profile_params": {
            "company_introduction": intro,
            "course_topic": topic,
            "course_duration": 0,
            "course_language": "Chinese",
            "profile_generation_enable_network_search": True,
            "profile_generation_reference_file_ids": [],
        },
    }


def build_outline_payload(course_id):
    """构建 POST outline 请求体"""
    return {
        "courseId": course_id,
        "outline_generation_enable_network_search": True,
        "outline_generation_reference_file_ids": [],
        "outline_template_type": "general",
        "ppt_page_range": "HALF_DAY",
    }


def build_speech_enter_payload(course_id):
    """POST .../huashi/course/{id}/speech/enter 请求体"""
    return {
        "course_id": course_id,
        "companion_generation_reference_file_ids": [],
        "companion_generation_slide_deck_version_choice": "ONLINE_PPT",
    }


INSTRUCTOR_WANG_PAYLOAD = {
    "id": "06ddf1c2-d3ad-4276-af3c-a0906fa55104",
    "name": "王老师",
    "gender": "female",
    "audio_demo_url": "",
    "brief_summary": "",
    "classification": "personality",
    "desc": "拥有丰富教学经验的老师",
    "is_default": False,
    "is_free": True,
    "language": "Chinese",
    "language_level": "a1",
    "life_stage": "youth",
    "opening_lines": [],
    "role": "instructor",
    "style_labels": [],
    "system": "enterprise_training",
    "user_id": None,
    "visual": {},
    "voice": {"voice_id": "Orus", "voice_source": None, "bytedance_voice_id": None},
}


def build_aippt_export_payload(course_id, design_id):
    """POST /third_party/aippt/design/export 请求体"""
    did = design_id
    if isinstance(did, str) and did.isdigit():
        did = int(did)
    return {
        "course_id": course_id,
        "design_id": did,
        "edit": True,
        "files_to_zip": False,
        "format": "png",
    }
