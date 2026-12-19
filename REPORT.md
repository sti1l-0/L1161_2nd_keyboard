# L1161 蓝牙翻页笔（IINE-reader）固件逆向分析报告 — 最终版

## 1. 设备与芯片

| 项目 | 内容 |
|---|---|
| 设备型号 | L1161 / L1162 |
| 蓝牙名 | IINE-reader（配 阅星瞳 阅读器） |
| 主控 | **杰理 Jieli AC632N**（BLE SoC，PI32 = RISC-V RV32IMC 变体核） |
| 应用 | 杰理 AC63 SDK **apps/hid** 演示工程 + IINE 定制（zhuhai_jieli / hid_mouse） |
| 编译信息 | BTCTRLER-@20241105-$2db2c60；UPDATE-@20221123-$330d72d |
| 固件 | L1161_L1162_IINE-reader.ufw（645184 字节） |
| USB | VID 0x0932 / PID 0x0004，序列号 00006F64096B22E7 |

---

## 2. 加密完全破解（cd03 + 分块状态）

### 2.1 算法（已从升级工具 1.4.40 逆向并验证）

```
cd03 流密码 (jl_crypto::cd03_crc_encode @ 0x439c60):
  state(16bit); buf[0] ^= state&0xff
  之后: state, ks = step(state); buf[i] ^= ks
  step: t = ((bh>>7)&1) ^ 0x10
        new_lo = ((((t&1)<<3)^bh)<<1) | ((bl>>7)&1)
        new_hi = ((((t&1)<<4)^bl)<<1) | (t&1)

密钥推导 (jl_key::byteArrayDataToKey @ 0x438190):
  s = sum(key_block[0:16]) & 0xff;  cl = 0x55 if s<=0x10 elif s>=0xe0: 0xaa else s
  state = Σ bit i where (key_block[15-i]^key_block[16+i]) < cl
  尾部密钥块 → state = 0x190D
```

### 2.2 关键突破：分块解码规则

`JL_PACKAGE_FORMAT_COMMON::decrypt` 按 **0x20 字节块** 解码，每块 cd03 初始状态：

```
state(块) = (块起始偏移 >> 2) ^ 0x190D
```

| 区域 | 偏移基准 | 内容 | 状态 |
|---|---|---|---|
| 0x0000-0x0040 文件头 | 连续流 | 大小 0x9D840 / AC632N / 跳转 0x200 | 0xFFFF |
| 0x2400-0x340BA **Copy A 主固件** | 区域内 0 起 | **app 区域**：目录+VM+app 代码 | 0x20块 ^0x190D |
| 0x34400-0x346C0 | 文件绝对偏移 | **[EXTRA_CFG_PARAM] 配置文本** | 0x20块 ^0x190D |
| 0x6A400-0x6BA00 | 文件绝对偏移 | cfg_tool 数据（RAC630N-v0.01-cfg_tool-v0.05） | 0x20块 ^0x190D |
| 0x6BA60-0x9D7F0 Copy B | 区域内 0 起 | = Copy A 副本 | 0x20块 ^0x190D |

> 之前的误区：以为整个文件是"连续流"或"每块同状态"。实际是**每 0x20 字节块独立**，状态随块偏移每块 +8（0x20>>2）再异或 0x190D。

### 2.3 解出的配置文本（0x34400 区）

```
[EXTRA_CFG_PARAM]  NEW_FLASH_FS=YES; CHIP_NAME=AC632N; PID=jm832; VID=GPM;
ENTRY=0x1e00120;  DOWNLOAD_MODEL=USB;
[SYS_CFG_PARAM]   SPI=2_3_0_0; UTTX=PA05; UTBD=1000000; UTRX=PP00; RESET=PB01_08_0;
UPDATE_JUMP=0; EOFFSET=0;
[RESERVED_CONFIG] BTIF/EXIF=0x1000@AUTO; USERIF=0x2000@0x7D000; PRCT=CODE_LEN; VM=8K;
[BURNER_CONFIG]   SIZE=32;
[TOOL_CONFIG]     1TO2_MIN_VER=2.26.1; 1TO8_MIN_VER=3.1.8;
```

---

## 3. app 区域（主固件）内容 — 完全解密

### 3.1 闪存布局（app_area_head 目录，偏移 0x2400 起）

