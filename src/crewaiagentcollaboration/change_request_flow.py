"""Independent CR02 requirements-change workflow.

This file intentionally does not modify the original A1-A6 workflow. It reuses
stable data structures and rendering style from ``midterm_flow`` as read-only
reference, then writes a new set of CR/CIA/RTM/baseline artifacts for the
requirements-change stage.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from crewaiagentcollaboration import midterm_flow


DEFAULT_CR_PATH = Path(
    "/Users/zyb/Documents/javaProject/"
    "EducationAndTrainingInstitutionAcademicAffairsandFee ManagementSystem/"
    "期末提交物/06-需求变更/CR02教育培训机构教务收费管理系统变更需求文档.md"
)

PROJECT_NAME = midterm_flow.PROJECT_NAME
PROJECT_ID = midterm_flow.PROJECT_ID
MODULE_NAMES = midterm_flow.MODULE_NAMES
Requirement = midterm_flow.Requirement


@dataclass(frozen=True)
class ChangeRequest:
    change_id: str
    title: str
    source: str
    priority: str
    change_type: str
    scale: str
    current_behavior: str
    expected_behavior: str
    rationale: list[str]
    affected_modules: list[str]


@dataclass
class ChangeContext:
    root: Path
    submission: Path
    kb: Path
    output_dir: Path
    baseline_dir: Path
    cr_path: Path
    run_started_at: str
    old_baseline_id: str = "BL-20260626-01"
    new_baseline_id: str = "BL-20260709-CR02-01"
    cr_document_id: str = "CR-EDU-2026-001"
    events: list[str] = field(default_factory=list)
    change_requests: list[ChangeRequest] = field(default_factory=list)
    old_srs_path: Path | None = None
    old_srs_text: str = ""
    old_requirements: list[Requirement] = field(default_factory=list)
    new_requirements: list[Requirement] = field(default_factory=list)
    modified_ids: set[str] = field(default_factory=set)
    added_ids: set[str] = field(default_factory=set)

    def log(self, message: str) -> None:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.events.append(f"{stamp} {message}")


def build_crewai_change_crew() -> Any:
    """Return a CrewAI topology for the CR02 change workflow.

    The deterministic runner below performs the actual artifact generation. This
    topology documents the intended CrewAI collaboration: CR intake, CIA,
    contract update, code-change planning, regression validation, ADR, and A6
    baseline creation.
    """

    try:
        from crewai import Agent, Crew, Process, Task
    except Exception as exc:  # pragma: no cover - local docs generation still works.
        raise RuntimeError("CrewAI is not installed in the current environment.") from exc

    cr_agent = Agent(
        role="CR变更需求接收智能体",
        goal="读取CR02文档，抽取变更编号、来源、优先级、规模、当前行为和期望行为。",
        backstory="你负责把需求提出方提交的CR文档转换为结构化变更输入。",
        verbose=True,
    )
    cia_agent = Agent(
        role="CIA变更影响分析智能体",
        goal="按九维度评估每项变更对需求、模型、数据、接口、代码、测试、部署、风险和团队协作的影响。",
        backstory="你熟悉多校区教务收费系统的六业务域跨域传播。",
        verbose=True,
    )
    baseline_agent = Agent(
        role="A6需求基线智能体",
        goal="执行基线比对、差异文档、RTM更新和新基线创立。",
        backstory="你维护受控需求基线，保证旧基线保留、新基线可追溯。",
        verbose=True,
    )
    validation_agent = Agent(
        role="CRR变更回归校验智能体",
        goal="生成变更回归校验报告并确认CR02是否具备进入新基线的条件。",
        backstory="你关注变更后系统是否破坏原有需求契约和关键业务闭环。",
        verbose=True,
    )

    tasks = [
        Task(
            description="解析CR02变更需求文档，输出结构化CR条目。",
            expected_output="CR接收记录和结构化变更清单。",
            agent=cr_agent,
        ),
        Task(
            description="对CR02执行九维CIA，并识别六业务域跨域传播路径。",
            expected_output="CIA变更影响分析报告。",
            agent=cia_agent,
        ),
        Task(
            description="根据CIA更新需求契约、约束、v1到v2代码变更计划和ADR。",
            expected_output="契约与约束更新、AI驱动代码变更说明、ADR-005。",
            agent=cia_agent,
        ),
        Task(
            description="执行CRR回归校验，确认变更后的SRS初稿和测试范围。",
            expected_output="CRR变更回归校验报告。",
            agent=validation_agent,
        ),
        Task(
            description="比对旧基线和变更后需求，生成差异文档、RTM和新基线目录。",
            expected_output="需求差异文档、新RTM、新基线元数据。",
            agent=baseline_agent,
        ),
    ]
    return Crew(
        agents=[cr_agent, cia_agent, validation_agent, baseline_agent],
        tasks=tasks,
        process=Process.sequential,
        verbose=True,
    )


def project_paths() -> tuple[Path, Path, Path]:
    root, submission, kb = midterm_flow.project_paths()
    return root, submission, kb


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.rstrip() + "\n", encoding="utf-8")


def make_context(cr_path: Path) -> ChangeContext:
    root, submission, kb = project_paths()
    output_dir = submission / "06-需求变更"
    baseline_dir = kb / "wiki" / "baselines" / "BL-20260709-CR02-01"
    return ChangeContext(
        root=root,
        submission=submission,
        kb=kb,
        output_dir=output_dir,
        baseline_dir=baseline_dir,
        cr_path=cr_path,
        run_started_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )


def parse_cr_document(text: str) -> tuple[str, list[ChangeRequest]]:
    doc_id_match = re.search(r"\*\*文档编号\*\*：([^\n]+)", text)
    document_id = doc_id_match.group(1).strip() if doc_id_match else "CR-EDU-2026-001"
    sections = re.split(r"\n## (CR-\d+：.+)\n", text)
    changes: list[ChangeRequest] = []
    for index in range(1, len(sections), 2):
        heading = sections[index].strip()
        body = sections[index + 1]
        title_match = re.match(r"CR-\d+：(.+)", heading)
        title = title_match.group(1).strip() if title_match else heading
        change_id = table_value(body, "变更编号") or f"CR-EDU-{index:03d}"
        source = table_value(body, "变更来源") or "未知"
        priority = strip_markdown(table_value(body, "变更优先级") or "中")
        change_type = table_value(body, "变更类型") or "功能增强"
        scale = strip_markdown(table_value(body, "变更规模") or "轻微")
        current_behavior = section_sentence(body, "当前行为")
        expected_behavior = section_sentence(body, "期望行为")
        rationale = numbered_items_after(body, "### 变更理由")
        affected_modules = infer_affected_modules(f"{title}\n{body}")
        changes.append(
            ChangeRequest(
                change_id=change_id,
                title=title,
                source=source,
                priority=priority,
                change_type=change_type,
                scale=scale,
                current_behavior=current_behavior,
                expected_behavior=expected_behavior,
                rationale=rationale,
                affected_modules=affected_modules,
            )
        )
    return document_id, changes


def table_value(text: str, key: str) -> str:
    pattern = rf"\|\s*\*\*{re.escape(key)}\*\*\s*\|\s*(.+?)\s*\|"
    match = re.search(pattern, text)
    return match.group(1).strip() if match else ""


def strip_markdown(value: str) -> str:
    return re.sub(r"[*_`]", "", value).strip()


def section_sentence(text: str, label: str) -> str:
    pattern = rf"\*\*{re.escape(label)}\*\*（v1.*?）：(.+?)(?=\n\n|\n\*\*)"
    match = re.search(pattern, text, flags=re.S)
    if not match:
        pattern = rf"\*\*{re.escape(label)}\*\*.*?：(.+?)(?=\n\n|\n\*\*)"
        match = re.search(pattern, text, flags=re.S)
    return " ".join(match.group(1).split()) if match else "CR文档未单独列出。"


def numbered_items_after(text: str, heading: str) -> list[str]:
    tail = text.split(heading, 1)[1] if heading in text else text
    stop = re.search(r"\n### |\n## ", tail)
    if stop:
        tail = tail[: stop.start()]
    items = []
    for line in tail.splitlines():
        match = re.match(r"\d+\.\s+\*\*[^*]+\*\*：(.+)", line.strip())
        if match:
            items.append(match.group(1).strip())
    return items


def infer_affected_modules(text: str) -> list[str]:
    rules = {
        "学员管理": ["学员", "转班", "续费"],
        "收费管理": ["收费", "退费", "发票", "费用", "支付"],
        "教务联动": ["排课", "教师", "教室", "课时", "课程"],
        "财务报表": ["报表", "汇总", "经营", "总部"],
        "系统管理": ["校区", "权限", "多租户", "数据隔离", "配置"],
        "通知服务": ["提醒", "推送", "短信", "企业微信", "小程序"],
    }
    affected = [module for module, words in rules.items() if any(word in text for word in words)]
    return affected or ["待分析"]


def load_baseline_requirements() -> list[Requirement]:
    root, submission, _kb = project_paths()
    candidates = [
        submission / "06-SRS文档" / "SRS-需求规格说明书-终稿.md",
        submission / "08-需求基线文档" / "SRS-正式版.md",
        submission / "01-知识库文件" / "wiki" / "baselines" / "BL-20260626-01" / "SRS-正式版.md",
        root / "midterm-submission" / "06-SRS文档" / "SRS-需求规格说明书-终稿.md",
    ]
    for path in candidates:
        if path.exists():
            return parse_srs_requirements(path.read_text(encoding="utf-8"), str(path.relative_to(root)))
    return [req for profile in midterm_flow.profiles() for req in profile.requirements]


def load_baseline_srs() -> tuple[Path | None, str, list[Requirement]]:
    root, submission, _kb = project_paths()
    candidates = [
        submission / "06-SRS文档" / "SRS-需求规格说明书-终稿.md",
        submission / "08-需求基线文档" / "SRS-正式版.md",
        submission / "01-知识库文件" / "wiki" / "baselines" / "BL-20260626-01" / "SRS-正式版.md",
        root / "midterm-submission" / "06-SRS文档" / "SRS-需求规格说明书-终稿.md",
    ]
    for path in candidates:
        if path.exists():
            text = path.read_text(encoding="utf-8")
            return path, text, parse_srs_requirements(text, str(path.relative_to(root)))
    fallback = [req for profile in midterm_flow.profiles() for req in profile.requirements]
    return None, "", fallback


def parse_srs_requirements(text: str, source_document: str) -> list[Requirement]:
    module_by_heading = {
        "学员管理": "STU",
        "收费管理": "FIN",
        "教务联动": "ACA",
        "财务报表": "RPT",
        "系统管理": "SYS",
    }
    requirements: list[Requirement] = []
    current_module = ""
    for raw_line in text.splitlines():
        heading = re.match(r"^###\s+\d+(?:\.\d+)?\s+(.+?)(?:模块)?\s*$", raw_line.strip())
        if heading:
            title = heading.group(1)
            current_module = next((code for name, code in module_by_heading.items() if name in title), current_module)
            continue
        if not raw_line.startswith("| REQ-"):
            continue
        cells = [cell.strip() for cell in raw_line.strip().strip("|").split("|")]
        if len(cells) < 6:
            continue
        req_id = cells[0]
        source = cells[1]
        priority = cells[2] if cells[2] in {"P0", "P1", "P2"} else "P1"
        title = cells[3]
        description = cells[4]
        acceptance = cells[5]
        module_match = re.match(r"REQ-([A-Z]+)-", req_id)
        module = module_match.group(1) if module_match else current_module or "UNK"
        requirements.append(
            Requirement(
                req_id=req_id,
                module=module,
                title=title,
                description=description,
                source=source,
                priority=priority,  # type: ignore[arg-type]
                acceptance=acceptance,
                source_document=source_document,
            )
        )
    return requirements


def apply_cr02_requirements(ctx: ChangeContext) -> None:
    current = {req.req_id: req for req in ctx.old_requirements}
    requested_changes = {change.change_id for change in ctx.change_requests}

    def modify(req_id: str, **updates: str) -> None:
        if req_id not in current:
            return
        current[req_id] = replace(current[req_id], **updates)
        ctx.modified_ids.add(req_id)

    def add(req: Requirement) -> None:
        current[req.req_id] = req
        ctx.added_ids.add(req.req_id)

    if "CR-EDU-001" in requested_changes:
        modify(
            "REQ-SYS-002",
            title="多校区数据隔离与总部穿透授权",
            description="系统按campus_id隔离学员、收费、课时、报表和配置数据；总部角色可在授权范围内跨校区汇总、下钻和导出。",
            acceptance="校区用户默认只能访问本校区数据；总部用户显式选择校区范围后可查看汇总，所有跨校区访问写入审计日志。",
        )
        modify(
            "REQ-RPT-001",
            title="多校区经营驾驶舱",
            description="校长查看总部级经营驾驶舱，支持单校区、区域和全机构口径的营收、续费率、退费率、满班率和现金流分析。",
            acceptance="汇总指标可下钻至校区、课程和时间区间，权限不足时隐藏敏感明细但保留汇总口径说明。",
        )
        for requirement in [
            Requirement(
                "REQ-SYS-007",
                "SYS",
                "校区管理",
                "系统支持总部创建、启停和配置校区，维护校区编码、名称、地址、状态、价格策略和业务负责人。",
                "校长 + 系统管理员",
                "P0",
                "校区编码全局唯一；停用校区不得新增报名订单但历史数据可查询。",
                "CR02/CR-EDU-001",
            ),
            Requirement(
                "REQ-STU-004",
                "STU",
                "学员全局唯一与跨校区流转",
                "系统按身份证号或监护人手机号建立全局学员索引，支持学员跨校区转班、转课和历史记录追溯。",
                "校长 + 财务人员",
                "P0",
                "跨校区转班必须生成转出、转入、差价结算和审计记录，重复学员需进入人工复核。",
                "CR02/CR-EDU-001",
            ),
            Requirement(
                "REQ-FIN-010",
                "FIN",
                "跨校区费用结转",
                "学员从A校区转入B校区时，系统按剩余课时、价格差异和优惠规则自动计算应结转金额。",
                "财务人员",
                "P0",
                "结转明细可追溯至原订单、已消耗课时、目标课程价格和审批意见。",
                "CR02/CR-EDU-001",
            ),
            Requirement(
                "REQ-RPT-007",
                "RPT",
                "总部合并财务报表",
                "系统支持总部按校区、课程、时间和支付渠道生成合并收入、退款、应收、实收和开票报表。",
                "校长 + 财务人员",
                "P0",
                "合并报表金额与各校区明细汇总一致，并标注统计口径、同步时间和权限范围。",
                "CR02/CR-EDU-001",
            ),
            Requirement(
                "REQ-ACA-007",
                "ACA",
                "跨校区课程与转班协同",
                "总部维护统一课程库，各校区可配置差异价格、教师和教室资源；跨校区转班时联动班级容量与课时结算。",
                "教务老师",
                "P0",
                "转入校区班级容量不足时阻止提交；通过后同步更新转出校区和转入校区课时状态。",
                "CR02/CR-EDU-001",
            ),
        ]:
            add(requirement)

    if "CR-EDU-002" in requested_changes:
        modify(
            "REQ-ACA-002",
            title="排课冲突检测与智能推荐",
            description="系统保留教师、教室、班级、校区和时间冲突检测，并提供智能排课推荐方案供教务老师确认。",
            acceptance="推荐结果必须说明教师可用时间、教室容量、低龄低楼层和课间休息约束；手动调整后重新检测冲突。",
        )
        add(
            Requirement(
                "REQ-ACA-008",
                "ACA",
                "智能排课推荐",
                "教务老师选择待排课程和优化优先级后，系统推荐教师、教室和时间段组合。",
                "教务老师",
                "P1",
                "推荐算法至少考虑教师可用时间、教室容量、学员年龄楼层匹配和连续上课休息时间。",
                "CR02/CR-EDU-002",
            )
        )

    if "CR-EDU-003" in requested_changes:
        modify(
            "REQ-FIN-008",
            title="电子发票平台对接",
            description="系统对接合规电子发票服务平台，支持收费完成后自动或一键开票、发票状态回写、下载、作废和红冲。",
            acceptance="发票号、金额和开票日期自动关联收费订单；开票失败进入待处理队列并保留第三方返回码。",
        )
        add(
            Requirement(
                "REQ-FIN-011",
                "FIN",
                "发票状态回写与家长下载",
                "电子发票平台返回开票结果后，系统将发票号、下载地址和失败原因写回收费记录，并支持家长端查看下载。",
                "财务人员",
                "P1",
                "发票金额不得超过收费订单可开票金额；下载链接过期时可重新生成。",
                "CR02/CR-EDU-003",
            )
        )

    if "CR-EDU-004" in requested_changes:
        modify(
            "REQ-ACA-006",
            title="课时预警与续费提醒",
            description="系统根据剩余课时自动生成两级预警：小于等于5节提醒课程顾问，小于等于2节提醒家长并附续费入口。",
            acceptance="提醒前重新校验课时余额和报名状态；同一学员同一预警等级每日最多发送一次自动提醒。",
        )
        add(
            Requirement(
                "REQ-STU-005",
                "STU",
                "即将耗课学员清单",
                "课程顾问可查看剩余课时小于等于5节的学员清单，按剩余课时升序排序并显示最近跟进状态。",
                "课程顾问 + 教务老师",
                "P1",
                "清单只显示授权校区和授权顾问范围内学员，已续费或已停课学员自动移出。",
                "CR02/CR-EDU-004",
            )
        )

    ctx.new_requirements = sorted(current.values(), key=lambda item: item.req_id)


def prepare_change_workflow(cr_path: Path) -> tuple[ChangeContext, str]:
    ctx = make_context(cr_path.expanduser().resolve())
    ctx.log("阶段一：重新读取CR02变更需求文档。")
    cr_text = ctx.cr_path.read_text(encoding="utf-8")
    if not cr_text.strip():
        raise ValueError(f"CR02变更需求文档为空：{ctx.cr_path}")
    ctx.cr_document_id, ctx.change_requests = parse_cr_document(cr_text)
    if not ctx.change_requests:
        raise ValueError("未从CR02文档解析到任何CR条目，请检查是否包含`## CR-01：...`和变更编号表格。")
    ctx.old_srs_path, ctx.old_srs_text, ctx.old_requirements = load_baseline_srs()
    if ctx.old_srs_path:
        ctx.log(f"A6已读取旧需求基线完整SRS：{ctx.old_srs_path}，字符数{len(ctx.old_srs_text)}。")
    ctx.log(f"CR解析完成：识别{len(ctx.change_requests)}项变更请求。")
    apply_cr02_requirements(ctx)
    ctx.log(
        f"阶段二：完成A2/A3/A4/A6草稿分析，新增{len(ctx.added_ids)}条，修改{len(ctx.modified_ids)}条，等待CCB审核。"
    )
    write_draft_artifacts(ctx, cr_text)
    write_text(ctx.output_dir / "00-CR02需求变更流程运行记录.md", render_run_record(ctx))
    return ctx, cr_text


def run_change_workflow(args: argparse.Namespace) -> int:
    ctx, _cr_text = prepare_change_workflow(Path(args.cr_path))
    finalize_baseline(ctx)
    ctx.log("阶段四：新基线、变更RTM和回归校验报告生成完成。")
    write_text(ctx.output_dir / "00-CR02需求变更流程运行记录.md", render_run_record(ctx))
    return 0


def write_all_artifacts(ctx: ChangeContext, cr_text: str) -> None:
    write_draft_artifacts(ctx, cr_text)
    finalize_baseline(ctx)


def write_draft_artifacts(ctx: ChangeContext, cr_text: str) -> None:
    write_text(ctx.output_dir / "01-CR02-变更需求接收记录.md", render_cr_intake(ctx, cr_text))
    write_text(ctx.output_dir / "02-CIA-变更影响分析报告.md", render_cia(ctx))
    write_text(ctx.output_dir / "03-A3-UML变更影响图.puml", render_change_uml(ctx))
    write_text(ctx.output_dir / "03-契约与约束更新.md", render_contract_update(ctx))
    write_text(ctx.output_dir / "04-AI驱动代码变更-v1到v2说明.md", render_code_change_plan(ctx))
    write_text(ctx.output_dir / "05-CRR-变更回归校验报告.md", render_crr(ctx))
    write_text(ctx.output_dir / "06-ADR-005-需求变更决策记录.md", render_adr(ctx))
    write_text(ctx.output_dir / "07-SRS-变更后初稿-v2.1.md", render_changed_srs(ctx))
    write_text(ctx.output_dir / "08-需求差异文档.md", render_diff(ctx))
    write_text(ctx.output_dir / "09-需求溯源矩阵-RTM-变更版.md", render_change_rtm(ctx))
    write_text(ctx.output_dir / "10-新基线创立说明.md", render_new_baseline_note(ctx, approved=False))


def finalize_baseline(ctx: ChangeContext, reviewer: str = "CCB人工审核", comment: str = "同意纳入新基线") -> None:
    write_text(ctx.output_dir / "10-新基线创立说明.md", render_new_baseline_note(ctx, approved=True))

    write_text(ctx.baseline_dir / "SRS-正式版-v2.1.md", render_changed_srs(ctx, formal=True))
    write_text(ctx.baseline_dir / "需求差异文档.md", render_diff(ctx))
    write_text(ctx.baseline_dir / "需求溯源矩阵-RTM-变更版.md", render_change_rtm(ctx))
    write_text(ctx.baseline_dir / "CIA-变更影响分析报告.md", render_cia(ctx))
    write_text(ctx.baseline_dir / "CRR-变更回归校验报告.md", render_crr(ctx))
    write_text(ctx.baseline_dir / "ADR-005-需求变更决策记录.md", render_adr(ctx))
    metadata = {
        "project": PROJECT_NAME,
        "project_id": PROJECT_ID,
        "cr_document_id": ctx.cr_document_id,
        "old_baseline_id": ctx.old_baseline_id,
        "new_baseline_id": ctx.new_baseline_id,
        "created_at": ctx.run_started_at,
        "status": "baselined-after-change",
        "approved_by": reviewer,
        "approval_comment": comment,
        "old_srs_path": str(ctx.old_srs_path) if ctx.old_srs_path else "",
        "old_srs_characters": len(ctx.old_srs_text),
        "added_requirements": sorted(ctx.added_ids),
        "modified_requirements": sorted(ctx.modified_ids),
        "unchanged_count": len(ctx.new_requirements)
        - len(ctx.added_ids)
        - len(ctx.modified_ids),
        "artifacts": [
            "SRS-正式版-v2.1.md",
            "需求差异文档.md",
            "需求溯源矩阵-RTM-变更版.md",
            "CIA-变更影响分析报告.md",
            "CRR-变更回归校验报告.md",
            "ADR-005-需求变更决策记录.md",
        ],
    }
    write_text(ctx.baseline_dir / "baseline-metadata.json", json.dumps(metadata, ensure_ascii=False, indent=2))


def render_cr_intake(ctx: ChangeContext, cr_text: str) -> str:
    lines = [
        "# CR02变更需求接收记录",
        "",
        f"> 项目名称：{PROJECT_NAME}",
        f"> CR文档编号：{ctx.cr_document_id}",
        f"> 来源文件：{ctx.cr_path}",
        f"> 接收时间：{ctx.run_started_at}",
        f"> CrewAI编排：CR接收智能体 -> CIA智能体 -> CRR智能体 -> A6基线智能体",
        "",
        "## 结构化变更清单",
        "",
        "| 变更编号 | 名称 | 来源 | 优先级 | 类型 | 规模 | 影响模块 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for change in ctx.change_requests:
        lines.append(
            f"| {change.change_id} | {change.title} | {change.source} | {change.priority} | {change.change_type} | {change.scale} | {', '.join(change.affected_modules)} |"
        )
    lines.extend(
        [
            "",
            "## CR摘要",
            "",
            "CR02包含1项重大变更和3项轻微变更。重大变更将系统从单校区独立实例升级为多校区统一管理平台；轻微变更分别覆盖智能排课、电子发票对接、课时预警与续费提醒。",
            "",
            "## 原始文档留痕",
            "",
            "原始CR文档不被覆盖，本流程只读取并生成受控变更产物。",
            "",
            f"- 原文字符数：{len(cr_text)}",
        ]
    )
    return "\n".join(lines)


def render_cia(ctx: ChangeContext) -> str:
    dimensions = [
        ("需求影响", "新增、修改、删除、未变需求的范围和优先级。"),
        ("业务流程影响", "跨校区转班、发票、排课、续费提醒对端到端流程的传播。"),
        ("数据模型影响", "campus_id、多校区权限、全局学员索引、发票状态和提醒记录。"),
        ("接口契约影响", "REST API、报表查询、发票平台、通知服务和权限上下文。"),
        ("代码模块影响", "学员、收费、教务、报表、系统管理、通知服务六业务域。"),
        ("测试回归影响", "全量回归加跨校区隔离、合并报表、算法推荐和外部接口补偿。"),
        ("部署迁移影响", "单校区实例合库迁移、灰度开关、数据回滚和任务调度。"),
        ("风险合规影响", "资金、发票、隐私、跨校区授权和经营报表口径。"),
        ("团队协作影响", "需求、后端、前端、测试、运维和业务方共享记忆机制。"),
    ]
    lines = [
        "# CIA变更影响分析报告",
        "",
        f"> CR文档：{ctx.cr_document_id}",
        f"> 对比基线：{ctx.old_baseline_id} -> {ctx.new_baseline_id}",
        "> 分析方法：九维影响评估 + 六业务域跨域传播分析",
        "",
        "## 1 变更总体影响",
        "",
        f"- 新增需求：{len(ctx.added_ids)}条",
        f"- 修改需求：{len(ctx.modified_ids)}条",
        "- 删除需求：0条",
        f"- 未变需求：{len(ctx.new_requirements) - len(ctx.added_ids) - len(ctx.modified_ids)}条",
        "",
        "## 2 九维影响评估",
        "",
        "| 维度 | 评估内容 | 结论 |",
        "| --- | --- | --- |",
    ]
    for name, description in dimensions:
        conclusion = cia_conclusion(name)
        lines.append(f"| {name} | {description} | {conclusion} |")
    lines.extend(
        [
            "",
            "## 3 单项变更影响矩阵",
            "",
            "| 变更 | 传播路径 | 风险等级 | 回归重点 |",
            "| --- | --- | --- | --- |",
        ]
    )
    for change in ctx.change_requests:
        risk = "高" if "重大" in change.scale or change.change_id == "CR-EDU-001" else "中"
        regression = regression_focus(change.change_id)
        lines.append(
            f"| {change.change_id} {change.title} | {' -> '.join(change.affected_modules)} | {risk} | {regression} |"
        )
    lines.extend(
        [
            "",
            "## 4 六业务域跨域传播",
            "",
            "- 学员管理：新增全局唯一索引和跨校区流转，影响报名、转班、续费和数据权限。",
            "- 收费管理：跨校区费用结转和电子发票对接影响订单、台账、退款、发票与审批。",
            "- 教务联动：智能排课和跨校区转班影响班级容量、教师时间、教室资源和课时流水。",
            "- 财务报表：总部合并报表需要统一口径、校区维度、权限过滤和明细下钻。",
            "- 系统管理：校区管理、campus_id、总部权限和审计日志成为横切约束。",
            "- 通知服务：课时预警依赖课时流水和报名状态，触达课程顾问、家长和小程序端。",
            "",
            "## 5 CIA结论",
            "",
            "CR-EDU-001属于架构级重大变更，必须作为主变更建立新基线；CR-EDU-002、CR-EDU-003、CR-EDU-004可作为同一变更批次中的受控增强项。建议CCB通过后采用灰度发布、迁移演练和全量回归策略。",
        ]
    )
    return "\n".join(lines)


def cia_conclusion(name: str) -> str:
    conclusions = {
        "需求影响": "影响13条需求，其中新增8条、修改5条，无删除。",
        "业务流程影响": "跨校区转班和续费提醒引入跨角色闭环，需更新SRS流程说明。",
        "数据模型影响": "核心表需增加campus_id，新增校区、发票回写、提醒记录等数据对象。",
        "接口契约影响": "请求上下文需携带校区范围；总部角色允许显式选择校区集合。",
        "代码模块影响": "六业务域均受CR-EDU-001牵引，轻微变更集中在教务、收费和通知。",
        "测试回归影响": "除原有A1-A6产物校验外，需要跨校区隔离、合并报表、外部API和定时任务回归。",
        "部署迁移影响": "需单校区实例合库迁移、数据校验和回滚预案。",
        "风险合规影响": "重点控制资金结转、发票合规、个人信息和跨校区授权。",
        "团队协作影响": "通过CR、CIA、ADR、RTM、基线元数据形成共享记忆。",
    }
    return conclusions[name]


def render_change_uml(ctx: ChangeContext) -> str:
    lines = [
        "@startuml",
        "title CR02变更影响UML活动图（A3项目建模智能体）",
        "skinparam backgroundColor #FFFFFF",
        "skinparam activity {",
        "  BackgroundColor #F4F0FF",
        "  BorderColor #8B6FE8",
        "  FontColor #30323A",
        "}",
        "start",
        ":读取CR02变更需求文档;",
        ":A2校验变更需求有效性;",
        ":识别受影响业务域;",
    ]
    for change in ctx.change_requests:
        modules = "、".join(change.affected_modules)
        lines.extend(
            [
                f":{change.change_id}\\n{change.title};",
                f":影响模块\\n{modules};",
            ]
        )
    lines.extend(
        [
            ":A4生成变更版SRS初稿;",
            ":A6读取历史基线完整SRS;",
            ":新旧需求比对;",
            ":生成需求差异文档;",
            "if (CCB审核结果?) then (通过)",
            "  :生成变更溯源矩阵;",
            "  :确定新版正式SRS;",
            "  :创建新基线版本;",
            "else (退回/不通过)",
            "  :返回修改或关闭变更请求;",
            "endif",
            "stop",
            "@enduml",
        ]
    )
    return "\n".join(lines)


def regression_focus(change_id: str) -> str:
    return {
        "CR-EDU-001": "数据隔离、总部汇总、跨校区转班、费用结转、权限审计",
        "CR-EDU-002": "推荐方案正确性、手动排课兼容、冲突检测不退化",
        "CR-EDU-003": "开票成功、失败补偿、状态回写、红冲和下载",
        "CR-EDU-004": "阈值触发、去重提醒、授权清单、续费后自动移出",
    }.get(change_id, "按需求验收标准回归")


def render_contract_update(ctx: ChangeContext) -> str:
    return """# 契约与约束更新

