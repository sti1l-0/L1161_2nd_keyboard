# L1161 蓝牙翻页笔 PC 配置工具 v2

无需官方手机 App，直接在电脑上读取/修改 IINE-reader (L1161/L1162) 翻页笔的
按键映射与翻页参数。协议来自官方 APK 反编译（`JoyMiManager.java`，权威），
帧格式与官方 App 完全一致（MessagePack），USB/BLE 双通道。

## 环境管理（本机：uv）

```bash
# 开发/直接运行（在 pc_tool 目录下，uv 自动按 pyproject 建 .venv）
uv run l1161_tool.py scan

# 全局安装（推荐，装完任意目录可用 l1161 命令）
uv tool install . --editable
```

依赖（bleak + hidapi）由 pyproject.toml 声明，uv 自动处理。

## 快速开始

```bash
l1161 scan                     # 1) 扫描（扫不到见下方"唤醒笔"）
l1161 mode                     # 1) 识别当前是什么模式（推荐第一步）
l1161 info                     # 2) USB 自动连接读设备信息（笔插线时）
l1161 CF:18:00:9C:99:E4 info   #    或 BLE 直连读设备信息
l1161 dump                     # 3) 备份全部配置 → JSON
l1161 keys                     # 4) 显示当前映射（物理键号 → 动作）
l1161 battery                  # 5) 读电量（走标准 BLE 0x180F/0x2A19，需 BLE 通道）
l1161 map 0 kb:c 1 kb:d        # 6) 改映射：可一次改多个键，同一节一次写完
                               #    （改前自动备份 + 改后回读验证，加 --nobackup 跳过备份）
l1161 map 1 kb:pagedown        #    单键写法
l1161 restore                  #    恢复出厂
l1161 shell                    #    交互模式
```

> **写操作前提**：`set_*` 负载必须用定长整数编码（uint8/int8/uint16/int16），
> 变长 MsgPack 整数会被设备静默丢弃。工具已内置处理，详见
> `HANDOFF.md` §1.5.1。

## 工作模式

笔有多个模式，**每个模式是一个独立的蓝牙 MAC**（切模式后旧地址立刻失效，
工具已内置遍历候选自动寻址，不用手填）。已实测识别：

| 广播名 | MAC | HID 角色 | 生效的配置节 |
|---|---|---|---|
| `IINE_keyboard` | `B6:93:64:57:2A:CA` | 键盘 + 媒体键 | `kb` / `cs` |
| `IINE_mouse` | `BF:9F:40:CC:68:8B` | 标准鼠标（相对位移） | `mouse` |
| `IINE_phone` | `22:5B:56:60:4F:FC` | 消费者控制（音量/切歌） | `cs` |
| `IINE_control` | `CF:18:00:9C:99:E4` | 触摸屏 + 手写笔 | `mt` |
| **手柄 Gamepad (DirectInput)** — 广播名 `Wireless Controller` | `43:9B:AD:D1:E5:1F` | HID 手柄，**输入报告 10 字节**，PnP `4353:9B09` | `dinput` |
| **手柄 XInput** — 广播名 `Xbox Wireless Controller` | `BD:1C:14:55:6F:48` | HID 手柄，**输入报告 16 字节**，PnP **`045E:0B13`**(微软 Xbox One) | `xinput` |
| `IINE_reader` | 未测 | 配阅星瞳的阅读器模式（非手柄） | `mt` |

`l1161 mode` 一键取证：广播名 + Appearance + **PnP ID (0x2A50)** + **Windows HID 层 usage**
+ **HID 输入报告长度** + 电量 + 结论。

> ⚠️ **两个手柄模式 `gamepad` / `xinput` 外观几乎完全相同**（都注册为 Gamepad，
> Usage `0x01/0x05`、Appearance `0x03C4` 全一样），**区分靠 PnP VID/PID**：
> Xbox 模式**冒用微软 `045E:0B13`**（这样 Windows 自动套内置 XInput 驱动、免驱），
> Gamepad 模式用杰理自有 `4353:9B09`。其次可用输入报告长度（10 vs 16 字节）。
> 官方说明书：两种手柄模式就是 `gamepad` 与 `xinput`。
> `Wireless Controller` 这个名字固件里搜不到独立副本 —— 它取的是
> `"Xbox Wireless Controller"` 字符串的 **+5 偏移**（跳过 `Xbox `），是别名引用。

