# api-demo 项目架构与运行说明书

## 当前版本 · Vue 与 PostgreSQL 快速启动

下文旧版教程演示基础 API。运行带记忆功能的页面时，请使用本仓库内的 `front-demo`。需要 Docker Desktop、Python 3.12 和 Node.js 24 或更新版本。在 api-demo 根目录打开 PowerShell。

1. 首次在新电脑运行时，创建虚拟环境并安装依赖。已有环境只需更新依赖。

   ```powershell
   if (!(Test-Path .venv)) { py -3.12 -m venv .venv }
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest httpx
   ```

2. 当前开发机已创建本地 .env。仅在新机器、没有旧数据卷时生成凭据。不要提交 .env，已有数据卷应保留配套密码。

   ```powershell
   .\.venv\Scripts\python.exe -c "import secrets; p=secrets.token_hex(24); open('.env','x').write(f'POSTGRES_PASSWORD={p}\nDATABASE_URL=postgresql://calculator:{p}@127.0.0.1:55432/calculator\n')"
   ```

3. 启动数据库，首次部署时创建管理员，再启动后端和前端。密码由终端提示输入两次，长度 12–256 个字符。已有账号时跳过 create 命令。

   ```powershell
   docker compose up -d --wait db
   .\.venv\Scripts\python.exe auth.py create admin --admin
   .\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000
   ```

   ```powershell
   Set-Location front-demo
   npm.cmd ci
   npm.cmd run dev
   ```

4. 打开 http://127.0.0.1:5173 登录。所有账号共享聊天记录、图片、头像和收藏夹。普通成员可以聊天和管理收藏夹。只有管理员可以清除会话和修改共享头像。计算器记录仍按浏览器 Cookie 保存，同一浏览器切换账号后可读到上次计算。

5. 管理员登录后，在聊天页左侧点击「用户管理」，手机端先打开会话菜单。当前窗口会进入 /users 页面，点击「返回聊天」即可回到首页。支持搜索、新建用户、重置密码、调整角色和删除账号。密码为 12–256 个字符。网页禁止删除自己或调整自己的角色。修改角色后目标账号需重新登录。首个管理员可由启动配置自动创建，也可使用服务器命令创建，无默认密码或公开注册入口。重置密码和移除账号会立即撤销该账号全部会话，保留共享内容。

   ```powershell
   .\.venv\Scripts\python.exe auth.py create alice
   .\.venv\Scripts\python.exe auth.py reset alice
   .\.venv\Scripts\python.exe auth.py remove alice
   ```

6. Docker 部署可在运行中的应用容器执行 `docker exec -it 容器名 python auth.py create admin --admin`。应用和账号管理命令必须连接同一 PostgreSQL 数据库，首次使用自动建表。宿主机更改 POSTGRES_HOST_PORT 后同步调整 DATABASE_URL。容器连接 Compose 数据库时使用 db:5432。公网部署请启用 HTTPS 并设置 COOKIE_SECURE=1，本地 HTTP 开发不设置此项。

### 云端首次启动自动创建管理员

在应用服务的运行时环境中设置以下变量。Docker 可使用 --env-file 传入受保护的配置文件。不要把密码写入源码、镜像或仓库。

| 变量 | 设置 |
| --- | --- |
| DATABASE_URL | 应用连接的远程 PostgreSQL 地址，首次启动需有建表权限 |
| INITIAL_ADMIN_USERNAME | 首个管理员用户名，例如 admin，长度 1–64，不能包含空白 |
| INITIAL_ADMIN_PASSWORD | 在平台的密钥设置中填写独立的随机密码，长度 12–256 |
| COOKIE_SECURE | HTTPS 部署设为 1 |

启动后用上述账号登录，确认能进入用户管理。随后从部署配置中删除两个 INITIAL_ADMIN 变量并重新部署，账号保留在数据库中。

- 两个变量都未设置时跳过初始化，仍可用 auth.py 手动创建账号。
- 已有任意管理员时跳过初始化，不创建第二个管理员，也不覆盖用户名、密码或角色。修改环境变量不能重置密码。
- 没有管理员且启用了初始化时，若配置不全、格式错误、数据库不可用或用户名被普通用户占用，服务会停止启动并提示原因。修正配置后重启。
- 如果保留初始化变量并删除全部管理员，下次启动会再次尝试创建。多个应用实例共用数据库时会串行检查。