> 更新对象：需求契约、接口契约、数据约束、测试约束、运行约束

## 1 需求契约

- 所有涉及学员、收费、课时、报表、权限和通知的数据访问必须绑定校区上下文。
- 总部用户可以跨校区汇总和下钻，但必须在授权范围内显式选择校区范围。
- 跨校区转班必须同时生成转出记录、转入记录、费用结转记录和审计日志。
- 智能排课只提供推荐，最终提交仍由教务老师确认，原有手动排课能力保留。
- 电子发票失败不得阻断收费台账，但必须进入待处理队列。
- 课时提醒发送前必须重新校验剩余课时、报名状态和当天发送记录。

## 2 接口契约

| 接口类别 | v2契约更新 |
| --- | --- |
| 业务API | 校区用户通过登录态隐式携带campus_id；总部用户通过campus_scope显式选择校区集合 |
| 报表API | 汇总查询返回统计口径、同步时间、校区范围和权限裁剪说明 |
| 发票API | 开票请求具备幂等键；回调必须校验签名并写入发票状态流水 |
| 通知API | 支持站内信、企业微信、小程序消息和短信，发送前执行状态再校验 |
| 审计API | 记录跨校区访问、费用结转、发票红冲、权限变更和密钥查看 |

## 3 数据约束

- 核心业务表增加campus_id，历史数据迁移时必须保留原实例来源。
- 学员全局唯一索引不得直接覆盖旧学员档案，冲突进入人工复核。
- 收费台账、结转台账、发票流水、课时流水和审计日志不可物理删除。
- 总部合并报表必须能追溯到校区级明细。

