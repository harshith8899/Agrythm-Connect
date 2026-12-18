import { useState, useEffect, useCallback } from 'react';

const STORAGE_KEY = 'agrythm_ui_mode'; // 'auto' | 'mobile' | 'desktop'
const MOBILE_QUERY = '(max-width: 767px)';

/**
 * Separates the Mobile App UI from the Desktop Website Dashboard.
 * Automatically picks Mobile on phone viewports (< 768px) or lets the user switch views explicitly.
 */
export function useViewportMode() {
  const [autoMobile, setAutoMobile] = useState(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false;
    return window.matchMedia(MOBILE_QUERY).matches;
  });

  const [overrideMode, setOverrideMode] = useState(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === 'mobile' || saved === 'desktop' || saved === 'auto') return saved;
    } catch {
      // ignore storage access issues
    }
    return 'auto';
  });

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return undefined;
    const mq = window.matchMedia(MOBILE_QUERY);
    const onChange = (e) => setAutoMobile(e.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  const setViewMode = useCallback((nextMode) => {
    setOverrideMode(nextMode);
    try {
      if (nextMode === 'auto') localStorage.removeItem(STORAGE_KEY);
      else localStorage.setItem(STORAGE_KEY, nextMode);
    } catch {
      // ignore
    }
  }, []);

  const isMobileView = overrideMode === 'mobile' ? true : overrideMode === 'desktop' ? false : autoMobile;

  return {
    isMobileView,
    autoMobile,
    overrideMode,
    setViewMode,
    switchToMobile: () => setViewMode('mobile'),
    switchToWebsite: () => setViewMode('desktop'),
    resetAutoView: () => setViewMode('auto'),
  };
}
