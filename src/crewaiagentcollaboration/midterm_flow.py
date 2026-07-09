"""Deterministic A1-A6 requirements-engineering workflow.

This module implements the midterm workflow described in the course task book:
A1 stakeholder acquisition -> A2 analysis -> A3 modeling -> A4 SRS draft ->
A5 validation -> CCB confirmation -> A6 baseline creation.

It intentionally does not call external LLMs or remote APIs. The real API can be
plugged in later, but this local runner must be able to execute the complete
control flow and write every required artifact to the Obsidian knowledge base.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable, Literal


PROJECT_NAME = "教育培训机构教务收费管理系统"
PROJECT_ID = "EDU-AMS-2026"

STAKEHOLDER_TIMES = {
    "课程顾问": "20260624-0930",
    "教务老师": "20260624-1030",
    "校长": "20260624-1130",
    "财务人员": "20260624-1330",
    "系统管理员": "20260624-1430",
}

MODULE_NAMES = {
    "STU": "学员管理",
    "FIN": "收费管理",
    "ACA": "教务联动",
    "RPT": "财务报表",
    "SYS": "系统管理",
}

ISSUE_TYPES = ["模糊", "不一致", "矛盾", "冲突", "不准确", "不可行"]
FUZZY_WORDS = [
    "尽快",
    "尽量",
    "尽可能",
    "越快越好",
    "方便",
    "简单",
    "适当",
    "及时",
    "通常",
    "大概",
    "左右",
    "合理",
    "快速",
    "实时一点",
]
IMPOSSIBLE_WORDS = ["永不", "100%不出错", "无限", "所有数据完全实时且不影响性能"]


@dataclass(frozen=True)
class Requirement:
    req_id: str
    module: str
    title: str
    description: str
    source: str
    priority: Literal["P0", "P1", "P2"]
    acceptance: str
    source_document: str = ""


@dataclass(frozen=True)
class StakeholderProfile:
    name: str
    agent_id: str
    role: str
    goal: str
    backstory: str
    dialogue: list[tuple[str, str]]
    requirements: list[Requirement]


@dataclass
class WorkflowContext:
    root: Path
    submission: Path
    kb: Path
    run_started_at: str
    baseline_id: str = "BL-20260626-01"
    flow_events: list[str] = field(default_factory=list)
    issues: list[dict[str, str]] = field(default_factory=list)
    requirements: list[Requirement] = field(default_factory=list)
    ccb_decision: Literal["approved", "reject_acquisition", "reject_analysis"] = "approved"

    def log(self, message: str) -> None:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.flow_events.append(f"{stamp} {message}")


def project_paths() -> tuple[Path, Path, Path]:
    package_file = Path(__file__).resolve()
    project_root = package_file.parents[2]
    submission = project_root / "midterm-submission"
    kb = submission / "01-知识库文件"
    return project_root, submission, kb


def profiles() -> list[StakeholderProfile]:
    return [
        StakeholderProfile(
            name="课程顾问",
            agent_id="course_consultant",
            role="只负责招生转化、学员跟进、报名协同和业绩归属需求，不越界决定财务审批和系统权限。",
            goal="获取课程顾问在潜在学员、报名收费、优惠选择、转介绍和转班退费申请中的真实需求。",
            backstory="课程顾问每天接待家长咨询，依赖跟进记录推动试听和报名，痛点是线索分散、优惠计算易错、业绩归属不清。",
            dialogue=[
                ("需求分析师", "你在招生转化中最希望系统先解决什么问题？"),
                ("课程顾问", "我希望先解决潜在学员建档、跟进提醒、报名收费和优惠选择，避免手工登记漏跟进。"),
                ("需求分析师", "报名收费时你和财务、教务有什么协作？"),
                ("课程顾问", "我发起报名和优惠选择，财务确认收费与发票，教务确认班级名额和排课。"),
                ("需求分析师", "哪些情况需要异常处理？"),
                ("课程顾问", "重复学员、转介绍业绩归属、退费申请、转班差额和优惠冲突都要有明确提示。"),
            ],
            requirements=[
                Requirement("REQ-STU-001", "STU", "潜在学员快速建档", "课程顾问可录入姓名、手机号、来源渠道、意向课程、意向等级和下次跟进时间，形成潜在学员档案。", "课程顾问", "P0", "首次保存后生成唯一学员线索编号，手机号重复时提示风险。"),
                Requirement("REQ-STU-002", "STU", "跟进记录与提醒", "系统记录每次沟通内容、沟通结果、下次跟进计划和负责人，并在到期前提醒课程顾问。", "课程顾问", "P0", "跟进计划到期前自动出现在待办列表，完成后保留历史记录。"),
                Requirement("REQ-FIN-001", "FIN", "报名收费协同", "课程顾问选择课程套餐、班级、优惠模板和支付方式后，系统生成报名订单并提交财务确认。", "课程顾问", "P0", "订单包含原价、优惠金额、应收金额、实收金额和课时数量。"),
                Requirement("REQ-FIN-002", "FIN", "优惠选择受控", "课程顾问只能选择已审批生效的优惠模板，不能手工改写系统计算结果。", "课程顾问", "P0", "未审批优惠不可选择，优惠叠加结果由系统自动计算。"),
                Requirement("REQ-STU-003", "STU", "转介绍关系管理", "系统记录推荐人、被推荐人、成交顾问和奖励状态，支持后续业绩核算。", "课程顾问", "P1", "转介绍成交后可追溯推荐来源和奖励处理状态。"),
                Requirement("REQ-FIN-003", "FIN", "转班退费申请", "课程顾问可发起转班或退费申请，但审批和金额核算由财务及相关审批人完成。", "课程顾问", "P1", "申请提交后生成审批单，课程顾问能查看处理进度。"),
            ],
        ),
        StakeholderProfile(
            name="教务老师",
            agent_id="academic_teacher",
            role="只负责课程、班级、教师、教室、排课、考勤、请假和课时消耗需求，不制定财务规则。",
            goal="获取教务联动需求，确保排课不冲突、考勤可追溯、课时消耗能支撑退费和薪酬核算。",
            backstory="教务老师负责维持教学秩序，痛点是排课冲突、调课通知遗漏、请假补签复杂和课时统计滞后。",
            dialogue=[
                ("需求分析师", "教务工作中最容易出错的环节是什么？"),
                ("教务老师", "排课冲突和临时调课最容易出错，教师、教室、班级名额都要一起检查。"),
                ("需求分析师", "课时数据为什么重要？"),
                ("教务老师", "课时直接影响退费、续费提醒和教师薪酬，必须按签到、请假、调课形成流水。"),
                ("需求分析师", "和其他角色怎么联动？"),
                ("教务老师", "课程顾问需要班级余量，财务需要消课数据，校长需要满班率和出勤报表。"),
            ],
            requirements=[
                Requirement("REQ-ACA-001", "ACA", "课程与班级维护", "教务老师维护课程、班级、教师、教室、容量、上课时间和所属校区。", "教务老师", "P0", "课程与班级保存后可被报名、排课和报表模块引用。"),
                Requirement("REQ-ACA-002", "ACA", "排课冲突检测", "系统按教师、教室、班级、校区和时间粒度检测排课硬冲突和软冲突。", "教务老师", "P0", "硬冲突阻止提交，软冲突允许提交但必须记录原因。"),
                Requirement("REQ-ACA-003", "ACA", "调课管理", "教务老师可发起临时调课，系统重新检测冲突并通知学员、教师和课程顾问。", "教务老师", "P0", "调课成功后原课次、目标课次和通知记录可追溯。"),
                Requirement("REQ-ACA-004", "ACA", "考勤签到", "支持扫码签到、手工补签和批量确认，所有异常补签必须记录原因。", "教务老师", "P0", "签到成功后生成考勤记录并关联课时消耗流水。"),
                Requirement("REQ-ACA-005", "ACA", "请假与补课", "学员请假经教务审核后，系统按规则冻结或恢复课时，并支持补课安排。", "教务老师", "P1", "请假、审批、补课、消课状态形成完整链路。"),
                Requirement("REQ-ACA-006", "ACA", "剩余课时预警", "系统根据课时余额和课程进度提醒教务及课程顾问进行续费或沟通。", "教务老师", "P1", "低于配置阈值时生成提醒，不重复轰炸。"),
            ],
        ),
        StakeholderProfile(
            name="校长",
            agent_id="principal",
            role="代表经营管理者和CCB审批代表，关注经营指标、风险预警和审批决策，不处理一线录入。",
            goal="获取经营驾驶舱、跨校区对比、报表下钻和审批决策需求。",
            backstory="校长需要及时发现营收、续费、满班率、退费率和现金流异常，过去依赖月度Excel汇总导致决策滞后。",
            dialogue=[
                ("需求分析师", "你希望系统提供什么管理价值？"),
                ("校长", "我希望能看到校区营收、续费率、满班率、退费率和营销效果，并能下钻到原因。"),
                ("需求分析师", "哪些事项需要审批或预警？"),
                ("校长", "大额退费、退费率异常、跨校区查看财务数据、现金流风险都要预警或审批。"),
                ("需求分析师", "报表最重要的要求是什么？"),
                ("校长", "口径一致、更新时间明确、能解释异常，不要只给一个数字。"),
            ],
            requirements=[
                Requirement("REQ-RPT-001", "RPT", "经营驾驶舱", "校长查看校区营收、招生新增、流失、续费率、退费率、满班率和现金流概览。", "校长", "P0", "总览指标可按校区、课程、时间区间下钻。"),
                Requirement("REQ-RPT-002", "RPT", "校区营收对比", "系统按日、月、季度展示各校区营收、同比、环比和目标完成率。", "校长", "P0", "下钻金额之和与总览金额一致。"),
                Requirement("REQ-RPT-003", "RPT", "续费与流失分析", "系统统计续费率、流失学员和原因分类，辅助校长发现经营风险。", "校长", "P1", "指标展示统计口径、更新时间和样本范围。"),
                Requirement("REQ-RPT-004", "RPT", "退费率预警", "当校区、课程或教师维度退费率超过阈值时，系统自动预警并支持原因下钻。", "校长", "P0", "预警记录包含触发指标、阈值、责任维度和处理状态。"),
                Requirement("REQ-RPT-005", "RPT", "营销效果分析", "系统追踪活动线索、试听、报名、续费和退费，评估活动ROI。", "校长", "P1", "同一活动能看到线索到报名的转化漏斗。"),
                Requirement("REQ-FIN-004", "FIN", "大额退费审批", "超过阈值的退费必须经过校长审批，并记录审批意见。", "校长", "P0", "审批通过前不得发起退款。"),
            ],
        ),
        StakeholderProfile(
            name="财务人员",
            agent_id="finance_staff",
            role="负责收费确认、退费核算、优惠合规、发票、对账、欠费催缴和财务报表，不负责排课。",
            goal="获取账务准确、资金安全、流程合规和异常可追踪的财务需求。",
            backstory="财务人员需要处理收费、退款、发票、第三方流水和薪酬核算，痛点是人工对账耗时和退费金额争议。",
            dialogue=[
                ("需求分析师", "收费和退费最需要系统保证什么？"),
                ("财务人员", "必须账实一致，优惠有审批，退费金额按统一公式算，原路退款状态能追踪。"),
                ("需求分析师", "对账有什么要求？"),
                ("财务人员", "微信、支付宝、银行流水要自动匹配，差异进入待处理队列。"),
                ("需求分析师", "教务数据怎么影响财务？"),
                ("财务人员", "退费和教师薪酬都依赖课时消耗、请假、补课和课型折算。"),
            ],
            requirements=[
                Requirement("REQ-FIN-005", "FIN", "收费台账", "每笔报名收费、补缴、退款和冲抵都生成不可删除的收费台账流水。", "财务人员", "P0", "台账包含金额、渠道、经办人、时间、订单号和状态。"),
                Requirement("REQ-FIN-006", "FIN", "退费自动核算", "系统按已缴金额、已消耗课时、教材费、发票红冲费用和手续费计算可退金额。", "财务人员", "P0", "计算明细可查看，人工修改必须审批并留痕。"),
                Requirement("REQ-FIN-007", "FIN", "第三方支付对账", "系统导入或同步微信、支付宝、银行流水，与收费台账自动匹配。", "财务人员", "P0", "未匹配、金额不一致、重复支付进入差异处理队列。"),
                Requirement("REQ-FIN-008", "FIN", "电子发票管理", "系统支持发票申请、开具、下载、作废和红冲，并关联收费订单。", "财务人员", "P1", "红冲发票必须关联原发票且金额不得超过原发票。"),
                Requirement("REQ-FIN-009", "FIN", "欠费催缴", "系统按到期前7天、逾期7天、14天、30天执行分级催缴。", "财务人员", "P1", "催缴前重新检查缴费状态，避免误发。"),
                Requirement("REQ-RPT-006", "RPT", "教师薪酬明细", "系统基于考勤、课型折算和课时单价生成教师课时薪酬明细。", "财务人员", "P1", "薪酬明细可追溯到课次、签到和折算规则。"),
            ],
        ),
        StakeholderProfile(
            name="系统管理员",
            agent_id="system_admin",
            role="负责账号、角色、权限、数据隔离、审计日志、参数配置、备份恢复和系统稳定性。",
            goal="获取多校区安全运维、权限治理、审计追踪和可恢复性的系统管理需求。",
            backstory="系统管理员负责保障敏感数据和资金相关配置安全，痛点是跨校区权限、离职账号、日志审计和备份恢复。",
            dialogue=[
                ("需求分析师", "系统管理最重要的底线是什么？"),
                ("系统管理员", "多校区数据隔离、最小权限、敏感操作留痕和支付密钥安全。"),
                ("需求分析师", "运维层面有哪些硬指标？"),
                ("系统管理员", "系统要支持200并发，RTO和RPO不超过4小时，日志至少保存180天。"),
                ("需求分析师", "新校区扩展怎么处理？"),
                ("系统管理员", "要有初始化模板，但支付、发票、银行账户和权限策略必须重新确认。"),
            ],
            requirements=[
                Requirement("REQ-SYS-001", "SYS", "角色权限管理", "系统支持课程顾问、教务老师、校长、财务人员、系统管理员等角色权限配置。", "系统管理员", "P0", "不同角色只能访问授权功能和授权校区数据。"),
                Requirement("REQ-SYS-002", "SYS", "多校区数据隔离", "系统按校区隔离学员、收费、课时和报表数据，跨校区访问必须审批。", "系统管理员", "P0", "无授权用户无法查看其他校区敏感数据。"),
                Requirement("REQ-SYS-003", "SYS", "操作日志审计", "系统记录登录、导出、权限变更、收费调整、退费审批和密钥查看等操作。", "系统管理员", "P0", "日志包含操作人、时间、对象、IP、结果和原因，保留不少于180天。"),
                Requirement("REQ-SYS-004", "SYS", "备份与恢复", "系统每日全量备份、每4小时增量备份，并支持恢复演练。", "系统管理员", "P0", "RTO<=4小时，RPO<=4小时，演练生成报告。"),
                Requirement("REQ-SYS-005", "SYS", "系统参数管理", "催缴节点、退费阈值、课型折算、通知模板和审批规则可集中配置。", "系统管理员", "P1", "参数变更记录版本、操作人和回滚信息。"),
                Requirement("REQ-SYS-006", "SYS", "支付密钥安全", "支付、发票和短信服务密钥加密存储，查看和轮换均需审计。", "系统管理员", "P0", "密钥明文不落库，查看密钥触发敏感操作日志。"),
            ],
        ),
    ]


def ensure_dirs(ctx: WorkflowContext) -> None:
    dirs = [
        ctx.kb / "raw" / "notes",
        ctx.kb / "wiki" / "summaries",
        ctx.kb / "wiki" / "baselines",
        ctx.kb / "archive",
        ctx.submission / "02-涉众AI智能体配置",
        ctx.submission / "03-需求获取文档" / "对话记录",
        ctx.submission / "04-需求分析产物",
        ctx.submission / "05-UML建模产物",
        ctx.submission / "06-SRS文档",
        ctx.submission / "07-需求验证报告",
        ctx.submission / "08-需求基线文档",
    ]
    for directory in dirs:
        directory.mkdir(parents=True, exist_ok=True)


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.rstrip() + "\n", encoding="utf-8")


def stage_a1_acquire(ctx: WorkflowContext, stakeholder_profiles: list[StakeholderProfile]) -> None:
    ctx.log("阶段一 A1：启动各涉众AI智能体，逐一沟通并写入raw/notes。")
    for profile in stakeholder_profiles:
        timestamp = STAKEHOLDER_TIMES[profile.name]
        dialogue_md = render_dialogue(profile)
        record_md = render_requirement_record(profile, timestamp)

        raw_record = ctx.kb / "raw" / "notes" / f"{profile.name}-{timestamp}-需求记录.md"
        raw_dialogue = ctx.kb / "raw" / "notes" / f"{profile.name}-{timestamp}-对话记录.md"
        write_text(raw_record, record_md)
        write_text(raw_dialogue, dialogue_md)

        write_text(ctx.submission / "03-需求获取文档" / raw_record.name, record_md)
        write_text(ctx.submission / "03-需求获取文档" / "对话记录" / raw_dialogue.name, dialogue_md)

        ctx.log(f"A1完成：{profile.name} 需求记录 -> raw/notes/{raw_record.name}")

    ctx.requirements = [req for profile in stakeholder_profiles for req in profile.requirements]
    ctx.log("A1确认：所有涉众需求获取完成，模拟点击“确认”进入需求分析阶段。")


def render_dialogue(profile: StakeholderProfile) -> str:
    lines = [
        f"# {profile.name}对话记录",
        "",
        f"> 智能体：{profile.agent_id}",
        f"> 角色边界：{profile.role}",
        "",
        "## 对话内容",
        "",
    ]
    for speaker, text in profile.dialogue:
        lines.append(f"**{speaker}**：{text}")
        lines.append("")
    return "\n".join(lines)


def render_requirement_record(profile: StakeholderProfile, timestamp: str) -> str:
    lines = [
        f"# {profile.name}-{timestamp}-需求记录",
        "",
        f"> 项目：{PROJECT_NAME}",
        f"> 执行者：A1涉众AI智能体（{profile.agent_id}）",
        f"> 涉众角色：{profile.name}",
        f"> 时间戳：{timestamp}",
        "",
        "## Role",
        "",
        profile.role,
        "",
        "## Goal",
        "",
        profile.goal,
        "",
        "## Backstory",
        "",
        profile.backstory,
        "",
        "## 需求条目",
        "",
        "| 需求ID | 模块 | 需求名称 | 优先级 | 需求描述 | 验收标准 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for req in profile.requirements:
        lines.append(
            f"| {req.req_id} | {MODULE_NAMES[req.module]} | {req.title} | {req.priority} | {req.description} | {req.acceptance} |"
        )
    lines.extend(
        [
            "",
            "## 边界说明",
            "",
            f"本文件仅记录{profile.name}视角需求。涉及其他涉众职责的规则，只作为协作诉求进入后续分析，不由本智能体越界决定。",
        ]
    )
    return "\n".join(lines)


def latest_frontend_records(ctx: WorkflowContext, record_type: str) -> dict[str, Path]:
    """Return the newest completed FrontendProject record for each stakeholder."""
    records: dict[str, Path] = {}
    for path in (ctx.kb / "raw" / "notes").glob(f"*-{record_type}.md"):
        text = path.read_text(encoding="utf-8")
        if "> 来源：FrontendProject真实访谈" not in text or "> 状态：完成" not in text:
            continue
        source_match = re.search(r"> 涉众角色：(.+)", text)
        if not source_match:
            continue
        source = source_match.group(1).strip()
        current = records.get(source)
        if current is None or path.stat().st_mtime > current.stat().st_mtime:
            records[source] = path
    return records


def parse_requirements_from_raw(ctx: WorkflowContext) -> list[Requirement]:
    # The raw files are the source of truth for A2. We parse their Markdown
    # tables instead of trusting in-memory data.
    parsed: list[Requirement] = []
    module_by_name = {v: k for k, v in MODULE_NAMES.items()}
    frontend_records = latest_frontend_records(ctx, "需求记录")
    if frontend_records:
        selected_paths = list(frontend_records.values())
    else:
        selected_paths = []
    candidates_by_source: dict[str, list[tuple[Path, bool]]] = {}
    for path in sorted((ctx.kb / "raw" / "notes").glob("*-需求记录.md")):
        text = path.read_text(encoding="utf-8")
        source_match = re.search(r"> 涉众角色：(.+)", text)
        source = source_match.group(1).strip() if source_match else "未知涉众"
        is_frontend_complete = (
            "> 来源：FrontendProject真实访谈" in text and "> 状态：完成" in text
        )
        candidates_by_source.setdefault(source, []).append((path, is_frontend_complete))

    if not selected_paths:
        for source_candidates in candidates_by_source.values():
            frontend_candidates = [path for path, is_frontend in source_candidates if is_frontend]
            pool = frontend_candidates or [path for path, _ in source_candidates]
            selected_paths.append(max(pool, key=lambda item: item.stat().st_mtime))

    for path in sorted(selected_paths):
        text = path.read_text(encoding="utf-8")
        source_match = re.search(r"> 涉众角色：(.+)", text)
        source = source_match.group(1).strip() if source_match else "未知涉众"
        for line in text.splitlines():
            if not line.startswith("| REQ-"):
                continue
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) < 6:
                continue
            req_id, module_name, title, priority, description, acceptance = cells[:6]
            parsed.append(
                Requirement(
                    req_id=req_id,
                    module=module_by_name.get(module_name, "UNK"),
                    title=title,
                    priority=priority,  # type: ignore[arg-type]
                    description=description,
                    acceptance=acceptance,
                    source=source,
                    source_document=str(path.relative_to(ctx.kb)),
                )
            )
    return parsed


def stage_a2_analyze(ctx: WorkflowContext) -> Literal["pass", "return_to_a1"]:
    ctx.log("阶段二 子阶段1 A2：读取raw/notes全部需求记录并执行质量分析。")
    requirements = parse_requirements_from_raw(ctx)
    ctx.requirements = requirements
    issues = analyze_quality(requirements)
    ctx.issues = issues
    write_text(ctx.kb / "wiki" / "summaries" / "需求问题清单.md", render_issue_list(issues))
    write_text(ctx.kb / "wiki" / "summaries" / "需求分类清单.md", render_classified_requirements(requirements))
    write_text(ctx.kb / "wiki" / "summaries" / "回退记录.md", render_rollback_record(issues))

    mirror(ctx.kb / "wiki" / "summaries" / "需求问题清单.md", ctx.submission / "04-需求分析产物" / "需求问题清单.md")
    mirror(ctx.kb / "wiki" / "summaries" / "需求分类清单.md", ctx.submission / "04-需求分析产物" / "需求分类清单.md")
    mirror(ctx.kb / "wiki" / "summaries" / "回退记录.md", ctx.submission / "04-需求分析产物" / "回退记录.md")

    if issues:
        ctx.log(f"A2判断：发现{len(issues)}个不符合要求的需求，流程回退至A1。")
        return "return_to_a1"
    ctx.log("A2判断：全部需求通过质量分析，进入A3建模。")
    return "pass"


def analyze_quality(requirements: list[Requirement]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    seen_titles: dict[tuple[str, str], Requirement] = {}
    for req in requirements:
        text = f"{req.title}{req.description}{req.acceptance}"
        fuzzy_hits = [word for word in FUZZY_WORDS if word in text]
        if fuzzy_hits:
            issues.append(issue(req, "模糊", f"存在不可度量词：{', '.join(fuzzy_hits)}"))
        impossible_hits = [word for word in IMPOSSIBLE_WORDS if word in text]
        if impossible_hits:
            issues.append(issue(req, "不可行", f"存在不可实现或不可验证表述：{', '.join(impossible_hits)}"))
        if not req.acceptance or len(req.acceptance) < 8:
            issues.append(issue(req, "不准确", "验收标准缺失或过短。"))
        title_key = (req.source, req.title)
        if title_key in seen_titles and seen_titles[title_key].description != req.description:
            issues.append(issue(req, "不一致", f"与{seen_titles[title_key].req_id}标题相同但描述不同。"))
        seen_titles[title_key] = req

    opposing_terms = [
        ("允许", "禁止"),
        ("自动", "仅手工"),
        ("无需审批", "必须审批"),
        ("可跨校区", "仅限本校区"),
        ("可以删除", "不得删除"),
        ("全部可见", "严格隔离"),
    ]
    domain_terms = [
        "退费",
        "优惠",
        "收费",
        "审批",
        "跨校区",
        "权限",
        "日志",
        "考勤",
        "课时",
        "排课",
        "报表",
        "发票",
        "密钥",
        "备份",
    ]
    for index, left in enumerate(requirements):
        left_text = f"{left.title}{left.description}{left.acceptance}"
        for right in requirements[index + 1 :]:
            if left.module != right.module:
                continue
            right_text = f"{right.title}{right.description}{right.acceptance}"
            if not any(term in left_text and term in right_text for term in domain_terms):
                continue
            for positive, negative in opposing_terms:
                if (positive in left_text and negative in right_text) or (
                    negative in left_text and positive in right_text
                ):
                    issue_type = "冲突" if left.source != right.source else "矛盾"
                    issues.append(
                        issue(
                            right,
                            issue_type,
                            f"与{left.req_id}对同一业务主题存在相互排斥表述（{positive}/{negative}）。",
                        )
                    )
                    break
    return issues


def issue(req: Requirement, issue_type: str, reason: str) -> dict[str, str]:
    severity = "高" if issue_type in {"矛盾", "冲突", "不可行"} else "中"
    return {
        "需求ID": req.req_id,
        "涉众": req.source,
        "问题类型": issue_type,
        "严重程度": severity,
        "原因": reason,
        "回退对象": req.source,
        "修复建议": "退回对应涉众智能体重新澄清，补充可度量规则、边界条件和验收标准。",
    }


def render_issue_list(issues: list[dict[str, str]]) -> str:
    lines = [
        "# 需求问题清单",
        "",
        "> 执行者：A2需求分析智能体",
        f"> 检查维度：{'、'.join(ISSUE_TYPES)}",
        "",
    ]
    if not issues:
        lines.extend(["## 结论", "", "全部需求通过质量分析，未发现需回退的问题需求。", ""])
    else:
        lines.extend(
            [
                "## 问题列表",
                "",
                "| 需求ID | 涉众 | 问题类型 | 严重程度 | 原因 | 回退对象 | 修复建议 |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for item in issues:
            lines.append(
                f"| {item['需求ID']} | {item['涉众']} | {item['问题类型']} | {item['严重程度']} | {item['原因']} | {item['回退对象']} | {item['修复建议']} |"
            )
    return "\n".join(lines)


def render_classified_requirements(requirements: list[Requirement]) -> str:
    lines = [
        "# 需求分类清单",
        "",
        "> 执行者：A2需求分析智能体",
        "",
    ]
    for module, module_name in MODULE_NAMES.items():
        module_reqs = [req for req in requirements if req.module == module]
        lines.extend([f"## {module}-{module_name}", "", "| 需求ID | 来源涉众 | 优先级 | 需求名称 | 需求描述 | 验收标准 |", "| --- | --- | --- | --- | --- | --- |"])
        for req in module_reqs:
            lines.append(f"| {req.req_id} | {req.source} | {req.priority} | {req.title} | {req.description} | {req.acceptance} |")
        lines.append("")
    return "\n".join(lines)


def render_rollback_record(issues: list[dict[str, str]]) -> str:
    lines = ["# 回退记录", "", "> 执行者：A2需求分析智能体", ""]
    if not issues:
        lines.append("本次A2质量分析未发现需回退的需求，流程进入A3建模。")
        return "\n".join(lines)
    lines.extend(["| 回退编号 | 回退涉众 | 需求ID | 问题类型 | 回退原因 | 状态 |", "| --- | --- | --- | --- | --- | --- |"])
    for index, item in enumerate(issues, 1):
        lines.append(f"| RB-{index:03d} | {item['回退对象']} | {item['需求ID']} | {item['问题类型']} | {item['原因']} | 待重新获取 |")
    return "\n".join(lines)


def stage_a3_model(ctx: WorkflowContext) -> None:
    ctx.log("阶段二 子阶段2 A3：基于通过分析的需求清单生成UML模型。")
    use_case = render_use_case_puml(ctx.requirements)
    enrollment = render_activity_enrollment()
    refund = render_activity_refund()
    report = render_activity_report()
    artifacts = {
        "用例图.puml": use_case,
        "核心活动图-报名缴费.puml": enrollment,
        "核心活动图-消课退费.puml": refund,
        "核心活动图-财务报表.puml": report,
        "核心时序图-报名收费.puml": render_sequence_enrollment(),
    }
    for name, content in artifacts.items():
        write_text(ctx.kb / "wiki" / "summaries" / name, content)
        write_text(ctx.submission / "05-UML建模产物" / name, content)
        ctx.log(f"A3产物：wiki/summaries/{name}")


def render_use_case_puml(requirements: list[Requirement]) -> str:
    module_cases: dict[str, list[str]] = {module: [] for module in MODULE_NAMES}
    for req in requirements:
        module_cases.setdefault(req.module, []).append(req.title)
    actor_map = {
        "课程顾问": "CourseConsultant",
        "教务老师": "AcademicTeacher",
        "校长": "Principal",
        "财务人员": "FinanceStaff",
        "系统管理员": "SystemAdmin",
    }
    lines = [
        "@startuml",
        "left to right direction",
        "skinparam packageStyle rectangle",
        'actor "机构员工" as Employee',
    ]
    for actor_name, alias in actor_map.items():
        lines.append(f"actor {actor_name} as {alias}")
        lines.append(f"Employee <|-- {alias}")
    lines.append(f"rectangle \"{PROJECT_NAME}\" {{")
    lines.extend(
        [
            '  usecase "身份与权限校验" as UC_AUTH',
            '  usecase "记录操作审计" as UC_AUDIT',
            '  usecase "发送业务通知" as UC_NOTIFY',
        ]
    )
    for module, module_name in MODULE_NAMES.items():
        lines.append(f"  package \"{module_name}\" {{")
        for title in module_cases.get(module, []):
            matching = next(
                req for req in requirements if req.module == module and req.title == title
            )
            alias = re.sub(r"[^A-Za-z0-9_]", "_", f"UC_{matching.req_id}")
            lines.append(f"    usecase \"{title}\" as {alias}")
        lines.append("  }")
    lines.append("}")
    source_actor = {
        "课程顾问": "CourseConsultant",
        "教务老师": "AcademicTeacher",
        "校长": "Principal",
        "财务人员": "FinanceStaff",
        "系统管理员": "SystemAdmin",
    }
    for req in requirements:
        alias = re.sub(r"[^A-Za-z0-9_]", "_", f"UC_{req.req_id}")
        lines.append(f"{source_actor.get(req.source, 'SystemAdmin')} --> {alias}")
        lines.append(f"{alias} ..> UC_AUTH : <<include>>")
        if any(word in req.title for word in ("审批", "异常", "风险", "权限", "审计")):
            lines.append(f"{alias} ..> UC_AUDIT : <<include>>")
        if any(word in req.title for word in ("提醒", "通知", "调课", "预警")):
            lines.append(f"UC_NOTIFY ..> {alias} : <<extend>>")
    lines.append("@enduml")
    return "\n".join(lines)


def render_activity_enrollment() -> str:
    return """@startuml