```
app_area_head @flash 0x01E00120 len 0x30C9A  ← 整个 app 区域
app.bin      @0x120 (相对) len 0x308A8      ← app 主代码
cfg_tool.bin @0x309C8 len 0x2D2
VM           @0x34000 len 0x47000
PRCT/CODE    len 0x34000
BTIF/EXIF/USERIF (蓝牙/扩展/用户信息区)
```

### 3.2 HID 设备模式（设备类型表 @0x236e6）

**IINE_reader / Xbox Wireless Controller / IINE_keyboard / IINE_mouse / IINE_phone / IINE_control**

### 3.3 BLE HID 报告描述符（app 代码区）

| 报告 | ID | 内容 |
|---|---|---|
| 键盘 | 2 | 8 修饰键 + 6 按键码 + LED |
| 鼠标 | 4 | **5 按键 + 16bit 相对 X/Y + 8bit 滚轮** |
| 消费键 | 1 | 16 个媒体键：POWER/MENU/SCAN_NEXT(0xB5)/SCAN_PREV(0xB6)/VOL_UP(0xE9)/VOL_DOWN(0xEA)/MUTE/PLAY_PAUSE 等 |
| 消费键2 | 5 | 16bit 消费码 + 数字化仪 |
| 数字化仪 | 6 | Tip/InRange |

消费键表（0x22BA0）：`0xE9 音量+/0xEA 音量-/0xB6 上一曲/0xB5 下一曲`（ScanNext/Prev 常用于翻页）

### 3.4 iOS/Android 翻页配置（关键！）

```
ios:  is_ios=%d, curvet_screen=%d, screen_dir=%d, version=V%d.%d
mode=%x, att=%x, r=%4x, t=%4x, k=%8x, x=%3x, y=%3x      ← 鼠标移动参数
%2d: ios_x=%d, ios_y=%d, andr_x=%d, andr_y=%d
hdmi=%d, simulate_touch=%d                              ← 可模拟触摸！
screen:%d %d, hdim screen:%d %d
```

**翻页机制**：设备发送**相对鼠标移动**（x/y 偏移），且 iOS 与 Android 用**不同偏移值**（ios_x/ios_y vs andr_x/andr_y），并按 ios_ver 检测 iOS 版本、curvet_screen/screen_dir 适配屏幕方向。

### 3.5 BLE 供应商命令接口（无需官方 App 即可配置！）

```
命令集：set/get_kb | set/get_mouse | set/get_cs | set/get_mt |
        set/get_xinput | set/get_dinput | set/get_sleep | set/get_screen |
        set_restore | get_info | cmd | getkey | remap_key | all
参数：  map fn but mode times period sidx sidy discon
        ios_ver ios_x ios_y andr_x andr_y mode_name version clock uart
帧协议：command_frame_rx/tx（BLE GATT 供应商服务，MTU 帧，含 CRC）
```

---

## 4. 你关心的两个问题的答案

### 4.1 iOS 翻页"不流畅、歪歪扭扭"的根因

固件用**鼠标相对移动**（x/y 偏移）实现翻页，iOS/Android 用不同偏移量（ios_x/ios_y/andr_x/andr_y），还有 `simulate_touch`（模拟触摸）与 `curvet_screen`（曲面屏）、`screen_dir`（屏幕方向）选项。iOS 上小段鼠标移动会被阅星瞳 app 当作**手势/滑动**识别，偏移不匹配就产生"歪歪扭扭"。

**修复路径**（按成本从低到高）：
1. **改配置**（若命令接口可达）：调整 ios_x/ios_y/mode/x/y 使单次翻页成为干净的单轴移动；或切到 `simulate_touch` 模式让阅读器按触摸处理。
2. **改固件**：把翻页从"鼠标移动"改成**键盘 PageUp/PageDown**（键盘报告 ID2）或**消费键 SCAN_NEXT/SCAN_PREV**（消费报告 ID1 已有这两个 usage）——iOS 阅读器对这两类按键通常有原生翻页支持，稳定且无手势问题。改的是 app 代码里的按键→HID 报文映射（键表 @0x22300 + 消费键表 @0x22BA0）。

### 4.2 自定义按键分配（不依赖官方 App）

