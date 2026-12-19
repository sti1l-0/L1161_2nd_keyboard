# L1161 按键映射工具 — 交接文档 

> 目标：制作 PC 端（Windows）工具，修改 IINE-reader L1161 蓝牙翻页笔的按键映射。>   
> 状态：**蓝牙协议已 100% 破解（从官方 APK 反编译获得，已验证大部分），PC 工具骨架已就绪，剩余工作是把新协议接入工具并完善 UI。**

---

## 一、最终协议规范（已从 APK 反编译确认，权威）

来源：`base.apk` → jadx 反编译 → `top/iine/android/client/data/JoyMiManager.java`（app 的 BLE 协议层）。  
反编译源码在 `apk_src/sources/top/iine/android/client/data/`，核心文件：

- `JoyMiManager.java`（4601 行）— 协议全部在这
- `JoyMiKeyboardConfig.java` / `JoyMiMouseConfig.java` / `JoyMiMediaKeyConfig.java` / `JoyMiTouchConfig.java` / `JoyMiScreenConfig.java` — 各配置数据结构

### 1.1 传输层（BLE GATT）

| 项           | 值                                                                                        |
| ----------- | ---------------------------------------------------------------------------------------- |
| 服务          | `0000AE40-0000-1000-8000-00805F9B34FB`                                                   |
| 写特征（主机→笔）   | `0000AE41-0000-1000-8000-00805F9B34FB`（app 里叫 rxChar，write-without-response，writeType=1） |
| 通知特征（笔→主机）  | `0000AE42-0000-1000-8000-00805F9B34FB`                                                   |
| OTA 服务（不用管） | AE00/AE01/AE02                                                                           |

**笔的 MAC（本用户实测机）：`CF:18:00:9C:99:E4`**，BLE 名 `IINE_control`，已与 Windows 配对。

### 1.2 帧格式（关键！与之前固件逆向的猜测不同）

```
帧 = [0xB4][len][flags][0xCC][MessagePack 数据块...]
```

- `[0] = 0xB4` 固定魔数（**注意：不是 0xB5！** 之前实测 B5 也能得到响应是设备解析宽松，但正确值是 B4）
- `[1] = 帧总长`（含 4 字节头，uint8；**设备会校验长度，不符即丢帧**）
- `[2] = flags`：bit7=首帧标志，低 7 位=**剩余帧数**（倒计数）。单帧= `0x81`；分片时第 1 帧 `0x80|N`，之后 `N-1, N-2, ... 1`
- `[3] = 0xCC` 固定（MessagePack UINT8 前缀字节，app 硬编码）
- `[4..]` = MessagePack 编码的命令负载；超长按 MTU-7 分片（MTU-3 是单次写上限，每片再包一层 4 字节帧头），片间 sleep 10ms

分片逻辑（app 的 `sendPayloadInBackground`）：

```java
maxData = MTU - 7;
chunks = ceil(payload.length / maxData);
for (i = 0; i < chunks; i++) {
    flags = (byte)(chunks - i);
    if (i == 0) flags |= 0x80;
    frame = [0xB4, chunkLen+4, flags, 0xCC, chunk];
    write(rxChar, frame, WRITE_TYPE_DEFAULT);  // writeType=1
    sleep(10ms);
}
```

### 1.3 响应解析（app 的 `parseJoyMiFrame`）

- 笔从 AE42 通知回复，帧格式同上（`[B4][len][flags][CC][msgpack]`），同样按 flags 倒计数组包
- 组包完成后用 MessagePack 解码，**必须是一个 map**
- map 中取 `"cmd"` 字段 = 响应命令名（如 `ret_kb`、`ret_info`、`g_kt`）
- 取 `"map"` 字段 = 载荷（若无 `"map"` 字段则整个 map 就是载荷）
- 请求时 app 注册 `responseCmd`（如 `ret_info`）的回调，收到匹配 cmd 的响应即触发
- 超时 `COMMAND_TIMEOUT_MS`（可在源码里查具体值）

### 1.4 命令集（全部为 MessagePack map，"cmd" 字段 + 参数）

**读取类**（响应命令名 = `ret_*`）：

| 请求 map                                      | 响应 cmd       | 说明                                                                       |
| ------------------------------------------- | ------------ | ------------------------------------------------------------------------ |
| `{"cmd":"get_info","key":"all"}`            | `ret_info`   | 设备信息，含 `mode_name`、`version`。注意 `mode_name`（如 `mt_IINE`）**不是当前模式**，详见第五节 |
| `{"cmd":"get_kb","key":"all"}`              | `ret_kb`     | 键盘映射列表                                                                   |
| `{"cmd":"get_mouse","key":"all"}`           | `ret_mouse`  | 鼠标映射                                                                     |
| `{"cmd":"get_cs","key":"all"}`              | `ret_cs`     | 消费键(媒体键)映射                                                               |
| `{"cmd":"get_mt","key":"all"}`              | `ret_mt`     | 触摸/滑动映射                                                                  |
| `{"cmd":"get_screen","key":"all"}`          | `ret_screen` | 屏幕翻页参数                                                                   |
| （还有 get_xinput/get_dinput/get_sleep 同理，见源码） |              |                                                                          |

**写入类**（app 不等响应直接发）：

`set_kb`（`manuallyEncodeSetKeyboardPayload`）：

```msgpack
{"cmd":"set_kb", "map":[ {"key":<uint8>, "fn":<uint8>, "kb":<ext(0,3字节): [键码,第二键码,0]>}, ... ]}
```

注意 `kb` 字段是 **MessagePack extension type 0，3 字节数据 `[主键码, 次键码, 0]`**（fixext3 = `0xD4 00 <3字节>`？不对——是 `packExtensionTypeHeader((byte)0, 3)` + payload，即 `0xC7 03 00 kb0 kb1 kb2`）。`fn` 含义见 JoyMiKeyboardConfig（默认 0）。

`set_cs`（媒体键）：

```msgpack
{"cmd":"set_cs", "map":[ {"key":<uint16 BE!>, "cs":<uint16 BE!>}, ... ]}
```

注意 app 用 `MessagePack.Code.UINT16 + (key>>8) + key` 手工大端拼字节（即 `0xCD xx xx`）。

`set_mouse`：

```msgpack
{"cmd":"set_mouse", "map":[ {"key":<uint8>, "but":<uint8>, "w":<int16>, "x":<int16>, "y":<int16>}, ... ]}
```

`set_mt`（触摸翻页）：

```msgpack
{"cmd":"set_mt", "map":[ {"key":<uint8>, "mode":<uint8>, "times":<uint8>, "period":<uint8>, "sidx":<int8>, "sidy":<int8>, "x":<uint16>, "y":<uint16>}, ... ]}
```

`set_screen`：

```msgpack
{"cmd":"set_screen", "map":[ {"ios_ver":<uint16>, "ios_x":<int16>, "ios_y":<int16>, "andr_x":<int16>, "andr_y":<int16>} ]}
```

`set_restore`（恢复出厂）：

```msgpack
{"cmd":"set_restore"}
```

**JoyMi v2 命令**（另一套，`JoyMiV2Repository.java`，游戏手柄用）：`g_rkey`/`s_rkey`/`g_devinfo`/`g_bat`/`g_mode`/`s_mode`/`g_screen`/`s_screen`/`g_slp_t`/`s_slp_t`/`g_vib`/`s_vib`/`g_mt`/`s_mt`/`g_joy`/`s_joy`/`g_joycur`/`s_joycur`/`g_macro`/`s_macro`/`s_key_test`/`g_kt`。文本格式如 `g_rkey gamepad map="4"`（详见 JoyMiV2Repository.java）。**L1161 翻页笔走的是上面 set_kb/get_kb 那套（v1），不是这套。**

### 1.5 MessagePack 快速参考（工具需要的编码）

- fixstr（len<32）: `0xA0|len` + utf8 字节
- uint8: `0xCC` + 1字节；int8: `0xD0`
- uint16: `0xCD` + 2字节**大端**；int16: `0xD1` + 大端
- fixmap（<16项）: `0x80|n`；fixarray: `0x90|n`
- ext type0 len3: `0xC7 03 00` + 3字节数据（set_kb 的 kb 字段用）
- nil: `0xC0`；bool: `0xC2/0xC3`

#### ⚠️ 1.5.1 set\_* 必须「定长编码」— 实测血泪教训 (2026-09-19)

**固件是用固定偏移解析负载的，不是标准 MsgPack 解析器。** 一开始按变长规则写  
`{"key": 0}` → `A3 6B6579 00`，设备**静默丢弃（无响应、改不动）**。官方 App 源码里  
（`manuallyEncodeSet*Payload`）每个数值都是 `addPayload([Code.UINT8/UINT16/INT8/INT16, hi, lo])`  
**强制定长**写的。工具里用 `U8/U16/I8/I16` 包装即可（`_SET_SCHEMA` 已内置）。

