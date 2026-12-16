# Ray Workbench

Ray 内容工作台是个人博客配套的桌面协作与内容生产系统。它把 Agent 对话、文章管理、笔记、素材库、能力配置、内嵌网页浏览器和本地文件协作整合到一个工作台中。

项目采用前后端分离结构：

- `astro-blog/`：Astro + Vue 3 前端
- `python-backend/`：FastAPI + SQLAlchemy 后端
- `desktop/`：Electron 桌面客户端与发行配置

## 主要功能

### Agent 工作区

- 流式展示思考、工具调用、工具结果和最终回答
- 支持只读、计划、执行三种模式
- 会话历史持久化、恢复、删除和状态同步
- Agent 可操作文章、笔记、能力资产和本地授权文件
- 支持导出 PDF、Word、TXT、HTML、PPT 和思维导图
- 支持内置技能、Prompt、新闻研究和网页读取
- 可配置跨会话记忆与 RAG 知识库

### 笔记

- 文件夹与知识库分类
- 连续正文编辑，支持标题、代码块、表格、引用、提示块和列表
- 快捷键与 `/` 菜单
- 笔记 Agent 协作
- 将笔记内容整理为博客草稿

### 素材库与能力中心

- 集中管理 Skill、Prompt、MCP 和网页素材
- 导入、编辑、启停和恢复默认内容
- 展示工具、触发词、关联文档和缺失映射提示
- Agent 新建能力默认进入待确认草稿
- 普通用户只能修改允许的 Prompt，Skill 与 MCP 由管理员管理
- 支持 Agent 预设导出、导入和恢复

### 内嵌网页浏览器

- 多标签页、前进、后退、刷新和地址导航
- 网页最小化到工作台任务栏
- 将当前网页内容附加给 Agent
- 将网页正文保存到素材库

### 密钥与安全

- 普通用户可在“密钥管理”中填写个人 API Key
- 用户密钥加密保存，接口只返回掩码和尾号
- 本地加密密钥目录 `python-backend/.workbench-data/` 已被 Git 忽略
- MCP 权限和访问范围由管理员统一管理
- 本地文件访问采用任务级或长期授权
- 桌面发行版不包含 Python 后端、`.env` 或数据库凭据

## 技术栈

| 模块 | 技术 |
| --- | --- |
| 前端 | Astro 5、Vue 3、TypeScript、Tailwind CSS、Prism.js |
| 后端 | Python、FastAPI、SQLAlchemy、Pydantic |
| 数据库 | MySQL 8 |
| 搜索与记忆 | ChromaDB、BGE / OpenAI 兼容嵌入、Mem0 |
| 实时通信 | Server-Sent Events（SSE） |
| 桌面端 | Electron、Electron Builder、NSIS |
| 文档处理 | PyPDF2、python-docx、python-pptx、openpyxl、xlrd |

## 目录结构

```text
workbench/
├── astro-blog/                 # Astro + Vue 前端
│   └── src/
│       ├── components/vue/      # Agent、笔记、素材库、密钥管理等组件
│       ├── layouts/
│       ├── lib/
│       ├── pages/
│       └── types/
├── python-backend/             # FastAPI 后端
│   ├── models/                 # SQLAlchemy 模型
│   ├── prompts/                # 常驻与按需提示词
│   ├── routers/                # API 路由
│   ├── services/               # Agent、笔记、能力、导出等服务
│   ├── skills/                 # 内置 Skill
│   └── tests/                  # 后端测试
├── desktop/                    # Electron 桌面客户端
│   ├── scripts/                # 构建与发行检查脚本
│   ├── test/                   # 桌面端测试
│   ├── main.mjs
│   ├── preload.cjs
│   └── local-server.mjs
├── start-backend.bat
├── start-frontend.bat
└── README.md
```

## 环境要求

- Windows 10/11（桌面端当前主要支持 Windows）
- Node.js 18 或更高版本
- Python 3.10 或更高版本
- MySQL 8.0 或更高版本
- Git

## 快速开始

### 1. 安装依赖

Windows PowerShell：

```powershell
# 项目根目录
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\python-backend\requirements.txt

cd .\astro-blog
npm install

cd ..\desktop
npm install
```

### 2. 配置后端

复制配置模板：

```powershell
Copy-Item .\python-backend\.env.example .\python-backend\.env
```

至少需要配置：

```env
DATABASE_URL=mysql+pymysql://user:password@localhost:3306/blog_db?charset=utf8mb4
JWT_SECRET=replace-with-a-long-random-secret
```

