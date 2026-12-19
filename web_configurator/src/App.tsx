import React, { useRef, useState } from 'react';
import {
  Battery,
  Bluetooth,
  Download,
  Gamepad2,
  Keyboard,
  Mouse,
  RefreshCw,
  RotateCcw,
  Save,
  Smartphone,
  Upload,
  Usb,
  Volume2,
  WifiOff,
  Wrench,
} from 'lucide-react';
import { L1161Client } from './protocol/client';
import {
  CS_KEYS,
  getPhysicalKeyLabel,
  inferModeFromName,
  KB_KEYS,
  MOUSE_BUTTONS,
  MT_MODES,
} from './protocol/keycodes';
import type { ConfigSection, DeviceConfig } from './protocol/types';
import { CapacitorBleTransport, isCapacitorNative } from './transport/capacitorBle';
import { DemoTransport } from './transport/demo';
import type { ITransport } from './transport/types';
import { isWebBluetoothSupported, WebBluetoothTransport } from './transport/webBluetooth';
import { isWebHidSupported, WebHidTransport } from './transport/webHid';

type TabId = 'kb' | 'cs' | 'mouse' | 'mt' | 'screen' | 'backup';

interface ToastState {
  type: 'info' | 'success' | 'error';
  text: string;
}

export function App() {
  const clientRef = useRef<L1161Client | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [connected, setConnected] = useState(false);
  const [busy, setBusy] = useState(false);
  const [transportName, setTransportName] = useState('');
  const [modeDesc, setModeDesc] = useState('');
  const [battery, setBattery] = useState<number | null>(null);
  const [config, setConfig] = useState<DeviceConfig | null>(null);
  const [activeTab, setActiveTab] = useState<TabId>('kb');
  const [csAsKeyboard, setCsAsKeyboard] = useState(true);
  const [toast, setToast] = useState<ToastState | null>(null);

  const isNative = isCapacitorNative();
  const bleSupported = isNative || isWebBluetoothSupported();
  const hidSupported = !isNative && isWebHidSupported();

  const showToast = (type: ToastState['type'], text: string) => {
    setToast({ type, text });
  };

  async function connectWith(transport: ITransport) {
    setBusy(true);
    showToast('info', '正在连接设备并读取全部配置...');
    try {
      await transport.connect();
      const client = new L1161Client(transport);
      clientRef.current = client;

      transport.onDisconnect?.(() => {
        setConnected(false);
        setBattery(null);
        showToast('error', '设备已断开连接');
      });

      const meta = (await transport.readDeviceMeta?.()) ?? { name: transport.name };
      setTransportName(meta.name);
      setModeDesc(inferModeFromName(meta.name, meta.pnpVid, meta.pnpPid));

      const bat = (await transport.readBattery?.()) ?? null;
      setBattery(bat);

      const all = await client.getAll();
      setConfig(all);
      setConnected(true);
      showToast('success', `已连接 ${meta.name}，配置读取完成`);
    } catch (err) {
      await transport.disconnect().catch(() => {});
      showToast('error', err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function handleDisconnect() {
    setBusy(true);
    try {
      clientRef.current?.dispose();
      await clientRef.current?.transport.disconnect();
      clientRef.current = null;
      setConnected(false);
      setConfig(null);
      setBattery(null);
      setTransportName('');
      setModeDesc('');
      showToast('info', '已断开设备');
    } finally {
      setBusy(false);
    }
  }

  async function handleReload() {
    if (!clientRef.current) return;
    setBusy(true);
    try {
      const all = await clientRef.current.getAll();
      setConfig(all);
      const bat = (await clientRef.current.transport.readBattery?.()) ?? null;
      if (bat !== null) setBattery(bat);
      showToast('success', '已重新从设备读取最新配置');
    } catch (err) {
      showToast('error', err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function saveSection(section: ConfigSection) {
    if (!clientRef.current || !config) return;
    setBusy(true);
    showToast('info', `正在写入 ${section} 并回读校验...`);
    try {
      await clientRef.current.setSection(section, config[section]);
      const verified = await clientRef.current.getSection(section);
      setConfig((prev) => (prev ? { ...prev, [section]: verified } : prev));
      showToast('success', `${section} 已写入并回读确认`);
    } catch (err) {
      showToast('error', `写入失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  function handleExportJson() {
    if (!config) return;
    const payload = {
      _meta: {
        tool: 'l1161-web-configurator',
        exportedAt: new Date().toISOString(),
        device: transportName,
      },
      ...config,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `l1161_backup_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.json`;
    a.click();
    URL.revokeObjectURL(url);
    showToast('success', '配置已导出为 JSON 文件');
  }

  async function handleImportJson(ev: React.ChangeEvent<HTMLInputElement>) {
    const file = ev.target.files?.[0];
    ev.target.value = '';
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text) as Partial<DeviceConfig>;
      if (!parsed.kb && !parsed.cs && !parsed.mouse && !parsed.mt && !parsed.screen) {
        throw new Error('JSON 中未找到有效的 L1161 配置节');
      }
      setConfig((prev) => ({
        info: parsed.info ?? prev?.info ?? {},
        kb: parsed.kb ?? prev?.kb ?? [],
        cs: parsed.cs ?? prev?.cs ?? [],
        mouse: parsed.mouse ?? prev?.mouse ?? [],
        mt: parsed.mt ?? prev?.mt ?? [],
        screen: parsed.screen ?? prev?.screen ?? [],
        sleep: parsed.sleep ?? prev?.sleep ?? [],
      }));
      showToast('info', '已加载 JSON 到界面（请点击各节的「保存到设备」写入硬件）');
    } catch (err) {
      showToast('error', `导入失败：${err instanceof Error ? err.message : String(err)}`);
    }
  }

  async function handleRestoreFactory() {
    if (!clientRef.current) return;
    if (!window.confirm('确认要恢复出厂设置吗？这会覆盖笔内所有自定义按键与翻页参数。')) {
      return;
    }
    setBusy(true);
    try {
      await clientRef.current.restoreFactory();
      const all = await clientRef.current.getAll();
      setConfig(all);
      showToast('success', '已恢复出厂设置并重新读取配置');
    } catch (err) {
      showToast('error', `恢复失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="app">
      <header className="header">
        <div className="title-group">
          <h1>
            <Gamepad2 size={22} />
            L1161 蓝牙翻页笔配置器
          </h1>
          <p>纯前端 JoyMi v2 协议 · 支持电脑 USB/BLE、Android BLE 与 iOS (Bluefy / Capacitor)</p>
        </div>

        <div className="status-bar">
          <span className={`badge ${connected ? 'ok' : 'warn'}`}>
            {connected ? `已连接 · ${transportName}` : '未连接设备'}
          </span>
          {battery !== null && (
            <span className="badge ok">
              <Battery size={14} />
              {battery}%
            </span>
          )}
          {modeDesc && <span className="badge">{modeDesc}</span>}
        </div>
      </header>

      {toast && (
        <div className={`toast ${toast.type}`}>
          <span>{toast.text}</span>
          <button className="btn sm" onClick={() => setToast(null)}>
            关闭
          </button>
        </div>
      )}

      <section className="connect-panel">
        <div className="btn-row">
          {!connected ? (
            <>
              <button
                className="btn primary"
                disabled={busy || !bleSupported}
                onClick={() =>
                  connectWith(isNative ? new CapacitorBleTransport() : new WebBluetoothTransport())
                }
              >
                <Bluetooth size={16} />
                {isNative ? '蓝牙连接 (直连已配对/扫描)' : '蓝牙连接 (BLE)'}
              </button>
              <button
                className="btn primary"
                disabled={busy || !hidSupported}
                onClick={() => connectWith(new WebHidTransport())}
              >
                <Usb size={16} />
                有线连接 (USB HID)
              </button>
              <button
                className="btn"
                disabled={busy}
                onClick={() => connectWith(new DemoTransport())}
              >
                <Wrench size={16} />
                离线模拟预览
              </button>
            </>
          ) : (
            <>
              <button className="btn" disabled={busy} onClick={handleReload}>
                <RefreshCw size={16} />
                重新读取
              </button>
              <button className="btn danger" disabled={busy} onClick={handleDisconnect}>
                <WifiOff size={16} />
                断开连接
              </button>
            </>
          )}
        </div>

        {!bleSupported && (
          <div className="hint-box">
            当前浏览器不支持 Web Bluetooth。如果你在 <strong>iPhone / iPad</strong> 上使用，请用
            App Store 中的 <strong>Bluefy</strong> 浏览器打开本页面，或使用后续打包的自签名 iOS
            App。
          </div>
        )}
      </section>

      {config && (
        <>
          <nav className="tabs">
            <button
              className={`tab ${activeTab === 'kb' ? 'active' : ''}`}
              onClick={() => setActiveTab('kb')}
            >
              <Keyboard size={15} />
              键盘 (kb)
            </button>
            <button
              className={`tab ${activeTab === 'cs' ? 'active' : ''}`}
              onClick={() => setActiveTab('cs')}
            >
              <Volume2 size={15} />
              媒体键 (cs)
            </button>
            <button
              className={`tab ${activeTab === 'mouse' ? 'active' : ''}`}
              onClick={() => setActiveTab('mouse')}
            >
              <Mouse size={15} />
              鼠标 (mouse)
            </button>
            <button
              className={`tab ${activeTab === 'mt' ? 'active' : ''}`}
              onClick={() => setActiveTab('mt')}
            >
              <Smartphone size={15} />
              触控滑动 (mt)
            </button>
            <button
              className={`tab ${activeTab === 'screen' ? 'active' : ''}`}
              onClick={() => setActiveTab('screen')}
            >
              <Wrench size={15} />
              翻页屏幕 (screen)
            </button>
            <button
              className={`tab ${activeTab === 'backup' ? 'active' : ''}`}
              onClick={() => setActiveTab('backup')}
            >
              <Save size={15} />
              休眠与备份
            </button>
          </nav>

          {activeTab === 'kb' && (
            <section className="card">
              <div className="card-header">
                <h2>键盘按键映射 (kb)</h2>
                <button
                  className="btn primary sm"
                  disabled={busy}
                  onClick={() => saveSection('kb')}
                >
                  <Save size={15} />
                  保存并回读校验
                </button>
              </div>
              <div className="entry-list">
                {config.kb.map((item, idx) => (
                  <div className="entry-row" key={item.key}>
                    <div>
                      <div className="entry-key">{getPhysicalKeyLabel(item.key)}</div>
                      <div className="entry-sub">
                        固件保留字节: 0x{item.kb[2].toString(16).padStart(2, '0')}
                      </div>
                    </div>
                    <div className="fields">
                      <div className="field">
                        <label>主键码</label>
                        <select
                          value={item.kb[0]}
                          onChange={(e) => {
                            const val = Number(e.target.value);
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.kb];
                              next[idx] = { ...item, kb: [val, item.kb[1], item.kb[2]] };
                              return { ...prev, kb: next };
                            });
                          }}
                        >
                          {Object.entries(KB_KEYS).map(([code, label]) => (
                            <option key={code} value={code}>
                              {label} (0x{Number(code).toString(16).padStart(2, '0')})
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="field">
                        <label>次键码 / 修饰键</label>
                        <select
                          value={item.kb[1]}
                          onChange={(e) => {
                            const val = Number(e.target.value);
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.kb];
                              next[idx] = { ...item, kb: [item.kb[0], val, item.kb[2]] };
                              return { ...prev, kb: next };
                            });
                          }}
                        >
                          {Object.entries(KB_KEYS).map(([code, label]) => (
                            <option key={code} value={code}>
                              {label} (0x{Number(code).toString(16).padStart(2, '0')})
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {activeTab === 'cs' && (
            <section className="card">
              <div className="card-header">
                <h2>{csAsKeyboard ? '第二键盘映射 (IINE_phone · v4 全功能键盘)' : '消费者 / 媒体键映射 (cs)'}</h2>
                <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                  <button
                    className="btn ghost sm"
                    onClick={() => setCsAsKeyboard((v) => !v)}
                  >
                    {csAsKeyboard ? '切换为原厂媒体键' : '切换为第二键盘模式'}
                  </button>
                  <button
                    className="btn primary sm"
                    disabled={busy}
                    onClick={() => saveSection('cs')}
                  >
                    <Save size={15} />
                    保存并回读校验
                  </button>
                </div>
              </div>
              <div className="entry-list">
                {[0, 1, 16, 17, 18, 19].map((physKey) => {
                  const existing = config.cs.find((e) => e.key === physKey);
                  const csVal = existing ? existing.cs : 0;
                  const mod = csVal & 0xff;
                  const keycode = (csVal >> 8) & 0xff;
                  const updateCsKey = (nextVal: number) => {
                    setConfig((prev) => {
                      if (!prev) return prev;
                      const map = new Map(prev.cs.map((e) => [e.key, e.cs]));
                      map.set(physKey, nextVal);
                      const next = [0, 1, 16, 17, 18, 19].map((k) => ({
                        key: k,
                        cs: map.get(k) ?? 0,
                      }));
                      return { ...prev, cs: next };
                    });
                  };
                  return (
                    <div className="entry-row" key={physKey}>
                      <div className="entry-key">{getPhysicalKeyLabel(physKey)}</div>
                      <div className="fields">
                        {csAsKeyboard ? (
                          <>
                            <div className="field">
                              <label>主键码</label>
                              <select
                                value={keycode}
                                onChange={(e) => {
                                  const nextKey = Number(e.target.value) & 0xff;
                                  updateCsKey((nextKey << 8) | mod);
                                }}
                              >
                                {Object.entries(KB_KEYS).map(([code, label]) => (
                                  <option key={code} value={code}>
                                    {label} (0x{Number(code).toString(16).padStart(2, '0')})
                                  </option>
                                ))}
                              </select>
                            </div>
                            <div className="field">
                              <label>修饰键</label>
                              <select
                                value={mod}
                                onChange={(e) => {
                                  const nextMod = Number(e.target.value) & 0xff;
                                  updateCsKey((keycode << 8) | nextMod);
                                }}
                              >
                                <option value={0x00}>无</option>
                                <option value={0x01}>LCtrl</option>
                                <option value={0x02}>LShift</option>
                                <option value={0x04}>LAlt</option>
                                <option value={0x08}>LWin / Cmd</option>
                                <option value={0x03}>Ctrl + Shift</option>
                                <option value={0x05}>Ctrl + Alt</option>
                                <option value={0x06}>Shift + Alt</option>
                              </select>
                            </div>
                          </>
                        ) : (
                          <div className="field">
                            <label>媒体功能</label>
                            <select
                              value={csVal}
                              onChange={(e) => updateCsKey(Number(e.target.value))}
                            >
                              {Object.entries(CS_KEYS).map(([code, label]) => (
                                <option key={code} value={code}>
                                  {label} (0x{Number(code).toString(16).padStart(2, '0')})
                                </option>
                              ))}
                            </select>
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {activeTab === 'mouse' && (
            <section className="card">
              <div className="card-header">
                <h2>鼠标映射 (mouse)</h2>
                <button
                  className="btn primary sm"
                  disabled={busy}
                  onClick={() => saveSection('mouse')}
                >
                  <Save size={15} />
                  保存并回读校验
                </button>
              </div>
              <div className="entry-list">
                {config.mouse.map((item, idx) => (
                  <div className="entry-row" key={item.key}>
                    <div className="entry-key">{getPhysicalKeyLabel(item.key)}</div>
                    <div className="fields">
                      <div className="field">
                        <label>按键</label>
                        <select
                          value={item.but}
                          onChange={(e) => {
                            const val = Number(e.target.value);
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.mouse];
                              next[idx] = { ...item, but: val };
                              return { ...prev, mouse: next };
                            });
                          }}
                        >
                          {Object.entries(MOUSE_BUTTONS).map(([code, label]) => (
                            <option key={code} value={code}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="field">
                        <label>X 偏移</label>
                        <input
                          type="number"
                          value={item.x}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.mouse];
                              next[idx] = { ...item, x: val };
                              return { ...prev, mouse: next };
                            });
                          }}
                        />
                      </div>
                      <div className="field">
                        <label>Y 偏移</label>
                        <input
                          type="number"
                          value={item.y}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.mouse];
                              next[idx] = { ...item, y: val };
                              return { ...prev, mouse: next };
                            });
                          }}
                        />
                      </div>
                      <div className="field">
                        <label>滚轮 (w)</label>
                        <input
                          type="number"
                          value={item.w}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.mouse];
                              next[idx] = { ...item, w: val };
                              return { ...prev, mouse: next };
                            });
                          }}
                        />
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {activeTab === 'mt' && (
            <section className="card">
              <div className="card-header">
                <h2>触控与滑动翻页 (mt)</h2>
                <button
                  className="btn primary sm"
                  disabled={busy}
                  onClick={() => saveSection('mt')}
                >
                  <Save size={15} />
                  保存并回读校验
                </button>
              </div>
              <div className="entry-list">
                {config.mt.map((item, idx) => (
                  <div className="entry-row" key={item.key}>
                    <div className="entry-key">{getPhysicalKeyLabel(item.key)}</div>
                    <div className="fields">
                      <div className="field">
                        <label>模式</label>
                        <select
                          value={item.mode}
                          onChange={(e) => {
                            const val = Number(e.target.value);
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.mt];
                              next[idx] = { ...item, mode: val };
                              return { ...prev, mt: next };
                            });
                          }}
                        >
                          {Object.entries(MT_MODES).map(([code, label]) => (
                            <option key={code} value={code}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="field">
                        <label>X 坐标 (0-4095)</label>
                        <input
                          type="number"
                          value={item.x}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.mt];
                              next[idx] = { ...item, x: val };
                              return { ...prev, mt: next };
                            });
                          }}
                        />
                      </div>
                      <div className="field">
                        <label>Y 坐标 (0-4095)</label>
                        <input
                          type="number"
                          value={item.y}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.mt];
                              next[idx] = { ...item, y: val };
                              return { ...prev, mt: next };
                            });
                          }}
                        />
                      </div>
                      <div className="field">
                        <label>水平步进 (sidx)</label>
                        <input
                          type="number"
                          value={item.sidx}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.mt];
                              next[idx] = { ...item, sidx: val };
                              return { ...prev, mt: next };
                            });
                          }}
                        />
                      </div>
                      <div className="field">
                        <label>垂直步进 (sidy)</label>
                        <input
                          type="number"
                          value={item.sidy}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.mt];
                              next[idx] = { ...item, sidy: val };
                              return { ...prev, mt: next };
                            });
                          }}
                        />
                      </div>
                      <div className="field">
                        <label>次数 (times)</label>
                        <input
                          type="number"
                          value={item.times}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.mt];
                              next[idx] = { ...item, times: val };
                              return { ...prev, mt: next };
                            });
                          }}
                        />
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {activeTab === 'screen' && (
            <section className="card">
              <div className="card-header">
                <h2>翻页屏幕参数 (screen)</h2>
                <div className="btn-row">
                  <button
                    className="btn sm"
                    disabled={busy || !config.screen.length}
                    onClick={() => {
                      setConfig((prev) => {
                        if (!prev) return prev;
                        return {
                          ...prev,
                          screen: prev.screen.map((s) => ({ ...s, ios_y: 0 })),
                        };
                      });
                      showToast('info', '已将 ios_y 设为 0（单轴翻页），请点击右侧「保存」生效');
                    }}
                  >
                    一键修复 iOS 歪斜 (ios_y=0)
                  </button>
                  <button
                    className="btn primary sm"
                    disabled={busy}
                    onClick={() => saveSection('screen')}
                  >
                    <Save size={15} />
                    保存并回读校验
                  </button>
                </div>
              </div>
              <div className="entry-list">
                {config.screen.map((item, idx) => (
                  <div className="entry-row" key={idx}>
                    <div className="entry-key">屏幕参数组 #{idx + 1}</div>
                    <div className="fields">
                      <div className="field">
                        <label>iOS 版本 (ios_ver)</label>
                        <input
                          type="number"
                          value={item.ios_ver}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.screen];
                              next[idx] = { ...item, ios_ver: val };
                              return { ...prev, screen: next };
                            });
                          }}
                        />
                      </div>
                      <div className="field">
                        <label>iOS X (ios_x)</label>
                        <input
                          type="number"
                          value={item.ios_x}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.screen];
                              next[idx] = { ...item, ios_x: val };
                              return { ...prev, screen: next };
                            });
                          }}
                        />
                      </div>
                      <div className="field">
                        <label>iOS Y (ios_y)</label>
                        <input
                          type="number"
                          value={item.ios_y}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.screen];
                              next[idx] = { ...item, ios_y: val };
                              return { ...prev, screen: next };
                            });
                          }}
                        />
                      </div>
                      <div className="field">
                        <label>Android X (andr_x)</label>
                        <input
                          type="number"
                          value={item.andr_x}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.screen];
                              next[idx] = { ...item, andr_x: val };
                              return { ...prev, screen: next };
                            });
                          }}
                        />
                      </div>
                      <div className="field">
                        <label>Android Y (andr_y)</label>
                        <input
                          type="number"
                          value={item.andr_y}
                          onChange={(e) => {
                            const val = Number(e.target.value) || 0;
                            setConfig((prev) => {
                              if (!prev) return prev;
                              const next = [...prev.screen];
                              next[idx] = { ...item, andr_y: val };
                              return { ...prev, screen: next };
                            });
                          }}
                        />
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {activeTab === 'backup' && (
            <section className="card">
              <div className="card-header">
                <h2>休眠时间与配置备份</h2>
              </div>

              {config.sleep.length > 0 && (
                <div className="entry-row" style={{ marginBottom: 16 }}>
                  <div className="entry-key">自动休眠 (分钟)</div>
                  <div className="fields">
                    <div className="field">
                      <label>未连接休眠 (discon)</label>
                      <input
                        type="number"
                        value={config.sleep[0].discon}
                        onChange={(e) => {
                          const val = Number(e.target.value) || 0;
                          setConfig((prev) =>
                            prev
                              ? { ...prev, sleep: [{ ...prev.sleep[0], discon: val }] }
                              : prev,
                          );
                        }}
                      />
                    </div>
                    <div className="field">
                      <label>已连接休眠 (con)</label>
                      <input
                        type="number"
                        value={config.sleep[0].con}
                        onChange={(e) => {
                          const val = Number(e.target.value) || 0;
                          setConfig((prev) =>
                            prev ? { ...prev, sleep: [{ ...prev.sleep[0], con: val }] } : prev,
                          );
                        }}
                      />
                    </div>
                    <div className="field" style={{ justifyContent: 'flex-end' }}>
                      <button
                        className="btn primary sm"
                        disabled={busy}
                        onClick={() => saveSection('sleep')}
                      >
                        <Save size={15} />
                        保存休眠设置
                      </button>
                    </div>
                  </div>
                </div>
              )}

              <div className="btn-row">
                <button className="btn" onClick={handleExportJson}>
                  <Download size={16} />
                  导出配置备份 (JSON)
                </button>
                <button className="btn" onClick={() => fileInputRef.current?.click()}>
                  <Upload size={16} />
                  导入配置备份 (JSON)
                </button>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="application/json"
                  style={{ display: 'none' }}
                  onChange={handleImportJson}
                />
                <button className="btn danger" disabled={busy} onClick={handleRestoreFactory}>
                  <RotateCcw size={16} />
                  恢复出厂设置
                </button>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