> ⚠️ 字段可靠性：`Device Name` 和 **Windows HID usage 会随模式变**（可用）；
> `Appearance` 会变但**多个模式复用同一值**（keyboard/control/mouse 三个都返回 `0x03C2 Mouse`，
> 仅 phone 是 `0x0040 Generic Phone`，手柄是 `0x03C4 Gamepad`，故不能唯一定位）；
> `Model`/`product_string` 恒为 `hid_mouse`、`ret_info.mode_name` 恒为 `mt_IINE`（固件懒得改，完全无用）。
> 另外：**配置跨模式共享**（全局 VM 存储），改一处全模式生效，只是当前模式下未必用得上那一节。

## 唤醒笔（扫描不到时）

- 笔省电策略激进：不用会休眠，BLE 停止广播 → **按笔上任意键唤醒**
- 若正连着手机/阅星瞳 App：先断开（关手机蓝牙或退出 App）
- 仍广播不出来：**长按配对键 + 方向上** 强制进入配对广播
- BLE 直连用的是历史 MAC `CF:18:00:9C:99:E4`；换笔/不通用时先 `l1161 scan`

## 协议速查（v2，与官方 App 一致）

**帧**：`[0xB4][len][flags][0xCC][MessagePack map]`
- `len` = 帧总长（含 4 字节头，设备校验；HANDOFF.md 旧示例的 `B4 19` 是笔误，
  get_info 实际应为 `B4 1A 81 CC ...`）
- `flags` = bit7 首帧 | 低 7 位剩余帧数倒计数（单帧 `0x81`）
- 负载超长按 MTU-7 分片，片间 sleep 10ms

**命令**（MessagePack map，`"cmd"` 字段；get_* 响应 `ret_*`）：

```
get_info / get_kb / get_mouse / get_cs / get_mt / get_screen / ...   参数 {"key":"all"}
set_kb    {"map":[{"key":u8,"fn":u8,"kb":ext0([主键码,次键码,0])},...]}
set_cs    {"map":[{"key":u16,"cs":u16},...]}        # 手工 0xCD 大端
set_mouse {"map":[{"key":u8,"but":u8,"w":i16,"x":i16,"y":i16},...]}
set_mt    {"map":[{"key":u8,"mode":u8,"times":u8,"period":u8,
                   "sidx":i8,"sidy":i8,"x":u16,"y":u16},...]}
set_screen{"map":[{"ios_ver":u16,"ios_x":i16,"ios_y":i16,"andr_x":i16,"andr_y":i16}]}
set_restore {}
```

**传输**：
- USB vendor HID：VID 0x4353 PID 0x8009，usage_page 0xFF80 / usage 0x01，
  64 字节报告 + report_id 0，协议与 BLE 相同（**优先，更稳**）
- BLE：服务 0xAE40（0xAE41 写 WriteNoResp / 0xAE42 通知）；
  设备被系统占用时必须 `BLEDevice(地址, None, None)` 直连绕过扫描

**翻页参数**（get_screen / set_screen）：6 组 Item，每组 ios_x/ios_y/andr_x/andr_y。
把 `ios_y` 设 0（单轴滑动）可解决 iOS 翻页"歪歪扭扭"。

## 动作语法（map 命令）

```
kb:pagedown  kb:enter,shift  kb:0x4E,0xE1     # 键盘（1-2 键，含修饰键）
cs:next  cs:prev  cs:volup  cs:voldown  cs:0xB5   # 消费键/媒体键
mouse:click  mouse:right  mouse:x=12,y=-3     # 鼠标
mt:left  mt:right  mt:up  mt:down  mt:mode=...,  # 触摸滑动
```

## 文件

- `l1161_tool.py` — 主工具（协议层 + 传输层 + CLI，单文件）
- `pyproject.toml` — uv/pip 包定义（`uv tool install . --editable`）
- `_test_offline.py` — 离线单元测试（`uv run _test_offline.py`，41 项）
- `l1161_log.txt` — 全部收发字节日志（自动生成，调试用）
- `l1161_dump_*.json` — 配置备份（dump 自动生成）
- `_legacy_l1161_tool_v1.py` — v1 旧协议版（存档，勿用）
- 协议细节权威文档：`HANDOFF.md`、`../REPORT.md`