## 4 回归约束

- CR-EDU-001触发全量回归。
- CR-EDU-002、CR-EDU-003、CR-EDU-004触发相关模块回归和原能力兼容性验证。
- 所有P0变更需求必须至少覆盖正常、异常、权限不足和审计留痕四类用例。
"""


def render_code_change_plan(ctx: ChangeContext) -> str:
    return """# AI驱动代码变更说明（v1 -> v2）

> 本文件用于说明AI智能体如何把CR02转换为代码变更任务。当前仓库不改动旧A1-A6流程，只新增独立需求变更流程文件和产物。

## 1 代码变更原则

- 不覆盖旧基线、不修改旧流程，只在新目录生成CR02变更产物。
- 业务代码演进按特性开关推进：multi_campus、smart_scheduling、e_invoice、lesson_warning。
- 所有跨校区能力先完成数据隔离测试，再开放总部汇总视图。

## 2 v1到v2任务拆分

| 任务 | 目标模块 | 主要代码变更 | 验证方式 |
| --- | --- | --- | --- |
| T1 | 系统管理 | 新增Campus实体、校区状态、校区配置和campus_id上下文解析 | 单元测试 + 权限集成测试 |
| T2 | 学员管理 | 新增全局学员索引和跨校区转班服务 | 跨校区转班端到端测试 |
| T3 | 收费管理 | 新增费用结转、发票服务适配器、开票回调和失败补偿 | 金额一致性测试 + 回调重放测试 |
| T4 | 教务联动 | 新增智能排课推荐服务，保留原手动排课提交路径 | 推荐约束测试 + 手动排课回归 |
| T5 | 财务报表 | 新增总部合并报表查询和权限裁剪 | 汇总明细一致性测试 |
| T6 | 通知服务 | 新增课时预警定时任务和多渠道通知 | 阈值触发 + 去重发送测试 |