固件内已有**完整的按键重映射命令接口**（BLE 供应商服务，`remap_key`/`set_kb`/`set_mouse`/`set_cs`/`set_mt` 等 + 参数 map/fn/but/mode/times/period...）。三种途径：
1. **逆向 BLE 命令协议**：连上设备的 BLE 供应商特征（RCSP vendor），按 command_frame 格式发 `remap_key` / `set_*` 命令即可在线改按键，无需官方 App。
2. **直接改固件键表**：修改解密后 app 代码中的键映射表（0x22300 区域，键码 0x39-0x85 的事件表）与消费键表（0x22BA0），重打包固件。
3. **换 HID 模式**：set_mt（多点触摸）模式本身带屏幕映射参数，可直接改触控行为。

---

## 5. 交付物

- `tools/cd03.py` — cd03 流密码 + 密钥推导（round-trip 验证）
- `tools/ufw_decrypt.py` — 完整解密器（头部/app区域/preOTA配置/endA/CopyB）
- `tools/ufw_parse.py` — UFW 结构解析（尾部密钥块/CRC/OTA 目录/双拷贝）
- `extracted/decrypted/` — 全部解密产物：
  - `app_area.bin`（203962B，app 区域，flash 0x01E00120）
  - `app.bin`（198824B，app 主代码）
  - `preOTA_cfg.bin`（704B，完整设备配置文本）
  - `endA.bin` / `copyB.bin` / `header.bin`
- 明文 OTA 固件（原分析）：ble_ota/edr_ota2/ble_app_ota/uart_user/usb_hid_ota .bin（PI32 代码，flash 0x01E00000）
- `REPORT.md` — 本报告

## 6. BLE 命令协议逆向（v2 成果）

### 6.0 v3 补充：PI32 代码基址修正与按键映射表解码

**代码基址修正**：app.bin 加载基址为 **0x1E00120**（即 ENTRY 地址），
而非 0x1E00000。修正后所有字符串指针引用完全对齐：

| 代码位置 | 加载的字符串 | 说明 |
|---|---|---|
| app 0x766e-0x7740 | set_kb/set_mouse/set_cs/set_mt/set_xinput/set_dinput/set_sleep/set_screen/set_restore | set 命令分发表 |
| app 0x7678/0x769c/0x76d2/0x7730 | fn/but/mode/ios_ver | 各 set 命令的参数名 |
| app 0x7842-0x78f2 | get_kb/all/get_mouse/get_cs/get_mt/get_xinput/get_dinput/get_sleep/get_screen/get_info | get 命令分发表 |
| app 0x9cda-0x9cf8 | x/y/mode/period/sidx/sidy | 鼠标移动参数组 |
| app 0x9b3e-0x9b56 | ios_ver/ios_x/ios_y/andr_x/andr_y | 屏幕翻页参数组 |

**按键映射表（固件默认值，app 0x2289c 起，6 字节/条目）**：

```
条目格式: [u16 类型][u8 修饰键][u8 键码][u16 保留] (键盘)
          [u16 类型][u16 用法] [u16 保留]      (消费键)
          [u16 类型][s16 偏移][u16 保留]      (滑动/鼠标)

类型 2 键盘  @0x2289c: Enter(0x28), Space(0x2C)          ← kb 模式默认
类型 2 键盘  @0x228fc: Up(0x52), Left(0x51), Down(0x50), Right(0x4F) ← 方向键
类型 3 滑动  @0x2295c: 值 1, 2                            ← 翻页滑动动作
类型 3 鼠标  @0x229bc: -384/+640 (x), -448/+576 (y)      ← 鼠标移动偏移
类型 4 消费键(报告 0x22BA0 区): Vol+(0xE9), Vol-(0xEA), Prev(0xB6), Next(0xB5)
```

**get_screen 响应结构**（代码 0x8d1e 区域实证）：共 6 组 Item，
每组含 ios_x/ios_y/andr_x/andr_y —— 对应 6 种阅读器适配模式。

**交付物**：`pc_tool/l1161_tool.py` —— PC 端配置工具（详见 `pc_tool/README.md`）。

### 6.1 GATT 服务表（从固件属性表解析，app 偏移 0x220C4）

