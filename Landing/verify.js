(() => {
  'use strict';

  const installerEl = document.getElementById('installer-sha256');
  const portableEl = document.getElementById('portable-sha256');
  const protocolEl = document.getElementById('manifest-protocol');
  const copyBtn = document.getElementById('copy-hash-cmd');
  const cmdEl = document.getElementById('powershell-hash-cmd');

  if (copyBtn && cmdEl) {
    copyBtn.addEventListener('click', async () => {
      const text = (cmdEl.textContent || '').trim();
      if (!text) return;
      try {
        await navigator.clipboard.writeText(text);
        copyBtn.textContent = 'Copied';
        window.setTimeout(() => {
          copyBtn.textContent = 'Copy command';
        }, 2000);
      } catch {
        copyBtn.textContent = 'Select command manually';
      }
    });
  }

  if (!installerEl && !portableEl) return;

  fetch('release-manifest.json', { cache: 'no-store' })
    .then((response) => {
      if (!response.ok) throw new Error('Manifest unavailable');
      return response.json();
    })
    .then((manifest) => {
      if (protocolEl && typeof manifest.protocol === 'number') {
        protocolEl.textContent = 'Protocol ' + manifest.protocol;
      }
      const files = Array.isArray(manifest.files) ? manifest.files : [];
      const installer = files.find(
        (entry) => entry && typeof entry.path === 'string' && /^ExamGuardian_Setup_(Prod|Dev)\.exe$/i.test(entry.path)
      );
      const portable = files.find(
        (entry) => entry && typeof entry.path === 'string' && /^ExamGuardian_Client_(Prod|Dev)\.zip$/i.test(entry.path)
      );
      if (installerEl) {
        installerEl.textContent = installer && typeof installer.sha256 === 'string'
          ? installer.sha256
          : 'Open release-manifest.json to view';
      }
      if (portableEl) {
        portableEl.textContent = portable && typeof portable.sha256 === 'string'
          ? portable.sha256
          : 'Open release-manifest.json to view';
      }
    })
    .catch(() => {
      if (installerEl) installerEl.textContent = 'Open release-manifest.json to view';
      if (portableEl) portableEl.textContent = 'Open release-manifest.json to view';
    });
})();
