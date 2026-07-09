# Crewaiagentcollaboration Crew

## AI辅助需求工程服务

本项目后端使用 `3001` 端口，避免与 FrontendProject 中已有的 Node `3000`
服务冲突。

```bash
cd /Users/zyb/Documents/crewAIProject/crewaiagentcollaboration
PYTHONPATH=src python3 -m crewaiagentcollaboration.backend --port 3001
```

另开终端启动前端：

```bash
cd /Users/zyb/Documents/FrontendProject/AgentInteraction/web
npm run serve
```

默认知识库为：

```text
/Users/zyb/Documents/crewAIProject/crewaiagentcollaboration/midterm-submission/01-知识库文件
```

如需连接另一座 Obsidian 仓库，可在启动后端前设置：

```bash
export OBSIDIAN_VAULT_PATH="/你的/Obsidian仓库路径"
```

后端只会在该仓库的 `raw/notes/`、`wiki/summaries/` 和
`wiki/baselines/` 中生成需求工程产物。

### A1-A6流程

1. A1分别进入五类涉众页面访谈，保持同一会话上下文。
2. A1将对话和结构化需求写入 `raw/notes/`，时间戳精确到分钟。
3. A2检查模糊、不一致、矛盾、冲突、不准确和不可行问题。
4. A3仅在A2通过后生成PlantUML用例图和核心活动图。
5. A4生成符合IEEE 830章节结构的SRS初稿。
6. A5对历史需求、对话记录、项目文档和SRS内部结构交叉验证。
7. CCB由人工选择通过或退回；只有人工通过后A6才能创建基线和RTM。

### 测试

```bash
cd /Users/zyb/Documents/crewAIProject/crewaiagentcollaboration
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_*.py' -v
```

测试使用临时知识库，不会修改正式 Obsidian 产物。

Welcome to the Crewaiagentcollaboration Crew project, powered by [crewAI](https://crewai.com). This template is designed to help you set up a multi-agent AI system with ease, leveraging the powerful and flexible framework provided by crewAI. Our goal is to enable your agents to collaborate effectively on complex tasks, maximizing their collective intelligence and capabilities.

## Installation

Ensure you have Python >=3.10 <3.14 installed on your system. This project uses [UV](https://docs.astral.sh/uv/) for dependency management and package handling, offering a seamless setup and execution experience.

First, if you haven't already, install uv:

```bash
pip install uv
```

Next, navigate to your project directory and install the dependencies:

(Optional) Lock the dependencies and install them by using the CLI command:
```bash
crewai install
```
### Customizing

**Add your `OPENAI_API_KEY` into the `.env` file**

- Modify `src/crewaiagentcollaboration/config/agents.yaml` to define your agents
- Modify `src/crewaiagentcollaboration/config/tasks.yaml` to define your tasks
- Modify `src/crewaiagentcollaboration/crew.py` to add your own logic, tools and specific args
- Modify `src/crewaiagentcollaboration/main.py` to add custom inputs for your agents and tasks

## Running the Project

To kickstart your crew of AI agents and begin task execution, run this from the root folder of your project:

```bash
$ crewai run
```

This command initializes the crewAIAgentCollaboration Crew, assembling the agents and assigning them tasks as defined in your configuration.

This example, unmodified, will run the create a `report.md` file with the output of a research on LLMs in the root folder.

## Understanding Your Crew

The crewAIAgentCollaboration Crew is composed of multiple AI agents, each with unique roles, goals, and tools. These agents collaborate on a series of tasks, defined in `config/tasks.yaml`, leveraging their collective skills to achieve complex objectives. The `config/agents.yaml` file outlines the capabilities and configurations of each agent in your crew.

## Support

For support, questions, or feedback regarding the Crewaiagentcollaboration Crew or crewAI.
- Visit our [documentation](https://docs.crewai.com)
- Reach out to us through our [GitHub repository](https://github.com/joaomdmoura/crewai)
- [Join our Discord](https://discord.com/invite/X4JWnZnxPb)
- [Chat with our docs](https://chatg.pt/DWjSBZn)

Let's create wonders together with the power and simplicity of crewAI.
