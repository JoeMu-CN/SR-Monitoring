import {useEffect, useState} from 'react';

/**
 * 当前是否处于深色主题。
 *
 * 主题由 App / SettingsModal 写成 <html class="dark">，这里只监听该 class，
 * 供需要按主题切换色值的地方（Leaflet 底图、内联 SVG、图表调色板）使用；
 * 纯样式差异一律用 CSS 的 dark: 变体或主题变量表达。
 */
const readIsDark = (): boolean => (
  typeof document !== 'undefined' && document.documentElement.classList.contains('dark')
);

export const useIsDarkTheme = (): boolean => {
  const [isDark, setIsDark] = useState(readIsDark);

  useEffect(() => {
    const root = document.documentElement;
    setIsDark(root.classList.contains('dark'));
    const observer = new MutationObserver(() => setIsDark(root.classList.contains('dark')));
    observer.observe(root, {attributes: true, attributeFilter: ['class']});
    return () => observer.disconnect();
  }, []);

  return isDark;
};