### DeepSeek 调用限制

管理员在「用户管理」中点击账号旁的「设置额度」，可分别修改每分钟、每日和每月上限。空白项跟随当前角色默认值，已填写的个人设置在变更角色后仍保留。点击「恢复角色默认值」并保存即可取消全部个人设置。设置仅影响该账号的后续请求，不清零已用次数。个人设置存入 PostgreSQL 的 ai_user_limits 表。

每个账号独立计数，文字和图片共用额度。普通用户最近 60 秒、当日、当月最多分别调用 5、50、1000 次，管理员分别为 20、200、5000 次。每日和每月按日本时间零点切换。在 Render 的 Environment 或本地 .env 中按需设置以下变量。进程环境变量优先，未设置的项目分别使用默认值。

```dotenv
AI_USER_MINUTE_LIMIT=5
AI_USER_DAILY_LIMIT=50
AI_USER_MONTHLY_LIMIT=1000
AI_ADMIN_MINUTE_LIMIT=20
AI_ADMIN_DAILY_LIMIT=200
AI_ADMIN_MONTHLY_LIMIT=5000
```

值必须为 1 至 2147483647 的整数。空值、0 和其他无效值会导致启动失败，日志会指出变量名。修改后重启应用或在 Render 重新部署，已消耗的额度不会清零。

发起模型请求前计数，包括上游失败。无效输入、未配置密钥和被限流的请求不计数。超限返回 HTTP 429 和 Retry-After 秒数。计数保存在 PostgreSQL 的 ai_usage 表中，重启、重新登录或更换设备不会重置。读取聊天记录、收藏夹和计算器不消耗额度。

### 登录与测试

- `POST /api/auth/login` 接收 username 和 password，成功时写入 7 天有效的 HttpOnly Session Cookie。服务端仅保存令牌摘要，密码使用 scrypt 加盐哈希。同一来源 IP 在 5 分钟内连续失败 10 次后暂时限制登录。反向代理应正确传递客户端地址，并仅信任受控代理。
- `GET /api/auth/me` 返回用户名和角色。`POST /api/auth/logout` 注销当前会话。所有写请求包括登录和退出都需携带 `X-App-Request: 1`，保持同源部署，不要对不可信站点开放携带凭据的跨域请求。
- 匿名访问业务接口返回 401，权限不足返回 403。健康检查、静态资源、GET /hello 和 GET /add 仍公开。
- 后端运行 `.\.venv\Scripts\python.exe -m pytest -q`。设置 TEST_DATABASE_URL 指向独立测试库后，可验证真实会话过期、注销和业务数据持久化。
- 前端在 front-demo 运行 `npm.cmd test`，默认模拟 API。设置 TEST_USERNAME 和 TEST_PASSWORD 后，计算器测试通过 Vite 代理登录实际测试后端，可用 API_TARGET 指定地址。

## 旧版基础 API 教程

