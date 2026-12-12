(() => {
  const version = chrome.runtime.getManifest().version;
  const here = () => window.postMessage({ type: 'odlin:here', version }, location.origin);
  document.documentElement.dataset.odlinExtension = version;
  window.addEventListener('message', (event) => {
    if (event.source === window && event.origin === location.origin && event.data?.type === 'odlin:ping') here();
  });
  here();
})();
