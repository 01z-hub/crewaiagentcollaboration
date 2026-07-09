from crewai import Agent, Crew, Process, Task
from crewai.project import CrewBase, agent, crew, task
from crewai.agents.agent_builder.base_agent import BaseAgent
from typing import List

# If you want to run a snippet of code before or after the crew starts,
# you can use the @before_kickoff and @after_kickoff decorators
# https://docs.crewai.com/concepts/crews#example-crew-class-with-decorators

@CrewBase
class Crewaiagentcollaboration():
    """教育培训机构教务收费管理系统 — 多涉众智能体协作框架"""

    agents: List[BaseAgent]
    tasks: List[Task]

    # ========== A1 涉众 Agent ==========

    @agent
    def course_consultant(self) -> Agent:
        return Agent(
            config=self.agents_config['course_consultant'],  # type: ignore[index]
            verbose=True
        )

    @agent
    def academic_teacher(self) -> Agent:
        return Agent(
            config=self.agents_config['academic_teacher'],  # type: ignore[index]
            verbose=True
        )

    @agent
    def principal(self) -> Agent:
        return Agent(
            config=self.agents_config['principal'],  # type: ignore[index]
            verbose=True
        )

    @agent
    def finance_staff(self) -> Agent:
        return Agent(
            config=self.agents_config['finance_staff'],  # type: ignore[index]
            verbose=True
        )

    @agent
    def system_admin(self) -> Agent:
        return Agent(
            config=self.agents_config['system_admin'],  # type: ignore[index]
            verbose=True
        )

    # ========== A1 涉众需求分析 Task ==========

    @task
    def consultant_analysis(self) -> Task:
        return Task(
            config=self.tasks_config['consultant_analysis'],  # type: ignore[index]
        )

    @task
    def teacher_analysis(self) -> Task:
        return Task(
            config=self.tasks_config['teacher_analysis'],  # type: ignore[index]
        )

    @task
    def principal_analysis(self) -> Task:
        return Task(
            config=self.tasks_config['principal_analysis'],  # type: ignore[index]
        )

    @task
    def finance_analysis(self) -> Task:
        return Task(
            config=self.tasks_config['finance_analysis'],  # type: ignore[index]
        )

    @task
    def admin_analysis(self) -> Task:
        return Task(
            config=self.tasks_config['admin_analysis'],  # type: ignore[index]
        )

    # ========== A1 汇总 Task ==========

    @task
    def stakeholder_summary(self) -> Task:
        return Task(
            config=self.tasks_config['stakeholder_summary'],  # type: ignore[index]
            output_file='stakeholder_report.md'
        )

    @crew
    def crew(self) -> Crew:
        """Creates the Crewaiagentcollaboration crew"""
        # To learn how to add knowledge sources to your crew, check out the documentation:
        # https://docs.crewai.com/concepts/knowledge#what-is-knowledge

        return Crew(
            agents=self.agents,  # Automatically created by the @agent decorator
            tasks=self.tasks,    # Automatically created by the @task decorator
            process=Process.sequential,
            verbose=True,
            # process=Process.hierarchical, # In case you wanna use that instead https://docs.crewai.com/how-to/Hierarchical/
        )