各节 schema（**字段顺序也不能变**）：

| 命令                          | 条目字段与类型                                                                              |
| --------------------------- | ------------------------------------------------------------------------------------ |
| `set_kb`                    | key `U8`, fn `U8`, kb `ext(0,3)`                                                     |
| `set_cs`                    | key `U16`, cs `U16`                                                                  |
| `set_mouse`                 | key `U8`, but `U8`, w `I16`, x `I16`, y `I16`                                        |
| `set_mt`                    | key `U8`, mode `U8`, times `U8`, period `U8`, sidx `I8`, sidy `I8`, x `U16`, y `U16` |
| `set_screen`                | ios_ver `U16`, ios_x `I16`, ios_y `I16`, andr_x `I16`, andr_y `I16`                  |
| `set_sleep`                 | discon `U8`, con `U8`                                                                |
| `set_xinput` / `set_dinput` | key `U8`, gp `U8`, times `U16`                                                       |

#### 1.5.2 kb ext 第 3 字节是固件内部字段

`get_kb` 返回的 ext 数据形如 `04 00 01`（a）、`05 00 10`（b）、`52 00 11`（up）——  
第 3 字节**非零**。App 写进去时恒定写 `0`，写入后设备回读仍返回自己原来的值，  
说明它由固件维护，**主机写什么都会被覆盖，不要试图保留/推导它**。  
键码只取 `data[0]`（主键）、`data[1]`（次键/修饰键）。

例：`{"cmd":"get_info","key":"all"}` 编码 =

```
82 A3 636D64 A8 6765745F696E666F A3 6B6579 A3 616C6C
```

完整帧（单帧）=

```
B4 19 81 CC 82 A3 636D64 A8 6765745F696E666F A3 6B6579 A3 616C6C
```

### 1.6.1 六种 HID 模式 + 对照（2026-09-19 补齐）

固件内含模式名表（`app.bin`，位于 IMIE 字符串池 `@0x211c6` 起，顺序固定）：

`IINE_reader` / `Xbox Wireless Controller` / `IINE_keyboard` / `IINE_mouse` / `IINE_phone` / `IINE_control`

| 蓝牙名                          | MAC (实测)            | 推断 HID 角色                                                 | 依据                                                                                                             |
| ---------------------------- | ------------------- | --------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| IINE_keyboard                | `B6:93:64:57:2A:CA` | **键盘** (Usage Page 0x07)                                  | 用户实按确认输出 c/d 字符 ✅                                                                                              |
| **IINE_phone**               | `22:5B:56:60:4F:FC` | **消费者控制：媒体/电话键** (Page 0x0C / Usage 0x01)                 | ✅ 实测，见下                                                                                                        |
| IINE_control                 | `CF:18:00:9C:99:E4` | **数字化仪：触摸屏 + 手写笔** (Page 0x0D)                            | ✅ Windows 枚举出「符合 HID 标准的触摸屏」+「符合 HID 标准的手写笔」，实例 ID `HID\{00001812...}_DEV_VID&024353_PID&9B09_REV&011B_CF180…` |
| IINE_mouse                   | `BF:9F:40:CC:68:8B` | **标准 BLE 鼠标** (Page 0x01 / Usage 0x02)                    | ✅ 三重证据齐全，见下                                                                                                    |
| **Wireless Controller**      | `43:9B:AD:D1:E5:1F` | **手柄 Gamepad (DirectInput)** — 输入报告 10 字节，PnP `4353:9B09` | ✅ 实测，见 §1.6.2                                                                                                  |
| **Xbox Wireless Controller** | `BD:1C:14:55:6F:48` | **手柄 XInput** — 输入报告 16 字节，PnP `045E:0B13`(微软)，XInput 槽 0 | ✅ 实测，见 §1.6.2b                                                                                                 |
| IINE_reader                  | 未测                  | 配阅星瞳的阅读器模式（新固件加入，非手柄模式）                                   | mt 节 mode=3 滑动                                                                                                 |

**IINE_phone 的判定依据（2026-09-19 实测）**：

1. **Windows HID 层** —— `hid.enumerate()` 里 `225b56604ffc` 只有**一个**节点：     
   `usage_page=0x0C Consumer` + `usage=0x01 Consumer Control`，`vendor='zhuhai_jieli'`。     
   没有 0x07 键盘节点也没有 0x01 鼠标节点 → 它在这个模式下既不是键盘也不是鼠标。
2. **广播名 / Appearance 自洽** —— `Device Name='IINE_phone'`、     
   `Appearance=0x0040 Generic Phone`（**这次跟着变了**，详见下方规则 3 的订正）。
3. **固件描述符** —— `app.bin @0x22691` ReportID 5 = Consumer Control 集合     
   （Usage Page 0x0C / Usage 0x01，LogicalMax 0x50E 覆盖全部 0x00-0x28C 消费键）。
4. **cs 节配置齐全**（7 条）：play(0xCD) / mute(0xE2) / prev(0xB6) / next(0xB5) /     
   voldown(0xEA) / volup(0xE9) —— 正好是这个模式唯一用得上的一节。

> 「phone」= **手机遥控器/媒体遥控**：这是个 7 消费键遥控器，适合刷短视频、切歌、调音量。>   
> 注意它**只能发媒体键**（不能直接解锁/Power），名字里的 phone 是"电话/便携"的语义定位。>   
> 刷抖音场景：up/down 是音量左右声道…不，实测 key16=prev / key17=next / key18=voldown />   
> key19=volup，即上下调音量、左右切歌。

**手柄模式 «Wireless Controller» 的判定依据（2026-09-19 实测）**：

1. **⚠️ 在 Windows PnP / 广播里它叫 `Wireless Controller`，不是 `Xbox Wireless Controller`**     
   —— 后者只是固件内部模式字符串表里的名字（`app.bin @0x211c6`）。     
   这导致早期版本工具按 `"IINE"` 过滤 PnP 设备**找不到它**。现已修：     
   `PEN_NAME_HINTS = ["IINE", "wireless controller", "xbox"]`（任一命中即算）。
2. **Appearance = `0x03C4 Gamepad`**（第 4 个模式有独立 Appearance 值）。
3. **Windows HID 层**：`usage_page=0x01 usage=0x05 Gamepad`，MAC 后缀 `225b…`→此处为 `439badd1e51f`。
4. **首次读到 xinput / dinput / sleep 三节** —— 它们是**只有手柄模式才用得上**的配置节：

```
[xinput] 6 项                      [dinput] 6 项
  key=0  → gp=0(?)   times=0        同左 (两节当前值完全一致)
  key=1  → gp=1(A)   times=0
  key=16 → gp=16(Left) times=0
  key=17 → gp=17(Home) times=0
  key=18 → gp=18(L3D) times=0
  key=19 → gp=19(R3D) times=0

[sleep] discon=10 con=15 (单位: 分钟, 范围 1-255, 详见 §1.6.4)
```

🔴 **`gp` 字段 = 固件硬件键位编号，≠ GamepadKey rawValue**（2026-09-19 定案）：

早期我把 APK `data/model/GamepadKey.kt` 的 rawValue 当成固件的 gp 编码，**这是错的**。  
真正权威的是 **`data/adapters/JoyMiSDKAdapter.kt`**：App 写配置时  
`gp = JoyMiSDKAdapter.convertToSdkKeyValue(目标键)`，而该类的反向函数  
`convertToSdkKeyValue`/`convertToGamepadKey(sdkKeyValue)` 就是完整映射表，  
且与同文件 `HW_KEY_{A,B,C,X,Y,Z,L1,R1,L2,R2,SELECT,START,HOME,L3,R3,CAPTURE,
UP,DOWN,LEFT,RIGHT,FN,M1..M6}_POS` 常量**逐项吻合**。

**完整 gp 编码表**（工具 `GP_KEYS`，已写入回归测试锁定）：

| gp | 0 | 1 | 2  | 3 | 4 | 5  | 6     | 7     | 8     | 9     |
| -- | - | - | -- | - | - | -- | ----- | ----- | ----- | ----- |
| 键  | A | B | C* | X | Y | Z* | L1/LB | R1/RB | L2/LT | R2/RT |

| gp | 10         | 11         | 12   | 13 | 14 | 15  | 16     | 17       | 18       | 19        |
| -- | ---------- | ---------- | ---- | -- | -- | --- | ------ | -------- | -------- | --------- |
| 键  | Minus/Back | Plus/Start | Home | L3 | R3 | CAP | **Up** | **Down** | **Left** | **Right** |

| gp | 20-21 | 22 | 23-28 |
| -- | ----- | -- | ----- |
| 键  | 保留    | Fn | M1…M6 |

\* `2(C)`/`5(Z)`：固件有位定义，但 App `convertToGamepadKey` 返回 null（UI 不提供），保留备用。

