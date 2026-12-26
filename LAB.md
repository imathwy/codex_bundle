# Codex Bundle 课题组管理台

## 管理员启动

在有 `profiles/` 的 bundle 根目录用原管理员身份运行，要求 Python 3.10+。管理台不用安装 Node.js、数据库服务或 Python 第三方包。

```bash
./bin/codex-lab
```

打开 [本机管理台](http://127.0.0.1:8790/)，首次运行自动生成管理密钥，保存在本机 `.work/lab/admin.key`。在另一个终端查看，勿转发给学生。

```bash
cat .work/lab/admin.key
```

服务运行在东京服务器时，在自己电脑上用 SSH 转发管理端口。把 tokyo 换成你的主机别名。

```bash
ssh -N -L 8790:127.0.0.1:8790 tokyo
```

访问地址仍用 127.0.0.1，端口保持一致。不要公开 8790。停机后可移走旧的 admin.key，重启生成新密钥。SQLite 数据库和操作记录在 `.work/lab/admin.sqlite3`，请按个人信息保护，随私有数据独立备份，不要随代码发布。

## 下发

1. 页面自动列出默认 profiles 目录内已初始化的账号。新建时输入不含邮箱的代号，例如 research-01，后台调用原仓库 init。管理员在服务器终端按页面生成的命令登录后刷新。页面仅检查持久登录文件是否存在且非空，不能验证实际订阅或会话有效性。
2. 点“绑定”，填写姓名、唯一学号或工号，选择启动方式。确认该学生是对应账号的唯一授权使用人。
3. 点“一键下发”。默认由管理员下载 ZIP 再私发，记录“领取”表示下载请求已被受理，不能证明学生已经收到或登录。启用外部站点后，复制一次性链接私发，30 分钟有效，仅第一个成功的请求可以领取。重发使前一链接失效。任何获得链接的人都能领取，学号绑定本身不验证接收人身份。
4. 学生解压后按包内说明使用。Windows 运行 LabCodex.cmd，macOS 运行 bash LabCodex.command，WSL 运行 bash LabCodex.sh。包内不含密码、登录文件、SSH 私钥和学生姓名学号。包只启动 CLI，桌面版需单独登录。

### 本机预配置

学生所在系统需要有官方 Codex CLI 和独立的个人配置。启动器使用用户主目录下的 `.lab-codex/research-01`。Windows 和 WSL 各自配置。未部署时由该账号的授权使用者在对应环境完成官方首次登录。以下命令只为当前终端设置配置目录，关闭终端后恢复。

macOS 或 WSL

```bash
CODEX_HOME="$HOME/.lab-codex/research-01" codex login
```

Windows PowerShell

```powershell
$env:CODEX_HOME = "$HOME\.lab-codex\research-01"
codex login
```

本机可控的学生能查看本机配置和账号信息。启动包不会把东京服务器的登录态复制到其他设备。若要求服务器保留登录状态，请使用独立远程环境。

### 独立 SSH 环境

学生的 SSH 客户端应已能访问本人专用、隔离的主机或系统用户，主机别名需与绑定时一致。该用户的 ~/codex_bundle 中应仅有本人的独立 profile 和独立的 shared 目录。学生启动后运行的远程命令为 `~/codex_bundle/bin/codex-profile run research-01`。项目在远程主机。管理台不创建 SSH 身份或校验远程环境。不要让学生通过 SSH 登录管理员账号或有权读取其他学生 bundle 的环境。

### 可选的外部领取服务

```bash
./bin/codex-lab --public-url https://download.example.org
```

换成实际 HTTPS 域名，反向代理到 127.0.0.1:8791。该监听器拒绝管理 API。仅允许 /receive、/lab.js、/lab.css、/icons.svg 和 /api/redeem，对公网入口设置请求体限制、超时、限速，用机构认证保护入口。不要记录请求体。领取码位于链接片段，通过 POST 兑换。只打开预览不会消耗领取码。

### 设备管理与离组

可用 `--hook /absolute/path/to/provision` 接入已有设备管理程序。它以服务身份运行，工作目录继承服务进程，仅传 PATH，标准输入为单个 JSON 对象。示例

```json
{"action":"issue","profile":"research-01","student":"S001","alias":""}
```

程序按本机构已核验的学号映射部署或回收对应的受管设备权限。下发和重发用 issue，撤回用 revoke。程序需在 10 秒内确认成功并返回 0，否则后台不提交状态变化。外部操作无法随数据库回滚，程序应幂等并可核对。每次重启保留相同的 hook 配置。此仓库未附带机构设备管理系统。

单独点击“撤回”只使未领取的链接失效，已下载的文件不会自行消失。离组时核对设备管理记录，收回 SSH、公钥及组织成员权限，退出对应的官方账号会话，核实旧设备无法继续使用后再解绑。解绑保留操作记录，不删除 profile 或历史。