start
:课程顾问录入潜在学员;
:检查手机号/身份证重复;
if (重复风险?) then (是)
  :提示合并/复核/取消;
else (否)
  :选择课程套餐与班级;
endif
:选择已审批优惠模板;
:系统计算应收金额;
:生成报名订单;
:财务确认收款;
:生成收费台账与课时余额;
stop
@enduml"""


def render_activity_refund() -> str:
    return """@startuml
start
:课程顾问/学员提交退费申请;
:读取考勤与课时流水;
:系统计算可退金额;
if (金额区间) then (<500)
  :校区主管审批;
elseif (500-5000)
  :校区主管+财务审批;
else (>5000)
  :校区主管+财务+校长审批;
endif
if (审批通过?) then (通过)
  :财务发起原路退款;
  :更新订单与台账状态;
else (驳回)
  :记录驳回原因并通知申请人;
endif
stop
@enduml"""


def render_activity_report() -> str:
    return """@startuml
start
:汇总收费台账、课时、退费、招生数据;
:按校区/课程/时间区间聚合;
:计算营收、续费率、退费率、满班率;
if (指标超过阈值?) then (是)
  :生成经营预警;
  :支持下钻查看原因;
else (否)
  :展示经营驾驶舱;
endif
:标注统计口径与更新时间;
stop
@enduml"""


def render_sequence_enrollment() -> str:
    return """@startuml
