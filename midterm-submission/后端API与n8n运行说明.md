# 后端API与n8n运行说明

> 当前状态：已实现本地后端API，供前端和n8n工作流调用。  
> 本地服务地址：`http://localhost:3000/api/v1`  
> 边界说明：当前后端为本地确定性流程，不调用外部AI平台；后续可替换A1-A6内部实现接入真实模型或学校需求平台。

## 一、启动后端

在项目目录执行：

```bash
cd /Users/zyb/Documents/crewAIProject/crewaiagentcollaboration
PYTHONPATH=src python3 -m crewaiagentcollaboration.backend
```

启动成功后会显示：

```text
Midterm backend running at http://127.0.0.1:3000
n8n API base URL: http://127.0.0.1:3000/api/v1
```

## 二、前端调用接口

前端项目位于：

```text
/Users/zyb/Documents/FrontendProject/AgentInteraction/web
```

已关闭Mock模式：

```js
export const USE_MOCK = false
```

前端聊天接口：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| POST | `/api/v1/chat/message` | 单个涉众与A1智能体对话 |
| GET | `/api/v1/chat/history?roleId=...` | 获取角色对话历史 |
| DELETE | `/api/v1/chat/clear` | 清空指定角色对话 |
| POST | `/api/v1/workflow/run` | 前端“确认进入需求分析并运行全流程”按钮调用 |

## 三、n8n工作流接口

n8n工作流文件：

```text
midterm-submission/09-n8n工作流1/workflow-requirements-engineering.json
```

节点调用顺序已经按任务书修正为：

```text
A1需求获取 -> A2质量分析 -> A3 UML建模 -> A4 SRS生成 -> A5需求验证 -> CCB人工审批 -> A6基线创立 -> 通知完成
```

对应后端接口：

| 阶段 | 方法 | 路径 | 输出 |
| --- | --- | --- | --- |
| A1 | POST | `/requirements/stakeholder/run` | 原始需求记录、对话记录 |
| A2 | POST | `/requirements/quality-analysis` | 需求问题清单、需求分类清单、回退记录 |
| A3 | POST | `/requirements/uml-modeling` | PlantUML用例图、活动图 |
| A4 | POST | `/requirements/srs-generation` | SRS初稿 |
| A5 | POST | `/requirements/validation` | 需求验证报告 |
| A6 | POST | `/requirements/baseline` | 正式SRS、基线目录、RTM |

## 四、等价命令测试

如果不启动n8n，也可以按n8n顺序调用后端接口验证：

```bash
python3 - <<'PY'
import json
import urllib.request
BASE='http://127.0.0.1:3000/api/v1'
def post(path, payload):
    data=json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req=urllib.request.Request(BASE+path, data=data, headers={'Content-Type':'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=60) as r:
        body=json.loads(r.read().decode('utf-8'))
    print(path, body.get('ok'), body.get('next_stage'), body.get('baseline_id'))
for path,payload in [
    ('/workflow/reset', {}),
    ('/requirements/stakeholder/run', {'project_id':'EDU-AMS-2026','reset':True}),
    ('/requirements/quality-analysis', {'project_id':'EDU-AMS-2026'}),
    ('/requirements/uml-modeling', {'project_id':'EDU-AMS-2026'}),
    ('/requirements/srs-generation', {'project_id':'EDU-AMS-2026'}),
    ('/requirements/validation', {'project_id':'EDU-AMS-2026'}),
    ('/requirements/baseline', {'project_id':'EDU-AMS-2026','ccb_decision':'approved'}),
]:
    post(path,payload)
PY
```

预期结果：A2输出 `next_stage=A3`，A5输出 `next_stage=CCB`，A6输出 `baseline_id=BL-20260626-01`。

## 五、可重复执行说明

- `/workflow/reset` 会重置服务内存状态；
- `/requirements/stakeholder/run` 可重新生成A1需求获取记录；
- `/workflow/run` 可一次性跑完整流程；
- 每次运行都会重新写入知识库和提交物目录；
- A6会重新生成基线目录中的正式SRS、RTM和编译报告。

## 六、后续可替换点

当前后端使用确定性本地逻辑生成A1-A6产物，优点是无需联网、可重复、可验收。后续如需接入真实外部AI或学校需求平台，只需要替换后端内部A1-A6实现，保持这些HTTP接口不变即可。