```
服务 0x1800 GAP      特征: 0x2A00 设备名 / 0x2A01 外观 / 0x2A04 连接参数
服务 0x1801 GATT     特征: 0x2A05 服务变更
服务 0x180A 设备信息  特征: 0x2A29 制造商(zhuhai_jieli) / 0x2A24 型号(hid_mouse) /
                    0x2A25 序列号(000000) / 0x2A26/27/28 版本(0.0.1) / 0x2A23 / 0x2A50 PnP
服务 0x180F 电池     特征: 0x2A19
服务 0x1812 HID     9 个报告特征 0x2A4D + 0x2A4B 报告映射 + 0x2A4E 协议模式 +
                    0x2A4A HID信息 + 0x2A4C 控制点 + 0x2902 CCCD + 0x2908 报告引用
服务 0xAE40 ★供应商  特征: 0xAE41 (WriteNoResp) + 0xAE42 (Notify) + CCCD
服务 0xAE00 ★供应商  特征: 0xAE01 (WriteNoResp) + 0xAE02 (Notify) + CCCD
```

### 6.2 命令帧格式（command_frame，已从 q32s 反汇编确认）

```
请求: [0]=0xB4 [1]=总长 [2]=flags [3]=类型 [4..]=文本负载 [末]=校验
响应: [0]=0xB5 (bit0 置位)
- frame[0] & ~1 == 0xB4  (0xB4 请求 / 0xB5 响应)
- frame[1] 总长度
- frame[2] bit7=续帧标志, 低7位=1
- frame[3] 类型: 0x12=命令 / 0xCC=扩展 / 1..31=命令开关表
- 负载: ASCII 文本命令
- 校验: 8位和 或 CRC16-XMODEM（查表法 0x1021，固件 0x69A4）
```

### 6.3 文本命令集（固件字符串确认）

```
get_info | get_kb | get_mouse | get_cs | get_mt | get_xinput | get_dinput |
get_sleep | get_screen | set_kb | set_mouse | set_cs | set_mt | set_xinput |
set_dinput | set_sleep | set_screen | set_restore | getkey | remap_key | cmd
参数: map fn but mode times period sidx sidy discon
      ios_ver ios_x ios_y andr_x andr_y mode_name version clock uart
响应: ret_kb / ret_mouse / ret_cs / ret_mt ...；
      "%d: ios_x=%d, ios_y=%d, andr_x=%d, andr_y=%d"
      "mode=%x,att=%x,r=%4x,t=%4x,k=%8x,x=%3x,y=%3x"
```

### 6.4 配置默认值 / 按键映射数据

- 键映射表（app 0x22300）：句柄 0x39-0x85 的 GATT 属性事件表（方向键→键盘 0x4F-0x52 箭头）
- 消费键表（app 0x22BA0）：`04 00 [usage] 00 00` — 0xE9 音量+/0xEA 音量-/0xB6 上一页/0xB5 下一页
- 多点触控表（app 0x22BF0）：屏幕坐标 2000x1500 / 2500x2200 等
- 帧缓冲：200 字节，MTU 分片，续帧重组

### 6.5 通道与协议归属（从处理器字符串确认）

- **0xAE00 服务** = Jieli **RCSP** 通道：0xAE01 写处理器日志 "[BLE_HOGP]rcsp_read"，
  帧魔数 **0xFE 0xDC 0xBA** + 16bit 长度 + 16bit 命令（固件 0x1972 校验，限长 0x214）。
  用于标准 JL 协议（固件升级、EQ、系统信息等）。
- **0xAE40 服务** = 自定义命令通道：0xAE41 写 + 0xAE42 通知，
  帧魔数 **0xB4/0xB5**（请求/响应，bit0 标志），type=0x12 文本命令。
- 设备信息：制造商 "zhuhai_jieli"，型号 "hid_mouse"，序列号 "000000"，版本 "0.0.1"。

### 6.6 工具

`tools/iine_ble_tool.py` — BLE 配置工具（bleak）：
```
python3 tools/iine_ble_tool.py <MAC> none ae00
python3 tools/iine_ble_tool.py <MAC> sum8  ae40
# 自动发现 0xAE00/0xAE40 供应商服务，发 0xB4 帧，收 0xB5 响应
```

## 7. 后续可做

1. **实机验证命令参数格式**：用 `pc_tool/l1161_tool.py` 连接设备，get_* 响应
   即为 set_* 参数格式模板（工具已内置自动探测/解析/映射解码）。
2. **恢复 PI32 精确反汇编**：安装杰理 LLVM pi32 工具链（clang -target pi32），
   可完整反编译 app.bin，精确定位翻页按键处理函数与全部配置默认值。
3. **制作定制固件**：改键表 + 翻页报文后，用升级工具（或逆向出的打包逻辑）
   重新打包 .ufw 烧录。
