---
name: zhihuishu-keeper
description: 在本机 Windows 上守护智慧树（zhihuishu.com，含“在线学堂” studyvideoh5）网课播放：视频被暂停时自动续播、弹出“AI助教出题”弹窗时自动作答并关闭、一节播完自动切下一节，全程不抢用户鼠标、随时可停。当用户说“挂课/刷课/智慧树自动播放/网课老暂停/自动答弹题/播完自动下一节”，或要求长时间无人值守播放 Edge 里的课程页面时使用。
---

# 智慧树网课守护

## 适用前提

- 必须在**本地 Windows 桌面**上跑（需要真实屏幕和鼠标；云主机、无桌面会话不适用）。
- 用户已用 Edge 打开智慧树课程播放页并处于登录状态，窗口标题形如
  `课程学习_智慧树 - 个人 - Microsoft Edge`。
- 系统 Python + Pillow。本机路径：`C:\Program Files\Python311\python.exe`。

## 跑起来

1. 让页面停在要看的章节，Edge 在前台。
2. 在**放日志的目录**（通常就是项目目录）里启动。启动器负责把窗口调前台，然后无窗口拉起守护：

```powershell
& "C:\Program Files\Python311\python.exe" "<skill>\scripts\start_keeper.py" --minutes 480
```

也可以直接跑主程序（会占着一个控制台，且控制台在前台时脚本不动手）：

```powershell
& "C:\Program Files\Python311\python.exe" "<skill>\scripts\zhihuishu_keeper.py" --minutes 480 --probe 8
```

3. 一分钟后看日志：

```powershell
Get-Content .\keep_playing_v2_log.txt -Tail 10
```

`接管 hwnd=…` 出现即接上。`检测到已暂停 → 点播放` / `已恢复播放` / `弹题弹窗 → … 已选第 N 个选项` /
`这一节被从头重放了 → 切下一节` 都是正常动作。

## 判断是否真的在推进

别只看有没有报错，要看进度涨没涨（两次采样间隔 20 秒）：

```powershell
& "C:\Program Files\Python311\python.exe" -c "import importlib.util,time;spec=importlib.util.spec_from_file_location('kp',r'<skill>\scripts\zhihuishu_keeper.py');kp=importlib.util.module_from_spec(spec);spec.loader.exec_module(kp);h,_=kp.find_window();p=kp.Player(h);print(p.progress());time.sleep(20);print(p.progress())"
```

两次数字不变、日志又只有 `守护中…`，按 `references/playbook.md` 的排查表逐条对。

## 停止

- `F10` 立即退出，`F9` 暂停/继续守护。
- 或在日志目录建 `stop_keep_playing.txt`。
- 兜底：按命令行杀进程

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*zhihuishu_keeper*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

## 硬约束（改代码前必读）

- **只用真实鼠标点击**：Chromium 没有可用的 render 子窗口，`PostMessage`、`WM_KEYDOWN`、`VK_MEDIA_PLAY_PAUSE` 全部无效。
- **窗口必须在前台**：被别的窗口盖住时 Chromium 会暂停视频，脚本也读不到按钮。任何“去看一眼”的操作本身都会抢焦点，观察时以日志时间戳为准。
- **坐标不能写死**：控制条会随页面滚动整体上下移动几十像素，脚本每次先找进度条轨道再推算按钮位置（`blue_y()` / `play_pt()` / `next_pt()`）。
- **一节播完平台是从头重放**，不是自动跳下一节；必须靠“进度从 ≥85% 掉回 0 且标题没变”触发“下一节”，否则会整夜循环同一节。
- **弹题不答就关不掉**（会弹“未做答的弹题不能关闭”），要按卡片实测位置点单选框，再点底部“关闭”。

## 资源

- `scripts/zhihuishu_keeper.py`：主程序，纯 Pillow + ctypes，无第三方依赖，可直接读改。
- `scripts/start_keeper.py`：启动器（把窗口调前台 + DETACHED 方式拉起守护，不抢焦点）。
- `references/playbook.md`：坐标常量、平台行为、失败模式的完整记录，改坐标或适配别的播放器前先读。
