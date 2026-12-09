# zhihuishu-keeper

智慧树（zhihuishu.com）网课守护脚本：视频被暂停自动续播、弹题自动作答并关闭、一节播完自动切下一节。
**全程只用真实鼠标点击，但只在你不碰键鼠时才动手，一有输入立刻让开、并把光标放回原处。**

Windows + Python + Pillow + ctypes，无第三方服务、无注入、不改浏览器。

## 它解决什么

- 网课页面被切到后台 / 被别的窗口盖住，视频自己暂停 → 自动点回播放
- 播放途中每 2~3 分钟弹「AI助教小智给你出题」，不答题点不了关闭 → 自动选答案再关掉
- 一节播完平台**不会**自动跳下一节，而是从头重放 → 靠"进度从 ≥85% 掉回 0 且标题没变"识别，自动点「下一节」
- 整夜无人值守 → 日志 + 诊断截图，随时可停

## 怎么判断"卡住了"

不靠画面帧差（静止 PPT 会被误判，越点越停），而是**读播放器左下角那颗按钮的图标形状**：

- 灰度和列投影出 2 段亮列 = `❚❚` = 正在播
- 1 段亮列 = `▶` = 已暂停
- 亮像素面积 < 8 = 图标没读到（控制条藏着）→ 只抖光标让它显形，绝不瞎点

坐标也不写死：每次先找进度条那条**灰色轨道**的 y，再按轨道推算播放键 / 下一节键，页面滚动、弹窗出现都不会点偏。

## 环境要求

| 项 | 要求 |
|---|---|
| 系统 | Windows 10/11，有真实桌面会话（云主机、无头环境不行） |
| Python | 3.8+（实测 3.11），`pip install pillow` |
| 浏览器 | Edge（Chrome 同样可用），窗口最大化且在前台 |
| 页面 | 已登录的智慧树课程播放页，标题形如 `课程学习_智慧树 - 个人 - Microsoft Edge` |

## 快速开始

1. Edge 打开课程页，停在要看的章节，最大化。
2. 在**放日志的目录**（一般就是工作目录）里启动：

```powershell
python scripts\start_keeper.py --minutes 480
```

`start_keeper.py` 会把课程窗口调到前台，然后用 `DETACHED_PROCESS` 拉起守护进程——不弹控制台、不抢焦点，自己立刻退出。

也可以直接跑主程序（会占一个控制台窗口，控制台在前台时它不动手）：

```powershell
python scripts\zhihuishu_keeper.py --minutes 480 --probe 8
```

3. 看日志确认接上了：

```powershell
Get-Content .\keep_playing_v2_log.txt -Tail 10
```

出现 `接管 hwnd=…` 即接管成功；`已恢复播放`、`已选第 N 个选项`、`这一节被从头重放了 → 切下一节` 都是正常动作。

## 常用参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `--minutes` | 240 | 守护总时长（分钟），到点自动退出 |
| `--probe` | 12 | 两次探测的间隔秒数 |
| `--min-idle` | 1 | 你的键鼠安静多少秒后才开始干活 |
| `--match` | `智慧树,Edge` | 窗口标题需同时包含的关键词，逗号分隔 |
| `--debug` | 关 | 打印按钮状态与进度 |

## 停止

- `F10` 立即退出，`F9` 暂停 / 继续
- 或在日志目录建 `stop_keep_playing.txt`
- 兜底杀进程：

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*zhihuishu_keeper*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

## 文件

```
zhihuishu-keeper/
├── SKILL.md                  # 给 AI Agent 用的技能说明（触发条件、流程、硬约束）
├── references/playbook.md    # 实测坐标、平台行为、失败模式与排查表
└── scripts/
    ├── zhihuishu_keeper.py   # 主程序（状态判定 + 决策 + 点击）
    └── start_keeper.py       # 启动器（调前台 + 后台拉起）
```

## 已知限制

- **窗口必须在前台**：被遮挡时 Chromium 会暂停视频，脚本也读不到按钮。任何"去看一眼"本身就抢焦点，观察请以日志时间戳为准。
- **只能真实点击**：Chromium 没有可用的 render 子窗口，`PostMessage`、`WM_KEYDOWN`、`VK_MEDIA_PLAY_PAUSE` 全部无效。
- **`PrintWindow` 抓不到视频层**：GPU 直合成导致抓到全黑且不刷新，只能用 `ImageGrab` 实时抓屏。
- **坐标为比例值**：实测基线 1920×1128 / DPI 150%，换分辨率要按 `references/playbook.md` 重新量比例。
- **弹题答案固定**：为了不间断播放，默认选第一个选项，连续出现时轮换 A→B→C→D；页面自述弹题不影响作业与考试成绩。
- 平台改版会让像素判定失效，届时按 playbook 的"适配其他播放器"重新标定。

## 合规提醒

仅供个人在已购买的课程上节省"盯着看暂停"的精力。是否允许自动播放、自动化操作，以智慧树及所在学校的用户协议与教学要求为准。