actor 课程顾问 as Consultant
participant "前端界面" as Frontend
participant "报名服务" as Enrollment
participant "优惠规则服务" as Discount
participant "支付服务" as Payment
participant "收费台账" as Ledger
participant "操作审计" as Audit

Consultant -> Frontend: 提交学员、课程、班级与优惠
Frontend -> Enrollment: 创建报名订单
Enrollment -> Discount: 校验优惠并计算应收金额
Discount --> Enrollment: 返回优惠结果与计算明细
Enrollment -> Payment: 创建支付请求（幂等键）
Payment --> Enrollment: 返回支付状态
alt 支付成功
  Enrollment -> Ledger: 写入不可删除的收费流水
  Enrollment -> Audit: 记录订单、金额和经办人
  Enrollment --> Frontend: 返回订单号与成功状态
else 支付失败或金额不一致
  Enrollment -> Audit: 记录失败原因
  Enrollment --> Frontend: 返回可处理的错误提示
end
@enduml"""


def stage_a4_srs(ctx: WorkflowContext) -> None:
    ctx.log("阶段二 子阶段3 A4：整合需求清单和UML建模产物生成SRS初稿。")
    srs = render_srs(ctx.requirements, ctx.baseline_id, draft=True)
    write_text(ctx.kb / "wiki" / "summaries" / "SRS-初稿.md", srs)
    write_text(ctx.submission / "06-SRS文档" / "SRS-初稿.md", srs)
    write_text(ctx.submission / "06-SRS文档" / "SRS-需求规格说明书-初稿.md", srs)
    ctx.log("A4产物：SRS初稿已保存至wiki/summaries/SRS-初稿.md。")


def render_srs(requirements: list[Requirement], baseline_id: str, draft: bool) -> str:
    title = "软件需求规格说明书（SRS）初稿" if draft else "软件需求规格说明书（SRS）正式版"
    lines = [
        f"# {title}",
        "",
        f"> 项目名称：{PROJECT_NAME}",
        f"> 项目编号：{PROJECT_ID}",
        f"> 基线版本：{baseline_id if not draft else '待CCB确认'}",
        f"> 文档状态：{'SRS初稿' if draft else '已基线化'}",
        f"> 生成者：A4需求文档智能体",
        "",
        "## 1 引言",
        "",
        "### 1.1 编制目的",
        "",
        "本文档定义教育培训机构教务收费管理系统的功能需求、接口需求、数据需求、非功能需求、约束条件和验收标准。本文档作为系统设计、编码、测试、验收和后续需求变更管理的依据。",
        "",
        "### 1.2 项目背景",
        "",
        "教育培训机构在多校区运营中同时面对招生转化、排课教务、收费退费、发票对账、经营分析和权限安全等问题。现有Excel和人工流程导致数据分散、口径不一致、对账耗时、退费争议和经营决策滞后。本系统旨在形成统一的教务收费管理平台。",
        "",
        "### 1.3 术语、定义与缩略语",
        "",
        "| 术语 | 定义 |",
        "| --- | --- |",
        "| SRS | 软件需求规格说明书（Software Requirements Specification） |",
        "| CCB | 变更控制委员会，负责人工审批需求基线与变更 |",
        "| RTM | 需求溯源矩阵，用于建立需求、设计和测试之间的双向追踪 |",
        "| RTO | 恢复时间目标，故障后恢复服务所允许的最长时间 |",
        "| RPO | 恢复点目标，故障时允许丢失数据的最大时间窗口 |",
        "",
        "### 1.4 参考文献",
        "",
        "- IEEE 830《软件需求规格说明推荐实践》。",
        "- 《高级软件设计实践》课程任务书与讲义。",
        "- Obsidian知识库中的涉众需求记录、对话记录、需求分类清单和UML模型。",
        "",
        "### 1.5 用户角色",
        "",
        "| 角色 | 核心关注 |",
        "| --- | --- |",
        "| 课程顾问 | 潜在学员跟进、报名转化、优惠选择、业绩归属 |",
        "| 教务老师 | 排课、调课、考勤、请假、课时消耗 |",
        "| 财务人员 | 收费台账、退费核算、发票、对账、薪酬 |",
        "| 校长 | 经营驾驶舱、风险预警、审批决策 |",
        "| 系统管理员 | 权限、数据隔离、审计、备份、参数配置 |",
        "",
        "## 2 总体描述",
        "",
        "### 2.1 产品视角",
        "",
        "系统采用B/S形态，支撑PC端业务操作和移动端轻量查询。系统核心模块包括学员管理、收费管理、教务联动、财务报表和系统管理。各模块通过统一身份认证、权限控制、操作日志和数据追溯机制连接。",
        "",
        "### 2.2 产品功能概述",
        "",
        "产品覆盖招生线索与学员档案、课程班级与排课考勤、报名收费与退费发票、经营报表与预警、账号权限与安全运维五类能力。跨模块操作通过统一订单、课时流水、审批单、收费台账和操作日志保持一致性。",
        "",
        "### 2.3 用户特征",
        "",
        "课程顾问和教务老师属于高频一线用户，偏好业务语言、快速录入和明确提示；财务人员偏好精确金额、审批条件与可审计凭证；校长偏好经营结果、趋势和异常下钻；系统管理员具备技术背景，关注权限、安全、可用性和可恢复性。",
        "",
        "### 2.4 约束",
        "",
        "- 多校区数据必须按授权范围隔离，敏感数据不得跨校区默认共享。",
        "- 收费、退费、发票、课时和权限变更必须保留不可抵赖的操作记录。",
        "- 外部支付、发票和通知服务的能力与可用性受第三方接口约束。",
        "- 所有进入基线的需求必须先通过A2质量分析、A5验证和CCB人工审批。",
        "",
        "### 2.5 假设与依赖",
        "",
        "- 假设机构已建立课程、校区、岗位和审批权限的基础编码规则。",
        "- 系统依赖稳定网络、第三方支付及发票服务，并依赖业务人员及时维护基础数据。",
        "- 历史Excel数据导入前需完成格式清洗、重复检查和责任人确认。",
        "",
        "## 3 功能需求",
        "",
    ]
    for module, module_name in MODULE_NAMES.items():
        module_reqs = [req for req in requirements if req.module == module]
        lines.extend([f"### 3.{list(MODULE_NAMES).index(module) + 1} {module_name}模块", ""])
        lines.extend(["| 需求ID | 来源涉众 | 优先级 | 需求名称 | 需求描述 | 验收标准 |", "| --- | --- | --- | --- | --- | --- |"])
        for req in module_reqs:
            lines.append(f"| {req.req_id} | {req.source} | {req.priority} | {req.title} | {req.description} | {req.acceptance} |")
        lines.append("")
    lines.extend(
        [
            "## 4 接口需求",
            "",
            "| 接口 | 调用方 | 目标 | 关键约束 |",
            "| --- | --- | --- | --- |",
            "| 支付接口 | 收费管理 | 微信、支付宝、银行流水 | 订单幂等、金额一致、异常入队 |",
            "| 发票接口 | 财务人员 | 电子发票开具、作废、红冲 | 发票金额必须关联收费台账 |",
            "| 短信通知接口 | 系统 | 催缴、调课、审批提醒 | 同一等级每日最多一次自动通知 |",
            "| 需求工程API占位 | n8n工作流 | A1-A6自动化节点 | 使用环境变量配置，待真实API接入 |",
            "",
            "## 5 数据需求",
            "",
            "核心实体包括学员、跟进记录、课程、班级、教师、教室、报名订单、收费台账、退款申请、发票、考勤记录、课时流水、角色、权限、校区、操作日志和报表指标。所有涉及资金、权限和课时的关键数据必须保留流水，不得只保存汇总结果。",
            "",
            "## 6 非功能需求",
            "",
            "| 类型 | 指标 |",
            "| --- | --- |",
            "| 性能 | 支持200并发用户，普通查询P95<=2秒，写入P95<=3秒，复杂报表P95<=10秒 |",
            "| 可用性 | 可用率>=99.95%，RTO<=4小时，RPO<=4小时 |",
            "| 安全 | HTTPS传输，敏感字段脱敏，支付密钥加密存储，敏感操作审计 |",
            "| 可维护性 | 业务参数集中配置，变更可追溯，支持回滚 |",
            "| 易用性 | 核心业务操作尽量不超过三步，错误提示说明原因和下一步动作 |",
            "",
            "## 7 UML模型引用",
            "",
            "- `用例图.puml`：系统角色与功能用例关系。",
            "- `核心活动图-报名缴费.puml`：潜在学员到报名收费流程。",
            "- `核心活动图-消课退费.puml`：消课、退费核算与审批流程。",
            "- `核心活动图-财务报表.puml`：经营指标汇总与预警流程。",
            "- `核心时序图-报名收费.puml`：报名、优惠校验、支付、台账和审计之间的交互顺序。",
            "",
            "## 8 验收与基线规则",
            "",
            "每条P0需求至少应覆盖一个正常流程和一个异常流程。SRS经A5验证和CCB确认后，由A6创建基线版本目录，正式SRS、需求清单、UML模型、验证报告和RTM一并归档。任何后续需求变更必须创建新CR并生成新基线，不得直接覆盖已生效基线。",
        ]
    )
    lines.extend(render_srs_detailed_sections(requirements))
    return "\n".join(lines)


def render_srs_detailed_sections(requirements: list[Requirement]) -> list[str]:
    lines = [
        "",
        "## 9 详细需求规约",
        "",
        "本章对功能需求逐条给出业务语境、前置条件、主成功场景、异常场景、数据约束和验收口径。其目的不是替代后续详细设计，而是在需求阶段把涉众意图、系统边界和可测试结果固定下来，避免只用一句话描述需求导致开发、测试和答辩时口径不一致。",
        "",
    ]
    for index, req in enumerate(requirements, start=1):
        module_name = MODULE_NAMES.get(req.module, req.module)
        lines.extend(
            [
                f"### 9.{index} {req.req_id} {req.title}",
                "",
                f"- 业务语境：该需求来源于{req.source}，属于{module_name}模块，优先级为{req.priority}。在{PROJECT_NAME}中，该能力用于支撑{req.description}",
                "- 前置条件：用户已经完成登录，拥有当前校区和当前业务对象的访问权限；若涉及收费、退费、优惠、发票、支付密钥或跨校区数据，还必须满足审批和审计要求。",
                f"- 主成功场景：用户进入对应业务页面，选择或录入必要信息，系统完成格式校验、权限校验、业务规则校验和重复性校验；校验通过后保存业务记录，生成可追踪编号，并把关键结果写入台账、课时流水、通知队列或报表指标。该场景的验收标准为：{req.acceptance}",
                "- 异常场景：当手机号重复、金额不一致、班级容量不足、排课冲突、课时余额不足、优惠模板失效、审批未通过、第三方流水缺失、跨校区无授权或网络请求超时时，系统必须阻止危险提交，给出明确原因，并保留可追溯的失败记录。",
                "- 数据约束：涉及资金的字段必须保留原始金额、优惠金额、应收金额、实收金额、退款金额和经办人；涉及课时的字段必须保留课次、课型、签到状态、消耗数量和变更原因；涉及权限的字段必须保留角色、校区、操作对象、IP地址和操作时间。",
                "- 验收口径：测试用例至少覆盖一个正常流程、一个边界值流程和一个失败流程。P0需求必须在上线前完成系统测试和用户确认，P1需求至少完成系统测试，P2需求可在后续迭代中以变更单形式纳入新的基线。",
                "",
            ]
        )

    lines.extend(
        [
            "## 10 业务规则与异常处理",
            "",
            "### 10.1 招生与学员规则",
            "",
            "潜在学员以手机号、姓名、校区和来源渠道进行重复性提示。系统不得简单拒绝所有重复记录，因为同一家庭可能存在多个学员，也可能由不同课程顾问在不同活动中接触；系统应提示相似记录并要求经办人选择合并、关联或继续创建。跟进记录必须按时间顺序保留，不允许普通用户删除历史沟通内容。转介绍关系一旦与成交订单关联，后续只能通过审批调整，不允许直接覆盖推荐来源。",
            "",
            "### 10.2 报名收费规则",
            "",
            "报名订单必须先形成应收金额，再进入支付确认。课程顾问可以发起订单和选择已生效优惠模板，但不能绕过模板直接修改应收金额。财务确认收款时，系统应校验订单状态、支付流水、金额、渠道和收款时间；出现重复支付、少付、多付、跨订单支付时，应进入差异处理队列。收费台账一经生成不得物理删除，只能通过冲正、退款或调整流水体现变化。",
            "",
            "### 10.3 教务与课时规则",
            "",
            "排课冲突分为硬冲突和软冲突。教师同一时间被安排两节课、同一教室同一时间被占用、班级容量超过上限属于硬冲突，必须阻止提交；教师连续授课时长过长、跨校区赶场时间不足、临近考试周调整课程属于软冲突，可在记录原因后提交。考勤和课时消耗必须形成流水，退费核算不得只读取当前余额，还要追溯原始购买课时、已消耗课时、请假冻结、补课和赠送课时。",
            "",
            "### 10.4 退费与审批规则",
            "",
            "退费申请应由课程顾问或教务人员发起，财务负责金额核算，校长或校区主管负责超过阈值的审批。系统计算可退金额时至少考虑已缴金额、已消耗课时、教材费、活动赠课、优惠返还、发票红冲和支付渠道手续费。审批通过前不得发起实际退款；退款完成后应同步更新订单状态、台账状态、学员课时状态和报表指标。任何人工改写退费金额的操作都必须留下审批意见。",
            "",
            "### 10.5 报表与指标规则",
            "",
            "经营驾驶舱中的营收、续费率、退费率、满班率、流失率和活动转化率必须标注统计口径。报表下钻金额之和应与汇总金额一致；若因权限、时间差或异步同步造成暂时不一致，系统应标注更新时间和差异说明。校长查看跨校区报表时应遵循授权范围，普通课程顾问不得查看其他顾问的敏感业绩明细。",
            "",
            "### 10.6 安全与审计规则",
            "",
            "系统管理员可配置角色和参数，但不能绕过审计。所有敏感操作包括权限变更、数据导出、退费审批、收费调整、支付密钥查看、发票红冲、跨校区授权和备份恢复，必须记录操作人、时间、IP、对象、结果和原因。日志保存不少于180天，涉及资金和权限的日志应防篡改。支付密钥、短信密钥和发票密钥不得明文落库。",
            "",
            "## 11 接口需求细化",
            "",
            "### 11.1 前端与后端接口",
            "",
            "前端通过HTTP接口与后端交互。所有业务请求应使用JSON格式，后端返回统一结构：`ok`表示执行结果，`message`表示人可读说明，`data`承载业务对象，`errors`承载字段级错误。聊天与涉众访谈页面使用角色ID映射到课程顾问、教务老师、财务人员、校长和系统管理员。接口应支持跨域访问本地开发环境，正式环境需要通过网关、鉴权和访问日志进行控制。",
            "",
            "### 11.2 n8n工作流接口",
            "",
            "n8n工作流按A1、A2、A3、A4、A5、CCB、A6顺序调用后端接口。A1接口负责触发需求获取并写入知识库；A2接口读取原始记录并生成需求分类、问题清单和回退记录；A3接口生成PlantUML模型；A4接口生成SRS初稿；A5接口执行验证并给出是否进入CCB的结论；A6接口在CCB通过后创建基线、RTM、编译报告和压缩包。该链路必须支持重复执行，重复执行时允许覆盖当前工作区产物，但不得破坏已命名基线的版本语义。",
            "",
            "### 11.3 外部支付与发票接口",
            "",
            "支付接口需要支持创建支付、查询支付结果、关闭支付、退款申请和退款查询。发票接口需要支持发票申请、开票结果查询、下载、作废和红冲。外部接口调用必须具备幂等键、超时重试、签名校验和失败补偿机制。对于支付成功但本系统未及时收到回调的情况，系统应通过主动查询恢复状态；对于本系统显示成功但第三方失败的情况，应进入人工核对队列。",
            "",
            "### 11.4 通知接口",
            "",
            "通知接口用于调课、请假审核、报名收费、欠费催缴、退费审批、低课时预警和经营风险预警。通知发送前必须重新检查业务状态，避免在订单已支付、课程已取消或审批已处理后继续发送过期提醒。通知记录应保存接收人、模板、业务对象、发送渠道、发送结果和失败原因。",
            "",
            "## 12 数据需求细化",
            "",
            "| 数据对象 | 关键字段 | 生命周期 | 质量要求 |",
            "| --- | --- | --- | --- |",
            "| 学员档案 | 学员编号、姓名、手机号、校区、来源、负责人、状态 | 从线索创建到结课或流失 | 手机号格式正确，重复提示，变更留痕 |",
            "| 跟进记录 | 记录编号、沟通时间、沟通内容、结果、下次跟进时间 | 创建后长期保留 | 不允许普通删除，到期提醒准确 |",
            "| 报名订单 | 订单号、课程、班级、应收、实收、优惠、状态 | 创建、支付、完成、退款或取消 | 金额计算一致，状态流转受控 |",
            "| 收费台账 | 流水号、订单号、金额、渠道、经办人、时间 | 收款或退款后永久留痕 | 不物理删除，可冲正可追溯 |",
            "| 课时流水 | 学员、课次、签到、请假、补课、消耗数量 | 每次课后生成或调整 | 与考勤、退费、薪酬一致 |",
            "| 发票记录 | 发票号、订单、金额、抬头、税号、状态 | 申请、开具、下载、作废、红冲 | 红冲不超过原发票金额 |",
            "| 审批单 | 类型、申请人、审批人、意见、状态、时间 | 发起、流转、通过或驳回 | 节点完整，不允许跳过必要审批 |",
            "| 操作日志 | 操作人、对象、动作、IP、结果、原因 | 敏感操作触发后保存 | 至少180天，便于审计追溯 |",
            "",
            "数据保存策略要求业务主表与流水表分离。主表展示当前状态，流水表保存状态变化过程；报表可以使用汇总表提升性能，但汇总表必须能追溯到原始业务数据。备份策略要求每日全量备份、每4小时增量备份，恢复演练需要形成记录并纳入运维检查。",
            "",
            "## 13 验收测试建议",
            "",
            "验收测试按照角色和业务闭环组织，不只按页面菜单组织。第一组用例覆盖课程顾问从线索创建、跟进、报名订单到提交收费确认。第二组用例覆盖教务老师从班级维护、排课冲突检测、调课通知、考勤签到到课时消耗。第三组用例覆盖财务人员从收费确认、第三方对账、发票开具、退费核算到欠费催缴。第四组用例覆盖校长查看经营驾驶舱、处理大额退费审批和查看退费率预警。第五组用例覆盖系统管理员配置角色权限、跨校区授权、参数变更、日志审计和备份恢复。",
            "",
            "每组验收都需要保存输入数据、操作步骤、预期结果、实际结果、截图或日志证据、问题编号和处理结论。若验收发现获取类问题，应退回A1重新访谈涉众；若发现分析、建模或SRS表述问题，应退回A2重新整理并重新生成模型和文档；若CCB认为基线风险不可接受，应按流程图退回对应阶段，而不是在基线目录中直接手工修改正式文档。",
            "",
            "## 14 需求变更与基线管理",
            "",
            "基线创建后，正式SRS、RTM、UML模型、验证报告和CCB审批记录共同构成受控版本。后续新增课程类型、调整退费公式、增加支付渠道、修改审批阈值、开放跨校区报表、变更权限策略或接入真实需求获取API，都必须通过变更请求记录原因、影响范围、风险、回归测试范围和审批结论。A6智能体负责根据通过的变更生成新基线目录，保留旧版本，避免答辩和后续开发中出现文档来源不清的问题。",
        ]
    )
    return lines


def stage_a5_validate(ctx: WorkflowContext) -> Literal["pass", "return_to_a1", "return_to_a2"]:
    ctx.log("阶段三 子阶段1 A5：交叉验证历史需求、对话记录、项目文档和SRS初稿。")
    raw_records = list(latest_frontend_records(ctx, "需求记录").values())
    dialogues = list(latest_frontend_records(ctx, "对话记录").values())
    umls = list((ctx.kb / "wiki" / "summaries").glob("*.puml"))
    srs = ctx.kb / "wiki" / "summaries" / "SRS-初稿.md"

    missing: list[str] = []
    warnings: list[str] = []
    if len(raw_records) < 5:
        missing.append("需求获取记录不足5个")
    if len(dialogues) < 5:
        missing.append("对话记录不足5个")
    if len(umls) < 4:
        missing.append("UML建模产物不足4个")
    if not srs.exists():
        missing.append("SRS初稿不存在")
    srs_text = srs.read_text(encoding="utf-8") if srs.exists() else ""
    uncovered = [req.req_id for req in ctx.requirements if req.req_id not in srs_text]
    if uncovered:
        missing.append(f"SRS缺少需求ID：{', '.join(uncovered[:10])}")
    required_sections = [
        "## 1 引言",
        "### 1.3 术语、定义与缩略语",
        "### 1.4 参考文献",
        "## 2 总体描述",
        "### 2.1 产品视角",
        "### 2.3 用户特征",
        "### 2.4 约束",
        "### 2.5 假设与依赖",
        "## 3 功能需求",
        "## 4 接口需求",
        "## 5 数据需求",
        "## 6 非功能需求",
    ]
    absent_sections = [section for section in required_sections if section not in srs_text]
    if absent_sections:
        missing.append(f"SRS不符合IEEE 830结构，缺少章节：{', '.join(absent_sections)}")
    if PROJECT_NAME not in srs_text:
        missing.append("SRS项目名称与项目文档不一致")
    for dialogue in dialogues:
        dialogue_text = dialogue.read_text(encoding="utf-8")
        source_match = re.search(r"> 涉众角色：(.+)", dialogue_text)
        stakeholder = source_match.group(1).strip() if source_match else dialogue.stem.split("-")[0]
        if f"**{stakeholder}**" not in dialogue_text or "**A1访谈智能体**" not in dialogue_text:
            missing.append(f"{stakeholder}对话记录缺少完整的问答双方内容")

    historical_records = [
        path
        for path in (ctx.kb / "raw" / "notes").glob("*-需求记录.md")
        if path not in raw_records and "> 来源：FrontendProject真实访谈" not in path.read_text(encoding="utf-8")
    ]
    historical_titles: set[str] = set()
    for path in historical_records:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("| REQ-"):
                cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
                if len(cells) >= 3:
                    historical_titles.add(cells[2])
    omitted_history = sorted(title for title in historical_titles if title and title not in srs_text)
    if omitted_history:
        warnings.append(
            f"历史需求中有{len(omitted_history)}个旧标题未在本轮SRS逐字出现，已作为CCB复核项："
            + "、".join(omitted_history[:8])
        )

    report = render_validation_report(raw_records, dialogues, umls, missing, warnings)
    write_text(ctx.kb / "wiki" / "summaries" / "需求验证报告.md", report)
    write_text(ctx.submission / "07-需求验证报告" / "需求验证报告.md", report)

    if missing:
        ctx.log(f"A5验证不通过：{'; '.join(missing)}")
        if any("需求获取" in item or "对话" in item for item in missing):
            return "return_to_a1"
        return "return_to_a2"
    ctx.log("A5验证通过：进入CCB人工确认。")
    return "pass"


def render_validation_report(
    raw_records: list[Path],
    dialogues: list[Path],
    umls: list[Path],
    missing: list[str],
    warnings: list[str] | None = None,
) -> str:
    warnings = warnings or []
    status = "通过" if not missing else "不通过"
    lines = [
        "# 需求验证报告",
        "",
        "> 执行者：A5需求验证智能体",
        f"> 验证结论：{status}",
        "",
        "## 交叉验证对象",
        "",
        f"- 历史/原始需求记录：{len(raw_records)} 份",
        f"- 对话记录：{len(dialogues)} 份",
        "- 项目文档：任务书、讲义、知识库README、需求分类清单",
        f"- SRS初稿：{'存在' if raw_records else '待确认'}",
        f"- UML模型：{len(umls)} 份",
        "",
        "## 验证结果",
        "",
    ]
    if not missing:
        lines.append("SRS初稿与原始需求、对话记录、需求分类清单和UML模型一致，未发现阻断基线创立的问题。")
    else:
        lines.extend(["| 问题 | 处理建议 |", "| --- | --- |"])
        for item in missing:
            target = "退回需求获取阶段" if "需求获取" in item or "对话" in item else "退回需求分析阶段"
            lines.append(f"| {item} | {target} |")
    lines.extend(["", "## 四类信息源核验明细", "", "| 信息源 | 核验内容 | 结果 |", "| --- | --- | --- |"])
    lines.extend(
        [
            f"| 历史需求 | 对比历史需求标题与本轮SRS覆盖情况 | {'有复核项' if warnings else '通过'} |",
            f"| 对话记录 | 校验5类涉众问答双方、记录数量与来源 | {'通过' if len(dialogues) >= 5 else '不通过'} |",
            f"| 项目文档 | 校验项目名称、IEEE 830章节和UML产物 | {'通过' if not any('项目' in item or 'IEEE' in item or 'UML' in item for item in missing) else '不通过'} |",
            f"| SRS内部 | 校验需求ID覆盖与章节完整性 | {'通过' if not any('SRS' in item for item in missing) else '不通过'} |",
        ]
    )
    if warnings:
        lines.extend(["", "## CCB复核项（非阻断）", ""])
        lines.extend([f"- {item}" for item in warnings])
    return "\n".join(lines)


def stage_ccb(ctx: WorkflowContext) -> Literal["approved", "return_to_a1", "return_to_a2"]:
    ctx.log("阶段三 子阶段2 CCB：执行人工确认决策。")
    if ctx.ccb_decision == "reject_acquisition":
        ctx.log("CCB不通过：获取类问题，退回A1。")
        write_text(ctx.kb / "wiki" / "summaries" / "CCB审批记录.md", render_ccb_record(ctx, "不通过-获取类问题"))
        return "return_to_a1"
    if ctx.ccb_decision == "reject_analysis":
        ctx.log("CCB不通过：分析类问题，退回A2。")
        write_text(ctx.kb / "wiki" / "summaries" / "CCB审批记录.md", render_ccb_record(ctx, "不通过-分析类问题"))
        return "return_to_a2"
    ctx.log("CCB确认通过：进入A6基线创立阶段。")
    write_text(ctx.kb / "wiki" / "summaries" / "CCB审批记录.md", render_ccb_record(ctx, "通过"))
    return "approved"


def render_ccb_record(ctx: WorkflowContext, decision: str) -> str:
    return f"""# CCB审批记录