**实按验证**（Xbox 模式 `XInputGetState`，`_xinput_probe.py`）——  
`gp0→A`、`gp1→B`、`gp2→不发`、`gp3→X`、`gp4→Y`、`gp5→不发`、`gp14→R3`、  
**`gp16→DPAD_UP`、`gp17→DPAD_DOWN`、`gp18→DPAD_LEFT`、`gp19→DPAD_RIGHT`**  
—— **11 点全中、零例外**。  
（曾一度以为 `gp17→X`/`gp18→Y`，后查明那是 `gp3/gp4` 那批数据被重复测了两次，非真值。）

✅ **闭环实验（2026-09-19 最终定案）**：把 `xinput` 节改成  
`key16→gp17 / key17→gp16 / key18→gp19 / key19→gp18 / key0→gp3 / key1→gp4`，  
实按六个物理键得到 `DOWN / UP / RIGHT / LEFT / X / Y`，与官方表**逐项吻合**；  
两个独立采样窗口（120s、256s）结果完全一致。这既证明了 `map` 改手柄键真实生效，  
也反过来坐实了 `gp16..19 = UP/DOWN/LEFT/RIGHT`。实验后已还原出厂 `gp == key`。

✅ **出厂默认 `gp == key` 是正确的、精心设计的布局**：  
`key0→A`、`key1→B`、`key16→Up`、`key17→Down`、`key18→Left`、`key19→Right`，  
两个主键 + 四个方向键，完全自洽。

用法：`l1161 <MAC> map 16 xinput:up` （→ gp=16；`xinput:up,times=5` 带连发）。  
别名支持 `lb/rb/lt/rt/back/start/guide/capture`。  
字段顺序 `key U8, gp U8, times U16`，与其他节一样必须定长编码。


> ✅ **`xinput` 与 `dinput` 是两块独立的配置区**（2026-09-19 写入实验证实）：>   
> 同一份 `JoyMiGamepadConfig(key, gp, times)`，App 通过 `setGamepadConfig(list, mode)`>   
> 传不同 mode 写入不同节（`"gp"` / `"xinput"` / `"dinput"`）。>   
> 实验：只发 `set_xinput` 把 key16 的 gp 从 16 改成 14 → 回读 `xinput` key16=gp14 ✅，>   
> **而 `dinput` key16 仍是 gp16，完全没被波及** ✅。设备按所处模式选用对应那张表。>   
> **第二次独立验证**：批量改 6 个键（`16→17/17→16/18→19/19→18/0→3/1→4`）后，>   
> `xinput` 六项全变、**`dinput` 六项仍全部是出厂值 0/1/16/17/18/19**，结论加固。

### 1.6.4 sleep 节：休眠时长（2026-09-19 定案 + 事故记录）

| 项        | 值                                                                                   |
| -------- | ----------------------------------------------------------------------------------- |
| **单位**   | **分钟** —— `JoyMiOtherSettingState.autoShutDownTimeText()` 用 `R.string.text_minutes` |
| **范围**   | **1 ~ 255**（`JoyMiSleepConfig.MIN_SHUTDOWN_TIME=1 / MAX_SHUTDOWN_TIME=255`，字段是 U8）  |
| `discon` | **未连接**（蓝牙断开）后多久休眠                                                                  |
| `con`    | **已连接但无操作**多久休眠                                                                     |
| App 默认值  | `{"discon":10,"con":30}`（`AppDatabase.java` 建表默认值）                                  |
| 本设备出厂值   | `discon=10 / con=15`                                                                |

🔴 **血的教训：`0` 是陷阱，别写。**  
App 里 `NEVER_SHUTDOWN_TIME = 0`（滑块 256 才代表"永不休眠"），但**只有 3 个特定 PID  
能解锁这个选项**（`JoyMiDeviceCapabilities.neverShutdownRules`：PocketMini / RetroMini2 /  
POCKET_PRO2）。本设备 PID 不在名单内 → `supportsNeverShutdown() == false`，  
**App 永远不会写 0**。而固件侧把 0 解释成"0 分钟后休眠"= **开机立即休眠**。

2026-09-19 我用 PC 工具写了 `discon=0 con=0` 探测下限 → 设备**开机即休眠**，  
BLE 随即失联。这是本项目第一次把设备写进不可用状态。

✅ **抢救方法（重要）**：此时 **BLE 已经连不上，但 USB vendor HID 仍然可写**。

```
uv run python _rescue.py 255 255 30     # 循环尝试 USB, 连上即写回并回读验证
```

USB 通道独立于 BLE 广播/休眠状态，第一次尝试即成功写回 `255/255`，设备恢复正常。  
**以后凡是改全局性参数（尤其 sleep），先用 USB 线连着，别只靠 BLE。**

写入举例（工具目前没有 sleep 子命令，用 Python 直接调）：

```python
c.set_entries("sleep", [{"discon": 255, "con": 255}])   # 必须 U8 定长, 见 §1.5.1
```

### 1.6.2 两个手柄模式：Gamepad vs XInput（2026-09-19 订正，重要）

**早期我把 `"Wireless Controller"` 直接判定为 Xbox 模式，这是错的。** 官方说明书明确写了  
**两种手柄模式：`gamepad` 和 `xinput`**。它们的关系：

|                       | **Gamepad (DirectInput)** | **XInput**                                |
| --------------------- | ------------------------- | ----------------------------------------- |
| 蓝牙广播名                 | `Wireless Controller`     | `Xbox Wireless Controller`                |
| 固件描述符                 | `app.bin @0x22490`        | `app.bin @0x224EF`                        |
| **PnP ID (0x2A50)** ⭐ | **`4353:9B09`**（杰理自有）     | **`045E:0B13`**（微软 Xbox One 蓝牙手柄）         |
| Appearance            | `0x03C4 Gamepad`          | `0x03C4 Gamepad`（**两者相同，不能用来区分**）         |
| HID Usage (Windows)   | `0x01/0x05 Gamepad`       | `0x01/0x05 Gamepad`（**也相同**）              |
| **HID 输入报告长度**        | **10 字节**                 | **16 字节**（固件描述符 17 字节，经 XInput 驱动映射后为 16） |
| 摇杆轴                   | X/Y/Z/Rz 各 **8 位**        | X/Y 与 Rx/Ry 各 **16 位**                    |
| 扳机                    | Brake/Accelerator 各 8 位   | Z/Rz 各 **10 位**                           |
| 按键数                   | **16** (UsageMax 0x10)    | **15** (UsageMax 0x0F) + Record 位         |
| 力反馈/震动                | 无输出报告                     | 有 Output ReportID 3 (PID Set Effect)      |
| 生效配置节                 | `dinput`                  | `xinput`                                  |

> ⚠️ **⚠️ 上一版写的「VID/PID 都是 4353/9B09」是错的（2026-09-19 订正）**：>   
> Xbox 模式实测 PnP 为 **`045E:0B13` = 微软 Xbox One 蓝牙手柄**，是**冒用**微软身份，>   
> 这样 Windows 才会自动套用内置 XInput 驱动、免驱即插即用（这也解释了为什么设备>   
> 在 Xbox 模式下能被 `XInputGetCapabilities` 直接看到）。
>
> ⚠️ 两个模式在 Windows HID 层的 **Usage 与 Appearance 完全相同**，>   
> 所以**最可靠的区分点是 PnP ID 的 VID/PID**（`0x2A50`），其次是 HID 输入报告长度>   
> （10 vs 16）。工具已同时集成两者：`l1161 mode` 现在会打印 `PnP ID (0x2A50)` 一行，>   
> 判定优先级 **PnP ID > 报告长度 > 广播名**。>   
> 实现坑：`HIDP_CAPS` 中间有 `USHORT Reserved[17]`，漏掉会让 `HidP_GetCaps`>   
> 越界写 → 进程直接 `0xC0000005` 崩溃（曾踩过）。

**名字之谜 —— 为什么固件里搜不到 `"Wireless Controller"`？**

因为固件**根本没存第二份**。整个 `app.bin` 只有一处：

```
0x211D2:  'X'\0  ← "Xbox Wireless Controller" 的起始
0x211D7:  "Wireless Controller"  ← 只是前一个串 +5 的偏移所指位置
```

搜索 `\x00Wireless\ Controller\x00`（NUL 包裹的独立串）**零命中**，而  
`\x00Xbox\ Wireless\ Controller\x00` 命中一次。结论：**Gamepad 模式取的是  
`"Xbox Wireless Controller"` 的 +5 偏移**，跳过 `Xbox ` 前缀。所以用户的直觉完全正确  
——固件里确实不该有这个名字的独立副本，它是同一个字符串的别名引用。

**官方 App 也印证了这一点**（`JoyMiManager.java:124`）：

```java
JOYMI_DEVICE_NAME_KEYWORDS = listOf("IINE_", "Wireless Controller")
```

