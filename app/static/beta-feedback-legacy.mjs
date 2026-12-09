import {mountBetaAdmin, mountBetaStudent} from '/static/beta-feedback.mjs';

const adminPanel = document.getElementById('admin-panel-beta-feedback');
const adminName = document.getElementById('beta-nav-label');
const studentHost = document.getElementById('beta-student-host');
let teardown, key;
function syncBetaFeedback() {
  const auth = window.systemAuth;
  const active = document.body.dataset.authState;
  const lang = document.documentElement.lang;
  const label = lang === 'en' ? 'Beta feedback' : 'Báo lỗi beta';
  if (adminName && adminName.textContent !== label) adminName.textContent = label;
  const host = active === 'admin' && adminPanel && !adminPanel.hidden ? adminPanel
    : active === 'workspace' ? studentHost : null;
  const next = host && auth?.account ? [host.id, auth.account.session_id, lang].join(':') : null;
  if (next === key) return;
  teardown?.();
  teardown = null;
  key = next;
  if (!next) return;
  const mount = host === adminPanel ? mountBetaAdmin : mountBetaStudent;
  teardown = mount(host, {lang, csrf: () => window.systemAuth?.csrf});
}
const watch = new MutationObserver(syncBetaFeedback);
watch.observe(document.body, {attributes: true, attributeFilter: ['data-auth-state']});
watch.observe(document.documentElement, {attributes: true, attributeFilter: ['lang']});
if (adminPanel) watch.observe(adminPanel, {attributes: true, attributeFilter: ['hidden']});
document.addEventListener('workspace:account-change', syncBetaFeedback);
syncBetaFeedback();
