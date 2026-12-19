# L1161 固件修改与重打包指南

## 核心结论

**可以"改回去"** —— 通过**二进制补丁 + 重新加密**（不需要源码/编译器）。
cd03 是自逆流密码，解密→改字节→重加密是精确可逆的（round-trip 已验证）。

## 工具链

```
tools/cd03.py            cd03 流密码 + 密钥推导
tools/ufw_decrypt.py     解密器（全部区域）
tools/ufw_rebuild.py     修改+重打包器（自动重算目录 hash）
tools/pi32_disasm.py     PI32 反汇编（SDK clang+objdump）
tools/pi32_smart_disasm.py  PI32 智能反汇编（识别内联地址）
```

## 重打包流程

```python
import sys
sys.path.insert(0, 'tools')
from ufw_rebuild import rebuild

def patch(app_area, preOTA, endA):
    """修改解密后的内容, 返回三个区域的字节"""
    # 例: 修改 app.bin (app_area 偏移 0x120) 第一个字节
    app_area[0x120] = 0xef
    return app_area, preOTA, endA

rebuild('原始.ufw', '修改后.ufw', patch)
```

**自动处理**：
- 重新加密所有区域（cd03 分块, state=(offset>>2)^0x190D）
- 更新 Copy B（= Copy A 加密副本）
- 更新 app 目录 hash（高 16 位 = CRC16-XMODEM 自动重算，低 16 位保留）
- 尾部 key_block/CRC16 不变

## 已验证

- 未修改时重打包 → 输出与原始**完全一致**（Copy A/B 双区正确处理）
- 修改 1 字节 → hash 正确更新 (0x38ee7e39 → 0xdb777e39, crc16 匹配)
- 全部区域解密 round-trip OK
- Copy B 同步修改，但保留其特有字段（VM@0x33100/PRCT 等双区地址）

## 注意事项

1. **低 16 位 hash 算法未知**：已确认高 16 位 = CRC16-XMODEM(内容)，低 16 位算法未确定（cfg_tool=0x31a8, app.bin=0x7e39）。若设备校验低 16 位且算法未知，修改后可能拒绝启动。**建议先在设备上小范围测试**。
2. **VM 覆盖问题**：若设备已用官方 App/命令设置过参数（写入 VM），改固件默认值可能不生效（VM 优先）。需先清 VM（set_restore 命令）或改 VM 数据。
3. **刷机风险**：刷改过的固件有变砖风险，建议保留原固件备份 + 确认进入升级模式的方法（配对+B 键 2 秒）。

## iOS 翻页参数（已确认存在，待定位默认值）

```
配置参数（BLE 命令接口可改）:
  mode / att / r / t / k / x / y      ← 鼠标移动参数
  ios_ver / ios_x / ios_y             ← iOS 专用偏移
  andr_x / andr_y                     ← Android 偏移
  times / period / sidx / sidy        ← 移动节奏
  simulate_touch / curvet_screen / screen_dir  ← 触摸/屏幕选项

命令集: set/get_kb|mouse|cs|mt|xinput|dinput|sleep|screen|restore|info
```

**"单轴平滑"修改方向**：ios_x/ios_y 为翻页移动量（iOS 上"歪歪扭扭"源于双轴+手势识别）。
- 单轴：y 恒 0（或 x 恒 0）
- 平滑：由 times/period（次数/间隔）控制小步移动

## 备选路径（无刷机风险）

设备固件内置 BLE 供应商命令接口（command_frame，MTU 帧）。
逆向该协议后可直接在线改 ios_x/ios_y 等参数试验，无需刷机。
需要：连接设备抓 BLE GATT 服务 + 观察命令帧。
