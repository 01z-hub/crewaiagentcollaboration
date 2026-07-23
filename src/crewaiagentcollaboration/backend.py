"""Local backend for the midterm requirements workflow.

The frontend in this workspace connects to ws://localhost:8000/chat/{sessionId}.
The n8n workflow calls HTTP endpoints under /api/v1/requirements/*. This module
implements both without external web-framework dependencies so the project can
run in the current offline environment.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import socket
import ssl
import struct
import threading
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

from crewaiagentcollaboration import change_request_flow, midterm_flow


HOST = "127.0.0.1"
PORT = 3001
API_PREFIX = "/api/v1"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
STAKEHOLDER_CHAT_URL = "https://210.34.148.101:5000/api/chat"
STAKEHOLDER_PROJECT_ID = "02"
STAKEHOLDER_PHASE = "v2"
STAKEHOLDER_CHAT_TIMEOUT = 60
STAKEHOLDER_PREFIX = {
    "课程顾问": "CON",
    "教务老师": "ACA",
    "财务人员": "FIN",
    "校长": "PRI",
    "系统管理员": "SYS",
}
STAKEHOLDER_TOPICS = {
    "课程顾问": ["核心业务流程", "业务痛点与风险", "学员跟进与报名", "优惠转班与退费", "异常处理", "数据与权限", "优先级与验收"],
    "教务老师": ["教务业务流程", "业务痛点与风险", "排课约束", "考勤与课时", "调课与通知", "数据与质量指标", "优先级与验收"],
    "财务人员": ["收费业务流程", "账务痛点与风险", "收费与优惠规则", "退费规则", "对账与差异处理", "报表与审计", "优先级与验收"],
    "校长": ["经营决策流程", "经营痛点与风险", "经营指标口径", "多维分析与下钻", "审批与预警", "多校区治理", "优先级与验收"],
    "系统管理员": ["账号权限流程", "安全运维风险", "授权与数据隔离", "审计与告警", "密钥与配置", "可用性与恢复", "校区初始化与导入", "优先级与验收"],
}


class WorkflowService:
    """Stateful service used by n8n to execute A1-A6 step by step."""

    def __init__(self) -> None:
        root, submission, kb = midterm_flow.project_paths()
        self.root = root
        configured_submission = os.environ.get("REQUIREMENTS_SUBMISSION_PATH", "").strip()
        self.submission = (
            Path(configured_submission).expanduser().resolve()
            if configured_submission
            else submission
        )
        self.kb = kb
        self.lock = threading.RLock()
        self.ctx = self._new_context()
        self.profiles = midterm_flow.profiles()
        self.role_map = {
            "course-advisor": "课程顾问",
            "academic-teacher": "教务老师",
            "finance-staff": "财务人员",
            "principal": "校长",
            "system-admin": "系统管理员",
        }
        configured_kb = os.environ.get("OBSIDIAN_VAULT_PATH", "").strip()
        if configured_kb:
            self.kb = Path(configured_kb).expanduser().resolve()
            self.ctx.kb = self.kb
            midterm_flow.ensure_dirs(self.ctx)
        self.chat_dir = self.submission / "03-需求获取文档" / "前端对话记录"
        self.interview_sessions: dict[str, dict[str, Any]] = {}
        midterm_flow.ensure_dirs(self.ctx)
        midterm_flow.sync_agent_configs(self.ctx)
        self.chat_dir.mkdir(parents=True, exist_ok=True)

    def _new_context(self) -> midterm_flow.WorkflowContext:
        return midterm_flow.WorkflowContext(
            root=self.root,
            submission=self.submission,
            kb=self.kb,
            run_started_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )

    def reset(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.lock:
            self.ctx = self._new_context()
            midterm_flow.ensure_dirs(self.ctx)
            midterm_flow.sync_agent_configs(self.ctx)
            return self.status("reset")

    def status(self, event: str = "status") -> dict[str, Any]:
        return {
            "ok": True,
            "event": event,
            "project_id": midterm_flow.PROJECT_ID,
            "project_name": midterm_flow.PROJECT_NAME,
            "baseline_id": self.ctx.baseline_id,
            "requirement_count": len(self.ctx.requirements),
            "issue_count": len(self.ctx.issues),
            "events": self.ctx.flow_events[-10:],
            "paths": {
                "submission": str(self.submission),
                "knowledge_base": str(self.kb),
                "baseline": str(self.kb / "wiki" / "baselines" / self.ctx.baseline_id),
            },
        }

    def a1_stakeholder_run(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            records = self._latest_frontend_records("需求记录")
            dialogues = self._latest_frontend_records("对话记录")
            missing = [name for name in self.role_map.values() if name not in records or name not in dialogues]
            return {
                "ok": not missing,
                "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                "all_complete": not missing,
                "missing_stakeholders": missing,
                "stakeholder_results": [str(path.relative_to(self.kb)) for path in records.values()],
                "conversation_records": [str(path.relative_to(self.kb)) for path in dialogues.values()],
                "artifact_paths": [
                    str(path.relative_to(self.kb))
                    for path in list(records.values()) + list(dialogues.values())
                ],
                "body": {
                    "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                    "all_complete": not missing,
                    "missing_stakeholders": missing,
                },
            }

    def a2_quality_analysis(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            readiness = self.a1_stakeholder_run(payload)
            if not readiness["all_complete"]:
                return {
                    "ok": False,
                    "error": "尚有涉众未完成真实访谈，不能进入A2。",
                    "next_stage": "A1",
                    "missing_stakeholders": readiness["missing_stakeholders"],
                }
            self.ctx = self._new_context()
            result = midterm_flow.stage_a2_analyze(self.ctx)
            artifacts = [
                "wiki/summaries/需求问题清单.md",
                "wiki/summaries/需求分类清单.md",
                "wiki/summaries/回退记录.md",
            ]
            return {
                "ok": True,
                "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                "issues_found": result == "return_to_a1",
                "next_stage": "A1" if result == "return_to_a1" else "A3",
                "issue_list": self.ctx.issues,
                "affected_stakeholders": sorted({item["涉众"] for item in self.ctx.issues}),
                "analyzed_requirements": [req.__dict__ for req in self.ctx.requirements],
                "artifact_paths": artifacts,
                "body": {
                    "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                    "issues_found": result == "return_to_a1",
                    "analyzed_requirements": [req.__dict__ for req in self.ctx.requirements],
                },
            }

    def a3_uml_modeling(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._refresh_requirements()
            overview = self.workflow_overview()
            if not overview["stages"]["A2"]["complete"]:
                return {"ok": False, "error": "A2尚未基于本轮访谈运行，请先运行A2。", "next_stage": "A2"}
            if not overview["stages"]["A2"]["passed"]:
                return {
                    "ok": False,
                    "error": "A2仍存在未澄清的问题需求，请先回到对应涉众完成新一轮访谈。",
                    "next_stage": "A1",
                }
            if not self.ctx.requirements:
                return {"ok": False, "error": "没有可用于建模的需求，请先完成A1和A2。", "next_stage": "A1"}
            midterm_flow.stage_a3_model(self.ctx)
            artifacts = sorted(str(p.relative_to(self.kb)) for p in (self.kb / "wiki" / "summaries").glob("*.puml"))
            return {
                "ok": True,
                "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                "uml_output": artifacts,
                "use_case_diagram": "wiki/summaries/用例图.puml",
                "activity_diagrams": [p for p in artifacts if "活动图" in p],
                "artifact_paths": artifacts,
                "body": {
                    "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                    "uml_output": artifacts,
                    "analyzed_requirements": [req.__dict__ for req in self.ctx.requirements],
                },
            }

    def a4_srs_generation(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._refresh_requirements()
            overview = self.workflow_overview()
            if not overview["stages"]["A3"]["complete"]:
                return {"ok": False, "error": "A3建模产物不存在，请先运行A3。", "next_stage": "A3"}
            midterm_flow.stage_a4_srs(self.ctx)
            path = "wiki/summaries/SRS-初稿.md"
            return {
                "ok": True,
                "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                "srs_document": path,
                "srs_draft": path,
                "requirement_count": len(self.ctx.requirements),
                "artifact_paths": [path],
                "body": {
                    "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                    "srs_document": path,
                    "srs_draft": path,
                },
            }

    def a5_validation(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._refresh_requirements()
            overview = self.workflow_overview()
            if not overview["stages"]["A4"]["complete"]:
                return {"ok": False, "error": "SRS初稿不存在，请先运行A4。", "next_stage": "A4"}
            result = midterm_flow.stage_a5_validate(self.ctx)
            passed = result == "pass"
            path = "wiki/summaries/需求验证报告.md"
            return {
                "ok": True,
                "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                "validation_passed": passed,
                "next_stage": "CCB" if passed else ("A1" if result == "return_to_a1" else "A2"),
                "validation_report": path,
                "validated_srs": "wiki/summaries/SRS-初稿.md" if passed else None,
                "artifact_paths": [path],
                "body": {
                    "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                    "validation_passed": passed,
                    "validation_report": path,
                    "validated_srs": "wiki/summaries/SRS-初稿.md" if passed else None,
                },
            }

    def a6_baseline(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._refresh_requirements()
            overview = self.workflow_overview()
            if not overview["stages"]["A5"]["passed"]:
                return {
                    "ok": False,
                    "baseline_created": False,
                    "next_stage": "A5",
                    "error": "A5验证尚未通过，CCB不能审批或创立基线。",
                }
            decision = payload.get("ccb_decision", "approved")
            self.ctx.ccb_decision = decision
            ccb_result = midterm_flow.stage_ccb(self.ctx)
            if ccb_result != "approved":
                status = "RETURN_TO_A1_FROM_CCB" if ccb_result == "return_to_a1" else "RETURN_TO_A2_FROM_CCB"
                midterm_flow.write_flow_report(self.ctx, status)
                return {
                    "ok": True,
                    "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                    "baseline_created": False,
                    "next_stage": "A1" if ccb_result == "return_to_a1" else "A2",
                    "message": "CCB审批未通过，流程已按分支回退。",
                    "body": {"baseline_created": False},
                }
            self.ctx.baseline_id = self._next_baseline_id()
            midterm_flow.stage_a6_baseline(self.ctx)
            midterm_flow.write_flow_report(self.ctx, "BASELINE_CREATED")
            midterm_flow.run_compile(self.ctx)
            baseline_dir = self.kb / "wiki" / "baselines" / self.ctx.baseline_id
            baseline_artifacts = [
                baseline_dir / "SRS-正式版.md",
                baseline_dir / "需求溯源矩阵-RTM.md",
                baseline_dir / "需求差异比对.md",
                baseline_dir / "compile-report.json",
            ]
            return {
                "ok": True,
                "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                "baseline_created": True,
                "baseline_id": self.ctx.baseline_id,
                "baseline_version": self.ctx.baseline_id,
                "srs_document_url": str(baseline_dir / "SRS-正式版.md"),
                "rtm_document_url": str(baseline_dir / "需求溯源矩阵-RTM.md"),
                "artifact_paths": [
                    str(path.relative_to(self.kb)) for path in baseline_artifacts if path.exists()
                ],
                "body": {
                    "project_id": payload.get("project_id", midterm_flow.PROJECT_ID),
                    "baseline_version": self.ctx.baseline_id,
                    "baseline_id": self.ctx.baseline_id,
                    "srs_document_url": str(baseline_dir / "SRS-正式版.md"),
                    "rtm_document_url": str(baseline_dir / "需求溯源矩阵-RTM.md"),
                },
            }

    def workflow_overview(self) -> dict[str, Any]:
        requirement_records = self._latest_frontend_records("需求记录")
        dialogue_records = self._latest_frontend_records("对话记录")
        stakeholders = []
        for role_id, stakeholder in self.role_map.items():
            requirement_path = requirement_records.get(stakeholder)
            dialogue_path = dialogue_records.get(stakeholder)
            stakeholders.append(
                {
                    "role_id": role_id,
                    "stakeholder": stakeholder,
                    "complete": bool(requirement_path and dialogue_path),
                    "requirement_record": str(requirement_path.relative_to(self.kb)) if requirement_path else None,
                    "dialogue_record": str(dialogue_path.relative_to(self.kb)) if dialogue_path else None,
                }
            )

        latest_a1_mtime = max(
            [path.stat().st_mtime for path in list(requirement_records.values()) + list(dialogue_records.values())],
            default=0,
        )
        a1_complete = (
            len(requirement_records) == len(self.role_map)
            and len(dialogue_records) == len(self.role_map)
        )
        summaries = self.kb / "wiki" / "summaries"
        a2_path = summaries / "需求问题清单.md"
        a3_path = summaries / "用例图.puml"
        a4_path = summaries / "SRS-初稿.md"
        a5_path = summaries / "需求验证报告.md"
        ccb_path = summaries / "CCB审批记录.md"
        a2_complete = a1_complete and self._is_fresh(a2_path, latest_a1_mtime)
        a2_passed = a2_complete and not self._a2_has_blocking_issues()
        a3_complete = a2_passed and self._is_fresh(a3_path, a2_path.stat().st_mtime if a2_complete else 0)
        a4_complete = a3_complete and self._is_fresh(a4_path, a3_path.stat().st_mtime)
        a5_complete = a4_complete and self._is_fresh(a5_path, a4_path.stat().st_mtime)
        validation_passed = a5_complete and "验证结论：通过" in a5_path.read_text(encoding="utf-8")
        ccb_decision = None
        if validation_passed and self._is_fresh(ccb_path, a5_path.stat().st_mtime):
            ccb_text = ccb_path.read_text(encoding="utf-8")
            match = re.search(r"> 审批结论：(.+)", ccb_text)
            ccb_decision = match.group(1).strip() if match else None

        artifacts = []
        if summaries.exists():
            for path in sorted(summaries.iterdir()):
                if path.is_file() and path.suffix in {".md", ".puml", ".json"}:
                    artifacts.append(
                        {
                            "name": path.name,
                            "path": str(path.relative_to(self.kb)),
                            "type": path.suffix.lstrip("."),
                            "updated_at": datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                        }
                    )
        baselines_dir = self.kb / "wiki" / "baselines"
        baselines = sorted(
            [
                path.name
                for path in baselines_dir.glob("BL-*")
                if path.is_dir()
                and ccb_decision == "通过"
                and path.stat().st_mtime >= ccb_path.stat().st_mtime
            ],
            reverse=True,
        )
        return {
            "ok": True,
            "project_id": midterm_flow.PROJECT_ID,
            "project_name": midterm_flow.PROJECT_NAME,
            "knowledge_base": str(self.kb),
            "stakeholders": stakeholders,
            "stages": {
                "A1": {"complete": a1_complete, "can_run": True},
                "A2": {
                    "complete": a2_complete,
                    "passed": a2_passed,
                    "can_run": a1_complete,
                },
                "A3": {"complete": a3_complete, "can_run": a2_passed},
                "A4": {"complete": a4_complete, "can_run": a3_complete},
                "A5": {
                    "complete": a5_complete,
                    "passed": validation_passed,
                    "can_run": a4_complete,
                },
                "CCB": {"complete": bool(ccb_decision), "decision": ccb_decision, "can_run": validation_passed},
                "A6": {"complete": bool(baselines), "latest_baseline": baselines[0] if baselines else None},
            },
            "artifacts": artifacts,
            "baselines": baselines,
            "events": self.ctx.flow_events[-20:],
        }

    def read_artifact(self, relative_path: str) -> dict[str, Any]:
        if not relative_path:
            raise ValueError("缺少产物路径")
        candidate = (self.kb / relative_path).resolve()
        kb_root = self.kb.resolve()
        if candidate != kb_root and kb_root not in candidate.parents:
            raise ValueError("非法产物路径")
        if not candidate.is_file():
            raise FileNotFoundError(f"产物不存在：{relative_path}")
        if candidate.suffix not in {".md", ".puml", ".json", ".txt"}:
            raise ValueError("不支持预览该文件类型")
        return {
            "ok": True,
            "name": candidate.name,
            "path": str(candidate.relative_to(self.kb)),
            "content": candidate.read_text(encoding="utf-8"),
        }

    def _latest_frontend_records(self, record_type: str) -> dict[str, Path]:
        raw_dir = self.kb / "raw" / "notes"
        latest: dict[str, Path] = {}
        for stakeholder in self.role_map.values():
            candidates = []
            for path in raw_dir.glob(f"{stakeholder}-*-{record_type}.md"):
                text = path.read_text(encoding="utf-8")
                if "> 来源：FrontendProject真实访谈" not in text or "> 状态：完成" not in text:
                    continue
                candidates.append(path)
            if candidates:
                latest[stakeholder] = max(candidates, key=lambda item: item.stat().st_mtime)
        return latest

    def _all_stakeholders_complete(self) -> bool:
        records = self._latest_frontend_records("需求记录")
        dialogues = self._latest_frontend_records("对话记录")
        return all(name in records and name in dialogues for name in self.role_map.values())

    def _refresh_requirements(self) -> None:
        self.ctx.requirements = midterm_flow.parse_requirements_from_raw(self.ctx)

    def _a2_has_blocking_issues(self) -> bool:
        path = self.kb / "wiki" / "summaries" / "需求问题清单.md"
        if not path.exists():
            return True
        text = path.read_text(encoding="utf-8")
        return bool(re.search(r"^\| REQ-", text, flags=re.MULTILINE))

    @staticmethod
    def _is_fresh(path: Path, dependency_mtime: float) -> bool:
        return path.exists() and path.stat().st_mtime >= dependency_mtime

    def _next_baseline_id(self) -> str:
        date = datetime.now().strftime("%Y%m%d")
        baseline_root = self.kb / "wiki" / "baselines"
        numbers = []
        for path in baseline_root.glob(f"BL-{date}-*"):
            match = re.fullmatch(rf"BL-{date}-(\d{{2}})", path.name)
            if match:
                numbers.append(int(match.group(1)))
        return f"BL-{date}-{max(numbers, default=0) + 1:02d}"

    def notify(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            message = payload.get("message", "需求开发流程已完成。")
            path = self.submission / "通知记录.md"
            existing = path.read_text(encoding="utf-8") if path.exists() else "# 通知记录\n\n"
            existing += f"- {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {message}\n"
            path.write_text(existing, encoding="utf-8")
            return {"ok": True, "message": message, "artifact_path": str(path), "body": {"ok": True}}

    def chat_message(self, payload: dict[str, Any]) -> dict[str, Any]:
        role_id = str(payload.get("roleId", ""))
        text = str(payload.get("text") or payload.get("message") or "").strip()
        stakeholder = self.role_map.get(role_id, role_id or "未知角色")
        if not text:
            return {"id": f"ai_{int(datetime.now().timestamp() * 1000)}", "text": "请先输入需求内容。", "timestamp": int(datetime.now().timestamp() * 1000)}

        reply = self._role_reply(stakeholder, text)
        item = {
            "id": f"msg_{datetime.now().strftime('%Y%m%d%H%M%S%f')}",
            "roleId": role_id,
            "stakeholder": stakeholder,
            "userText": text,
            "assistantText": reply,
            "timestamp": int(datetime.now().timestamp() * 1000),
        }
        self._append_chat_history(item)
        self._persist_frontend_dialogue(stakeholder)
        return {"id": item["id"], "text": reply, "timestamp": item["timestamp"]}

    def chat_history(self, role_id: str, limit: int = 50) -> list[dict[str, Any]]:
        history = self._read_chat_history(role_id)
        messages: list[dict[str, Any]] = []
        for item in history[-limit:]:
            messages.append({"id": f"{item['id']}_u", "role": "user", "text": item["userText"], "timestamp": item["timestamp"]})
            messages.append({"id": f"{item['id']}_a", "role": "assistant", "text": item["assistantText"], "timestamp": item["timestamp"]})
        return messages

    def chat_clear(self, role_id: str) -> dict[str, Any]:
        path = self.chat_dir / f"{role_id or 'all'}.json"
        if path.exists():
            path.unlink()
        return {"ok": True}

    def chat_prompts(self, role_id: str) -> dict[str, Any]:
        stakeholder = self.role_map.get(role_id, "涉众")
        return {
            "roleId": role_id,
            "prompts": [
                f"我是{stakeholder}，我想说明我的核心业务场景",
                "我最痛的三个问题是……",
                "我希望系统必须实现这些功能……",
                "异常情况和验收标准是……",
            ],
        }

    def stakeholder_interview_ask(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Proxy one interviewer-agent question to the simulated stakeholder.

        The browser talks only to this local endpoint so that the teaching
        server's self-signed certificate and CORS policy do not leak into the
        frontend. Interview answers are deliberately not persisted.
        """
        role_id = str(payload.get("roleId", "")).strip()
        stakeholder = str(payload.get("stakeholder", "")).strip()
        question = str(payload.get("question", "")).strip()
        expected_stakeholder = self.role_map.get(role_id)

        if not question:
            raise ValueError("访谈问题不能为空")
        if expected_stakeholder:
            stakeholder = expected_stakeholder
        if not stakeholder:
            raise ValueError("涉众角色不能为空")
        if stakeholder not in self.role_map.values():
            raise ValueError(f"不支持的涉众角色：{stakeholder}")

        remote_question = self._question_with_context(payload, question)
        request_payload = {
            "project_id": str(payload.get("project_id") or STAKEHOLDER_PROJECT_ID),
            "stakeholder": stakeholder,
            "phase": str(payload.get("phase") or STAKEHOLDER_PHASE),
            "question": remote_question,
        }
        request = Request(
            STAKEHOLDER_CHAT_URL,
            data=json.dumps(request_payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )

        # The course server is addressed by IP and uses a certificate that
        # cannot be validated against that IP. Restrict the exception to this
        # single, hard-coded teaching endpoint.
        tls_context = ssl._create_unverified_context()
        try:
            with urlopen(request, timeout=STAKEHOLDER_CHAT_TIMEOUT, context=tls_context) as response:
                raw = response.read().decode("utf-8")
                remote_data = json.loads(raw)
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"涉众服务返回 HTTP {exc.code}: {detail[:300]}") from exc
        except URLError as exc:
            raise RuntimeError(f"无法连接涉众服务：{exc.reason}") from exc
        except TimeoutError as exc:
            raise RuntimeError("涉众服务响应超时") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError("涉众服务返回了无法解析的数据") from exc

        answer = self._extract_stakeholder_answer(remote_data)
        if not answer:
            raise RuntimeError("涉众服务未返回有效回答")
        persist_requested = payload.get("persist") is True
        artifact_paths = {}
        if persist_requested:
            artifact_paths = self._record_interview_exchange(
                payload=payload,
                role_id=role_id,
                stakeholder=stakeholder,
                question=question,
                answer=answer,
            )
        return {
            "ok": True,
            "answer": answer,
            "request": request_payload,
            "session_id": artifact_paths.get("session_id") or payload.get("sessionId"),
            "artifact_paths": artifact_paths,
            "persisted": persist_requested,
        }

    def interview_feedback(self, role_id: str) -> dict[str, Any]:
        stakeholder = self.role_map.get(role_id)
        if not stakeholder:
            raise ValueError("未知涉众角色")
        issue_path = self.kb / "wiki" / "summaries" / "需求问题清单.md"
        issues: list[dict[str, str]] = []
        if issue_path.exists():
            latest_record = self._latest_frontend_records("需求记录").get(stakeholder)
            if latest_record and latest_record.stat().st_mtime > issue_path.stat().st_mtime:
                return {"ok": True, "role_id": role_id, "stakeholder": stakeholder, "issues": []}
            for line in issue_path.read_text(encoding="utf-8").splitlines():
                if not line.startswith("| REQ-"):
                    continue
                cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
                if len(cells) < 7 or cells[1] != stakeholder:
                    continue
                issues.append(
                    {
                        "requirement_id": cells[0],
                        "stakeholder": cells[1],
                        "issue_type": cells[2],
                        "severity": cells[3],
                        "reason": cells[4],
                        "suggestion": cells[6],
                        "clarification_question": self._build_a2_feedback_question(
                            requirement_id=cells[0],
                            issue_type=cells[2],
                            reason=cells[4],
                        ),
                    }
                )
        return {"ok": True, "role_id": role_id, "stakeholder": stakeholder, "issues": issues}

    @staticmethod
    def _build_a2_feedback_question(
        requirement_id: str,
        issue_type: str,
        reason: str,
    ) -> str:
        strategy = {
            "模糊": (
                "请找出上一版中的模糊词并逐一替换为明确数值或范围。"
                "例如响应时间给出具体秒数，提醒时效给出具体分钟数，保留期给出具体天数；"
                "若由参数配置，说明配置人、默认值、上下限和验收取值。"
            ),
            "不准确": (
                "请补齐适用角色、前置条件、输入数据、业务规则、系统输出、异常分支，"
                "并给出可直接判定通过或失败的验收标准。"
            ),
            "不可行": (
                "请把绝对承诺改为可实现且可测试的服务目标，给出成功率、可用率、"
                "RTO/RPO或时间上限，并说明目标未达到时的降级、补偿和告警方式。"
            ),
            "不一致": (
                "请明确相关术语的唯一定义、适用范围、状态集合和版本；"
                "如果两个规则适用于不同场景，分别写明触发条件。"
            ),
            "矛盾": (
                "请明确相互矛盾规则各自的适用条件和优先级；"
                "条件重叠时必须指定最终生效规则。"
            ),
            "冲突": (
                "请忠实说明本角色的业务底线、可接受范围和超出范围的后果，"
                "不要代替其他涉众做妥协，保留给A2和CCB集中分析。"
            ),
        }.get(
            issue_type,
            "请重新说明适用角色、触发条件、业务规则、异常处理和量化验收标准。",
        )
        return (
            f"A2在需求{requirement_id}中发现“{issue_type}”问题：{reason}\n"
            f"{strategy}\n"
            "请给出完整替代陈述，不要只解释或补充一句话；新陈述不得重复被指出的问题表达。"
        )

    def _question_with_context(self, payload: dict[str, Any], question: str) -> str:
        session_id = str(payload.get("sessionId") or payload.get("session_id") or "").strip()
        session = self.interview_sessions.get(session_id)
        context_lines: list[str] = []
        if session and session["exchanges"]:
            recent = session["exchanges"][-2:]
            context_lines.append("以下是同一涉众最近的对话上下文，请保持回答连贯且不要重复已明确内容：")
            for item in recent:
                answer_summary = self._summarize_answer(item["answer"])[:360]
                context_lines.append(f"- 已问：{item['question']}")
                context_lines.append(f"- 已答：{answer_summary}")
            context_lines.append("")
        context_lines.extend(
            [
                f"本轮问题：{question}",
                "",
                "回答质量要求（用于形成可通过需求质量分析的原始记录）：",
                "1. 明确说明适用角色、触发条件、业务动作、系统输出和异常处理；",
                "2. 时间、数量、比例、金额、保留期等必须给出具体数值或上下限；",
                "3. 若暂时无法确定数值，必须说明由谁配置、允许范围以及验收时如何确认；",
                "4. 不使用“尽快、尽量、尽可能、方便、简单、适当、及时、通常、大概、左右、合理、快速”等模糊词；",
                "5. 不使用“永不、100%不出错、无限、完全实时”等不可实现的绝对表述；",
                "6. 最后单列“验收标准”，至少包含一个正常场景和一个异常或边界场景。",
            ]
        )
        return "\n".join(context_lines)

    def stakeholder_interview_finalize(self, payload: dict[str, Any]) -> dict[str, Any]:
        session_id = str(payload.get("sessionId") or payload.get("session_id") or "").strip()
        if not session_id or session_id not in self.interview_sessions:
            raise ValueError("访谈会话不存在或后端已重启，请重新开始访谈")
        session = self.interview_sessions[session_id]
        requirements = self._session_requirements(session)
        quality_issues = midterm_flow.analyze_quality(requirements)
        if quality_issues:
            session["complete"] = False
            session["quality_round"] = int(session.get("quality_round", 0)) + 1
            paths = self._persist_interview_session(session)
            grouped_issues: dict[str, list[dict[str, str]]] = {}
            for issue in quality_issues:
                grouped_issues.setdefault(issue["需求ID"], []).append(issue)
            remediation_questions = [
                self._build_remediation_question(session, issues)
                for issues in grouped_issues.values()
            ]
            return {
                "ok": True,
                "quality_passed": False,
                "session_id": session_id,
                "stakeholder": session["stakeholder"],
                "quality_round": session["quality_round"],
                "quality_issues": quality_issues,
                "remediation_questions": remediation_questions,
                "artifact_paths": paths,
                "message": "A1提交前预检未通过，已生成定向澄清问题；本轮不会标记为完成。",
            }

        session["complete"] = True
        paths = self._persist_interview_session(session)
        self.ctx.log(f"A1完成：{session['stakeholder']}真实访谈已写入Obsidian知识库。")
        return {
            "ok": True,
            "quality_passed": True,
            "session_id": session_id,
            "stakeholder": session["stakeholder"],
            "exchange_count": len(session["exchanges"]),
            "artifact_paths": paths,
            "knowledge_base": str(self.kb),
            "all_stakeholders_complete": self._all_stakeholders_complete(),
        }

    def _record_interview_exchange(
        self,
        payload: dict[str, Any],
        role_id: str,
        stakeholder: str,
        question: str,
        answer: str,
    ) -> dict[str, str]:
        session_id = str(payload.get("sessionId") or payload.get("session_id") or "").strip()
        if not session_id:
            session_id = f"{role_id}-{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
        session = self.interview_sessions.get(session_id)
        if session is None:
            timestamp = datetime.now().strftime("%Y%m%d-%H%M")
            session = {
                "session_id": session_id,
                "role_id": role_id,
                "stakeholder": stakeholder,
                "timestamp": timestamp,
                "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "complete": False,
                "quality_round": 0,
                "exchanges": [],
            }
            self.interview_sessions[session_id] = session
        if session["stakeholder"] != stakeholder:
            raise ValueError("同一访谈会话不能跨涉众使用")

        question_index = int(payload.get("questionIndex") or len(session["exchanges"]) + 1)
        exchange = {
            "index": question_index,
            "topic": str(payload.get("topic") or "").strip(),
            "question": question,
            "answer": answer,
            "asked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "revises_index": int(payload.get("revisesIndex")) if payload.get("revisesIndex") else None,
        }
        existing_index = next(
            (index for index, item in enumerate(session["exchanges"]) if item["index"] == question_index),
            None,
        )
        if existing_index is None:
            session["exchanges"].append(exchange)
        else:
            session["exchanges"][existing_index] = exchange
        session["exchanges"].sort(key=lambda item: item["index"])
        return self._persist_interview_session(session)

    def _effective_requirement_exchanges(self, session: dict[str, Any]) -> list[dict[str, Any]]:
        base_items = [
            dict(item) for item in session["exchanges"] if not item.get("revises_index")
        ]
        by_index = {item["index"]: item for item in base_items}
        for revision in session["exchanges"]:
            target_index = revision.get("revises_index")
            if target_index not in by_index:
                continue
            by_index[target_index]["answer"] = revision["answer"]
            by_index[target_index]["revision_question"] = revision["question"]
            by_index[target_index]["revised_at"] = revision["asked_at"]
        return [by_index[index] for index in sorted(by_index)]

    def _session_requirements(self, session: dict[str, Any]) -> list[midterm_flow.Requirement]:
        stakeholder = session["stakeholder"]
        timestamp = session["timestamp"]
        prefix = STAKEHOLDER_PREFIX.get(stakeholder, "GEN")
        requirements: list[midterm_flow.Requirement] = []
        for item in self._effective_requirement_exchanges(session):
            title = item["topic"] or self._topic_for(stakeholder, item["index"])
            requirements.append(
                midterm_flow.Requirement(
                    req_id=f"REQ-{prefix}-{timestamp.replace('-', '')}-{item['index']:02d}",
                    module={
                        "学员管理": "STU",
                        "收费管理": "FIN",
                        "教务联动": "ACA",
                        "财务报表": "RPT",
                        "系统管理": "SYS",
                    }.get(self._module_for(stakeholder, title), "UNK"),
                    title=title,
                    description=self._refine_requirement_description(
                        stakeholder, title, item["answer"]
                    ),
                    source=stakeholder,
                    priority="P0" if item["index"] <= 3 else "P1",
                    acceptance=self._extract_acceptance(item["answer"], title),
                )
            )
        return requirements

    def _build_remediation_question(
        self,
        session: dict[str, Any],
        issues: list[dict[str, str]],
    ) -> dict[str, Any]:
        first = issues[0]
        try:
            target_index = int(first["需求ID"].rsplit("-", 1)[-1])
        except ValueError:
            target_index = 1
        target = next(
            (
                item
                for item in self._effective_requirement_exchanges(session)
                if item["index"] == target_index
            ),
            None,
        )
        original = self._summarize_answer(target["answer"])[:420] if target else ""
        instructions: list[str] = []
        for issue in issues:
            issue_type = issue["问题类型"]
            reason = issue["原因"]
            if issue_type == "模糊":
                instructions.append(
                    f"模糊问题（{reason}）：请完全替换这些模糊词，给出具体秒数、分钟数、数量、比例、金额或上下限；"
                    "若数字由配置决定，请说明配置角色、默认值、允许范围和验收取值。"
                )
            elif issue_type == "不可行":
                instructions.append(
                    f"不可行问题（{reason}）：请将绝对承诺改为可实现的服务目标，例如成功率、可用率、RTO/RPO或失败后的降级与补偿措施。"
                )
            elif issue_type == "不准确":
                instructions.append(
                    "不准确问题：请补全前置条件、输入、系统输出、正常场景、异常场景和可执行的验收判定。"
                )
            elif issue_type == "不一致":
                instructions.append(
                    f"不一致问题（{reason}）：请明确术语定义、适用范围、版本和规则优先级，使两处表述采用同一口径。"
                )
            elif issue_type == "矛盾":
                instructions.append(
                    f"矛盾问题（{reason}）：请说明两个规则分别适用的条件；若条件重叠，明确哪条规则优先。"
                )
            elif issue_type == "冲突":
                instructions.append(
                    f"涉众冲突（{reason}）：不要替其他涉众妥协，请量化本角色底线、可接受范围和超出范围的业务后果，供CCB裁决。"
                )
        question = "\n".join(
            [
                f"我们需要返工需求 {first['需求ID']}（原始主题：{target['topic'] if target else '待确认'}）。",
                f"上一版回答摘要：{original}",
                "",
                *instructions,
                "",
                "请重新给出一份完整替代答案。新答案必须包含：适用角色、触发条件、业务规则、系统输出、异常处理、明确边界和量化验收标准；不要只补一句说明。",
            ]
        )
        return {
            "requirement_id": first["需求ID"],
            "target_index": target_index,
            "issue_types": [item["问题类型"] for item in issues],
            "topic": f"A1质量预检返工-{first['需求ID']}",
            "question": question,
        }

    def _persist_interview_session(self, session: dict[str, Any]) -> dict[str, str]:
        stakeholder = session["stakeholder"]
        timestamp = session["timestamp"]
        dialogue_name = f"{stakeholder}-{timestamp}-对话记录.md"
        requirement_name = f"{stakeholder}-{timestamp}-需求记录.md"
        raw_dir = self.kb / "raw" / "notes"
        raw_dir.mkdir(parents=True, exist_ok=True)
        dialogue_path = raw_dir / dialogue_name
        requirement_path = raw_dir / requirement_name

        profile = next((item for item in self.profiles if item.name == stakeholder), None)
        dialogue_lines = [
            f"# {stakeholder}-{timestamp}-对话记录",
            "",
            f"> 项目：{midterm_flow.PROJECT_NAME}",
            f"> 涉众角色：{stakeholder}",
            f"> 会话ID：{session['session_id']}",
            f"> 开始时间：{session['started_at']}",
            f"> 状态：{'完成' if session['complete'] else '进行中'}",
            "> 来源：FrontendProject真实访谈",
            f"> A1质量预检：{'通过' if session['complete'] else '待澄清'}",
            "",
            "## 对话内容",
            "",
        ]
        for item in session["exchanges"]:
            dialogue_lines.extend(
                [
                    f"### 第{item['index']}轮：{item['topic'] or self._topic_for(stakeholder, item['index'])}",
                    "",
                    f"**A1访谈智能体**：{item['question']}",
                    "",
                    f"**{stakeholder}**：",
                    "",
                    item["answer"],
                    "",
                ]
            )

        requirement_lines = [
            f"# {stakeholder}-{timestamp}-需求记录",
            "",
            f"> 项目：{midterm_flow.PROJECT_NAME}",
            f"> 执行者：A1涉众AI智能体（{session['role_id']}）",
            f"> 涉众角色：{stakeholder}",
            f"> 时间戳：{timestamp}",
            f"> 会话ID：{session['session_id']}",
            f"> 状态：{'完成' if session['complete'] else '进行中'}",
            "> 来源：FrontendProject真实访谈",
            f"> A1质量预检：{'通过' if session['complete'] else '待澄清'}",
            "",
            "## Role",
            "",
            profile.role if profile else f"仅面向{stakeholder}开展需求获取，不跨涉众访谈。",
            "",
            "## Goal",
            "",
            profile.goal if profile else f"完整获取{stakeholder}的业务、数据、异常和验收需求。",
            "",
            "## Backstory",
            "",
            profile.backstory if profile else f"基于{stakeholder}的工作背景与沟通偏好开展结构化访谈。",
            "",
            "## 结构化需求条目",
            "",
            "| 需求ID | 模块 | 需求名称 | 优先级 | 需求描述 | 验收标准 |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        requirements = self._session_requirements(session)
        for requirement in requirements:
            requirement_lines.append(
                "| "
                + " | ".join(
                    [
                        requirement.req_id,
                        midterm_flow.MODULE_NAMES.get(requirement.module, requirement.module),
                        self._table_cell(requirement.title),
                        requirement.priority,
                        self._table_cell(requirement.description),
                        self._table_cell(requirement.acceptance),
                    ]
                )
                + " |"
            )
        requirement_lines.extend(
            [
                "",
                "## 原始回答索引",
                "",
                f"完整逐轮原文见：`raw/notes/{dialogue_name}`。A2必须同时读取本记录和对话原文，不得只依赖摘要。",
                "",
            ]
        )

        midterm_flow.write_text(dialogue_path, "\n".join(dialogue_lines))
        midterm_flow.write_text(requirement_path, "\n".join(requirement_lines))
        submission_dialogue = self.submission / "03-需求获取文档" / "对话记录" / dialogue_name
        submission_requirement = self.submission / "03-需求获取文档" / requirement_name
        midterm_flow.write_text(submission_dialogue, "\n".join(dialogue_lines))
        midterm_flow.write_text(submission_requirement, "\n".join(requirement_lines))
        return {
            "session_id": session["session_id"],
            "requirement_record": str(requirement_path.relative_to(self.kb)),
            "dialogue_record": str(dialogue_path.relative_to(self.kb)),
        }

    @staticmethod
    def _table_cell(value: str) -> str:
        return re.sub(r"\s+", " ", value).replace("|", "｜").strip()

    @staticmethod
    def _summarize_answer(answer: str) -> str:
        plain = re.sub(r"[#>*_`~\-]+", " ", answer)
        plain = re.sub(r"\s+", " ", plain).strip()
        sentences = re.split(r"(?<=[。！？；])", plain)
        selected = "".join(sentences[:4]).strip()
        return (selected or plain)[:520]

    @classmethod
    def _refine_requirement_description(
        cls,
        stakeholder: str,
        title: str,
        answer: str,
    ) -> str:
        summary = cls._summarize_answer(answer)
        return f"作为{stakeholder}，我希望系统针对“{title}”执行已确认的业务规则，以便完成本角色工作并控制业务风险：{summary}"

    @staticmethod
    def _extract_acceptance(answer: str, title: str) -> str:
        plain = re.sub(r"\s+", " ", re.sub(r"[#>*_`~]+", " ", answer)).strip()
        sentences = [
            sentence.strip()
            for sentence in re.split(r"(?<=[。！？；])", plain)
            if sentence.strip()
        ]
        measurable = [
            sentence
            for sentence in sentences
            if re.search(r"\d|%|小时|分钟|天|保留|不得|必须|应当|自动|审批|记录|可追溯", sentence)
        ]
        if measurable:
            return "".join(measurable[:2])[:300]
        return f"针对“{title}”至少验证正常、异常和权限边界场景，结果与涉众原始回答一致并保留可追溯记录。"

    @staticmethod
    def _module_for(stakeholder: str, title: str) -> str:
        if stakeholder == "课程顾问":
            return "收费管理" if any(word in title for word in ("收费", "优惠", "退费")) else "学员管理"
        if stakeholder == "教务老师":
            return "教务联动"
        if stakeholder == "财务人员":
            return "财务报表" if "报表" in title else "收费管理"
        if stakeholder == "校长":
            return "财务报表"
        return "系统管理"

    @staticmethod
    def _topic_for(stakeholder: str, index: int) -> str:
        topics = STAKEHOLDER_TOPICS.get(stakeholder, [])
        if 0 < index <= len(topics):
            return topics[index - 1]
        return f"补充需求{index}"

    @staticmethod
    def _extract_stakeholder_answer(data: Any) -> str:
        if isinstance(data, str):
            return data.strip()
        if not isinstance(data, dict):
            return ""
        for key in ("answer", "message", "content", "text", "response"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        nested = data.get("data")
        if isinstance(nested, (dict, str)):
            return WorkflowService._extract_stakeholder_answer(nested)
        return ""

    def _role_reply(self, stakeholder: str, text: str) -> str:
        lower = text.lower()
        if stakeholder == "课程顾问":
            focus = "请继续补充学员建档、跟进、报名收费、优惠选择、转介绍或退费申请中的触发条件和验收标准。"
        elif stakeholder == "教务老师":
            focus = "请继续补充排课、调课、考勤、请假、课时消耗或班级资源中的冲突规则和异常处理。"
        elif stakeholder == "财务人员":
            focus = "请继续补充收费台账、退费核算、发票、对账、欠费催缴或薪酬核算中的金额口径和审批条件。"
        elif stakeholder == "校长":
            focus = "请继续补充经营指标、报表口径、下钻维度、预警阈值或审批规则。"
        elif stakeholder == "系统管理员":
            focus = "请继续补充角色权限、跨校区数据隔离、日志审计、备份恢复、参数配置或密钥安全规则。"
        else:
            focus = "请继续补充该涉众的角色边界、业务场景、异常情况和验收标准。"

        if any(word in text for word in ["验收", "标准", "通过"]):
            return f"已记录验收信息。为了让A2能判定需求质量，请把验收标准量化到可检查的条件，例如时间、数量、状态变化或审批结果。{focus}"
        if any(word in text for word in ["异常", "失败", "冲突", "重复", "退回"]):
            return f"已记录异常场景。后续会进入A2检查模糊、不一致、矛盾、冲突、不准确、不可行问题。{focus}"
        if any(word in lower for word in ["api", "接口"]) or "接口" in text:
            return f"已记录接口诉求。真实接口会通过n8n调用后端A1-A6 API，需求获取结果会写入Obsidian知识库。{focus}"
        return f"已按{stakeholder}视角记录该需求。为满足任务书要求，请继续说明：触发条件、涉及角色、系统输出、异常处理、验收标准。{focus}"

    def _history_path(self, role_id: str) -> Path:
        return self.chat_dir / f"{role_id}.json"

    def _read_chat_history(self, role_id: str) -> list[dict[str, Any]]:
        path = self._history_path(role_id)
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    def _append_chat_history(self, item: dict[str, Any]) -> None:
        path = self._history_path(item["roleId"])
        history = self._read_chat_history(item["roleId"])
        history.append(item)
        path.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")

    def _persist_frontend_dialogue(self, stakeholder: str) -> None:
        reverse = {v: k for k, v in self.role_map.items()}
        role_id = reverse.get(stakeholder, stakeholder)
        history = self._read_chat_history(role_id)
        timestamp = datetime.now().strftime("%Y%m%d-%H%M")
        lines = [
            f"# {stakeholder}-{timestamp}-前端对话记录",
            "",
            f"> 来源：FrontendProject对话界面",
            f"> 涉众：{stakeholder}",
            f"> 保存时间：{timestamp}",
            "",
        ]
        for item in history:
            lines.append(f"**涉众**：{item['userText']}")
            lines.append("")
            lines.append(f"**A1智能体**：{item['assistantText']}")
            lines.append("")
        content = "\n".join(lines)
        frontend_record = self.chat_dir / f"{stakeholder}-{timestamp}-前端对话记录.md"
        frontend_record.write_text(content, encoding="utf-8")
        kb_record = self.kb / "raw" / "notes" / frontend_record.name
        kb_record.write_text(content, encoding="utf-8")

    def full_run(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            a2 = self.a2_quality_analysis(payload)
            if not a2.get("ok") or a2.get("issues_found"):
                return a2
            a3 = self.a3_uml_modeling(payload)
            if not a3.get("ok"):
                return a3
            a4 = self.a4_srs_generation(payload)
            if not a4.get("ok"):
                return a4
            a5 = self.a5_validation(payload)
            if not a5.get("ok") or not a5.get("validation_passed"):
                return a5
            midterm_flow.write_flow_report(self.ctx, "WAITING_FOR_CCB")
            return {
                "ok": True,
                "event": "waiting_for_ccb",
                "next_stage": "CCB",
                "message": "A2-A5已完成，等待CCB人工审批；系统不会自动替人做审批决定。",
                "artifact_paths": (
                    a2.get("artifact_paths", [])
                    + a3.get("artifact_paths", [])
                    + a4.get("artifact_paths", [])
                    + a5.get("artifact_paths", [])
                ),
            }


class ChangeRequestService:
    """HTTP facade for the CR02 change-request workflow.

    The service deliberately rebuilds its ChangeContext on every start call so
    the frontend button always reads the current CR02 markdown and current
    baseline files from disk.
    """

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.ctx: change_request_flow.ChangeContext | None = None
        self.review: dict[str, Any] = {"status": "idle"}

    def start(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            n8n_result = self._trigger_n8n(payload)
            cr_path = Path(
                payload.get("cr_path")
                or os.environ.get("CR02_DOCUMENT_PATH")
                or change_request_flow.DEFAULT_CR_PATH
            )
            ctx, _cr_text = change_request_flow.prepare_change_workflow(cr_path)
            self.ctx = ctx
            self.review = {
                "status": "waiting",
                "reviewed_at": None,
                "reviewer": None,
                "comment": "",
            }
            return self.status(event="waiting_for_review", n8n_result=n8n_result)

    def status(self, event: str = "status", n8n_result: dict[str, Any] | None = None) -> dict[str, Any]:
        ctx = self.ctx
        if ctx is None:
            return {
                "ok": True,
                "event": event,
                "started": False,
                "review": self.review,
                "message": "CR02需求变更流程尚未启动。点击开始后会重新读取CR02文档。",
            }
        review_status = self.review.get("status")
        return {
            "ok": True,
            "event": event,
            "started": True,
            "project_id": change_request_flow.PROJECT_ID,
            "project_name": change_request_flow.PROJECT_NAME,
            "cr_document_id": ctx.cr_document_id,
            "cr_path": str(ctx.cr_path),
            "old_baseline_id": ctx.old_baseline_id,
            "new_baseline_id": ctx.new_baseline_id,
            "old_srs_path": str(ctx.old_srs_path) if ctx.old_srs_path else "",
            "old_srs_characters": len(ctx.old_srs_text),
            "stats": {
                "change_count": len(ctx.change_requests),
                "added": len(ctx.added_ids),
                "modified": len(ctx.modified_ids),
                "unchanged": len(ctx.new_requirements) - len(ctx.added_ids) - len(ctx.modified_ids),
            },
            "review": self.review,
            "events": ctx.events[-20:],
            "artifacts": self._artifact_list(ctx.output_dir),
            "baseline_artifacts": (
                self._artifact_list(ctx.baseline_dir)
                if review_status == "approved" and ctx.baseline_dir.exists()
                else []
            ),
            "n8n": n8n_result,
        }

    def review_decision(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            if self.ctx is None:
                raise ValueError("请先点击开始，完成CR02变更分析后再进行CCB审核。")
            decision = str(payload.get("decision") or "").strip().lower()
            reviewer = str(payload.get("reviewer") or "CCB人工审核").strip()
            comment = str(payload.get("comment") or "").strip()
            reviewed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if decision in {"approve", "approved", "pass", "通过", "确认"}:
                self.ctx.log(f"阶段三：CCB审核通过，审核人：{reviewer}。")
                change_request_flow.finalize_baseline(
                    self.ctx,
                    reviewer=reviewer,
                    comment=comment or "审核通过，进入新基线创立阶段。",
                )
                self.ctx.log("阶段四：A6已生成变更RTM、正式SRS和新基线版本。")
                status = "approved"
                message = "CCB审核通过，A6已创立新需求基线。"
            elif decision in {"reject", "rejected", "deny", "否决", "不通过"}:
                self.ctx.log(f"阶段三：CCB审核不通过，流程结束，审核人：{reviewer}。")
                status = "rejected"
                message = "CCB审核不通过，所有变更请求关闭，未创立新基线。"
            elif decision in {"return", "returned", "revise", "退回", "退回修改"}:
                self.ctx.log(f"阶段三：CCB退回修改，返回变更需求获取阶段，审核人：{reviewer}。")
                status = "returned"
                message = "CCB退回修改，请修订CR02文档后重新点击开始。"
            else:
                raise ValueError("decision必须为approve、reject或return。")

            self.review = {
                "status": status,
                "reviewed_at": reviewed_at,
                "reviewer": reviewer,
                "comment": comment,
            }
            change_request_flow.write_text(
                self.ctx.output_dir / "11-CCB人工审核记录.md",
                self._render_review_record(message),
            )
            change_request_flow.write_text(
                self.ctx.output_dir / "00-CR02需求变更流程运行记录.md",
                change_request_flow.render_run_record(self.ctx),
            )
            result = self.status(event=f"review_{status}")
            result["message"] = message
            return result

    def read_artifact(self, artifact_path: str) -> dict[str, Any]:
        if self.ctx is None:
            raise FileNotFoundError("CR02流程尚未启动")
        if not artifact_path:
            raise ValueError("缺少产物路径")
        candidate = Path(artifact_path)
        if not candidate.is_absolute():
            candidate = (self.ctx.output_dir / artifact_path).resolve()
        else:
            candidate = candidate.resolve()
        roots = [self.ctx.output_dir.resolve(), self.ctx.baseline_dir.resolve()]
        if not any(candidate == root or root in candidate.parents for root in roots):
            raise ValueError("非法产物路径")
        if not candidate.is_file():
            raise FileNotFoundError(f"产物不存在：{artifact_path}")
        return {
            "ok": True,
            "name": candidate.name,
            "path": str(candidate),
            "content": candidate.read_text(encoding="utf-8"),
        }

    def _trigger_n8n(self, payload: dict[str, Any]) -> dict[str, Any]:
        webhook_url = str(payload.get("n8n_webhook_url") or os.environ.get("N8N_CR02_WEBHOOK_URL") or "").strip()
        if not webhook_url:
            return {
                "triggered": False,
                "mode": "local-change_request_flow",
                "message": "未配置N8N_CR02_WEBHOOK_URL，本次由后端直接运行change_request_flow.py逻辑。",
            }
        data = json.dumps(
            {
                "project_id": change_request_flow.PROJECT_ID,
                "change_id": "CR02",
                "cr_path": str(payload.get("cr_path") or os.environ.get("CR02_DOCUMENT_PATH") or change_request_flow.DEFAULT_CR_PATH),
            },
            ensure_ascii=False,
        ).encode("utf-8")
        request = Request(webhook_url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=90) as response:
                body = response.read().decode("utf-8", errors="replace")
            return {"triggered": True, "mode": "n8n", "response": body[:1000]}
        except Exception as exc:
            return {"triggered": False, "mode": "local-change_request_flow", "error": str(exc)}

    @staticmethod
    def _artifact_list(directory: Path) -> list[dict[str, str]]:
        if not directory.exists():
            return []
        artifacts = []
        for path in sorted(directory.iterdir()):
            if path.is_file() and path.suffix in {".md", ".json", ".puml"}:
                artifacts.append(
                    {
                        "name": path.name,
                        "path": str(path),
                        "updated_at": datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    }
                )
        return artifacts

    def _render_review_record(self, message: str) -> str:
        return "\n".join(
            [
                "# CCB人工审核记录",
                "",
                f"> 审核状态：{self.review.get('status')}",
                f"> 审核人：{self.review.get('reviewer')}",
                f"> 审核时间：{self.review.get('reviewed_at')}",
                f"> 审核意见：{self.review.get('comment') or '无'}",
                "",
                message,
            ]
        )


SERVICE = WorkflowService()
CHANGE_SERVICE = ChangeRequestService()


class BackendHandler(BaseHTTPRequestHandler):
    server_version = "MidtermBackend/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[backend] {self.address_string()} - {fmt % args}")

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/chat/") and self.headers.get("Upgrade", "").lower() == "websocket":
            self._handle_websocket(parsed.path.split("/")[-1])
            return
        if parsed.path == "/":
            self._serve_html()
            return
        if parsed.path == f"{API_PREFIX}/health":
            self._json({"ok": True, "service": "midterm-backend", "time": datetime.now().isoformat()})
            return
        if parsed.path == f"{API_PREFIX}/workflow/status":
            self._json(SERVICE.status())
            return
        if parsed.path == f"{API_PREFIX}/workflow/overview":
            self._json(SERVICE.workflow_overview())
            return
        if parsed.path == f"{API_PREFIX}/change-requests/cr02/status":
            self._json(CHANGE_SERVICE.status())
            return
        if parsed.path == f"{API_PREFIX}/change-requests/cr02/artifact":
            try:
                query = self._query(parsed.query)
                self._json(CHANGE_SERVICE.read_artifact(query.get("path", "")))
            except FileNotFoundError as exc:
                self._json({"ok": False, "error": str(exc)}, HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == f"{API_PREFIX}/interview/feedback":
            try:
                query = self._query(parsed.query)
                self._json(SERVICE.interview_feedback(query.get("roleId", "")))
            except Exception as exc:
                self._json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == f"{API_PREFIX}/artifacts":
            try:
                query = self._query(parsed.query)
                self._json(SERVICE.read_artifact(query.get("path", "")))
            except FileNotFoundError as exc:
                self._json({"ok": False, "error": str(exc)}, HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == f"{API_PREFIX}/chat/history":
            query = self._query(parsed.query)
            role_id = query.get("roleId", "")
            limit = int(query.get("limit", "50") or "50")
            self._json({"messages": SERVICE.chat_history(role_id, limit)})
            return
        if parsed.path == f"{API_PREFIX}/chat/prompts":
            query = self._query(parsed.query)
            self._json(SERVICE.chat_prompts(query.get("roleId", "")))
            return
        self._json({"ok": False, "error": f"Unknown GET {parsed.path}"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        payload = self._read_json()
        routes = {
            f"{API_PREFIX}/workflow/reset": SERVICE.reset,
            f"{API_PREFIX}/workflow/run": SERVICE.full_run,
            f"{API_PREFIX}/chat/message": SERVICE.chat_message,
            f"{API_PREFIX}/interview/ask": SERVICE.stakeholder_interview_ask,
            f"{API_PREFIX}/interview/finalize": SERVICE.stakeholder_interview_finalize,
            f"{API_PREFIX}/requirements/stakeholder/run": SERVICE.a1_stakeholder_run,
            f"{API_PREFIX}/requirements/quality-analysis": SERVICE.a2_quality_analysis,
            f"{API_PREFIX}/requirements/uml-modeling": SERVICE.a3_uml_modeling,
            f"{API_PREFIX}/requirements/srs-generation": SERVICE.a4_srs_generation,
            f"{API_PREFIX}/requirements/validation": SERVICE.a5_validation,
            f"{API_PREFIX}/requirements/baseline": SERVICE.a6_baseline,
            f"{API_PREFIX}/change-requests/cr02/start": CHANGE_SERVICE.start,
            f"{API_PREFIX}/change-requests/cr02/review": CHANGE_SERVICE.review_decision,
            f"{API_PREFIX}/notifications/send": SERVICE.notify,
        }
        handler = routes.get(parsed.path)
        if handler is None:
            self._json({"ok": False, "error": f"Unknown POST {parsed.path}"}, HTTPStatus.NOT_FOUND)
            return
        try:
            self._json(handler(payload))
        except Exception as exc:  # pragma: no cover - surfaced in manual testing
            self._json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == f"{API_PREFIX}/chat/clear":
            payload = self._read_json()
            query = self._query(parsed.query)
            self._json(SERVICE.chat_clear(str(payload.get("roleId") or query.get("roleId", ""))))
            return
        self._json({"ok": False, "error": f"Unknown DELETE {parsed.path}"}, HTTPStatus.NOT_FOUND)

    def _query(self, query: str) -> dict[str, str]:
        parsed = parse_qs(query, keep_blank_values=True)
        return {key: values[-1] if values else "" for key, values in parsed.items()}

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def _json(self, data: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self._cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Project-Id")

    def _serve_html(self) -> None:
        html_path = SERVICE.root / "new.html"
        if not html_path.exists():
            self._json({"ok": False, "error": "new.html not found"}, HTTPStatus.NOT_FOUND)
            return
        body = html_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle_websocket(self, session_id: str) -> None:
        key = self.headers.get("Sec-WebSocket-Key")
        if not key:
            self.send_error(HTTPStatus.BAD_REQUEST, "Missing Sec-WebSocket-Key")
            return
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
        self.send_response(HTTPStatus.SWITCHING_PROTOCOLS)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        sock: socket.socket = self.connection
        self._ws_send(sock, {"type": "TEXT", "agent": "agent", "content": f"会话{session_id}已连接。请选择或说明你的涉众角色。"})
        while True:
            message = self._ws_recv(sock)
            if message is None:
                break
            try:
                data = json.loads(message)
            except json.JSONDecodeError:
                data = {"type": "message", "content": message}
            reply = self._chat_reply(data)
            self._ws_send(sock, {"type": "TEXT", "agent": "agent", "content": reply})
            if data.get("type") == "init":
                self._ws_send(sock, {"type": "DONE"})

    def _chat_reply(self, data: dict[str, Any]) -> str:
        content = data.get("content") or data.get("message") or ""
        if data.get("type") == "init":
            return "你好，我是A1涉众AI智能体。请说明你是课程顾问、教务老师、校长、财务人员还是系统管理员，我会只围绕你的角色获取需求。"
        if any(role in content for role in ["课程顾问", "教务老师", "校长", "财务", "系统管理员"]):
            return "收到。请继续说明你的核心业务场景、最痛的三个问题、必须实现的功能、异常情况和验收标准。"
        return "我已记录这条需求。为了满足任务书要求，请补充：触发条件、期望结果、涉及角色、异常处理和可验证的验收标准。"

    def _ws_send(self, sock: socket.socket, data: dict[str, Any]) -> None:
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        header = bytearray([0x81])
        length = len(payload)
        if length < 126:
            header.append(length)
        elif length < 65536:
            header.append(126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", length))
        sock.sendall(bytes(header) + payload)

    def _ws_recv(self, sock: socket.socket) -> str | None:
        first = sock.recv(2)
        if not first:
            return None
        opcode = first[0] & 0x0F
        if opcode == 0x8:
            return None
        masked = first[1] & 0x80
        length = first[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", sock.recv(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", sock.recv(8))[0]
        mask = sock.recv(4) if masked else b""
        payload = sock.recv(length)
        if masked:
            payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        return payload.decode("utf-8")


def run(host: str = HOST, port: int = PORT) -> None:
    server = ThreadingHTTPServer((host, port), BackendHandler)
    print(f"Midterm backend running at http://{host}:{port}")
    print(f"Frontend preview: http://{host}:{port}/")
    print(f"n8n API base URL: http://{host}:{port}/api/v1")
    server.serve_forever()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run local backend for frontend and n8n workflow.")
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", default=PORT, type=int)
    args = parser.parse_args(argv)
    run(args.host, args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