App 把 `"Wireless Controller"` 和 `"IINE_"` 并列作为本设备的正式识别关键词，  
说明这是**官方认可的广播名**，不是意外。

另外 App 的 `DeviceMode` 枚举里也同时存在两个手柄相关模式：

```
MODE_XBOX(2)   MODE_SWITCH(6)   MODE_GMACRO_GAMEPAD(132)   MODE_GMACRO_TOUCH(128)
```

伴随 `DeviceInfo.isXboxLayout` 字段 —— UI 据此画 Xbox 布局图还是另一套布局图。

> **`IINE_reader` 不是这两个手柄模式中的任何一个**：据用户提供的官方说明书，>   
> reader 模式是后续某次固件更新才加入的独立模式（配阅星瞳阅读器）。>   
> 当前实测到的 `Wireless Controller` = **Gamepad(DirectInput) 模式**。
>
> 切换方式提醒：不是「A 键 + 当前模式」，而是**方向键上键 + 配对键**。

**IINE_control 的判定依据（三重）**：

1. Windows HID 设备名就是「触摸屏 + 手写笔」——最直接的行为证据
2. 固件 HID 报告映射里含 `Usage Page 0x0D` (Digitizer) / `Usage 0x04` Touch Screen /     
   `0x22` Finger / `0x42` Tip Switch / In Range，正是 Windows 判定为 touchscreen+pen 的组合
3. mt 节配置带绝对坐标语义（如 key=0 `x=3702 y=1912`），符合数字化仪定位方式

> 「control」= 用数字笔/手指**直接操作屏幕**（定位、点选、画写），区别于 reader 的>   
> 相对滑动翻页。注意：**在该模式下 Windows 会多出一块触摸输入**，按键发出的是>   
> digitizer 事件而非键鼠事件。

**IINE_mouse 的判定依据（三重，2026-09-19 实测）**：

1. **Windows HID 层**（最权威）—— `hid.enumerate()` 直接给出该 MAC 的 HID 节点：     
   `product='hid_mouse'`，`usage_page=0x01 GenericDesktop`、`usage=0x02 Mouse`，     
   路径 `\\?\HID#{00001812-...}_Dev_VID&024353_PID&9b09_REV&011b_bf9f40cc688b...`。
2. **固件 HID 报告映射** —— 四份描述符在 `app.bin` 里连续存放：     
   `@0x2260A` ReportID 2 = Keyboard(0x07) ／ `@0x2264F` ReportID 4 = **Mouse** ／     
   `@0x22691` ReportID 5 = Consumer(0x0C) ／ `@0x226AA` ReportID 6 = Digitizer(0x0D)。     
   ReportID 4 的内容是标准鼠标：5 个 Button + X/Y **相对**位移 ±32767 + Wheel ±127。
3. **mouse 节配置语义自洽**（相对坐标）：     
   `key0→but=1`(左键) / `key1→but=2`(右键) / up→`y=-2` / down→`y=+2` /     
   left→`x=-2` / right→`x=+2`。是相对位移而非绝对坐标。

⚠️ 注意：GAP `Device Name` 会随模式变（`IINE_mouse` / `IINE_control` / `IINE_keyboard`），  
但 **`Appearance`(恒 0x03C2 Mouse)、`Model`(恒 "hid_mouse")、`mode_name`(恒 mt_IINE)  
三个是固件写死的静态值**，任何模式下读都一模一样。碰巧 mouse 模式下 Appearance 是对的，  
属巧合，不能反过来用它证模式。

### 1.6.2b Xbox (XInput) 模式实机取证（2026-09-19）

用户切到 Xbox 模式后实测，MAC `BD:1C:14:55:6F:48`：

```
广播名 (0x2A00) : 'Xbox Wireless Controller'
Appearance(0x2A01): 0x03C4  Gamepad
PnP ID   (0x2A50): VID=045E PID=0B13 REV=011B   ← 微软 Xbox One 蓝牙手柄
Windows HID 层   : 手柄 Gamepad, product='hid_mouse', VID=045E PID=0B13
                   UsagePage=0x0001 Usage=0x0005 (Gamepad)
                   InputReport=16 字节  Output=0  Feature=0
                   InputButtonCaps=1  InputValueCaps=6  LinkCollectionNodes=4
电量 (0x180F)    : 78%
ret_info         : mode_name='mt_IINE' version=0x0300  (mode_name 仍与模式无关)
```

**XInput API 直查**（`_xinput_probe.py`，`xinput1_4.dll`）：

```
XInput 槽 0: Type=1 SubType=0x01 GAMEPAD  Flags=0x0002 (WIRELESS)   电池=DISCONNECTED  ← 本设备
XInput 槽 1: Type=1 SubType=0x01 GAMEPAD  Flags=0x0011 (FFB|NO_NAV) 电池=WIRED/FULL     ← 用户的 Xbox 360 手柄(045E:028E)
连续采样: [5.1s] 按钮=A  → (松开) → [5.6s] 按钮=A …   ← 实按翻页笔确实上报 Xbox A 键
```

即：**系统把它当成"玩家 1"的 Xbox 无线手柄**，翻页笔按键经 `xinput` 节映射后，  
以标准 XInput `wButtons` 位图上报（实按观察到 `A = 0x1000`）。

踩坑记录：

- `HidD_GetRawReportDescriptor` **不是** Windows 的导出名，不存在；    
  取描述符要用 `DeviceIoControl(IOCTL_HID_GET_REPORT_DESCRIPTOR = 0x000B0007)`。
- 但 Xbox 模式下该 IOCTL 直接返回 `ERROR_INVALID_FUNCTION(1)` —— 设备被微软    
  XUSB 驱动接管，HID 层 IOCTL 走不通，只能从 BLE 侧（GATT）取证。
- `ctypes.PULONG` 不存在，用 `POINTER(wintypes.DWORD)`。

### 1.6.2 一键识别当前模式：`l1161 mode`

上述取证流程已固化成命令，输出「广播名 + Appearance + Windows HID usage + 电量 + 结论」：

```
$ l1161 mode
MAC            : BF:9F:40:CC:68:8B
广播名 (0x2A00): 'IINE_mouse'
Appearance     : 0x03C2  Mouse
Windows HID 层 :
     鼠标 Mouse                     product='hid_mouse'
电量           : 81%
ret_info       : mode_name='mt_IINE' version=0x0300
结论: 已注册 HID 设备: 鼠标 Mouse  → 标准 BLE 鼠标 — 5 按键 + X/Y 相对位移 + 滚轮([mouse] 节)
```

判定优先级：**Windows HID 层 usage > 广播名 > Appearance**。  
若 HID 层为空（系统尚未完成枚举），先按一下笔再查。

#### ⚠️ 模式相关的三条硬规则

1. **每个模式是独立的蓝牙 MAC** —— 切模式后旧 MAC 立刻失效（`was not found`），     
   Windows PnP 里却仍保留所有历史模式的节点。工具已改为**遍历所有候选逐个尝试**     
   （`resolve_ble_macs`），切完模式直接 `l1161 info` 即可，不用手填 MAC。
2. **配置跨模式共享** —— kb/cs/mouse/mt/screen 在 keyboard 与 control 模式下读到的值     
   完全一致（含我们改的 c/d）。配置是全局 VM 存储，不是每模式一套；改一处即全模式生效     
   （只是当前模式下未必用得上那一节）。
3. **判模式的可靠字段 vs 不可靠字段**（2026-09-19 据 phone 模式实测订正）：
   | 字段                      | 是否随模式变             | 实测值                                                                            |
   | ----------------------- | ------------------ | ------------------------------------------------------------------------------ |
   | `Device Name` (0x2A00)  | ✅ **会变**           | keyboard / mouse / phone / control 各不相同                                        |
   | **Windows HID 层 usage** | ✅ **会变（最权威）**      | mouse→Mouse，control→触摸屏+手写笔，phone→Consumer Control                             |
   | `Appearance` (0x2A01)   | ⚠️ **会变但不可靠**      | phone→`0x0040 Generic Phone`；而 keyboard/control/mouse **三者全返回 `0x03C2 Mouse`** |
   | `Model` (0x2A24)        | ❌ 恒为 `"hid_mouse"` | 固件懒得改，`product_string` 也是 `hid_mouse`                                          |
   | `ret_info.mode_name`    | ❌ 恒为 `"mt_IINE"`   | 产品标识串，与模式无关                                                                    |
   > 之前写"Appearance 是静态的"是**错的**（当时只测了 keyboard/control 两个模式，   >   
   > 它们都返回 Mouse 就下了结论；phone 模式证据出来后修正）。   >   
   > 正确说法：Appearance 会更新，但**多个模式复用同一个值**，无法唯一定位。   >   
   > 判模式请用 `l1161 mode`（按 HID usage → 广播名 → Appearance 的优先级给出结论）。