`AI_API_KEY`、`BAIDU_API_KEY`、`EMBEDDING_API_KEY` 和 SMTP 配置可以作为服务端默认值，也可以由用户在个人密钥管理中提供自己的密钥。

创建数据库：

```sql
CREATE DATABASE blog_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

后端启动时会自动创建缺失的数据表和结构迁移。

### 3. 启动后端

```powershell
cd .\python-backend
..\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 1235 --reload --reload-exclude "*uploads*" --reload-exclude "*chroma_db*" --reload-exclude "*logs*" --reload-exclude "*__pycache__*"
```

也可以双击根目录的 `start-backend.bat`。健康检查地址：

```text
http://localhost:1235/api/health
```

Swagger 文档：

```text
http://localhost:1235/docs
```

### 4. 启动前端

```powershell
cd .\astro-blog
npm run dev
```

默认访问：

```text
http://localhost:4321/workbench
```

### 5. 启动桌面端

开发模式下，桌面端会连接本地后端。`desktop/start-workbench.ps1` 内包含当前机器的 Python 与 npm 路径，换机器后需要按实际环境修改。

也可以手动启动：

```powershell
$env:WORKBENCH_PYTHON = 'C:\Path\To\python.exe'
$env:PYTHONPATH = 'C:\Path\To\site-packages'

cd .\desktop
npm start
```

## 桌面端发行

桌面发行版只包含界面、内嵌浏览器和本地代理层，不包含 Python 后端源码、`.env`、数据库凭据或 FFmpeg。

发行前在 `desktop/app-config.json` 中设置线上后端：

```json
{
  "backendUrl": "https://workbench-api.example.com"
}
```

也可以通过环境变量 `WORKBENCH_BACKEND_URL` 提供地址。随后执行：

```powershell
cd .\desktop
npm run package:win
```

构建脚本会先检查发行配置，再构建前端并生成 NSIS 安装程序。更多说明见 [desktop/DISTRIBUTION.md](desktop/DISTRIBUTION.md)。

## 常用配置

| 变量 | 说明 | 必填 |
| --- | --- | --- |
| `DATABASE_URL` | MySQL 连接字符串 | 是 |
| `JWT_SECRET` | JWT 签名密钥 | 是 |
| `JWT_EXPIRATION_HOURS` | 登录令牌有效时间 | 否，默认 `24` |
| `AI_API_KEY` | 服务端默认模型密钥 | 否 |
| `AI_BASE_URL` | OpenAI 兼容接口地址 | 否 |
| `AI_MODEL` | 默认模型名称 | 否 |
| `BAIDU_API_KEY` | 百度搜索密钥 | 否 |
| `EMBEDDING_PROVIDER` | `local` 或 `openai` | 否 |
| `EMBEDDING_MODEL` | 嵌入模型名称 | 否 |
| `SMTP_HOST` | 邮箱验证码 SMTP 地址 | 否 |
| `CORS_ORIGINS` | 允许访问 API 的前端来源 | 否 |
| `WORKBENCH_BACKEND_URL` | 桌面发行版后端地址 | 打包时必填 |

完整示例见 [python-backend/.env.example](python-backend/.env.example)。

## 测试与构建

### 后端测试

```powershell
cd .\python-backend
..\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests -q
```

### 桌面端测试

```powershell
cd .\desktop
npm test
node --check main.mjs
```

### 前端生产构建

```powershell
cd .\astro-blog
$env:ASTRO_TELEMETRY_DISABLED = '1'
$env:DO_NOT_TRACK = '1'
npm run build
```

## 数据与本地文件

- 上传文件：`python-backend/uploads/`
- ChromaDB 数据：`python-backend/chroma_db/`
- 用户密钥本地加密密钥：`python-backend/.workbench-data/`
- 桌面发行产物：`desktop/release/`

`.env`、本地加密密钥、数据库文件、上传文件和构建产物不应提交到 Git。迁移或备份时请单独保存 `.workbench-data/`，否则已保存的加密 API Key 将无法解密。

## 相关仓库

- 工作台：`LeoterStomes/Blog-s-workbench`
- 个人博客：`LeoterStomes/Ray-s-Agent-blog`

## 开发约定

- 保持 Agent 的只读、计划、执行模式边界
- 普通用户不得修改全局 Skill 或 MCP 配置
- Agent 新建能力必须先进入待确认状态
- 敏感信息不能写入仓库、日志或桌面发行包
- 修改后运行对应模块测试与生产构建