适用环境为 Windows PowerShell、Python 3.12 和 Docker Desktop Linux 容器。本文以 [33b16e7](https://github.com/lzqdiy/api-demo/commit/33b16e7) 为基线。

**第一次运行**请从第 2 节开始。**日常提交**看第 5 节。**判断新版本是否上线**看第 7 节。项目已验证到 GHCR 发布，Render 的服务地址和部署状态仍需在控制台核实。

## 1. 系统由哪些部分组成

一次请求经过 Uvicorn 进入 FastAPI。以 `GET /add?a=10&b=20` 为例，FastAPI 先把查询参数转换为整数，再调用 `add(10, 20)`，最后将结果转换为 JSON。参数不合法时直接返回 HTTP 422。当前服务无数据库，也没有用户登录或访问控制。

```mermaid
flowchart TD
    A["需求与验收样例"] --> B["开发者或 AI 修改 main.py 和 test_main.py"]
    B --> C{"本地 pytest"}
    C -->|失败，定位原因| B
    C -->|通过| D["Docker 构建与容器测试"]
    D -->|失败| B
    D -->|通过| E["Git 提交并推送"]
    E --> F["GitHub Actions · verify"]
    F -->|失败，停止发布| B
    F -->|main 推送且通过| G["publish · 发布已测试镜像到 GHCR"]
    G --> H["main 的 CI 检查通过"]
    H -.->|需先关联仓库并启用自动部署| I["Render 从该提交重新构建"]
    I --> J["公网 HTTPS → Uvicorn 8000 → FastAPI"]
    J --> K["核对提交号与接口响应"]
```

实线描述操作顺序，虚线表示需要另行配置的 Render 集成。编码、修复、发起推送和公网验收目前需要人工或 AI 助手参与。仓库没有常驻的 AI 修复任务。直接执行 Git 命令可以跳过本地构建，云端仍会独立检查。

| 位置 | 职责 | 如何确认 |
|---|---|---|
| [main.py](main.py) | 路由、参数类型和业务逻辑 | 浏览器打开 `/docs` |
| [test_main.py](test_main.py) | 在 Python 进程内调用接口 | pytest 显示通过数 |
| [requirements.txt](requirements.txt) 和 [Dockerfile](Dockerfile) | 运行依赖、镜像构建、测试和启动 | 构建退出码为 0 |
| [build-docker.ps1](build-docker.ps1) | 本地测试、准备 Linux 依赖、构建镜像 | 输出镜像 ID |
| [deploy.ps1](deploy.ps1) | 在本机运行 Uvicorn 并保存可恢复的源码 | 查看 `deploy/deploy.log` |
| [publish.ps1](publish.ps1) | 构建、按文件清单提交、可选推送 | `git status -sb` |
| [ci.yml](.github/workflows/ci.yml) | 云端验证和 GHCR 发布 | [Actions 运行记录](https://github.com/lzqdiy/api-demo/actions) |
| Render | 托管公网服务，独立维护部署设置 | Events、Logs、Live 版本及公网响应 |

## 2. 从空白电脑建立开发环境

安装 Git、Python 3.12、Docker Desktop，启动 Docker Desktop 并选择 Linux 容器。以下命令均在 PowerShell 中执行。先检查工具，再选择一种项目来源。

```powershell
git --version
py -3.12 --version
docker info --format '{{.OSType}}'
```

最后一行应输出 `linux`。若没有 `py` 命令，确认 `python --version` 是 3.12 后，可以用 `python` 替代 `py -3.12`。

**已有本地项目**只需进入目录，避免重复克隆。

```powershell
Set-Location D:\project\AI-Demo\api-demo
git status -sb
```

**新电脑**在希望存放项目的父目录执行以下命令。克隆会带回源码、部署脚本和工作流，并配置名为 `origin` 的远端。

```powershell
git clone https://github.com/lzqdiy/api-demo.git
Set-Location api-demo
```

**从空目录练习**可以另建 `api-demo-lab`，执行 `git init -b main`，然后按第 3 节编写文件。要复现完整流程，请从基线仓库复制 Dockerfile、两个忽略文件、三个 PowerShell 脚本和 `.github/workflows/ci.yml`，并补齐测试。使用自己的空 GitHub 仓库时，执行 `git remote add origin https://github.com/用户名/仓库名.git`，同时把工作流中的 `IMAGE` 改为自己的小写 GHCR 路径。原项目已经有远端，无需再次添加。

从空目录练习时，先将以下两行写入 `requirements.txt`。pytest 和 httpx 仅供测试使用。

```text
fastapi==0.168.1
uvicorn==0.57.0
```

**准备 Python 环境**。仅首次创建虚拟环境，后续进入新终端只需重新设置 `$python`。已有项目可直接使用现有的 `.venv`。

```powershell
if (!(Test-Path .\.venv\Scripts\python.exe)) { py -3.12 -m venv .venv }
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt pytest==9.2.0 httpx==0.29.0
```

## 3. 从需求写到第一个通过的测试

先约定一个能判断对错的例子。需求为“接收两个整数并返回和”，验收条件为 10 加 20 得 30、负数可参与运算、参数非法或缺失返回 422。使用 AI 编码时，也应把这些例子一起交给助手。

下面是空目录练习用的最小版本。已有项目请保留完整文件，避免覆盖另外两个接口。

**第一步**，在 `main.py` 创建应用和路由。

```python
from fastapi import FastAPI

app = FastAPI()

@app.get("/add")
def add(a: int, b: int):
    return {"result": a + b}
```

**第二步**，在 `test_main.py` 写出成功和失败两种请求。

```python
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

def test_add():
    response = client.get("/add", params={"a": 10, "b": 20})
    assert response.status_code == 200
    assert response.json() == {"result": 30}

def test_invalid_number():
    assert client.get("/add?a=x&b=20").status_code == 422
```

**第三步**，运行测试。测试失败时先看第一个失败用例，核对需求、输入、期望值和实际值，修复后重跑。不要仅为消除失败而放宽断言。

```powershell
& .\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

最小示例应通过 2 项。完整项目有 14 项，涵盖问候、健康检查、7 组有效加法、4 组无效参数和 1 组缺参。继续部署前应补齐 [完整源码](main.py) 和 [完整测试](test_main.py)，否则后面的健康检查会失败。

**第四步**，启动开发服务器，在第二个终端验证真实 HTTP 请求。用 Ctrl+C 停止开发服务器。

```powershell
& .\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

| 浏览器或客户端请求 | HTTP | 预期结果 |
|---|---|---|
| [交互文档](http://127.0.0.1:8000/docs) | 200 | 可展开接口并执行请求 |
| [问候](http://127.0.0.1:8000/hello) | 200 | `{"message":"Hello World"}` |
| [健康检查](http://127.0.0.1:8000/health) | 200 | `{"status":"I amOK"}` |
| [加法](http://127.0.0.1:8000/add?a=10&b=20) | 200 | `{"result":30}` |
| [非法参数](http://127.0.0.1:8000/add?a=x&b=20) | 422 | 返回参数校验错误 |

当前 `I amOK` 的空格和大小写会影响测试。修改响应格式前，请一起审查 `test_main.py`、`deploy.ps1` 和 `.github/workflows/ci.yml` 中的判断。

## 4. 本地部署和 Docker 构建

| 使用方式 | 访问端口 | 生命周期 |
|---|---|---|
| 开发服务器 | 8000 | 随终端运行，保存代码后重载 |
| 本地部署脚本 | 8001 | 后台 Uvicorn，脚本记录 PID |
| Docker 示例 | 8002 → 容器 8000 | 启动和停止由 Docker 控制 |
| Render | 公网 HTTPS → 容器 8000 | 由托管平台管理 |

### 4.1 构建并验收容器

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build-docker.ps1
if ($LASTEXITCODE) { throw 'Build failed' }
docker image inspect api-demo:local --format '{{.Id}}'
docker ps -a
```

存在虚拟环境时，脚本先运行 pytest，再将 Linux x86-64、Python 3.12 的依赖包下载到 `.wheels`，让容器离线安装。首次下载仍需要网络。没有虚拟环境时，构建会在容器内联网安装并运行测试。

Dockerfile 分三阶段。**base** 安装运行依赖，**test** 加入测试工具并执行 pytest，**runtime** 从测试阶段复制通过验证的源码，以非 root 用户启动 Uvicorn。Docker 的健康检查访问容器内的 `/health`，不会逐字段比较 JSON。

若 8002 空闲且不存在同名容器，可以首次启动常驻实例。

```powershell
docker run -d --name api-demo --restart unless-stopped -p 127.0.0.1:8002:8000 api-demo:local
```

若已有实例，重新构建不会自动替换它。可另起临时容器验证新镜像，避免误测旧版本。在另一终端访问 18002，测试完用 Ctrl+C 停止。

```powershell
docker run --rm -p 127.0.0.1:18002:8000 api-demo:local
```

### 4.2 可选的本地 Uvicorn 部署

运行前先保存未提交改动。脚本成功时保存 `deploy/known_good/main.py`，新实例验收失败时可能**用旧快照覆盖工作区 main.py**。快照不包含依赖、配置或其他源码，也不控制云端服务。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\deploy.ps1
Get-Content .\deploy\deploy.log -Tail 20
```

脚本先测试，再管理 8001 进程，核对健康响应和加法结果。回滚检查还允许旧版 `OK`。首次部署没有快照时无法恢复旧源码。

## 5. 提交代码到 GitHub

先确认当前目录、分支、远端和改动范围。首次使用 Git 时，按提示配置自己的提交姓名和邮箱。首次推送使用 Git 凭据管理器登录，凭据不要写进文件。

```powershell
git status -sb
git remote -v
git diff
git diff --cached
```

### 方式 A · 日常修改已有业务文件

当没有已暂存的文件，且改动都属于脚本清单时，在项目根目录执行以下命令。提交说明应替换成此次修改的实际内容。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\publish.ps1 -Message "Update add validation tests" -Push
```

脚本检查当前分支和远端，比较构建前后的文件内容，构建通过后提交并推送到同名分支。省略 `-Push` 只在本地提交。即使没有新变更，带 `-Push` 仍会推送已有提交。

**范围限制**：脚本只处理 `.gitignore`、`.dockerignore`、`Dockerfile`、`requirements.txt`、`main.py`、`test_main.py`、`deploy.ps1`、`build-docker.ps1` 和 `publish.ps1`。README、工作流和新增模块需要手动提交。若已经暂存文件，脚本会退出。

### 方式 B · 首次提交或跨文件修改

先完成第 4 节的构建。下例适用于同时修改健康接口和验收逻辑的情况。按本次实际改动调整清单，首次建仓还要加入 Dockerfile、依赖文件、忽略文件和脚本。

```powershell
git add -- main.py test_main.py deploy.ps1 .github/workflows/ci.yml
git diff --cached --check
git diff --cached
```

确认差异符合预期后，再执行提交和推送。只有准备发布到主分支时才在 `main` 上执行。团队协作可先推送功能分支，再发起合并到 `main` 的 Pull Request。

```powershell
git commit -m "Update health response and deployment checks"
git push -u origin HEAD
git status -sb
git log -1 --oneline
```

记录最后一条命令输出的短提交号。例如 `33b16e7`，它能把本地修改、Actions 运行、镜像和 Render 部署对应起来。若新增 Python 模块，别忘了同步修改 `.dockerignore` 允许的文件，以及 Dockerfile 的测试和运行阶段复制清单。

## 6. GitHub Actions 怎样验证并发布镜像

仓库工作流位于 [CI 配置](.github/workflows/ci.yml)。新仓库需允许 Actions 运行，且发布任务能写入目标 GHCR 包。可参考[已成功的运行记录](https://github.com/lzqdiy/api-demo/actions/runs/49758624100)。

| 触发事件 | verify 验证 | publish 发布 |
|---|---|---|
| 推送到 main，包括合并 PR | 执行 | 验证通过后执行 |
| 针对 main 的 Pull Request | 执行 | 跳过 |
| Actions 页面手动运行 | 执行 | 跳过 |
| 普通功能分支推送且没有关联 PR | 不触发 | 不触发 |

1. **verify** 在 Ubuntu 24.04 上检出源码，构建 `api-demo:ci`。Dockerfile 中的 pytest 失败会阻止生成运行镜像。
2. 工作流启动临时容器，等待服务就绪，对 `/health`、`/hello` 和 `/add?a=10&b=20` 同时核对 HTTP 200 和 JSON 内容。失败时打印容器日志，最后移除容器。
3. 仅当主分支推送通过验证，才将通过测试的镜像导出成 `tested-image` 构件，保留一天。这个期限只适用于 Actions 中转文件。
4. **publish** 下载并载入该镜像，使用 GitHub 提供的临时令牌登录 GHCR。只有此任务获得 `packages: write` 权限。
5. 每次发布写入 `ghcr.io/lzqdiy/api-demo:sha-完整提交号`。只有该提交仍位于远端 main 顶端，才更新 `latest`。排查历史问题优先使用提交标签或镜像摘要。

在对应提交已经发布且拥有镜像读取权限时，可用下面的命令核对远端镜像。若当前 HEAD 尚未发布，应将变量换成已发布的完整提交号。

```powershell
$sha = git rev-parse HEAD
docker buildx imagetools inspect "ghcr.io/lzqdiy/api-demo:sha-$sha"
```

## 7. 配置 Render 并确认公网版本

**先查现有服务**。打开 [Render 控制台](https://dashboard.render.com/)，若已有服务，直接核对 Settings 和 Events，避免重复创建。若还没有，按下面的步骤完成一次性配置。当前仓库没有调用 Render 部署 API 的任务。

1. 选择 **New → Web Service → Git Provider**，关联 GitHub，并授权访问 `lzqdiy/api-demo`。使用 Git 仓库作为来源，才能按以下方式跟踪提交。[创建 Web Service](https://render.com/docs/web-services)
2. 对照下表填写配置，确认套餐和公网访问范围后再创建服务。示例应用没有鉴权，公开后任何人都能访问接口与文档。
3. 查看 Events 和 Logs，等待目标提交进入 **Live**。后续推送由 Git 集成监听，无需在本机持续运行 Docker Desktop。[自动部署规则](https://render.com/docs/deploys)

| 设置 | 建议值 |
|---|---|
| 服务名、区域、套餐 | 示例 `lzqdiy-api-demo`、Singapore、Free（以账户可用选项为准） |
| Branch、Runtime | `main`、Docker |
| Root Directory、Dockerfile Path | 根目录留空，路径填 `./Dockerfile` |
| Docker Command | 留空，使用镜像自身启动命令 |
| 环境变量 | `PORT=8000`，与 Dockerfile 的固定监听端口一致。仅修改变量不会改变 Uvicorn 的启动参数 |
| Health Check Path | `/health` |
| Auto-Deploy | **After CI Checks Pass** |

**两次构建的区别**：GitHub Actions 把通过测试的镜像推到 GHCR。上述 Render 配置取相同提交的源码重新构建，未直接拉取 GHCR 的 `latest`。两者可对应相同源码，但镜像摘要可能不同。发布镜像成功只能证明镜像仓库已更新。

### 公网验收

复制 Render 实际分配的 HTTPS 地址，去掉末尾斜杠。下面这段 PowerShell 也可用来检查本地容器，只要输入 `http://127.0.0.1:8002` 或临时端口地址。

```powershell
$base = (Read-Host 'Base URL').TrimEnd('/')
$health = Invoke-RestMethod "$base/health" -ErrorAction Stop
$hello = Invoke-RestMethod "$base/hello" -ErrorAction Stop
$sum = Invoke-RestMethod "$base/add?a=10&b=20" -ErrorAction Stop
if ($health.status -cne 'I amOK' -or $hello.message -cne 'Hello World' -or $sum.result -ne 30) {
    throw 'Unexpected API response'
}
Write-Host 'PASS /health /hello /add'
```

Render 的[健康检查](https://render.com/docs/health-checks)接受成功或重定向状态码，不会验证本项目的 JSON 字段。**完成上线的判据**是 Actions 对应提交成功、Render 的 Live 提交号一致、实际公网地址通过上面三个接口检查。仓库目前没有自动执行最后这项公网验收。

## 8. 故障定位和恢复

| 现象 | 优先检查 | 恢复办法 |
|---|---|---|
| pytest 失败 | 失败请求、参数与响应差异 | 核对接口约定，修复后重新运行 |
| 找不到 dockerDesktopLinuxEngine | Docker Desktop、WSL 2、`docker info` | 等 Linux 引擎就绪再构建 |
| 容器安装依赖时报证书错误 | 虚拟环境是否存在、主机 pip 是否能验证证书 | 使用构建脚本下载依赖，检查受信任证书，保留 TLS 校验 |
| 8002 返回旧值 | `docker ps`、`docker logs api-demo` | 在 18002 验证新镜像，再安排替换旧容器 |
| Git 报 dubious ownership | 项目及 .git 的实际所有者 | 确认来源后使用正确账户或在本人目录重新克隆，先备份未提交改动 |
| 推送成功但没有新镜像 | 事件类型、分支、verify 和 publish 日志 | 检查是否推送至 main，以及 GHCR 写入权限 |
| 镜像发布成功但公网未更新 | Render 关联仓库、分支、CI 设置、Events 和构建日志 | 对照提交号，检查 8000 监听和健康路径 |
| 公网版本有问题 | 最近变更和上个正常版本 | 对有问题的普通提交执行 Git 回退并重新发布，完成公网复验 |

**回退示例**。先确认工作区干净、当前分支正确并核对目标提交。下面的操作会创建新的反向提交。合并提交需要另行确认主线，不能直接套用。

```powershell
git status -sb
git log -5 --oneline
$bad = Read-Host 'Commit to revert'
git show --stat $bad
```

确认后执行 `git revert $bad`。若发生冲突先停止发布，处理冲突或用 `git revert --abort` 取消。成功后重新测试、构建、推送，按第 7 节验收。当前仅本地 Uvicorn 脚本有源码快照恢复逻辑，项目没有配置公网业务验收失败后的自动回滚。

## 9. 每次发布的核对清单

- [ ] 明确输入、输出、失败条件，更新相关测试。
- [ ] pytest 通过，容器内接口结果符合预期。
- [ ] 核对 Git 差异和分支，确认没有凭据、虚拟环境或日志。
- [ ] 推送并记录提交号，确认远端 Actions 的 verify 和 publish 结果。
- [ ] 核对 GHCR 提交标签；若启用 Render，再核对 Live 提交号。
- [ ] 从公网验证三个接口，记录版本、地址、验收时间和结果。