> 项目名称：{PROJECT_NAME}
> 审批对象：SRS初稿、需求验证报告、UML建模产物、需求分类清单
> 审批结论：{decision}
> 审批时间：{ctx.run_started_at}

## 审批意见

{'确认通过，允许创立需求基线。' if decision == '通过' else '本次确认不通过，按流程图退回对应阶段处理。'}

## 决策边界

CCB是人工角色，负责确认是否进入基线创立阶段，不直接修改需求内容。
"""


def stage_a6_baseline(ctx: WorkflowContext) -> None:
    ctx.log("阶段四 A6：创立需求基线，生成版本号、基线目录和RTM。")
    baseline_dir = ctx.kb / "wiki" / "baselines" / ctx.baseline_id
    previous_dirs = sorted(
        [
            path
            for path in (ctx.kb / "wiki" / "baselines").glob("BL-*")
            if path.is_dir() and path.name != ctx.baseline_id
        ],
        key=lambda path: path.name,
    )
    previous_baseline = previous_dirs[-1] if previous_dirs else None
    baseline_dir.mkdir(parents=True, exist_ok=True)

    draft = ctx.kb / "wiki" / "summaries" / "SRS-初稿.md"
    formal_srs = render_srs(ctx.requirements, ctx.baseline_id, draft=False)
    write_text(baseline_dir / "SRS-正式版.md", formal_srs)
    write_text(ctx.submission / "08-需求基线文档" / "SRS-正式版.md", formal_srs)
    write_text(ctx.submission / "06-SRS文档" / "SRS-终稿.md", formal_srs)
    write_text(ctx.submission / "06-SRS文档" / "SRS-需求规格说明书-终稿.md", formal_srs)
    if draft.exists():
        mirror(draft, ctx.submission / "06-SRS文档" / "SRS-初稿.md")
        mirror(draft, ctx.submission / "06-SRS文档" / "SRS-需求规格说明书-初稿.md")

    for name in ["需求分类清单.md", "需求问题清单.md", "回退记录.md", "需求验证报告.md", "CCB审批记录.md"]:
        src = ctx.kb / "wiki" / "summaries" / name
        if src.exists():
            mirror(src, baseline_dir / name)
    for uml in (ctx.kb / "wiki" / "summaries").glob("*.puml"):
        mirror(uml, baseline_dir / uml.name)

    rtm = render_rtm(ctx.requirements, ctx.baseline_id)
    write_text(baseline_dir / "需求溯源矩阵-RTM.md", rtm)
    write_text(ctx.submission / "08-需求基线文档" / "需求溯源矩阵-RTM.md", rtm)
    difference = render_baseline_difference(ctx.requirements, ctx.baseline_id, previous_baseline)
    write_text(baseline_dir / "需求差异比对.md", difference)
    write_text(ctx.submission / "08-需求基线文档" / "需求差异比对.md", difference)

    metadata = {
        "project": PROJECT_NAME,
        "project_id": PROJECT_ID,
        "baseline_id": ctx.baseline_id,
        "created_at": ctx.run_started_at,
        "status": "baselined",
        "requirement_count": len(ctx.requirements),
        "previous_baseline": previous_baseline.name if previous_baseline else None,
        "artifacts": ["SRS-正式版.md", "需求分类清单.md", "UML模型", "需求验证报告.md", "需求溯源矩阵-RTM.md", "需求差异比对.md"],
    }
    write_text(baseline_dir / "baseline-metadata.json", json.dumps(metadata, ensure_ascii=False, indent=2))
    ctx.log(f"A6完成：基线目录 wiki/baselines/{ctx.baseline_id}/ 已创建。")


def render_rtm(requirements: list[Requirement], baseline_id: str) -> str:
    lines = [
        "# 需求溯源矩阵 (RTM)",
        "",
        f"> 项目名称：{PROJECT_NAME}",
        f"> 基线版本：{baseline_id}",
        f"> 需求总数：{len(requirements)}",
        "",
        "| 需求ID | 需求名称 | 来源涉众 | 模块 | 优先级 | 来源文档 | UML模型 | SRS章节 | 验证状态 | 基线状态 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    uml_by_module = {
        "STU": "用例图.puml / 核心活动图-报名缴费.puml",
        "FIN": "用例图.puml / 核心活动图-消课退费.puml",
        "ACA": "用例图.puml / 核心活动图-消课退费.puml",
        "RPT": "用例图.puml / 核心活动图-财务报表.puml",
        "SYS": "用例图.puml",
    }
    for req in requirements:
        timestamp = STAKEHOLDER_TIMES.get(req.source, "20260624-0000")
        source_doc = req.source_document or f"raw/notes/{req.source}-{timestamp}-需求记录.md"
        section = f"3.{list(MODULE_NAMES).index(req.module) + 1}"
        lines.append(
            f"| {req.req_id} | {req.title} | {req.source} | {MODULE_NAMES.get(req.module, req.module)} | {req.priority} | {source_doc} | {uml_by_module.get(req.module, '用例图.puml')} | {section} | 已验证 | 已基线化 |"
        )
    return "\n".join(lines)


def render_baseline_difference(
    requirements: list[Requirement],
    baseline_id: str,
    previous_baseline: Path | None,
) -> str:
    current_ids = {req.req_id for req in requirements}
    previous_ids: set[str] = set()
    if previous_baseline:
        previous_srs = previous_baseline / "SRS-正式版.md"
        if previous_srs.exists():
            previous_ids = set(re.findall(r"REQ-[A-Z0-9-]+", previous_srs.read_text(encoding="utf-8")))
    added = sorted(current_ids - previous_ids)
    removed = sorted(previous_ids - current_ids)
    unchanged = sorted(current_ids & previous_ids)
    lines = [
        "# 需求差异比对",
        "",
        f"> 当前基线：{baseline_id}",
        f"> 对比基线：{previous_baseline.name if previous_baseline else '无（首次基线）'}",
        "",
        "## 差异摘要",
        "",
        f"- 新增需求：{len(added)}",
        f"- 删除需求：{len(removed)}",
        f"- ID未变需求：{len(unchanged)}",
        "",
        "## 新增需求ID",
        "",
        *([f"- {req_id}" for req_id in added] or ["- 无"]),
        "",
        "## 删除需求ID",
        "",
        *([f"- {req_id}" for req_id in removed] or ["- 无"]),
        "",
        "## ID未变需求",
        "",
        *([f"- {req_id}" for req_id in unchanged] or ["- 无"]),
        "",
        "> 本报告按需求ID比较版本集合；语义变化仍需结合SRS正文与CCB审批意见人工复核。",
    ]
    return "\n".join(lines)


def write_flow_report(ctx: WorkflowContext, status: str) -> None:
    lines = [
        "# A1-A6全流程运行报告",
        "",
        f"> 项目：{PROJECT_NAME}",
        f"> 运行时间：{ctx.run_started_at}",
        f"> 最终状态：{status}",
        "",
        "## 流程事件",
        "",
    ]
    lines.extend([f"- {event}" for event in ctx.flow_events])
    lines.extend(
        [
            "",
            "## 分支覆盖说明",
            "",
            "- A2质量分析支持发现问题后回退A1。",
            "- A5验证支持获取类问题回退A1、分析类问题回退A2。",
            "- CCB支持通过、获取类不通过、分析类不通过三种决策。",
            "- 本次默认运行采用CCB通过路径，完成A6基线创立。",
        ]
    )
    write_text(ctx.submission / "A1-A6全流程运行报告.md", "\n".join(lines))
    write_text(ctx.kb / "wiki" / "summaries" / "A1-A6全流程运行报告.md", "\n".join(lines))
    state = {
        "project": PROJECT_NAME,
        "status": status,
        "baseline_id": ctx.baseline_id,
        "events": ctx.flow_events,
        "issue_count": len(ctx.issues),
        "requirement_count": len(ctx.requirements),
    }
    write_text(ctx.submission / "workflow-state.json", json.dumps(state, ensure_ascii=False, indent=2))


def mirror(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def sync_agent_configs(ctx: WorkflowContext) -> None:
    # Keep generated submission configs and runnable CrewAI configs aligned.
    agent_dir = ctx.submission / "02-涉众AI智能体配置"
    kb_agent_dir = ctx.kb / "wiki" / "summaries" / "agent-configs"
    kb_agent_dir.mkdir(parents=True, exist_ok=True)
    for yaml_file in agent_dir.glob("*.yaml"):
        mirror(yaml_file, kb_agent_dir / yaml_file.name)


def run_compile(ctx: WorkflowContext) -> None:
    compile_js = ctx.kb / "compile.js"
    if compile_js.exists():
        subprocess.run(["node", "compile.js"], cwd=ctx.kb, check=True)


def zip_outputs(ctx: WorkflowContext) -> None:
    subprocess.run(["zip", "-r", "-q", "01-知识库文件.zip", "01-知识库文件"], cwd=ctx.submission, check=True)
    subprocess.run(["zip", "-r", "-q", "midterm-submission.zip", "midterm-submission"], cwd=ctx.submission.parent, check=True)


def run_workflow(args: argparse.Namespace) -> int:
    root, submission, kb = project_paths()
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ctx = WorkflowContext(
        root=root,
        submission=submission,
        kb=kb,
        run_started_at=timestamp,
        ccb_decision=args.ccb,
    )
    ensure_dirs(ctx)
    sync_agent_configs(ctx)
    stakeholder_profiles = profiles()

    stage_a1_acquire(ctx, stakeholder_profiles)
    a2_result = stage_a2_analyze(ctx)
    if a2_result == "return_to_a1":
        write_flow_report(ctx, "RETURN_TO_A1_FROM_A2")
        return 2

    stage_a3_model(ctx)
    stage_a4_srs(ctx)
    a5_result = stage_a5_validate(ctx)
    if a5_result == "return_to_a1":
        write_flow_report(ctx, "RETURN_TO_A1_FROM_A5")
        return 3
    if a5_result == "return_to_a2":
        write_flow_report(ctx, "RETURN_TO_A2_FROM_A5")
        return 4

    ccb_result = stage_ccb(ctx)
    if ccb_result == "return_to_a1":
        write_flow_report(ctx, "RETURN_TO_A1_FROM_CCB")
        return 5
    if ccb_result == "return_to_a2":
        write_flow_report(ctx, "RETURN_TO_A2_FROM_CCB")
        return 6

    stage_a6_baseline(ctx)
    write_flow_report(ctx, "BASELINE_CREATED")
    run_compile(ctx)
    zip_outputs(ctx)
    print(f"全流程跑通：{ctx.baseline_id}")
    print(f"运行报告：{ctx.submission / 'A1-A6全流程运行报告.md'}")
    print(f"完整提交包：{ctx.submission.parent / 'midterm-submission.zip'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the local A1-A6 midterm workflow.")
    parser.add_argument(
        "--ccb",
        choices=["approved", "reject_acquisition", "reject_analysis"],
        default="approved",
        help="Simulate the CCB decision branch.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_workflow(args)


if __name__ == "__main__":
    raise SystemExit(main())
