"""Headed, session-only exploration of the VNU student portal."""

import re
from time import monotonic, sleep
from urllib.parse import parse_qs, urljoin, urlsplit

from app.integrations.daotao.parser import normalize_rows
from app.integrations.daotao.session_state import validated_cookies
from app.integrations.daotao.snapshot import PortalFailure, source_profile

LOGIN_URL = "https://daotao.vnu.edu.vn/dkmh/login.asp"
PROFILE_URL = "https://daotao.vnu.edu.vn/dkmh/default.asp"
STUDENT_TRANSCRIPT_MENU = (
    '[id^="PortalModule_"][title="Xem điểm sinh viên"], '
    '[id^="PortalModule_"]:text-is("Xem điểm sinh viên"), '
    '[id^="PortalModule_"][title="Kết quả học tập"], '
    '[id^="PortalModule_"]:text-is("Kết quả học tập"), '
    '[id^="PortalModule_"]:has-text("Kết quả học tập")'
)
# The header repeats the same title; only divList3 contains actual course rows.
TRANSCRIPT_CELL = '#divList3 td[title="Mã môn học"]'
PROFILE_MENU = ('[id^="PortalModule_"][title="Hồ sơ sinh viên"], '
                '[id^="PortalModule_"]:text-is("Hồ sơ sinh viên")')
PROFILE_LABELS = ("Họ và tên", "Họ tên", "Ngành học", "Ngành", "Khóa học", "Khoá học")
ENROLLMENT_MENU = ('[id^="PortalModule_"][title="Cập nhật hồ sơ sinh viên"], '
                   '[id^="PortalModule_"]:text-is("Cập nhật hồ sơ sinh viên")')

# A rejected POST returns the login form with HTTP 200 and no reviewed error text.
# The form must stay, idle, this long before it counts as a rejection.
LOGIN_REJECTION_GRACE_SECONDS = 6.0


def navigation_interrupted(error) -> bool:
    """Recognize document replacement only; never retry credentials/network errors."""
    message = str(error).casefold()
    return any(code in message for code in (
        'execution context was destroyed', 'cannot find context with specified id',
        'frame was detached', 'frame has been detached',
        'interrupted by another navigation',
    ))


