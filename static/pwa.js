'use strict';

(() => {
  let installPrompt;
  const root = document.documentElement;
  const display = matchMedia('(display-mode: standalone)');
  const showInstall = () => root.classList.toggle('pwa-browser', !display.matches && !navigator.standalone);
  showInstall();
  display.addEventListener('change', showInstall);
  window.addEventListener('appinstalled', () => {
    installPrompt = null;
    root.classList.remove('pwa-browser');
  });
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    installPrompt = event;
  });
  document.addEventListener('click', async event => {
    if (!event.target.closest('[data-pwa-install]')) return;
    const ua = navigator.userAgent;
    const apple = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    const android = /Android/.test(ua);
    if (installPrompt && !/MicroMessenger/i.test(ua)) {
      const prompt = installPrompt;
      installPrompt = null;
      try { await prompt.prompt(); return; } catch {}
    }
    const steps = /MicroMessenger/i.test(ua)
      ? `点微信右上角「···」，选择在${apple ? ' Safari ' : '浏览器'}中打开，再添加到桌面。`
      : apple ? '先把这次拍摄上传完。用 Safari 点「分享」→「添加到主屏幕」，开启「作为 Web App 打开」（如有），然后点「添加」。'
      : android ? '用 Chrome 打开此页，点右上角「⋮」，选择「安装应用」或「添加到主屏幕」。'
      : '打开浏览器菜单，选择「安装此网站」或「将页面安装为应用」。';
    document.querySelector('#pwa-install-steps').textContent = steps;
    document.querySelector('#pwa-install-dialog').showModal();
  });

  const curtain = document.querySelector('#teacher-session-curtain');
  if (!curtain) return;
  const owner = document.querySelector('meta[name="capture-owner"]').content;
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const login = document.querySelector('meta[name="teacher-login"]').content;
  const message = document.querySelector('#teacher-session-message');
  const retry = document.querySelector('#teacher-session-retry');
  let checking = false;
  let changed = false;

  function pause(text, canRetry = false) {
    root.classList.add('teacher-session-paused');
    message.textContent = text;
    retry.hidden = !canRetry;
    if (!curtain.open) {
      try { curtain.showModal(); } catch {}
    }
  }

  async function checkSession() {
    if (checking) return;
    checking = true;
    changed = false;
    pause('正在核对会话…');
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10000);
    try {
      const response = await fetch('/api/teacher-session', {
        cache:'no-store', headers:{'X-CSRF-Token':csrf}, signal:controller.signal
      });
      if (changed) return;
      if (response.status === 401) {
        const destination = new URL(login, location.origin);
        destination.searchParams.set('next', location.pathname + location.search);
        location.replace(destination);
        return;
      }
      if (response.status === 403) {
        location.replace('/');
        return;
      }
      if (!response.ok) throw new Error();
      const session = await response.json();
      if (changed) return;
      if (session.owner !== owner) {
        location.replace('/');
        return;
      }
      if (!session.same_session) {
        location.replace(location.pathname + location.search);
        return;
      }
      curtain.close();
      root.classList.remove('teacher-session-paused');
    } catch {
      if (!changed) pause('暂时无法确认登录状态，请联网后重试。', true);
    } finally {
      checking = false;
      clearTimeout(timer);
    }
  }

  curtain.addEventListener('cancel', event => event.preventDefault());
  retry.addEventListener('click', checkSession);
  window.addEventListener('pagehide', () => pause('正在核对会话…'));
  window.addEventListener('pageshow', event => { if (event.persisted) void checkSession(); });
  window.addEventListener('storage', event => {
    if (event.key === 'assignment-capture-owner' && event.newValue !== owner) {
      changed = true;
      pause('账号状态已变化，请重新核对。', true);
    }
  });
})();
