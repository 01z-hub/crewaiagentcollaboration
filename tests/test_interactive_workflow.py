from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from crewaiagentcollaboration.backend import STAKEHOLDER_TOPICS, WorkflowService


class InteractiveWorkflowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.kb = root / "obsidian-vault"
        self.submission = root / "submission"
        env = {
            "OBSIDIAN_VAULT_PATH": str(self.kb),
            "REQUIREMENTS_SUBMISSION_PATH": str(self.submission),
        }
        self.env_patch = patch.dict(os.environ, env)
        self.env_patch.start()
        self.service = WorkflowService()

    def tearDown(self) -> None:
        self.env_patch.stop()
        self.temp_dir.cleanup()

    def _complete_all_interviews(self, fuzzy_role: str | None = None) -> dict[str, dict]:
        results = {}
        for role_id, stakeholder in self.service.role_map.items():
            session_id = f"test-{role_id}"
            for index, topic in enumerate(STAKEHOLDER_TOPICS[stakeholder], start=1):
                answer = (
                    f"{stakeholder}要求系统支持{topic}。系统必须记录操作人、时间和处理结果，"
                    "异常时阻止提交并提示原因；处理完成后生成可追溯编号，关键记录至少保留180天。"
                )
                if role_id == fuzzy_role and index == 1:
                    answer = f"{stakeholder}希望系统尽量方便，并且越快越好。"
                self.service._record_interview_exchange(
                    payload={
                        "sessionId": session_id,
                        "questionIndex": index,
                        "topic": topic,
                    },
                    role_id=role_id,
                    stakeholder=stakeholder,
                    question=f"请说明{topic}的角色、条件、结果和验收标准。",
                    answer=answer,
                )
            result = self.service.stakeholder_interview_finalize({"sessionId": session_id})
            self.assertTrue(result["ok"])
            results[role_id] = result
        return results

    def test_a1_to_a5_writes_expected_obsidian_artifacts(self) -> None:
        results = self._complete_all_interviews()
        self.assertTrue(all(result["quality_passed"] for result in results.values()))
        overview = self.service.workflow_overview()
        self.assertTrue(overview["stages"]["A1"]["complete"])

        a2 = self.service.a2_quality_analysis({})
        self.assertTrue(a2["ok"])
        self.assertFalse(a2["issues_found"])

        a3 = self.service.a3_uml_modeling({})
        self.assertTrue(a3["ok"])
        a4 = self.service.a4_srs_generation({})
        self.assertTrue(a4["ok"])
        a5 = self.service.a5_validation({})
        self.assertTrue(a5["ok"])
        self.assertTrue(a5["validation_passed"])

        expected = [
            "wiki/summaries/需求问题清单.md",
            "wiki/summaries/需求分类清单.md",
            "wiki/summaries/用例图.puml",
            "wiki/summaries/核心活动图-报名缴费.puml",
            "wiki/summaries/SRS-初稿.md",
            "wiki/summaries/需求验证报告.md",
        ]
        for relative_path in expected:
            self.assertTrue((self.kb / relative_path).is_file(), relative_path)

        final_overview = self.service.workflow_overview()
        self.assertTrue(final_overview["stages"]["A5"]["passed"])
        self.assertFalse(final_overview["stages"]["CCB"]["complete"])

        baseline = self.service.a6_baseline({"ccb_decision": "approved"})
        self.assertTrue(baseline["ok"])
        self.assertTrue(baseline["baseline_created"])
        baseline_dir = self.kb / "wiki" / "baselines" / baseline["baseline_id"]
        self.assertTrue((baseline_dir / "SRS-正式版.md").is_file())
        self.assertTrue((baseline_dir / "需求溯源矩阵-RTM.md").is_file())
        self.assertTrue((baseline_dir / "需求差异比对.md").is_file())

    def test_a1_preflight_repairs_fuzzy_requirement_before_a2(self) -> None:
        results = self._complete_all_interviews(fuzzy_role="course-advisor")
        failed = results["course-advisor"]
        self.assertFalse(failed["quality_passed"])
        self.assertTrue(failed["remediation_questions"])
        self.assertIn("完全替换这些模糊词", failed["remediation_questions"][0]["question"])

        readiness = self.service.a1_stakeholder_run({})
        self.assertFalse(readiness["all_complete"])
        self.assertIn("课程顾问", readiness["missing_stakeholders"])

        remediation = failed["remediation_questions"][0]
        self.service._record_interview_exchange(
            payload={
                "sessionId": "test-course-advisor",
                "questionIndex": 8,
                "topic": remediation["topic"],
                "revisesIndex": remediation["target_index"],
            },
            role_id="course-advisor",
            stakeholder="课程顾问",
            question=remediation["question"],
            answer=(
                "课程顾问提交建档后，系统应在2秒内返回唯一线索编号；手机号重复时阻止直接保存并展示重复档案。"
                "正常场景验收为100条测试数据中编号均生成；异常场景验收为重复手机号全部进入人工复核列表。"
            ),
        )
        repaired = self.service.stakeholder_interview_finalize(
            {"sessionId": "test-course-advisor"}
        )
        self.assertTrue(repaired["quality_passed"])

        result = self.service.a2_quality_analysis({})
        self.assertTrue(result["ok"])
        self.assertFalse(result["issues_found"])
        a3 = self.service.a3_uml_modeling({})
        self.assertTrue(a3["ok"])

    def test_a2_feedback_uses_issue_specific_prompt(self) -> None:
        self._complete_all_interviews()
        issue_path = self.kb / "wiki" / "summaries" / "需求问题清单.md"
        issue_path.parent.mkdir(parents=True, exist_ok=True)
        issue_path.write_text(
            "# 需求问题清单\n\n"
            "| 需求ID | 涉众 | 问题类型 | 严重程度 | 原因 | 回退对象 | 修复建议 |\n"
            "| --- | --- | --- | --- | --- | --- | --- |\n"
            "| REQ-CON-X-01 | 课程顾问 | 模糊 | 中 | 存在不可度量词：及时 | 课程顾问 | 量化 |\n",
            encoding="utf-8",
        )
        feedback = self.service.interview_feedback("course-advisor")
        self.assertTrue(feedback["issues"])
        prompt = feedback["issues"][0]["clarification_question"]
        self.assertIn("具体秒数", prompt)
        self.assertIn("完整替代陈述", prompt)


if __name__ == "__main__":
    unittest.main()
