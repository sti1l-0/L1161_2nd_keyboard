import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'com.l1161.configurator',
  appName: 'L1161配置器',
  webDir: 'dist',
  server: {
    androidScheme: 'https',
  },
};

export default config;