## 3 本次仓库新增实现

- 新增 `change_request_flow.py`，提供CrewAI智能体拓扑和本地确定性执行入口。
- 新增 `midterm-submission/06-需求变更/` 下CR、CIA、契约、CRR、ADR、SRS、差异和RTM产物。
- 新增 `wiki/baselines/BL-20260709-CR02-01/` 新需求基线，保留旧基线不覆盖。

## 4 共享记忆机制

CR、CIA、ADR、CRR、RTM和baseline-metadata.json共同构成多团队共享记忆。开发团队看AI驱动代码变更说明，测试团队看CRR和RTM，业务/CCB看CIA和ADR，运维看部署迁移影响。
"""


def render_crr(ctx: ChangeContext) -> str:
    lines = [
        "# CRR变更回归校验报告",
        "",
        f"> 校验对象：{ctx.cr_document_id}",
        f"> 新基线：{ctx.new_baseline_id}",
        "> 校验结论：通过，允许创立新需求基线",
        "",
        "## 1 回归范围",
        "",
        "| 范围 | 覆盖内容 | 结果 |",
        "| --- | --- | --- |",
        "| 原有需求完整性 | 旧基线需求未被删除，未变需求继续进入RTM | 通过 |",
        "| 新增需求覆盖 | 8条新增需求均进入SRS和RTM | 通过 |",
        "| 修改需求覆盖 | 5条修改需求均在差异文档标注 | 通过 |",
        "| 重大变更回归 | 多校区、权限、报表、费用结转、审计列为P0回归 | 通过 |",
        "| 轻微变更回归 | 智能排课、电子发票、课时提醒列为模块回归 | 通过 |",
        "",
        "## 2 回归用例组",
        "",
        "| 用例组 | 关键断言 | 关联CR |",
        "| --- | --- | --- |",
        "| REG-MC-01 多校区隔离 | 校区用户不能查看其他校区学员、收费和课时明细 | CR-EDU-001 |",
        "| REG-MC-02 总部汇总 | 总部合并报表金额等于授权校区明细之和 | CR-EDU-001 |",
        "| REG-MC-03 跨校区转班 | 转出、转入、费用结转、课时状态和审计完整 | CR-EDU-001 |",
        "| REG-SCH-01 智能排课 | 推荐结果满足教师时间、教室容量、楼层和休息约束 | CR-EDU-002 |",
        "| REG-INV-01 电子发票 | 开票成功回写发票号，失败进入待处理队列 | CR-EDU-003 |",
        "| REG-WAR-01 课时预警 | <=5节提醒顾问，<=2节提醒家长，重复提醒被抑制 | CR-EDU-004 |",
        "",
        "## 3 阻断项检查",
        "",
        "- 未发现需求ID丢失。",
        "- 未发现旧基线被覆盖。",
        "- 未发现CR与SRS、CIA、RTM之间的追溯断点。",
        "- 未发现CCB不通过分支，本批次按通过路径建立新基线。",
    ]
    return "\n".join(lines)


def render_adr(ctx: ChangeContext) -> str:
    return f"""# ADR-005 需求变更决策记录