设备身份：`Manufacturer=zhuhai_jieli`，PnP ID `vendor 0x4353 / product 0x9B09 / rev 0x011B`  
（0x4353 与 USB 通道 VID 一致）。

### 1.7 按键 ID / 键码（固件默认表，已从 app+固件确认）

键盘映射条目默认（固件 app.bin 0x2289C）：Enter=0x28、Space=0x2C、方向键 0x4F-0x52。  
媒体键默认：音量+ 0xE9、音量- 0xEA、上一曲 0xB6、下一曲 0xB5。

**方向键实机回读值（2026-09-19 修正）**，同时校验了 kb / mouse / mt 三节的自洽性：

| key | kb.code | 含义        | mouse  | mt sid     |
| --- | ------- | --------- | ------ | ---------- |
| 16  | `0x52`  | **up**    | `y=-2` | `(0,+50)`  |
| 17  | `0x51`  | **down**  | `y=+2` | `(0,-50)`  |
| 18  | `0x50`  | **left**  | `x=-2` | `(+80,0)`  |
| 19  | `0x4F`  | **right** | `x=+2` | `(-80,-2)` |

> ⚠️ 曾把 `KB_KEYS` 表写成 `0x50:down / 0x51:left`（**两者互换**），导致 `l1161 keys`>   
> 显示的方向与设备实际相反 —— 若据此去改键会改错物理键。>   
> HID `Usage ID` 标准定义是 `0x4F Right / 0x50 Left / 0x51 Down / 0x52 Up`，已订正。>   
> **排查方法**：kb 的方向值要和 mouse 节的 `x/y` 符号对得上（up 必为 `y<0`）。

另外：mt 节的 `sidx/sidy` 是**手势起点偏移**，方向与滑动方向相反（向左划 = 起点在右  
`sidx>0`），所以它和 mouse 节 x/y 反号是**正常的**，不是错误。  
鼠标移动默认偏移：-384/+640（x）、-448/+576（y）。  
**`key` 字段 = 笔上物理按键编号**：先用 `get_kb` 读当前配置即可知道每个键的编号（实测建议：读取后让用户按键对照）。app 资产 `assets/gamepad_key_location.json` 有按键布局参考（编号 1-19、93-104 等）。

---

## 二、实机已验证结果（勿走弯路）

以下都在用户实机（CF:18:00:9C:99:E4）验证过：

1. ✅ **BLE 可用**：bleak 3.0.2；**设备被系统占用时 `BleakClient(地址字符串)` 会报 not found，必须构造 `BLEDevice(地址, None, None)` 直连绕过扫描**（工具里已实现）
2. ✅ **USB 也可用**：笔插 USB 后枚举为 HID（VID 0x4353 PID 0x8009），vendor 报告接口 `usage_page=0xFF80 usage=0x01`，64 字节输出报告 + report_id=0，用 `pip install hidapi` 的 `hid.device()` 直接读写，**协议完全相同**。USB 比 BLE 稳定（不会被 Windows HID 栈挡），**推荐工具优先用 USB**，BLE 做备用。注意：笔休眠/大量发垃圾帧后 USB 会掉线，需拔插或重启笔恢复
3. ✅ 旧协议探测中 B5 魔数+type 字节那套（cmd 1-31 数字命令）确实存在（固件里另一层），但对配置没用——**配置就是上面的 MessagePack 协议**，之前所有失败都是因为：魔数应为 B4、第 3 字节应为 0xCC、负载应是 MsgPack 而非文本
4. ⚠️ AE00/AE01 是杰理 RCSP/OTA 通道（固件升级用），配置不需要碰
5. ⚠️ 笔按键时 HID 事件走 Windows HID 栈（BLE digitizer），hidapi 读不到（被系统独占），监听按键事件不可行；改用 `get_kb` 读配置推断按键编号


**最后一次验证被笔休眠打断**：已构造 get_info 帧准备发 USB，设备恰好掉线。

> **勘误 (2026-09-19)**：上文 `[B4 19 81 CC ...]` 的长度字节是笔误。len = 负载 22 字节 + 4 字节头 = 26 = **0x1A**，>   
> 正确 get_info 单帧为 `B4 1A 81 CC 82 A3 636D64 A8 6765745F696E666F A3 6B6579 A3 616C6C`。>   
> （app 源码 sendPayloadInBackground: len 字节 = chunkLen + 4 = 帧总长，parseJoyMiFrame 校验 len == 整帧字节数。）

## 六、v2 工具已完成 + 实机验证通过 (2026-09-19)

- `l1161_tool.py` 已重写为 v2（MsgPack + B4 帧 + USB/BLE 双通道 + dump/keys/map/restore/shell CLI），41 项离线测试全过（`uv run _test_offline.py`）
- 环境管理改为 uv：`uv tool install . --editable`（全局 `l1161` 命令），pyproject.toml 声明 bleak/hidapi
- **实机验证 ✅**：`l1161 info` → `ret_info {mode_name: "mt_IINE", version: 768(=0x0300, V3.0)}`；    
  `keys`/`dump` 读取 kb/cs/mouse/mt/screen 五节全部成功
- 实测屏幕配置: screen = ios(393,852) andr(1200,0) ver=3840（ios 393x852 即 iPhone 逻辑分辨率）
- **新机器经验**：
  1. 笔已连接时不广播（扫描看不到），走 Windows PnP 记录解析 MAC（工具已内置 `resolve_ble_mac`）
  2. **切换模式后 MAC 会变**（IINE_reader→IINE_keyboard: CF:18:...→B6:93:64:57:2A:CA），工具会缓存最新 MAC 到 `.l1161_recipe.json`
  3. 本机笔的地址类型是 **public**（bleak 需 `winrt={"address_type":"public"}`；工具自动尝试 public→random）
  4. winrt v3 Python 投影的枚举 API 损坏（Invalid parameter count），如需系统枚举用 winrt 2.x（`pc_tool/.venv-winrt2` 环境有完整投影）
- 剩余可做：iOS 翻页参数调整（set_screen ios_y=0 单轴化）
- **写命令已实测通过 (2026-09-19 01:0x)**：`map 0 kb:c 1 kb:d` 一次写入两个键 →    
  回读 `06 00 01` / `07 00 10` → 断线重连仍是 c/d（**已落盘到 VM 闪存**）。    
  关键前提是上面 1.5.1 的定长编码，此前变长编码写入被静默丢弃。
- **电量可查**：标准 BLE 电量服务 `0x180F` / 特征 `0x2A19`（同官方 App    
  `BATTERY_SERVICE_UUID`/`BATTERY_LEVEL_CHAR_UUID`），`l1161 battery` 读出 **82%**。    
  注意 USB 通道下没有这个服务，必须走 BLE。

---

## 三、现有代码资产

```
pc_tool/
├── l1161_tool.py        # 主工具骨架（956 行，已含：BLE 扫描/连接/BLEDevice直连/服务发现/断线重连/交互shell/日志）
├── README.md            # 旧协议版说明（协议部分需按本文档更新）
├── L1161工具.bat        # 启动器
├── _probe*.py           # 各种实验脚本（可删）
├── _dual_test.py        # BLE+USB 双通道测试
├── _listen*.py          # 按键监听尝试（结论：不可行）
├── _test_offline.py     # 离线单元测试（旧帧格式，需重写）
└── _test_fakes.py       # 模拟设备测试（旧帧格式，需重写）
```

工具里**可复用**的部分：`L1161Client` 的 BLE 连接（BLEDevice 直连绕过扫描）、`wait_online()`（WinRT 轮询设备上线）、`robust_connect()`、USB vendor 通道代码（各 `_probe*.py` 里有现成的 hidapi 读写函数，抽出来即可）。

**需要重写**的部分：帧构建/解析（改成 B4/flags 倒计数/0xCC/MsgPack）、命令层（get\_*/set\_* 全部换成 MsgPack map）、响应处理（MsgPack 解码 + 按 `cmd` 字段分发）。

Python MsgPack 库：`pip install msgpack`（或手工编解码，量不大；注意 app 手工拼 ext-type0 用于 kb 字段，标准库没有 ext，建议手工编码函数）。

---

## 四、剩余工作清单（按顺序）

1. **验证协议**：唤醒笔（按任意键）→ USB vendor 或 BLE AE41 发 `B4 19 81 CC 82 A3 636D64 A8 6765745F696E666F A3 6B6579 A3 616C6C` → 确认收到 `ret_info`
2. **重写 pc_tool/l1161_tool.py 协议层**：
   - MsgPack 编解码（fixstr/uint8/int16/ext0）
   - 帧构建（B4/len/flags 倒计数/CC）+ 分片（MTU-7）
   - 响应组包（flags 倒计数）+ MsgPack 解码 + 按 cmd 分发
   - USB 优先 / BLE 备用的传输抽象
