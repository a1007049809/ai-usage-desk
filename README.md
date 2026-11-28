# AI 用量监视器

Windows 桌面角落的 MagSafe 风格悬浮环，自动读取本机已登录客户端的 AI 用量。

| 客户端 | 读取方式 |
|---|---|
| **Cursor** | 本机 `state.vscdb` 登录态 → 周期用量 |
| **Grok Bot** | `%APPDATA%\Grok Bot\sand-secrets.json` → 周用量池 |
| **Antigravity** | Language Server `RetrieveUserQuotaSummary` → 限额（需保持打开） |

不在本工具内二次登录；不上传凭据；刷新得到的 token 只留在内存。

## 默认设置

- 置顶：**开**
- 颜色：**靛蓝**
- 跟随前台：**开**

首次运行会在程序目录生成 `config.json`（已加入 `.gitignore`，不会进仓库）。

## 使用

### 运行源码

```bat
安装依赖.bat
启动AI用量.bat
```

需要本机已安装 Python 3.10+。

### 打包 exe

```bat
build_exe.bat
```

输出：`dist\AI用量监视器.exe`

请确认本机已登录 Cursor / Grok Bot；查看 Antigravity 时保持客户端打开。

## 操作

- **左键点击**：轮换 Cursor → Grok Bot → Antigravity
- **拖动**：移动位置（松手后写入本地配置）
- **右键菜单**：刷新 / 切换客户端（可点选本机已保存账户）/ 颜色 / 跟随前台 / 置顶 / 关闭
- **跟随前台**：切到对应客户端窗口时，小窗自动显示那一家
- 悬浮窗标题只显示客户端名；账户细节仅在「切换客户端」菜单里选择

## 说明

- 用量接口多为客户端内部接口，厂商改动后可能需要适配。
- 仓库不包含你的 `config.json`、账号或本地凭据。