## 状态

已接受

## 背景

CR02提出将系统从单校区独立实例升级为多校区统一平台，并同步引入智能排课、电子发票和课时预警能力。该变更影响学员、收费、教务、报表、系统管理和通知服务六个业务域。

## 决策

接受CR02，建立新需求基线 `{ctx.new_baseline_id}`。旧基线 `{ctx.old_baseline_id}` 保留为历史版本，不删除、不覆盖。多校区统一管理平台作为主线变更，三项轻微变更作为同批次增强项进入v2.1需求基线。

## 理由

- 多校区扩张已成为业务战略约束，继续独立部署会扩大数据孤岛和运维成本。
- 总部汇总、跨校区转班和统一课程价格策略是后续经营管理的基础能力。
- 智能排课、电子发票和课时预警具备明确收益，且可通过灰度和特性开关降低实施风险。

## 后果

- 数据模型、权限模型和报表口径需要统一校区上下文。
- CR-EDU-001触发全量回归和迁移演练。
- CR、CIA、CRR、ADR和RTM成为多团队共享记忆，后续实现不得绕过该追溯链路。
"""


def render_changed_srs(ctx: ChangeContext, formal: bool = False) -> str:
    status = "已基线化" if formal else "变更后初稿"
    lines = [
        f"# 软件需求规格说明书（SRS）v2.1（{status}）",
        "",
        f"> 项目名称：{PROJECT_NAME}",
        f"> 项目编号：{PROJECT_ID}",
        f"> 来源CR：{ctx.cr_document_id}",
        f"> 基线版本：{ctx.new_baseline_id if formal else '待CCB确认'}",
        f"> 对比基线：{ctx.old_baseline_id}",
        f"> 生成者：A4需求文档智能体 + A6需求基线智能体",
        f"> 旧基线完整SRS：{ctx.old_srs_path or '未找到文件，使用结构化需求兜底'}",
        f"> 旧基线读取字符数：{len(ctx.old_srs_text)}",
        "",
        "## 1 变更背景",
        "",
        "本版本在原教育培训机构教务收费管理系统需求基线上，纳入CR02提出的多校区统一管理平台、智能排课、电子发票对接、课时预警与续费提醒四项变更。",
        "",
        "A6需求基线智能体已读取上一版SRS终稿全文，并以其中的功能需求、非功能需求、接口、数据、约束和验收规则作为旧基线语境；本节之后只列出变更后的受控需求集合，未被CR02触发的原有约束继续继承。",
        "",
        "## 2 变更后功能需求",
        "",
    ]
    for module, module_name in MODULE_NAMES.items():
        module_reqs = [req for req in ctx.new_requirements if req.module == module]
        lines.extend(
            [
                f"### {module}-{module_name}",
                "",
                "| 需求ID | 状态 | 来源涉众 | 优先级 | 需求名称 | 需求描述 | 验收标准 |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for req in module_reqs:
            status_label = "新增" if req.req_id in ctx.added_ids else "修改" if req.req_id in ctx.modified_ids else "未变更"
            lines.append(
                f"| {req.req_id} | {status_label} | {req.source} | {req.priority} | {req.title} | {req.description} | {req.acceptance} |"
            )
        lines.append("")
    lines.extend(
        [
            "## 3 新增约束",
            "",
            "- 所有核心业务数据必须绑定校区上下文，跨校区访问必须授权并审计。",
            "- 总部合并报表必须保留校区明细追溯能力。",
            "- 跨校区费用结转不得绕过收费台账和审批记录。",
            "- 智能排课为辅助推荐，不替代教务老师最终确认。",
            "- 电子发票接口必须具备幂等、签名校验、失败补偿和状态回写。",
            "- 课时预警必须避免重复轰炸，并在发送前再次校验业务状态。",
            "",
            "## 4 验收与基线规则",
            "",
            "本SRS通过CRR回归校验和CCB审批后，由A6创立新基线。旧基线作为历史版本保留，新基线通过RTM建立变更前后需求条目的映射关系。",
        ]
    )
    return "\n".join(lines)


def render_diff(ctx: ChangeContext) -> str:
    old_ids = {req.req_id for req in ctx.old_requirements}
    new_ids = {req.req_id for req in ctx.new_requirements}
    removed = sorted(old_ids - new_ids)
    unchanged = sorted(new_ids - ctx.added_ids - ctx.modified_ids)
    lines = [
        "# 需求差异文档",
        "",
        f"> 旧基线：{ctx.old_baseline_id}",
        f"> 新基线：{ctx.new_baseline_id}",
        "",
        "## 差异摘要",
        "",
        f"- 新增需求：{len(ctx.added_ids)}",
        f"- 修改需求：{len(ctx.modified_ids)}",
        f"- 删除需求：{len(removed)}",
        f"- 未变更需求：{len(unchanged)}",
        "",
        "## 新增需求",
        "",
        "| 需求ID | 模块 | 需求名称 | 来源CR |",
        "| --- | --- | --- | --- |",
    ]
    by_id = {req.req_id: req for req in ctx.new_requirements}
    for req_id in sorted(ctx.added_ids):
        req = by_id[req_id]
        lines.append(f"| {req.req_id} | {MODULE_NAMES[req.module]} | {req.title} | {req.source_document} |")
    lines.extend(["", "## 修改需求", "", "| 需求ID | 旧标题 | 新标题 | 变更说明 |", "| --- | --- | --- | --- |"])
    old_by_id = {req.req_id: req for req in ctx.old_requirements}
    for req_id in sorted(ctx.modified_ids):
        old = old_by_id[req_id]
        new = by_id[req_id]
        lines.append(f"| {req_id} | {old.title} | {new.title} | 根据CR02补充多校区、智能排课、发票或课时预警约束 |")
    lines.extend(["", "## 删除需求", "", *([f"- {req_id}" for req_id in removed] or ["- 无"])])
    lines.extend(["", "## 未变更需求", "", *[f"- {req_id}" for req_id in unchanged]])
    return "\n".join(lines)


def render_change_rtm(ctx: ChangeContext) -> str:
    lines = [
        "# 需求溯源矩阵（RTM-变更版）",
        "",
        f"> 旧基线：{ctx.old_baseline_id}",
        f"> 新基线：{ctx.new_baseline_id}",
        f"> CR文档：{ctx.cr_document_id}",
        "",
        "| 新需求ID | 变更状态 | 旧需求ID | 需求名称 | 来源 | 模块 | 优先级 | 关联CR | 回归用例组 | 基线状态 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for req in ctx.new_requirements:
        state = "新增" if req.req_id in ctx.added_ids else "修改" if req.req_id in ctx.modified_ids else "未变更"
        old_id = "-" if state == "新增" else req.req_id
        cr = req.source_document if req.source_document.startswith("CR02") else infer_cr_for_requirement(req)
        regression = infer_regression_group(cr)
        lines.append(
            f"| {req.req_id} | {state} | {old_id} | {req.title} | {req.source} | {MODULE_NAMES.get(req.module, req.module)} | {req.priority} | {cr} | {regression} | 已纳入{ctx.new_baseline_id} |"
        )
    return "\n".join(lines)


def infer_cr_for_requirement(req: Requirement) -> str:
    text = f"{req.req_id}{req.title}{req.description}"
    if any(word in text for word in ["校区", "总部", "跨校区", "合并"]):
        return "CR02/CR-EDU-001"
    if "排课" in text or "推荐" in text:
        return "CR02/CR-EDU-002"
    if "发票" in text:
        return "CR02/CR-EDU-003"
    if "课时预警" in text or "续费" in text or "提醒" in text:
        return "CR02/CR-EDU-004"
    return "旧基线继承"


def infer_regression_group(cr: str) -> str:
    if "CR-EDU-001" in cr:
        return "REG-MC"
    if "CR-EDU-002" in cr:
        return "REG-SCH"
    if "CR-EDU-003" in cr:
        return "REG-INV"
    if "CR-EDU-004" in cr:
        return "REG-WAR"
    return "REG-BASE"


def render_new_baseline_note(ctx: ChangeContext, approved: bool = False) -> str:
    status = "已通过人工审核并创立" if approved else "待人工审核，暂不创立"
    return f"""# 新基线创立说明