3. **实现命令**：get_info / get_kb / get_cs / get_mouse / get_mt / get_screen / set_kb / set_cs / set_mouse / set_mt / set_screen / set_restore
4. **按键映射 UI（CLI 即可）**：
   - `dump`：读全部配置存 JSON 备份
   - `keys`：列出当前映射（物理键号 → 动作，含中文名）
   - `map <键号> <动作>`：如 `map 1 pagedown`、`map 2 cs:next`（媒体键）、`map 3 kb:enter,shift`（组合键）
   - `restore` 恢复出厂
   - 修改前先 dump，改完自动 get 验证回读
5. **收尾**：更新 README、重写单元测试（模拟设备用新协议）、写使用文档

## 五、注意事项

- 笔省电策略激进：不用时很快休眠，BLE/USB 都会断；工具要有重连逻辑（按笔上任意键唤醒）
- set\_* 命令 app 不等响应，但 get 回读验证是好习惯
- 修改映射会写 VM（flash），set_restore 可恢复；建议先 dump 备份
- ⚠️ **`mode_name = "mt_IINE"` 不是「当前运行模式」，别据此推断笔处于哪种模式！**    
  它更像固件/产品型号的标识串，实&#x6D4B;**（2026-09-19，用户实机确认）**：`ret_info` 返回    
  `mt_IINE` 时笔其实正处于**键盘模式**，`kb` 节的按键（如刚改成 c/d 的 key 0/1）按下直接    
  输出字符，完全生效。更强的证据：切到 `IINE_control` 模式后 `ret_info` **仍然返回完全    
  一样的 `mt_IINE`**。完整模式对照见 §1.6.1。    
  （曾经据此错误地提示用户"需切到键盘模式"，是误判。）
- jadx 反编译源码位置：`apk_src/sources/top/iine/android/client/data/JoyMiManager.java`（协议唯一真相源，写代码时直接对着它抄格式）
- 用户环境：Python 3.14（scoop，`C:\Users\17374\scoop\shims\python3`）、已装 bleak/hidapi/jadx(JDK25)；Windows 11 自带蓝牙

## 1.8 模式分发函数逆向进展（2026-09-19 会话，reader→keyboard 改造前置研究）

目标：把 IINE_reader 槽位整体改成键盘行为（用户已确认接受刷机变砖风险）。

### 1.7.1 已确证的结构

**模式名分发改写函数**（app.bin 文件偏移 ~0x7080–0x71C0，加载基址 0x1E00120）：

- 7 个模式的名字全部通过 **6 字节 ld2 长指令**（）内联加载，无独立指针表：
  | 模式名                                    | ld2 位置     | 字符串地址         |
  | -------------------------------------- | ---------- | ------------- |
  | Xbox Wireless Controller               | 0x709A     | 0x1E212F2     |
  | ""（空串，0x1E21173=get_dinput 结尾 NUL）     | 0x70BE     | 0x1E21173     |
  | IINE_mouse                             | 0x7126     | 0x1E21319     |
  | **IINE_reader**                        | **0x712E** | **0x1E212E6** |
  | IINE_control                           | 0x7184     | 0x1E2132F     |
  | Wireless Controller（=Xbox+5 别名，dinput） | 0x718C     | 0x1E212F7     |
  | IINE_keyboard                          | 0x7194     | 0x1E2130B     |
  | IINE_phone                             | 0x719C     | 0x1E21324     |
- **case 体不只是加载名字**：reader case 尾随 `60 08`（goto join），keyboard case 尾随 `03 18`（条件分支），    
  各 case 体长度/内容不同 → 名字、外观、HID 角色、配置节绑定都编译在各 case 体内部。    
  ⇒ 安全补丁策略必须是「让 reader case 跳转到 keyboard case 体执行」，需要精确定位 case 入口。
- 该区域包含两个形状相似的块（~0x7090-0x7150 与 ~0x7160-0x71C0，cmp 常量成对出现，差值 ≈ -54/-55），    
  疑为同一逻辑的两份实例（get_info 显示用 + 实际 GAP 设置用）或函数+内联副本。
- 外观值 0x03C2/0x03C4 在全镜像各只出现一次（0xC201/0xB6D2），说明按模式的外观/角色也是代码分支不是数据表。

### 1.7.2 PI32 编码知识（本次新证）

- ：ld2 长指令（6B），加载 32 位立即数/地址 —— 最可靠的锚点。
- ：cmp 立即数（4B）；：4B call/运算类；    
  ：macc 4B；其余 2B。
- **反汇编方法论**：长指令中和后（清零保长）objdump 对任意偶地址起点都能一致解码；    
  desync 全部来自长指令被误解码。工具：（现行版）、    
  （迭代同步版，有 dict 覆盖混合 bug 勿直接信输出）。
- 遗留问题：objdump 认识的助记符与真实语义仍有出入（ 系条件分支的 cond 位、    
  等待确认）；cmp 常量（-431/-449/-448/-486/-503/-502 成对）意义未明。

### 1.7.3 下一步计划（按序）

1. **汇编器逆向 ISA**：用 release/pi32toolchain/clang 按 objdump 输出的助记符反写汇编片段再汇编，     
   交叉验证编码，建立完整 opcode 表（尤其条件分支 12/13/18/08 家族与 goto 编码）。
2. 解码 0x7080-0x71C0 全部 case 体 → 确定 reader/keyboard case 入口与 case 体范围。
3. 全镜像搜索同一 cmp 常量序列 → 找到其余按模式分支的 switch（HID 角色/配置节绑定）。
4. 补丁：reader case 入口处写 （PI32 goto 编码待 ISA 表确定），其余 case 体 nop 填充。
5. 重打包 → 产出 .ufw（低 16 位 hash 风险仍在，先小步验证）。

## 1.9 ISA 全面破解 + 模式分发机制查明（2026-09-19 第二会话，重大突破）

### 1.9.1 工具链实证方法（本会话核心方法论）

- **汇编往返验证**：release/pi32toolchain/clang 可直接汇编 pi32 汇编（`clang -target pi32-unknown-unknown -c`），    
  llvm-objdump 反汇编 —— 用 C 代码编译（`-O0/-O2`）观察编译器原生输出，是最可靠的编码来源。
- **权威资料**（已下载到 `extracted/isa_test/slaspec/` 和 `slaspec_v2/`）：
  - ghidra-jieli 仓库（github.com/kagaimiq/ghidra-jieli）的 pi32/pi32v2 slaspec；
  - kagaimiq.github.io/jielie/cpu/pi32.html 和 pi32v2.html 的完整 opcode 表。
- **字节序（已实证）**：32 位指令 4 字节 b0..b3：iword1 = b0|b1<<8（LE，含 opcode 主段），    
  iword2 = b2|b3<<8。即 iword1 = 页面位图的左 16 位。
- **固件是 pi32v2 系（或其扩展）**：6 字节 `rD = imm32`（`cX ff imm32le`）与 pi32v2 48-bit    
  load-imm32（`111111111100Xxxx`）完全吻合；pi32 v1 会把它误解成 macc+goto r10。    
  clang 也支持 `-target pi32v2-unknown-unknown`。
- **已实证编码**（clang 往返确认）：
  - call rel24：iword1=0xE1xx, iword2：offset = (addr1619s<<21)|(addr0007<<13)|(addr2031<<1)，      
    addr0007=iword1[7:0]，addr1619s=iword2[3:0]，addr2031=iword2[15:4]。
  - goto rel24：iword1=0xFAxx；j<cond> rel24：iword1=0xFBxx，cond=iword2[3:0]。
  - cmp rX, imm12：iword1=0xEF8X（imm12 高 4 位在 iword1[3:0]，低 8 位在 iword2[15:8]，reg 在 iword2[7:4]）。
  - movz/movl/movh/movs rX, imm16：b1=0xEA/0xEB 家族（4B）。
  - cmp rX, imm8（2B）：iword=0xB0..0xBF（group4, bits11-12=11），imm=iword[3:10]，reg=iword[0:2]。
  - pi32 16 位条件分支 `0x10-0x1E` 前缀（jeq..j）+ rel8×2；goto rel11 = (iword&0x1800)==0x0800。

### 1.9.2 固件扩展指令（任何公开资料都没有，本会话新证）

- **6 字节 rD = imm32**：`[0xC0|rd, 0xFF, imm32le]`。pi32v2 objdump 原生解码确认。
- **6 字节融合比较跳转**：`[0x90|reg, 0xF3, imm16le, branch_iword]` = `cmp reg, imm16` + 相关分支。    
  本固件中 reg 恒为 r7，imm16 全部是 BLE 服务 UUID 或外观值。branch_iword 观察：    
  0x180B/0x1803/0x183A（跳 join）、0x0802/0x0804、0x6A00 等。pi32 v1 把它们解成 jhi/goto。
- 工具：`tools/pi32_dec2.py`（含 objdump_verify）、`tools/pi32_dec3.py`（现行版，6B/4B 规则完整）。