class DaotaoClient:
    """Operate inside a caller-owned, ephemeral Playwright browser context."""

    def __init__(self, context):
        self.context = context
        self._pending_reads = set()
        self._network_tracking = hasattr(context, "on")
        self._transcript_menu_path = None
        if self._network_tracking:
            context.on("request", lambda request: self._pending_reads.add(request)
                       if request.resource_type in {"document", "xhr", "fetch"} else None)
            context.on("requestfinished", lambda request: self._pending_reads.discard(request))
            context.on("requestfailed", lambda request: self._pending_reads.discard(request))
        self.page = context.new_page()
        self.resuming = False
        self.login_stage = "login_open_form"

    def resume(self, subject: str, cookies: list[dict], timeout_ms: int = 30000) -> str:
        """Restore only the authenticated state supplied by the owning server session.

        This method never authenticates a new account. Explicit source identity
        evidence is still checked by the worker after reading profile/transcript.
        """
        cookies = validated_cookies(cookies)
        if not cookies:
            raise PortalFailure("vnu_reauth_required")
        self.context.add_cookies(cookies)
        self.resuming = True
        self.page.goto(PROFILE_URL, wait_until="domcontentloaded")
        self._wait_for_element(STUDENT_TRANSCRIPT_MENU, timeout_ms)
        return subject

    def _login_rejection_check(self, form, action):
        """Build a poll that raises once the portal has settled back on its login form.

        Only a document received after submission counts. Any navigation, pending
        document/XHR/fetch, or absence of the form restarts the grace period.
        Create this before submitting so the replacement document is observed.
        """
        from playwright.sync_api import Error

        replaced, held_since = False, None

        def navigated(frame):
            nonlocal replaced, held_since
            replaced = replaced or frame.parent_frame is None
            held_since = None

        if self._network_tracking:
            self.page.on("framenavigated", navigated)

        def check():
            nonlocal held_since
            try:
                # Query first: it also delivers queued navigation/request events.
                visible = form.is_visible()
            except Error:
                visible = False  # Unreadable is never evidence of a rejection.
            if (not visible or not replaced or self._pending_reads
                    or not self._at_login_action(action)):
                held_since = None
                return
            now = monotonic()
            if held_since is None:
                held_since = now
            elif now - held_since >= LOGIN_REJECTION_GRACE_SECONDS:
                self._check_interaction()
                # That scan may have delivered a navigation or a new request.
                if held_since is not None and not self._pending_reads:
                    raise PortalFailure("identity_unverified")

        return check

    def _at_login_action(self, action) -> bool:
        landing = urlsplit(self.page.url)
        return (landing.scheme == "https" and landing.netloc == action.netloc
                and landing.path.casefold() == action.path.casefold())

    def login(self, username: str, password: str, timeout_ms: int = 45000) -> str:
        """Bind the submitted account to a fresh, accepted portal login transaction.

        A grade table alone is never authentication evidence. Existing cookies,
        pre-authenticated menus, missing/mismatched form POSTs and a remaining
        login form all fail closed.
        """
        from playwright.sync_api import TimeoutError

        self.login_stage = "login_open_form"
        if self.context.cookies(LOGIN_URL):
            raise PortalFailure("identity_unverified")
        self.page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=timeout_ms)
        self.login_stage = "login_prepare_form"
        self._check_interaction()
        if any(menu.is_visible() for menu in self.page.locator(STUDENT_TRANSCRIPT_MENU).all()):
            raise PortalFailure("identity_unverified")
        form = self.page.locator("#frmLogin")
        target = form.evaluate("form => ({action: form.action, method: form.method})")
        action = urlsplit(target["action"])
        if (action.scheme != "https" or action.hostname != "daotao.vnu.edu.vn"
                or target["method"].casefold() != "post"):
            raise PortalFailure("identity_unverified")
        username_field = self.page.locator("#txtLoginId")
        field_name = username_field.get_attribute("name")
        if not field_name:
            raise PortalFailure("identity_unverified")
        username_field.fill(username)
        self.page.locator("#txtPassword").fill(password)
        def is_login_response(response):
            url = urlsplit(response.url)
            return (response.request.method == "POST" and url.scheme == "https"
                    and url.hostname == action.hostname
                    and url.path.casefold() == action.path.casefold())

        check_rejection = self._login_rejection_check(form, action)
        self.login_stage = "login_submit"
        with self.page.expect_response(is_login_response, timeout=timeout_ms) as accepted:
            form.locator('input[type="submit"]').click(timeout=timeout_ms)
        response = accepted.value
        submitted = parse_qs(response.request.post_data or "")
        if response.status == 429 or response.status >= 500:
            raise PortalFailure("portal_unavailable")
        if (not 200 <= response.status < 400
                or submitted.get(field_name) != [username]):
            raise PortalFailure("identity_unverified")
        self.login_stage = "login_wait_for_workspace"
        self.page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
        try:
            self._wait_for_element(STUDENT_TRANSCRIPT_MENU, timeout_ms, on_miss=check_rejection)
            form.wait_for(state="hidden", timeout=timeout_ms)
        except TimeoutError:
            # Fallback when the login form never settled long enough to reject early.
            self._check_interaction()
            if self._at_login_action(action) and form.is_visible():
                raise PortalFailure("identity_unverified") from None
            raise
        return username.strip().casefold()

    def _wait_for_element(self, selector: str, timeout_ms: int, on_miss=None):
        """Find a visible element even when showApp loads it in a child frame.

        ``on_miss`` runs after each complete scan without a match and may raise.
        """
        from playwright.sync_api import Error, TimeoutError

        deadline = monotonic() + timeout_ms / 1000
        while monotonic() < deadline:
            self._check_interaction()
            for page in self.context.pages:
                for frame in page.frames:
                    try:
                        for element in frame.locator(selector).all():
                            if element.is_visible():
                                return element
                    except Error as exc:
                        if (not navigation_interrupted(exc)
                                and not frame.is_detached() and not page.is_closed()):
                            raise
            if on_miss is not None:
                on_miss()
            sleep(0.2)
        raise TimeoutError("Không thấy mục xem điểm hoặc bảng điểm trong thời gian chờ.")

    def _check_interaction(self):
        """Recognize explicit visible challenges without guessing from body text."""
        selector = ('input[autocomplete="one-time-code"], '
                    'input[name*="captcha" i], input[id*="captcha" i], '
                    'iframe[src*="recaptcha"], iframe[src*="hcaptcha"], '
                    '.g-recaptcha, .h-captcha')
        def check(frame):
            if any(node.is_visible() for node in frame.locator(selector).all()):
                raise PortalFailure("interaction_required")
            if self.resuming and frame.locator('#frmLogin').is_visible():
                raise PortalFailure("vnu_reauth_required")
            return []

        self._read_frames(check, 15000)

    def open_transcript(self, timeout_ms: int = 30000) -> None:
        """Wait for the authenticated menu and invoke its existing showApp handler."""
        menu = self._wait_for_element(STUDENT_TRANSCRIPT_MENU, timeout_ms)
        # Follow the literal route of the existing source menu, whose shell may
        # load the module under a deeper directory. Never invoke a guessed URL.
        target = menu.evaluate("node => ({handler: node.getAttribute('onclick') || '', base: node.ownerDocument.baseURI})")
        route = re.search(r"\bshowApp\s*\(\s*this\.id\s*,\s*(['\"])([^'\"]+)\1", target["handler"])
        self._transcript_menu_path = None
        if route:
            location = urlsplit(urljoin(target["base"], route[2]))
            if (location.scheme == "https" and location.hostname == "daotao.vnu.edu.vn"
                    and urlsplit(route[2]).path.casefold() == "listpoint/listpoint.asp"):
                self._transcript_menu_path = location.path.casefold()
        menu.click(timeout=timeout_ms)
        self._wait_for_element(TRANSCRIPT_CELL, timeout_ms)

    def read_profile_texts(self, timeout_ms: int = 30000) -> list[str]:
        """Open the source student profile before opening the transcript.

        Keep source text in worker memory only. The URL is fixed, never supplied
        by a browser request. No profile values are authentication evidence.
        """
        if self.page.url != PROFILE_URL:
            from playwright.sync_api import Error

            try:
                self.page.goto(PROFILE_URL, wait_until="domcontentloaded", timeout=timeout_ms)
            except Error as exc:
                if not navigation_interrupted(exc):
                    raise
                # The accepted login may still be redirecting. Wait for its
                # authenticated menu below, without submitting credentials again.
        self._wait_for_element(STUDENT_TRANSCRIPT_MENU, timeout_ms)
        texts = self.frame_texts(timeout_ms)
        # default.asp is a shell: its existing menu handler loads the profile.
        # Use the observed menu label, never guess a module ID or frame URL.
        menus = self._visible_menus(PROFILE_MENU, timeout_ms)
        if menus:
            menus[0].click(timeout=timeout_ms)
            deadline = monotonic() + timeout_ms / 1000
            while monotonic() < deadline:
                self._check_interaction()
                details = self._profile_cell_texts(timeout_ms=max(1, int((deadline - monotonic()) * 1000)))
                if source_profile(details)["name"]:
                    texts.extend(details)
                    texts.extend(self.frame_texts(timeout_ms))
                    return [*texts, *self._enrollment_texts(timeout_ms)]
                sleep(0.2)
            from playwright.sync_api import TimeoutError

            raise TimeoutError("Student profile fields did not load.")
        # Preserve support for a landing page that already contains the profile.
        return [*texts, *self._profile_cell_texts(), *self._enrollment_texts(timeout_ms)]

    def _enrollment_texts(self, timeout_ms: int) -> list[str]:
        """Read the disabled management-class select; never edit/submit the form."""
        menus = self._visible_menus(ENROLLMENT_MENU, timeout_ms)
        if not menus:
            return []
        menus[0].click(timeout=timeout_ms)
        deadline = monotonic() + timeout_ms / 1000
        while monotonic() < deadline:
            self._check_interaction()
            details = self._profile_cell_texts(labels=("Lớp quản lý",),
                timeout_ms=max(1, int((deadline - monotonic()) * 1000)))
            if details:
                return details
            sleep(0.2)
        from playwright.sync_api import TimeoutError

        raise TimeoutError("Student enrollment fields did not load.")

    def _read_frames(self, read, timeout_ms: int):
        """Restart an interrupted scan so no partial/old document is returned."""
        from playwright.sync_api import Error, TimeoutError

        deadline = monotonic() + timeout_ms / 1000
        while True:
            try:
                values = []
                for page in self.context.pages:
                    for frame in page.frames:
                        values.extend(read(frame))
                return values
            except Error as exc:
                if not navigation_interrupted(exc):
                    raise
                if monotonic() >= deadline:
                    raise TimeoutError('Portal documents did not finish navigating.') from None
                sleep(0.1)

    def frame_texts(self, timeout_ms: int = 30000) -> list[str]:
        return self._read_frames(lambda frame: [frame.locator('body').inner_text(
            timeout=timeout_ms)], timeout_ms)

    def _visible_menus(self, selector, timeout_ms):
        return self._read_frames(lambda frame: [node for node in frame.locator(selector).all()
                                               if node.is_visible()], timeout_ms)

    def _profile_cell_texts(self, labels=PROFILE_LABELS, timeout_ms: int = 30000) -> list[str]:
        """Read allowlisted adjacent cells, including multi-column layout rows.

        Never flatten a whole row: it can contain unrelated personal fields.
        Nested layout cells and hidden controls are not profile values.
        """
        return self._read_frames(lambda frame: frame.locator("body").evaluate(r"""(body, labels) => {
                        const normalize = s => s.replace(/\s+/g, ' ').trim();
                        const results = [];
                        for (const cell of body.querySelectorAll('td, th')) {
                            if (!cell.getClientRects().length || cell.querySelector('table')) continue;
                            const label = normalize(cell.innerText).replace(/[:：]$/, '').trim();
                            if (!labels.includes(label)) continue;
                            const next = cell.nextElementSibling;
                            if (!next || !['TD', 'TH'].includes(next.tagName)
                                || !next.getClientRects().length || next.querySelector('table')) continue;
                            const controls = [...next.querySelectorAll('input, select, textarea')]
                                .filter(node => node.getClientRects().length && node.type !== 'hidden');
                            let value;
                            if (controls.length === 1) {
                                const node = controls[0];
                                if (node.tagName === 'SELECT') {
                                    value = node.selectedOptions.length === 1
                                        && node.selectedOptions[0].value
                                        ? node.selectedOptions[0].text : '';
                                } else if (node.tagName === 'TEXTAREA'
                                           || ['text', ''].includes(node.type)) value = node.value;
                            } else if (!controls.length) value = next.innerText;
                            if (value && !/[\r\n\t:：]/.test(value.trim())) {
                                results.push(label + '\t' + value.trim());
                            } else if (!value && label === 'Lớp quản lý') {
                                results.push(label + '\t');
                            }
                        }
                        return results;
                    }""", labels, timeout=timeout_ms), timeout_ms)

    def read_transcript(self, timeout_ms: int = 30000) -> list[list[str]]:
        """Read grade rows plus cumulative totals rendered under the table."""
        cell = self._wait_for_element(TRANSCRIPT_CELL, timeout_ms)
        table = cell.locator("xpath=ancestor::table[1]")
        rows = table.evaluate("""table => {
            const rows = Array.from(table.rows)
                .filter(row => row.closest('table') === table)
                .map(row => Array.from(row.cells).map(cell => cell.innerText));
            const scope = table.closest('#divList3');
            const lines = (scope?.innerText || '').split(/\\r?\\n/).map(line => line.trim()).filter(Boolean);
            const labels = ['Tổng tín chỉ tích lũy', 'Điểm trung bình tích lũy hệ 4'];
            for (const label of labels) {
                const hasLabel = value => value.slice(0, label.length).toLocaleLowerCase() === label.toLocaleLowerCase()
                    && (!value.slice(label.length) || /^[\\s:：]/.test(value.slice(label.length)));
                if (rows.some(row => hasLabel(row.join(' ').trim()))) continue;
                const index = lines.findIndex(line => hasLabel(line));
                if (index < 0) continue;
                let summary = lines[index];
                const value = summary.slice(label.length).replace(/^[\\s:：]*/, '').trim();
                if (!value && /^[\\d.,]+$/.test(lines[index + 1] || '')) summary += ` ${lines[index + 1]}`;
                rows.push([summary]);
            }
            return rows;
        }""")
        return normalize_rows(rows)

    def read_transcript_capture(self, timeout_ms: int = 8000) -> tuple[list[list[str]], dict]:
        """Select the reviewed include-all view, then validate the full-table layout.

        Other filters, paging, hidden records, multiple tables, pending network reads or
        an unsupported document keep completeness unknown. No values from controls,
        URLs, credentials or raw DOM enter this diagnostic evidence.
        """
        # The reviewed source has an opt-in "Xem cả môn ..." checkbox. Its
        # unchecked default restricts the transcript; request the full view.
        source_cell = self._wait_for_element(TRANSCRIPT_CELL, timeout_ms)
        labels = ("Tổng tín chỉ tích lũy", "Điểm trung bình tích lũy hệ 4")
        source_totals = {}
        for row in self.read_transcript(timeout_ms):
            line = " ".join(row).strip()
            for label in labels:
                if line.startswith(label):
                    source_totals[label] = row
        frame = source_cell.element_handle().owner_frame()
        if frame is None:
            raise PortalFailure("structure_changed")
        for control in frame.locator('input[type="checkbox"]').all():
            include_all = control.evaluate(r"""node => {
                const label = [...(node.labels || [])].map(label => label.innerText).join(' ')
                    || node.getAttribute('aria-label') || (node.parentElement.innerText.length < 200 ? node.parentElement.innerText : '');
                const caption = label.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
                return /\bxem\s+ca\s+(?:(?:cac|nhung)\s+)?mon\b/.test(caption)
                    && /\bsubmit_d\s*\(/.test((node.getAttribute('onclick') || node.onclick?.toString() || '')
                        + ' ' + (node.getAttribute('onchange') || node.onchange?.toString() || ''));
            }""")
            if include_all and control.is_visible() and not control.is_disabled() and not control.is_checked():
                # This source control submits a form. A navigation may replace
                # the checkbox; inspect the resulting page instead of asserting
                # the old control's post-click state.
                control.evaluate("node => node.click()")
        deadline = monotonic() + timeout_ms / 1000
        previous, stable = None, 0
        rows = self.read_transcript()
        while monotonic() < deadline:
            current = self.read_transcript()
            if current == previous and not self._pending_reads:
                stable += 1
            else:
                stable = 1 if not self._pending_reads else 0
            rows, previous = current, current
            if stable >= 3:
                break
            sleep(0.5)
        cell = self._wait_for_element(TRANSCRIPT_CELL, timeout_ms)
        table = cell.locator("xpath=ancestor::table[1]")
        evidence = table.evaluate(r"""(table, menuPath) => {
            const doc = table.ownerDocument;
            const visible = node => node.getClientRects().length > 0
                && getComputedStyle(node).visibility !== 'hidden';
            const scope = table.closest('#divList3');
            const dataTables = new Set([...doc.querySelectorAll('#divList3 td[title="Mã môn học"]')]
                .filter(visible).map(node => node.closest('table')));
            const controls = [...doc.querySelectorAll('select, textarea, input')].filter(node =>
                visible(node) && !node.disabled && !node.readOnly
                && !['hidden', 'button', 'submit', 'reset', 'image'].includes(node.type))
                .filter(node => {
                    if (node.type !== 'checkbox' || !node.checked) return true;
                    const label = [...(node.labels || [])].map(label => label.innerText).join(' ')
                        || node.getAttribute('aria-label') || (node.parentElement.innerText.length < 200 ? node.parentElement.innerText : '');
                    const caption = label.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
                    return !(/\bxem\s+ca\s+(?:(?:cac|nhung)\s+)?mon\b/.test(caption)
                        && /\bsubmit_d\s*\(/.test((node.getAttribute('onclick') || node.onclick?.toString() || '')
                            + ' ' + (node.getAttribute('onchange') || node.onchange?.toString() || '')));
                });
            const paging = [...doc.querySelectorAll('[rel="next"], [rel="prev"], .pagination, .pager, '
                + '[aria-label*="pagination" i], [aria-label*="phân trang" i], '
                + 'a[onclick*="page" i], button[onclick*="page" i], select[name*="page" i]')].filter(visible);
            const hiddenRecords = [...table.rows].some(row => row.closest('table') === table
                && /^\d+$/.test(row.cells[0]?.innerText.trim() || '') && !visible(row));
            const virtual = scope?.querySelector('[data-virtualized="true"], .virtual-scroll')
                || [...(scope?.querySelectorAll('[aria-rowcount]') || [])].some(node =>
                    Number(node.getAttribute('aria-rowcount')) > table.rows.length);
            const loading = [...doc.querySelectorAll('[aria-busy="true"], .loading, .spinner, '
                + '[id*="loading" i]')].some(visible);
            const url = new URL(doc.URL);
            return {
                layout_contract: 'vnu-full-table-20261025',
                source_host_valid: url.protocol === 'https:' && url.hostname === 'daotao.vnu.edu.vn',
                source_path_valid: ['/dkmh/default.asp', '/dkmh/listpoint/listpoint.asp', menuPath].includes(url.pathname.toLowerCase())
                    || (menuPath !== null && (url.pathname.toLowerCase().endsWith('/listpoint/listpoint.asp')
                        || url.pathname.toLowerCase().startsWith('/listpoint/'))),
                transcript_container_valid: Boolean(scope), data_table_count: dataTables.size,
                filters_absent: controls.length === 0, pagination_absent: paging.length === 0,
                hidden_records_absent: !hiddenRecords, virtualization_absent: !virtual,
                loading_absent: !loading
            };
        }""", self._transcript_menu_path)
        evidence.update(stable_reads=min(stable, 3),
                        network_idle=self._network_tracking and not self._pending_reads)
        # The include-all form can omit the source's cumulative totals after submission.
        for label, row in source_totals.items():
            if not any(" ".join(current).strip().startswith(label) for current in rows):
                rows.append(row)
        return rows, evidence

    def read_tables(self, selector: str = "table") -> list[dict]:
        """Read visible tables from all open pages and their frames, in memory."""
        tables = []
        for page_index, page in enumerate(self.context.pages):
            for frame_index, frame in enumerate(page.frames):
                for table_index, table in enumerate(frame.locator(selector).all()):
                    if not table.is_visible():
                        continue
                    # Keep nested layout tables from duplicating their children's rows.
                    rows = table.evaluate("""table => Array.from(table.rows)
                        .filter(row => row.closest('table') === table)
                        .map(row => Array.from(row.cells).map(cell => cell.innerText))""")
                    rows = normalize_rows(rows)
                    if rows:
                        tables.append({
                            "page_index": page_index,
                            "frame_index": frame_index,
                            "table_index": table_index,
                            "rows": rows,
                        })
        return tables