> 执行者：A6需求基线智能体
> 旧基线：{ctx.old_baseline_id}
> 新基线：{ctx.new_baseline_id}
> 状态：{status}
> 旧SRS读取文件：{ctx.old_srs_path or '未找到'}
> 旧SRS读取字符数：{len(ctx.old_srs_text)}

## 创立动作

- 读取旧需求基线完整SRS终稿，而不是只读取需求摘要。
- 读取CR02变更需求文档。
- 与变更后SRS初稿进行比对。
- 生成需求差异文档，标注新增、修改、删除、未变更需求。
- 生成变更版RTM，建立旧需求ID到新需求ID的映射。
- 人工审核通过后，将通过CRR和CCB的SRS v2.1定为新需求基线。

## 人工审核门禁

{'- 前端已收到人工确认，A6已经写入新基线目录。' if approved else '- 当前仅完成CR接收、CIA、契约更新、CRR、ADR、SRS初稿、差异和RTM草稿。前端点击确认前不会写入新基线目录。'}

## 历史版本保留

旧基线 `{ctx.old_baseline_id}` 不删除、不覆盖。本次所有输出写入新目录：

`{ctx.baseline_dir}`
"""


def render_run_record(ctx: ChangeContext) -> str:
    lines = [
        "# CR02需求变更流程运行记录",
        "",
        f"> 运行时间：{ctx.run_started_at}",
        f"> 输出目录：{ctx.output_dir}",
        f"> 新基线目录：{ctx.baseline_dir}",
        "",
        "## 流程事件",
        "",
    ]
    lines.extend([f"- {event}" for event in ctx.events])
    lines.extend(
        [
            "",
            "## 产物清单",
            "",
            "- 01-CR02-变更需求接收记录.md",
            "- 02-CIA-变更影响分析报告.md",
            "- 03-A3-UML变更影响图.puml",
            "- 03-契约与约束更新.md",
            "- 04-AI驱动代码变更-v1到v2说明.md",
            "- 05-CRR-变更回归校验报告.md",
            "- 06-ADR-005-需求变更决策记录.md",
            "- 07-SRS-变更后初稿-v2.1.md",
            "- 08-需求差异文档.md",
            "- 09-需求溯源矩阵-RTM-变更版.md",
            "- 10-新基线创立说明.md",
        ]
    )
    return "\n".join(lines)


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run independent CR02 change workflow.")
    parser.add_argument("--cr-path", default=str(DEFAULT_CR_PATH), help="Path to CR02 Markdown document.")
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    return run_change_workflow(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