### 1.9.3 模式分发机制（决定性发现）

**模式身份 = 当前活动的 BLE 服务 UUID**（不是模式索引！）。比较指令即上面的 6 字节融合比较。

UUID→模式 映射（全部 15 处比较都在 name/config 函数 0x7094-0x71D6 内，reg=r7）：

| UUID              | 模式           | 比较位置              |
| ----------------- | ------------ | ----------------- |
| 0xFE9C            | Xbox         | 0x7094            |
| 0xFE94            | dinput""     | 0x70B0            |
| 0xFE7D/0xFE7E     | dinput       | 0x70C6/0x70D0     |
| 0xFE80            | dinput       | 0x70D8            |
| 0xFE6A/0xFE6B     | dinput       | 0x70EC/0x70F6     |
| 0xFE51            | mouse        | 0x7136            |
| **0xFE3F/0xFE40** | **reader**   | **0x7142/0x714C** |
| 0xFE39            | control      | 0x7166            |
| **0xFE1A**        | **keyboard** | **0x71A4**        |
| 0xFE09/0xFE0A     | phone        | 0x71AE/0x71B8     |
| 0xFE0C            | ?            | 0x71C0            |
| 0xFDF5            | ?            | 0x71D6            |

### 1.9.4 三个分发函数/区域

1. **名字/配置函数 0x7080-0x71F6**（已完全解剖）：
   - reader case 体 = 0x712E（`r6 = 0x01E212E6` "IINE_reader"）+ 0x7134 goto join(0x71F6)；
   - keyboard case 体 = 0x7194（`r5 = 0x01E2130B` "IINE_keyboard"）+ 0x719A jhi+6 → join 0x71A2；
   - block2（0x7160-0x71A2）case 顺序：control(0x7184) → WC(0x718C) → keyboard(0x7194) → phone(0x719C) → join(0x71A2)。
2. **配置指针分发 0x7256-0x7274**：按 0xFDBB/0xFDB4/0xFDAE 加载配置结构指针（0x2D38、0x29B0）     
   与字符串（0x1E229B9）。这些是各模式附属服务（config service 等）。
3. **外观值分发 0x26636**：`cmp r7, 0x03C5`（0x03C5 = 蓝牙数位板外观 = reader 特征！）。     
   键盘外观应为 0x03C1。此处即 HID 角色分发的入口之一。

### 1.9.5 补丁策略（下一会话执行，纯数据替换、零长度变化）

**reader 槽位 → keyboard 行为**，两步：

1. 名字：0x712E 的 ldimm32 立即数 `0x01E212E6` → `0x01E2130B`（reader case 返回键盘名）。
2. UUID 重定向（待逐点验证链序）：把 reader 专属比较的 UUID 操作数改成 keyboard 的：
   - 0x7142: `3F FE` → `1A FE`；0x714C: `40 FE` → `1A FE`（name 函数）；
   - 0x26636: `C5 03`(0x03C5) → `C1 03`(0x03C1)（外观分发）；
   - 0x27xxx / 0x7256 区域按 FDBB/FDB4 等找到 reader 相关配置指针 case 后同样处理。
   - **风险点**：链是"首个匹配生效"，改成 0xFE1A 后 keyboard 连接会先命中改造过的 reader case       
     （若 reader case 在前）→ 行为正确（都是 keyboard 体）；但必须逐个函数确认 case 顺序，       
     以及没有"注册服务"类副作用（改了会导致服务注册重复/丢失）。
3. 所有补丁都是立即数字节替换（等长），无分支重算 → 唯一剩余风险是 ufw 低 16 位 hash。

### 1.9.6 本会话产物

- `tools/pi32_dec2.py`、`tools/pi32_dec3.py`（新解码器）；
- `extracted/isa_test/`（clang 实验场：t0-t5、bigimm、sw、chain、cmp2、far、slaspec、slaspec_v2）；
- `extracted/ac63sdk/`（杰理官方 SDK 源码，BLE 栈参考：apps/hid/modules/bt/ble_hogp.c 的    
  `le_hogp_set_icon(cfg->appearance)` 证实外观经配置结构设置）；
- HANDOFF §1.9（本文）。

### 1.9.7 下一步（按序）

1. 解码 0x27xxx 区域（0x272EA-0x27340 的 FD5D/FD63/FD6B/FD40 分发 + 0x26636 外观分发），     
   确定 reader 的配置指针/角色 case 体与 keyboard 对应体。
2. 逐点应用 §1.9.5 补丁（先 name + appearance 两处最稳）。
3. `tools/ufw_rebuild.py` 重打包 → .ufw（记得先确认原固件备份与升级步骤）。

### 1.10 报告映射池 + 分发函数定位（2026-09-19 第三会话）

#### 1.10.1 重打包可行性确认（重要里程碑）

- **无修改重打包往返 100% 逐字节还原原 .ufw**（`tools/ufw_rebuild.py` + 往返测试通过）。    
  重加密 cd03 与 CRC16 完全可逆，hash 高 16 位 = CRC16-XMODEM 已双重验证（app.bin 0x38ee、cfg_tool.bin 0xbed5 均与原 hash 吻合）。
- **低 16 位 hash 破解失败**（已知答案测试全灭）：CRC16 全变体（xmodem/ccitt-false/x25/kermit/modbus/arc）、    
  CRC32 截断、adler、sum16、加密内容 CRC、种子=crc16 结果、目录项 CRC、仿射求解 init×跨条目一致性 —— 全不匹配。    
  判定：低 16 位可能是键控 MAC 或其他私有算法。**风险决策**：升级程序/设备若校验，失败模式为"拒绝升级"（安全失败），    
  不烧写不坏砖；用户已接受风险，补丁时保留原低 16 位不动。
- 升级程序 exe（6MB）非 PyInstaller（原生 C++/Qt），静态提逻辑成本高，未走。


#### 1.10.2 HID 报告映射池（本会话最大发现）

app.bin 0x22490–0x22950 为**连续的 HID Report Map 池**（VM 地址 = file + 0x1E00120）：

| 映射           | file 偏移     | VM 地址          | 内容                                                            |
| ------------ | ----------- | -------------- | ------------------------------------------------------------- |
| gamepad1     | 0x22490     | 0x01E225B0     | 0x05 01 09 05（手柄，hat+16键）                                     |
| gamepad2     | 0x224EF     | 0x01E2260F     | 手柄变体                                                          |
| **keyboard** | **0x22609** | **0x01E2272A** | 0x05 01 09 06（键盘，报告 ID 2，修饰键+LED）                             |
| mouse        | 0x2264F     | 0x01E2276F     | 0x05 01 09 02（鼠标，报告 ID 4）+consumer(0x01E227B1, ID5)           |
| touchpad     | 0x226AA     | 0x01E227CA     | 0x05 0D 09 04（Digitizers/touchpad，报告 ID 6，tip/in-range+X/Y16） |
| finger       | 0x226F0     | 0x01E22810     | 0x05 0D 09 20（手指）                                             |
| map_22897    | 0x22897     | 0x01E22897     | （未细看）                                                         |
| map_2292C    | 0x2292C     | 0x01E2292C     | （未细看）                                                         |

#### 1.10.3 报告映射选择函数（0xAB60–0xAC10 一带）

结构已完全摸清（8 个 case）：

```
[compare 词]          <- 2B，语义未破（候选: 75f0 7450 7420 7cd0 7190 e073 71e0）
[24 XX]               <- jnz→default(0xAC08)，rel = XX*2（已对全部 8 case 验证同一目标 ✓）
[c1 ff <map_va>]      <- r1 = 映射指针
[18 XX]               <- goto join(0xAC08)，rel = XX*2（全部 8 case 验证 ✓）
```

case 顺序与映射：0x30→gamepad2, 0x2a→gamepad1, **0x24→keyboard**, 0x1e→mouse, 0x18→touchpad,  
0x12→consumer, 0x0a→map_2292C, 0x04→map_22897（K 值即 compare 词中的待定值或分发输入）。  
join 0xAC08 后接 `r8 = 0x2BB0`（服务回调，同 0x7256 区注册模式）。  
**调用入口未找到**：call24/goto24/j24 全格式扫描无命中 → 经寄存器/函数指针表间接调用。

#### 1.10.4 新 ISA 知识（已实证）

- 2B 无条件跳转：iword 0x18XX（bytes [XX, 0x18]），target = pc+2 + XX*2。
- 2B 条件分支：iword 0x24XX（bytes [XX, 0x24]），条件型跳 default，rel = XX*2。
- F3 家族完整语义：b0 高 4 位 = 子操作（9=cmp 融合跳转 6B），b0 低 4 位 = 寄存器。    
  已知出现 sub=0,8,9,b,d,f。sub=8 例：0x2449C `8e f3 9c fe`（r14, 0xFE9C=Xbox UUID）。
- 全固件 UUID 引用总计 23 处（F3 家族全 sub 扫描）：name 函数 16 + svc 回调分发 0x7256/0x7264/0x7270    
  (FDBB/FDB4/FDAE) + 0x272EA/0x272FA/0x27306 (FD6B/FD63/FD5D, reg=r6) + 0x2449C (FE9C, sub=8)。    
  **reader/keyboard 的 UUID 只在 name 函数出现** → FE3F/FE40/FE1A 是内部 profile ID，    
  真实 GATT 服务表用 128 位 UUID 或其他机制。

#### 1.10.5 其余确认

- 外观分发函数（0x26620 一带）case：0x03C5(reader)/0x03A3/0x0355/0x020B，keyboard 的 0x03C1 不在其中    
  → 该函数只覆盖部分模式，勿按 §1.9.5 盲改外观操作数（0x03C5→0x03C1 会落 default）。
- 0x29B0/0x2D38 是**回调函数代码**不是配置结构体（此前误判）；0x7256 区是按附属服务 UUID 注册回调。
- cfg_tool.bin (0x309c8, 0x2d2B) 无可读字符串。

#### 1.10.6 下一步（按优先级）

1. **破 compare 词语义**（0x75f0/0x7450/0x7420/0x7cd0/0x7190）：用 clang 汇编 0x74xx/0x75xx/0x7cxx     
   空间逐个试编码（对齐 §1.9.1 方法），或与 name 函数已破指令比对 —— 确定分发输入值与 case K。
2. 找 map 选择函数的函数指针表：搜索 4 字节值 ∈ [0x1E0AB60..0x1E0AC10]（VM 形式）的表项，     
   定位调用者结构体 → 追输入寄存器来源。
3. 决定补丁形态：若 K 由 profile ID 派生 → 改 UUID 操作数即可全链生效；     
   否则需在 name 函数 reader case 内联跳转/复制 keyboard case 体（ISA 已够用）。
4. 补丁后 `tools/ufw_rebuild.py` 重打包（往返已验证）→ .ufw。

## 1.11 case 链全解码 + 补丁固件已产出（2026-09-19 第四会话，reader→keyboard 落地）

### 1.11.1 报告映射选择函数 0xAB60-0xAC10 最终结构（彻底破解）

每个 case 严格 12 字节：**`[4B 融合比较词 b0 b1 K 0x24]` + `[6B ldimm32: rX = 映射VA]` + `[2B goto join]`**（case 0x04 无 goto，落入 join）。

🔴 **关键更正**：此前当成两条指令的 `c1 ff lo hi` + `e2 01` 实为**一条 6B ldimm32** `[0xC0|rd, 0xFF, imm32le]`。`c1 ff 2a 27 e2 01` = `r1 = 0x01E2272A`。

| K | 映射 VA | file | 内容 | 模式 |
| --- | --- | --- | --- | --- |
| 0x30 | 0x01E2260F | 0x224EF | gamepad2 | Xbox |
| 0x2A | 0x01E225B0 | 0x22490 | gamepad1 | dinput |
| 0x24 | 0x01E2272A | 0x2260A | 键盘 (05 01 09 06, ID2) | keyboard |
| 0x1E | 0x01E2276F | 0x2264F | 鼠标 (ID4) | mouse |
| 0x18 | 0x01E227CA | 0x226AA | 触摸板/数字化仪 (ID6) | control |
| 0x12 | 0x01E227B1 | 0x22691 | 消费键 (ID5) | phone |
| 0x0A | **0x01E2292C** | 0x2280C | **消费键(ID1)+数字化仪(ID2) 复合** | **reader** |
| 0x04 | 0x01E22897 | 0x22777 | 厂商页 0xFF80 vendor HID + USB 端点描述符 | vendor/USB |

⚠️ **地址换算坑**：映射 file 偏移 = VM − 0x1E00120（§1.10.2 表中的 0x22609 等带 c0 前导字节，真描述符从 +1 开始）。

reader=K0x0A 判定依据：排除法（其余 7 个全对号）+ 复合描述符语义（消费键翻页 + 数字化仪滑动 = reader 的 mt 滑动）+ `IINE_reader` 字符串引用、reader 映射指针引用全文各只有 1 处。

4B 融合比较词 b0 低 4 位恒 0、b1 ∈ 0x70-0x7F（公开 ISA 的 group3=load/store，固件私有复用）；特例 `1b 01 30 24`。`0x24KK`（iword 0x24KK）= 固件私有条件跳转。均无公开资料对应，**已无需再破**（补丁不依赖）。

### 1.11.2 附属发现

- **goto 双形态**：iword 0x08xx（name 函数，rel=iword&0x7FF，target=pc+2+rel*2，0x0860→0x71F6 join ✓）与 0x18xx（mapsel，rel 同法，0x182B→0xAC08 ✓）。bit11 区分两形态，语义未明，rel 计算一致。
- **FB 家族融合比较**：`[b0=sub|reg, 0xFB, imm16le]`，如 `02 fb 3f fe` = cmp r2, 0xFE3F。出现于 0x23F2C/0x240D6/0x2452C（r2）/0x25026（r1）—— reader 的 4 个运行时分发点。
- **FE40 的 10 处引用中 6 处是巧合**（位掩码 0xFE40/0xFEE0 成对：0xC8D2/0xC8DA/0xEFC8/0xF54E/0xF560/0x14D57）；真引用：name 函数 0x714E + GATT 表 0x229CA + 0xB584/0x251E4 存疑。
- **0x229CA GATT 服务表**（数据）：12 字节记录含 (FE80, 0x0280)、(FE40, 0x0240) 服务项。
- **0x03C5 第二处** 0x27C1D：疑似另一个外观/角色分发点，未破。
- **0x03C2（键盘/控制/鼠标模式实际广播的外观）** 在 0x6605、0xC201 各一处。
- **app_area.bin 开头 = flash 目录**：app.bin @0x120（size 0x308A8，VM 基址 0x1E00000+0x120 吻合 ✓）、cfg_tool.bin @0x309C8（size 0x2D2）、VM 区。cfg_tool.bin 内容 = 配置工具的 20 个 BLE 名字槽（AC632N_1..20），与模式分发无关。
- `extracted/decrypted/hid_reports.bin`（316B: gamepad ID1+keyboard ID2 复合）、`key_table.bin`、`consumer_table.bin`（4 条媒体键）为另一层配置表，本轮未用。

### 1.11.3 §1.9.5 UUID 重定向方案的否决（重要）

~~把 reader 比较操作数 FE3F/FE40 改成 FE1A~~ **方向反了**：链是"首个匹配生效"，改后 (a) 键盘模式 FE1A 会先命中 reader case（0x7142 早于 keyboard case 0x71A4），(b) reader 槽位 FE3F/FE40 匹配不到任何 case 落 default——结果是弄坏 reader 而不是转换它。**正确策略：保留 reader 的 UUID 比较，只替换 reader case 体的输出常量。**

### 1.11.4 已产出补丁固件（`release/firmware/L1161_reader2keyboard.ufw`）

| # | app.bin 偏移 | 旧 → 新 | 效果 |
| --- | --- | --- | --- |
| 1 | 0x7130 | `e6 12 e2 01` → `0b 13 e2 01` | reader 槽位广播名 → IINE_keyboard |
| 2 | 0xABF8 | `2c 29 e2 01` → `2a 27 e2 01` | reader 槽位 HID 映射 → 键盘描述符 |

- 均为 6B ldimm32 立即数等长替换；补丁点旧字节先校验后写入。
- 重打包：app.bin 目录 hash 高 16 位 38ee→6bfa（CRC16-XMODEM 重算），低 16 位保留；cfg_tool.bin hash 不变；Copy B 同步。
- 无修改往返复测 = 原文件 sha256 完全一致（73005e7c…）✅；补丁后回读解密验证两处落位 ✅。
- 工具：`tools/make_reader2kb.py`（一键补丁+重打包+回读验证）、`tools/roundtrip_check.py`。

### 1.11.5 明确不补/待实机测试

- **不补**：name 函数 reader UUID 比较（保留可达性）；4 处 FB 家族 FE3F 运行时分发（改操作数会反向波及键盘模式，改分支目标需先破 rel24 编码）；外观 0x03C5（键盘模式本来就广播 0x03C2）；GATT 表 FE40 项（多余服务无害）。
- **待实测**：reader 槽位切到 keyboard 后按键是否真出键盘码。若仍走 reader 输入路径（mt 滑动/消费键），需回来破解 0x23F2C 等 4 处 FB 分发的分支目标（指向 keyboard 处理体）。
- 回滚：刷回 `extracted/L1161_firmware/L1161_L1162_IINE-reader.ufw` 原厂包即可。
- 风险不变：ufw 低 16 位 hash 为私有算法，若升级程序校验则拒绝升级（安全失败，不烧写）。
