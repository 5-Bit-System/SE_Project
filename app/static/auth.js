/* VNU student sign-in and independent local administrator authentication. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const copy = {
    vi: {eyebrow:'Tài khoản Sổ học tập',headline:'Một nơi cho hành trình học tập của bạn.',description:'Đăng nhập Sổ học tập để quản lý hồ sơ. Kết nối VNU khi bạn muốn lấy bảng điểm từ cổng đào tạo.',login:'Đăng nhập',register:'Đăng ký',loginTitle:'Chào mừng bạn quay lại',registerTitle:'Tạo tài khoản Sổ học tập',email:'Email',password:'Mật khẩu Sổ học tập',name:'Tên hiển thị',confirmPassword:'Xác nhận mật khẩu',passwordHint:'Dùng mật khẩu mạnh từ 12 đến 128 ký tự.',resend:'Gửi lại email xác thực',sendEmail:'Gửi email',verifyTitle:'Xác thực email của bạn',verifyDescription:'Xác nhận để hoàn tất đăng ký. Nếu dùng thiết bị khác, bạn sẽ được yêu cầu đặt mật khẩu để bảo vệ tài khoản.',verify:'Xác nhận email',changePassword:'Đổi mật khẩu',changeHint:'Tài khoản có mật khẩu tạm cần đổi mật khẩu trước khi sử dụng.',currentPassword:'Mật khẩu hiện tại',newPassword:'Mật khẩu mới',savePassword:'Lưu mật khẩu',workspace:'Sổ học tập',admin:'Quản trị',logout:'Đăng xuất hệ thống',adminTitle:'Quản lý tài khoản',searchUsers:'Tìm email hoặc tên',search:'Tìm kiếm',previous:'Trước',next:'Tiếp',adminRole:'Quản trị viên',studentRole:'Người dùng',active:'Hoạt động',disabled:'Đã khóa',disable:'Khóa',enable:'Mở khóa',role:'Vai trò',status:'Trạng thái',actions:'Thao tác',confirmChange:'Xác nhận thay đổi tài khoản này?',pending:'Chờ xác thực',accepted:'Nếu email hợp lệ, thư xác thực sẽ được gửi. Hãy kiểm tra hộp thư; liên kết có hiệu lực 30 phút.',verified:'Đã xác thực email. Bạn có thể đăng nhập.',changed:'Đã đổi mật khẩu.',mismatch:'Hai mật khẩu chưa khớp.',loading:'Đang xử lý…',invalid_login:'Email hoặc mật khẩu chưa đúng.',email_not_verified:'Bạn cần xác thực email trước khi đăng nhập.',account_disabled:'Tài khoản đã bị khóa hoặc chưa được phép sử dụng.',weak_password:'Mật khẩu cần đủ 12–128 ký tự, đủ độ mạnh và không chứa tên đăng nhập/email.',invalid_email:'Địa chỉ email chưa hợp lệ.',invalid_display_name:'Tên hiển thị cần từ 1 đến 100 ký tự.',verification_invalid:'Liên kết không hợp lệ, đã dùng hoặc hết hạn. Vui lòng gửi lại email xác thực.',verification_password_required:'Hãy đặt mật khẩu để hoàn tất xác thực trên thiết bị này.',rate_limited:'Bạn thao tác quá nhiều lần. Vui lòng chờ rồi thử lại.',session_expired:'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.',csrf_rejected:'Phiên bảo vệ đã thay đổi. Tải lại trang rồi thử lại.',forbidden:'Tài khoản của bạn không có quyền thực hiện thao tác này.',last_admin:'Cần giữ ít nhất một quản trị viên hoạt động.',cannot_disable_self:'Bạn không thể tự khóa hoặc hạ quyền tài khoản đang dùng.',storage_unavailable:'Chưa kết nối được hệ thống tài khoản. Vui lòng thử lại sau.',invalid_auth_request:'Thông tin gửi lên chưa hợp lệ.',fallback:'Thao tác chưa thành công. Vui lòng thử lại.'},
    en: {eyebrow:'Your study workspace',headline:'A home for your academic journey.',description:'Sign in to manage your profile. Connect VNU when you want to retrieve your transcript from the student portal.',login:'Sign in',register:'Create account',loginTitle:'Welcome back',registerTitle:'Create your study account',email:'Email',password:'Study account password',name:'Display name',confirmPassword:'Confirm password',passwordHint:'Use a strong passphrase of 12–128 characters.',resend:'Resend verification email',sendEmail:'Send email',verifyTitle:'Verify your email',verifyDescription:'Confirm to finish registration. On another device, you will be asked to set a password to protect your account.',verify:'Verify email',changePassword:'Change password',changeHint:'Accounts with a temporary password must change it before continuing.',currentPassword:'Current password',newPassword:'New password',savePassword:'Save password',workspace:'Workspace',admin:'Admin',logout:'Sign out',adminTitle:'Account management',searchUsers:'Search email or name',search:'Search',previous:'Previous',next:'Next',adminRole:'Administrator',studentRole:'User',active:'Active',disabled:'Disabled',disable:'Disable',enable:'Enable',role:'Role',status:'Status',actions:'Actions',confirmChange:'Confirm this account change?',pending:'Pending verification',accepted:'If the email is eligible, a verification message will be sent. Check your inbox; the link expires in 30 minutes.',verified:'Email verified. You can now sign in.',changed:'Password changed.',mismatch:'The passwords do not match.',loading:'Processing…',invalid_login:'The email or password is incorrect.',email_not_verified:'Verify your email before signing in.',account_disabled:'This account is disabled or unavailable.',weak_password:'Use 12–128 strong characters and avoid common passwords or your username/email.',invalid_email:'Enter a valid email address.',invalid_display_name:'Display name must contain 1–100 characters.',verification_invalid:'This link is invalid, used or expired. Request another verification email.',verification_password_required:'Set a password to finish verification on this device.',rate_limited:'Too many attempts. Please wait and try again.',session_expired:'Your session expired. Please sign in again.',csrf_rejected:'Your security session changed. Reload and try again.',forbidden:'You do not have permission for this action.',last_admin:'At least one active administrator is required.',cannot_disable_self:'You cannot disable or demote your current account.',storage_unavailable:'Account storage is unavailable. Please try again later.',invalid_auth_request:'The submitted information is invalid.',fallback:'The action could not be completed. Please try again.'}
  };
  let restoringSession = true;
  let account = null, csrfToken = '', mode = 'student', busy = false, epoch = 0, noticeKey = '', noticeError = false, adminPage = 1, adminTotal = 0, adminRows = [];
  let totpChallenge = '', admin2faState = null;
  let activeSessions = [];
  const turnstileState = {enabled: false, siteKey: '', scriptLoading: false, widgets: {}, tokens: {}};
  let adminCurrentTab = 'overview';
  const adminTabs = ['overview', 'curriculum', 'crawler', 'users', 'audit', 'beta-feedback', 'announcements'];
  Object.assign(copy.vi, {accountMenu: 'Menu tài khoản'});
  Object.assign(copy.en, {accountMenu: 'Account menu'});
  const headerControls = $('system-header-controls');
  const menuToggle = $('system-menu-toggle');
  function positionAccountMenu() {
    const button = menuToggle.getBoundingClientRect();
    const top = Math.min(button.bottom + 10, innerHeight - 80);
    headerControls.style.top = `${top}px`;
    headerControls.style.right = `${Math.max(16, innerWidth - button.right)}px`;
    headerControls.style.maxHeight = `${innerHeight - top - 16}px`;
  }
  headerControls.addEventListener('beforetoggle', event => {
    if (event.newState === 'open') positionAccountMenu();
  });
  window.addEventListener('resize', () => {
    if (account?.role === 'admin' && mode === 'admin') {
      const compact = typeof matchMedia === 'function' && matchMedia('(max-width: 1080px)').matches;
      if (compact !== !menuToggle.hidden) render();
    }
    if (headerControls.matches(':popover-open')) positionAccountMenu();
  });
  headerControls.addEventListener('toggle', event => {
    menuToggle.setAttribute('aria-expanded', String(event.newState === 'open'));
  });

  Object.assign(copy.vi, {
    restoringSession:'Đang khôi phục phiên đăng nhập…', eyebrow:'Không gian học tập của sinh viên VNU', headline:'Mỗi học kỳ,\nmột bước tiến rõ ràng.', description:'Bảng điểm và thông tin học tập của bạn, gọn trong một không gian. Theo dõi hành trình và chủ động lên kế hoạch cho kỳ tiếp theo.',
    featureTranscript:'Bảng điểm theo học kỳ', featurePlans:'Kế hoạch học tập cá nhân', featureLookup:'Tra cứu CTĐT & môn học HUS', visualKicker:'KHÁM PHÁ KHÔNG GIAN', visualTitle:'Trọn vẹn lộ trình học tập', visualFoot:'Toán · Toán tin · KHMTTT · Khoa học dữ liệu',
    authKicker:'ĐĂNG NHẬP AN TOÀN', authWelcome:'Chào mừng bạn', authTypePrompt:'Chọn loại tài khoản để tiếp tục vào không gian học tập.', authFooter:'ĐHKHTN · Đại học Quốc gia Hà Nội', showPassword:'Hiện mật khẩu', hidePassword:'Ẩn mật khẩu',
    vnuUsernamePlaceholder:'Nhập tài khoản VNU', adminUsernamePlaceholder:'Nhập tài khoản quản trị', passwordPlaceholder:'Nhập mật khẩu',
    studentTab:'Sinh viên VNU', adminTab:'Quản trị viên', studentTitle:'Đăng nhập bằng VNU',
    studentHint:'Nhập tài khoản bạn dùng tại cổng đào tạo VNU. Hồ sơ được tạo tự động sau khi xác thực thành công.',
    vnuUsername:'Tài khoản VNU', vnuPassword:'Mật khẩu VNU', vnuLogin:'Đăng nhập bằng VNU',
    privacyHint:'Mật khẩu VNU chỉ dùng cho lần xác thực này và không được lưu. Quá trình có thể mất đến 2 phút.',
    loginTitle:'Đăng nhập quản trị', adminUsername:'Tài khoản quản trị', password:'Mật khẩu quản trị', studentRole:'Sinh viên',
    email:'Tài khoản', searchUsers:'Tìm tài khoản VNU, email hoặc tên',
    identity_unverified:'Tài khoản, mật khẩu VNU chưa đúng hoặc chưa xác minh được danh tính. Vui lòng kiểm tra lại.',
    interaction_required:'VNU yêu cầu CAPTCHA hoặc mã xác thực. Ứng dụng chưa hỗ trợ bước này.',
    network_access_denied:'Máy chủ đang bị chặn truy cập VNU. Vui lòng liên hệ quản trị viên kiểm tra quyền truy cập mạng.',
    portal_unavailable:'Chưa kết nối được VNU. Vui lòng thử lại sau.', timeout:'Kết nối VNU quá thời gian chờ. Vui lòng thử lại.',
    browser_unavailable:'Chưa khởi động được kết nối VNU. Vui lòng thử lại sau.', busy:'Đang có nhiều lượt kết nối. Vui lòng thử lại sau.',
    worker_failed:'Kết nối VNU gặp lỗi xử lý. Vui lòng thử lại.', worker_output_invalid:'Chưa xác minh được phản hồi VNU. Vui lòng thử lại.',
    invalid_credentials:'Vui lòng nhập tài khoản và mật khẩu VNU hợp lệ.', invalid_login:'Tài khoản hoặc mật khẩu quản trị chưa đúng.',
    vnu_already_linked:'Danh tính VNU đang có liên kết khác. Vui lòng liên hệ quản trị viên.',
    admin_credentials_required:'Tài khoản này chưa có thông tin đăng nhập quản trị riêng.', use_vnu_password:'Mật khẩu VNU được quản lý tại VNU.',
    adminConsoleKicker:'QUẢN TRỊ HỆ THỐNG', adminConsoleHeader:'Bảng điều khiển quản trị', adminConsoleDesc:'Giám sát tổng quan, quản lý danh mục đào tạo và phân quyền tài khoản.', adminSystemReady:'Hệ thống sẵn sàng', adminBackToWorkspace:'Về Sổ học tập', adminTabOverview:'Tổng quan', adminTabCurriculum:'Chương trình đào tạo', adminTabCrawler:'Kiểm duyệt tài liệu', adminTabUsers:'Tài khoản', adminOverviewHeading:'Chỉ số và trạng thái hệ thống', adminOverviewSubheading:'Dữ liệu nguồn xác thực, cập nhật theo thời gian thực.', adminCurriculumHeading:'Danh mục chương trình và học phần', adminCurriculumSubheading:'Duyệt chương trình đào tạo, điều kiện tiên quyết và trạng thái kiểm định.', adminCurriculumPlaceholder:'Đang tải danh mục chương trình đào tạo…', adminUsersHeading:'Quản lý tài khoản', adminUsersSubheading:'Danh sách tài khoản sinh viên và quản trị viên trong hệ thống.', searchUsersPlaceholder:'Tìm tài khoản VNU, email hoặc tên…',
    confirmDisableAccount:'Bạn có chắc chắn muốn khóa tài khoản', confirmDisableSessionWarning:'Lưu ý: Mọi phiên đăng nhập hiện tại của tài khoản này sẽ bị thu hồi ngay lập tức.', confirmEnableAccount:'Bạn có muốn mở khóa tài khoản', confirmRoleChange:'Bạn có muốn thay đổi vai trò của tài khoản'
  });
  Object.assign(copy.en, {
    eyebrow:'A study space for VNU students', headline:'Every semester,\na clearer next step.', description:'Your transcript and study information, together in one place. Follow your progress and plan ahead for the next semester.',
    featureTranscript:'Transcript by semester', featurePlans:'Personal study plans', featureLookup:'HUS curriculum lookup', visualKicker:'WORKSPACE OVERVIEW', visualTitle:'Your full academic path', visualFoot:'Math · Math & Info · CS & IT · Data Science',
    authKicker:'SECURE SIGN IN', authWelcome:'Welcome', authTypePrompt:'Choose an account type to continue to your study space.', authFooter:'VNU University of Science · Vietnam National University', showPassword:'Show password', hidePassword:'Hide password',
    vnuUsernamePlaceholder:'Enter your VNU account', adminUsernamePlaceholder:'Enter your administrator account', passwordPlaceholder:'Enter your password',
    studentTab:'VNU student', adminTab:'Administrator', studentTitle:'Sign in with VNU',
    studentHint:'Use your VNU student portal credentials. Your profile is created after successful verification.',
    vnuUsername:'VNU account', vnuPassword:'VNU password', vnuLogin:'Sign in with VNU',
    privacyHint:'Your VNU password is used only for this verification and is never saved. This can take up to 2 minutes.',
    loginTitle:'Administrator sign-in', adminUsername:'Administrator account', password:'Administrator password', studentRole:'Student',
    email:'Account', searchUsers:'Search VNU account, email or name',
    identity_unverified:'The VNU credentials are incorrect or identity could not be verified. Please check and try again.',
    interaction_required:'VNU requires a CAPTCHA or verification code. This step is not supported yet.',
    network_access_denied:'The server is blocked from accessing VNU. Contact the administrator to check network permissions.',
    portal_unavailable:'VNU is unavailable. Please try again later.', timeout:'The VNU connection timed out. Please try again.',
    browser_unavailable:'The VNU connection could not start. Please try again later.', busy:'Connections are busy. Please try again later.',
    worker_failed:'The VNU connection could not be processed. Please try again.', worker_output_invalid:'The VNU response could not be verified. Please try again.',
    invalid_credentials:'Enter valid VNU credentials.', invalid_login:'The administrator account or password is incorrect.',
    vnu_already_linked:'This VNU identity has a conflicting account link. Please contact an administrator.',
    admin_credentials_required:'This account does not have separate administrator credentials.', use_vnu_password:'Your VNU password is managed by VNU.',
    adminConsoleKicker:'SYSTEM ADMINISTRATION', adminConsoleHeader:'Admin Console', adminConsoleDesc:'System overview, curriculum management, and user access control.', adminSystemReady:'System operational', adminBackToWorkspace:'Back to workspace', adminTabOverview:'Overview', adminTabCurriculum:'Curriculum', adminTabUsers:'Accounts', adminOverviewHeading:'System Metrics & Health', adminOverviewSubheading:'Sourced operational data, updated in real time.', adminCurriculumHeading:'Programs & Course Catalog', adminCurriculumSubheading:'Browse curricula, prerequisite conditions, and audit verification states.', adminCurriculumPlaceholder:'Loading curriculum catalog…', adminUsersHeading:'Account Management', adminUsersSubheading:'Manage registered student and administrator accounts.', searchUsersPlaceholder:'Search VNU account, email or name…',
    confirmDisableAccount:'Are you sure you want to disable account', confirmDisableSessionWarning:'Warning: All active login sessions for this account will be revoked immediately.', confirmEnableAccount:'Do you want to enable account', confirmRoleChange:'Do you want to change the role of account'
  });
  copy.en.restoringSession = 'Restoring your session…';
  Object.assign(copy.vi, {
    accountDetail:'Thông tin tài khoản', accountHistory:'Lịch sử hoạt động',
    accountHistoryLimit:'30 sự kiện gần nhất', accountHistoryNote:'Lượt hỏi đáp và tư vấn chỉ được ghi nhận kể từ khi tính năng này được triển khai; hệ thống không lưu nội dung trao đổi tại đây.',
    accountDetailOpen:'Xem thông tin và lịch sử của', accountDetailClose:'Đóng chi tiết tài khoản',
    accountDetailLoading:'Đang tải thông tin tài khoản…', accountDetailEmpty:'Chưa có hoạt động được ghi nhận.',
    accountDetailError:'Không tải được thông tin tài khoản. Vui lòng thử lại.',
    accountCreated:'Ngày tạo', accountEmail:'Email', accountIdentifier:'Tài khoản VNU', accountName:'Họ và tên',
    accountProgram:'Ngành học', accountCohort:'Khóa học',
    accountLastLogin:'Đăng nhập gần nhất', accountLastLogout:'Đăng xuất gần nhất',
    accountLogin:'Đăng nhập quản trị', accountLoginVnu:'Đăng nhập VNU', accountLogout:'Đăng xuất',
    accountAdvisor:'Hỏi đáp', accountRecommendation:'Tư vấn môn học'
  });
  Object.assign(copy.en, {
    accountDetail:'Account details', accountHistory:'Activity history',
    accountHistoryLimit:'30 most recent events', accountHistoryNote:'Advisor and recommendation events are recorded only from this feature’s deployment; conversation content is not stored here.',
    accountDetailOpen:'View details and history for', accountDetailClose:'Close account details',
    accountDetailLoading:'Loading account details…', accountDetailEmpty:'No recorded activity yet.',
    accountDetailError:'Could not load account details. Please try again.',
    accountCreated:'Created', accountEmail:'Email', accountIdentifier:'VNU account', accountName:'Name',
    accountProgram:'Program', accountCohort:'Cohort',
    accountLastLogin:'Last sign-in', accountLastLogout:'Last sign-out',
    accountLogin:'Admin sign-in', accountLoginVnu:'VNU sign-in', accountLogout:'Sign-out',
    accountAdvisor:'Advisor question', accountRecommendation:'Course recommendation'
  });
  Object.assign(copy.vi, {
    totpTitle:'Xác thực hai lớp (2FA)', totpHint:'Nhập mã OTP 6 chữ số từ ứng dụng Authenticator hoặc mã dự phòng (XXXX-XXXX).',
    totpCodeLabel:'Mã OTP hoặc mã dự phòng', totpCodePlaceholder:'123456 hoặc XXXX-XXXX',
    totpVerify:'Xác minh & đăng nhập', totpBack:'Quay lại đăng nhập',
    invalid_2fa_code:'Mã OTP hoặc mã dự phòng không đúng, đã hết hạn hoặc đã được sử dụng.',
    invalid_2fa_challenge:'Phiên xác thực 2FA đã hết hạn. Vui lòng đăng nhập lại từ đầu.',
    totp_setup_not_started:'Hãy khởi tạo mã QR 2FA trước khi xác nhận.',
    totp_not_enabled:'Tài khoản chưa bật 2FA.',
    totp_required:'Tài khoản quản trị yêu cầu xác thực 2FA.',
    admin2faTitle:'Bảo mật 2FA cho tài khoản quản trị',
    admin2faDesc:'Bật xác thực TOTP (Google/Microsoft Authenticator) và lưu mã dự phòng một lần.',
    admin2faStart:'Thiết lập 2FA', admin2faScanHint:'Quét mã QR bằng ứng dụng Authenticator hoặc nhập khóa thủ công bên dưới:',
    admin2faCopy:'Sao chép', admin2faCopied:'Đã sao chép vào bộ nhớ tạm.',
    admin2faConfirmLabel:'Nhập mã OTP 6 chữ số để kích hoạt', admin2faActivate:'Kích hoạt 2FA',
    admin2faBackupTitle:'Mã dự phòng một lần (chỉ hiển thị một lần)',
    admin2faCopyAll:'Sao chép tất cả',
    admin2faBackupWarning:'Hãy lưu các mã này ở nơi an toàn. Mỗi mã chỉ dùng được một lần khi mất thiết bị Authenticator.',
    admin2faRegen:'Tạo lại mã dự phòng', admin2faDisable:'Tắt 2FA',
    admin2faEnabledBadge:'Đã bật 2FA', admin2faDisabledBadge:'Chưa bật 2FA',
    admin2faRemaining:'mã dự phòng còn lại', admin2faEnabledMsg:'Đã bật 2FA thành công. Hãy lưu ngay bộ mã dự phòng bên dưới.',
    admin2faRegenMsg:'Đã tạo mới bộ mã dự phòng. Các mã cũ không còn hiệu lực.',
    admin2faDisabledMsg:'Đã tắt 2FA cho tài khoản quản trị.',
    admin2faDisableConfirm:'Bạn có chắc chắn muốn tắt xác thực 2FA cho tài khoản quản trị này?',
    admin2faRegenConfirm:'Tạo lại mã dự phòng sẽ vô hiệu hóa toàn bộ mã dự phòng cũ. Tiếp tục?',
    account_locked:'Tài khoản tạm thời bị khóa do đăng nhập sai nhiều lần liên tiếp. Vui lòng thử lại sau ít phút.',
    turnstile_required:'Vui lòng hoàn thành bước xác minh chống bot (Cloudflare Turnstile) trước khi đăng nhập.',
    turnstile_failed:'Xác minh chống bot không thành công. Vui lòng thử lại.',
    turnstile_unavailable:'Dịch vụ xác minh chống bot tạm thời không khả dụng. Vui lòng thử lại sau.',
    sessionsTitle:'Phiên đăng nhập & Thiết bị',
    sessionsDesc:'Xem các thiết bị đang hoạt động và thu hồi phiên đăng nhập lạ.',
    sessionsRefresh:'Làm mới', sessionsRevokeOthers:'Đăng xuất thiết bị khác',
    sessionsCurrent:'Thiết bị hiện tại', sessionsRevoke:'Thu hồi',
    sessionsCreated:'Đăng nhập lúc', sessionsLastSeen:'Hoạt động gần nhất',
    sessionsIp:'IP', sessionsEmpty:'Không có phiên đăng nhập nào khác đang hoạt động.',
    sessionsRevokedMsg:'Đã thu hồi phiên đăng nhập đã chọn.',
    sessionsRevokedOthersMsg:'Đã đăng xuất toàn bộ các thiết bị khác.',
    sessionsConfirmRevoke:'Bạn có chắc chắn muốn thu hồi phiên đăng nhập này?',
    sessionsConfirmRevokeOthers:'Đăng xuất tất cả các thiết bị khác ngoại trừ phiên hiện tại?',
    session_not_found:'Phiên đăng nhập này đã hết hạn hoặc đã được thu hồi.',
    vnuRoleLockedHint:'Tài khoản VNU không chuyển trực tiếp thành Quản trị viên',
    createAdminBtn:'+ Tạo quản trị viên mới',
    createAdminTitle:'Tạo tài khoản quản trị mới',
    createAdminDesc:'Tạo tài khoản quản trị độc lập với mật khẩu tạm mạnh (≥ 16 ký tự). Quản trị viên mới bắt buộc đổi mật khẩu ở lần đăng nhập đầu tiên.',
    createAdminEmail:'Email quản trị',
    createAdminDisplayName:'Tên hiển thị',
    createAdminUsername:'Tên đăng nhập (tùy chọn)',
    createAdminUsernamePlaceholder:'VD: admin-ctdt (để trống sẽ đăng nhập bằng email)',
    createAdminSubmit:'Tạo tài khoản',
    createAdminCancel:'Hủy',
    createAdminSuccess:'Đã tạo tài khoản quản trị mới thành công.',
    createAdminTempPassword:'Mật khẩu tạm (chỉ hiển thị một lần):',
    createAdminOneTimeWarning:'Hãy bàn giao an toàn cho quản trị viên mới. Lần đăng nhập đầu tiên sẽ yêu cầu đổi mật khẩu mới (≥ 12 ký tự) và khuyến nghị bật 2FA ngay.',
    createAdminDone:'Đã lưu mật khẩu tạm',
    createAdminClose:'Đóng hộp thoại tạo quản trị viên',
    createAdminCopied:'Đã sao chép thông tin đăng nhập tạm vào bộ nhớ tạm.',
    email_already_exists:'Email này đã tồn tại trong hệ thống.',
    username_already_exists:'Tên đăng nhập này đã được sử dụng.',
    invalid_username:'Tên đăng nhập chỉ gồm 3–64 ký tự chữ, số, dấu chấm, gạch dưới hoặc gạch ngang.',
    account_not_found:'Không tìm thấy tài khoản.'
  });
  Object.assign(copy.en, {
    totpTitle:'Two-factor authentication (2FA)', totpHint:'Enter the 6-digit code from your authenticator app or a one-time backup code (XXXX-XXXX).',
    totpCodeLabel:'OTP or backup code', totpCodePlaceholder:'123456 or XXXX-XXXX',
    totpVerify:'Verify & sign in', totpBack:'Back to sign-in',
    invalid_2fa_code:'The OTP or backup code is invalid, expired, or already used.',
    invalid_2fa_challenge:'Your 2FA challenge expired. Please sign in again.',
    totp_setup_not_started:'Start 2FA setup before confirming.',
    totp_not_enabled:'2FA is not enabled on this account.',
    totp_required:'Administrator sign-in requires 2FA verification.',
    admin2faTitle:'Administrator 2FA Security',
    admin2faDesc:'Protect your admin account with RFC 6238 TOTP (Authenticator app) and one-time backup codes.',
    admin2faStart:'Set up 2FA', admin2faScanHint:'Scan this QR code with your authenticator app or enter the secret key manually:',
    admin2faCopy:'Copy', admin2faCopied:'Copied to clipboard.',
    admin2faConfirmLabel:'Enter the 6-digit OTP to activate', admin2faActivate:'Activate 2FA',
    admin2faBackupTitle:'One-time backup codes (shown once)',
    admin2faCopyAll:'Copy all',
    admin2faBackupWarning:'Store these codes safely. Each code can be used once if you lose access to your authenticator.',
    admin2faRegen:'Regenerate backup codes', admin2faDisable:'Disable 2FA',
    admin2faEnabledBadge:'2FA enabled', admin2faDisabledBadge:'2FA disabled',
    admin2faRemaining:'backup codes remaining', admin2faEnabledMsg:'2FA is now active. Save your backup codes below immediately.',
    admin2faRegenMsg:'New backup codes generated. Previous backup codes are no longer valid.',
    admin2faDisabledMsg:'2FA has been disabled for your admin account.',
    admin2faDisableConfirm:'Are you sure you want to disable 2FA on this administrator account?',
    admin2faRegenConfirm:'Regenerating backup codes invalidates all existing backup codes. Continue?',
    account_locked:'Too many consecutive failed sign-in attempts. This account is temporarily locked—please try again later.',
    turnstile_required:'Please complete the bot verification challenge before signing in.',
    turnstile_failed:'Bot verification failed. Please retry the challenge.',
    turnstile_unavailable:'Bot verification is temporarily unavailable. Please try again shortly.',
    sessionsTitle:'Active Sessions & Devices',
    sessionsDesc:'Review active devices signed in to your account and revoke unfamiliar sessions.',
    sessionsRefresh:'Refresh', sessionsRevokeOthers:'Sign out other devices',
    sessionsCurrent:'This device', sessionsRevoke:'Revoke',
    sessionsCreated:'Signed in', sessionsLastSeen:'Last active',
    sessionsIp:'IP', sessionsEmpty:'No active sessions found.',
    sessionsRevokedMsg:'The selected session has been revoked.',
    sessionsRevokedOthersMsg:'Signed out all other devices.',
    sessionsConfirmRevoke:'Are you sure you want to revoke this login session?',
    sessionsConfirmRevokeOthers:'Sign out every other active device except this session?',
    session_not_found:'This session has already expired or been revoked.',
    vnuRoleLockedHint:'VNU student accounts cannot be promoted directly to Administrator',
    createAdminBtn:'+ New administrator',
    createAdminTitle:'Create administrator account',
    createAdminDesc:'Create an independent administrator account with a strong temporary password (≥ 16 chars). Password change is required on first sign-in.',
    createAdminEmail:'Administrator email',
    createAdminDisplayName:'Display name',
    createAdminUsername:'Username (optional)',
    createAdminUsernamePlaceholder:'e.g. admin-curriculum (leave blank to sign in with email)',
    createAdminSubmit:'Create account',
    createAdminCancel:'Cancel',
    createAdminSuccess:'Administrator account created successfully.',
    createAdminTempPassword:'Temporary password (shown once):',
    createAdminOneTimeWarning:'Share this securely with the new administrator. First sign-in requires setting a new password (≥ 12 chars) and enabling 2FA is recommended.',
    createAdminDone:'I have saved the temporary password',
    createAdminClose:'Close create administrator dialog',
    createAdminCopied:'Temporary credentials copied to clipboard.',
    email_already_exists:'This email address is already registered.',
    username_already_exists:'This username is already taken.',
    invalid_username:'Username must be 3–64 letters, numbers, dots, underscores, or hyphens.',
    account_not_found:'Account not found.'
  });
  const t = key => copy[window.workspaceI18n.language === 'en' ? 'en' : 'vi'][key] || copy.vi[key] || copy.vi.fallback;
  function notice(key = '', error = false) { noticeKey = key; noticeError = error; $('auth-notice').textContent = key ? t(key) : ''; $('auth-notice').classList.toggle('is-error', error); }
  function clearSecrets() {
    document.querySelectorAll('#system-auth input[type=password], #system-auth input[data-secret]').forEach(input => {
      input.value = '';
      if (input.hasAttribute('data-secret')) input.type = 'password';
    });
    document.querySelectorAll('#system-auth [data-reveal-target]').forEach(button => {
      button.setAttribute('aria-label', t('showPassword'));
      button.title = t('showPassword');
    });
  }
  function emit() { document.dispatchEvent(new CustomEvent('workspace:account-change', {detail: account})); }
  function expire(reason = '') { restoringSession = false; epoch++; closeAccountDetail(false); closeCreateAdminModal(false); account = null; csrfToken = ''; totpChallenge = ''; admin2faState = null; activeSessions = []; adminRows = []; adminTotal = 0; mode = 'student'; clearSecrets(); $('admin-users').replaceChildren(); showAdminUsersNotice(''); notice(reason, Boolean(reason)); render(); emit(); }
  function lock(value) { busy = value; document.querySelectorAll('#system-auth button, #system-logout').forEach(node => { node.disabled = value; }); }
  async function request(path, method = 'GET', body) {
    const current = epoch;
    const response = await fetch(path, {method, credentials:'same-origin', cache:'no-store', headers:{...(body ? {'Content-Type':'application/json'} : {}), ...(method !== 'GET' && csrfToken ? {'X-CSRF-Token':csrfToken} : {})}, body:body ? JSON.stringify(body) : undefined});
    const result = await response.json();
    if (path.startsWith('/admin/') && (current !== epoch || account?.role !== 'admin')) {
      throw new DOMException('Admin session changed', 'AbortError');
    }
    if (!response.ok) { if (current === epoch && response.status === 401 && !['/auth/login','/auth/login/2fa','/auth/vnu','/me/password','/me/2fa/setup','/me/2fa/confirm','/me/2fa/backup-codes/regenerate','/me/2fa/disable'].includes(path)) expire('session_expired'); throw new Error(result.detail || 'fallback'); }
    return result;
  }
  async function refresh() {
    const current = epoch, result = await request('/auth/session');
    if (current !== epoch) return;
    restoringSession = false;
    if (!result.authenticated) { if (account) expire('session_expired'); else { account = null; csrfToken = ''; render(); } }
    else { if(account && account.session_id !== result.account.session_id) { epoch++; closeAccountDetail(false); } account = result.account; csrfToken = result.csrf_token; mode = account.must_change_password || (account.role === 'admin' && mode === 'password') ? 'password' : account.role === 'admin' ? 'admin' : 'workspace'; render(); emit(); }
    return account;
  }
  function switchAdminTab(tabName, focus = false, historyMode = 'push') {
    if (!adminTabs.includes(tabName)) return;
    if (tabName !== adminCurrentTab && detailDialog?.open) closeAccountDetail(false);
    adminCurrentTab = tabName;
    const route = `#admin/${tabName}`;
    if (account?.role === 'admin' && mode === 'admin' && historyMode !== 'preserve' && location.hash !== route)
      history[historyMode === 'replace' ? 'replaceState' : 'pushState'](null, '', route);
    adminTabs.forEach(name => {
      const btn = $(`admin-tab-${name}`);
      const panel = $(`admin-panel-${name}`);
      const active = name === tabName;
      if (btn) {
        btn.setAttribute('aria-selected', String(active));
        btn.setAttribute('tabindex', active ? '0' : '-1');
        btn.classList.toggle('active', active);
        if (active && focus) btn.focus();
      }
      if (panel) {
        const entering = active && panel.hidden;
        panel.hidden = !active;
        panel.classList.toggle('active', active);
        if (entering) window.workspaceMotion?.reveal(panel, 'pop');
      }
    });
    if (tabName === 'users') {
      loadAdmin();
      loadAdmin2FA();
      loadSessions('admin');
    } else if (tabName === 'overview') {
      if (window.adminOverview?.load) window.adminOverview.load();
    } else if (tabName === 'curriculum') {
      if (window.adminCurriculum?.load) window.adminCurriculum.load();
    } else if (tabName === 'crawler') {
      if (window.adminCrawler?.load) window.adminCrawler.load();
    } else if (tabName === 'audit') {
      if (window.adminAudit?.load) window.adminAudit.load();
    } else if (tabName === 'announcements') {
      if (window.adminAnnouncements?.load) window.adminAnnouncements.load();
    }
  }
  function render() {
    if (account?.role === 'admin' && mode === 'workspace') mode = 'admin';
    document.querySelectorAll('[data-auth-copy]').forEach(node => { node.textContent = t(node.dataset.authCopy); });
    document.querySelectorAll('[data-auth-placeholder]').forEach(node => { node.placeholder = t(node.dataset.authPlaceholder); });
    document.querySelectorAll('[data-reveal-target]').forEach(button => {
      const input = $(button.dataset.revealTarget), key = input?.type === 'text' ? 'hidePassword' : 'showPassword';
      button.setAttribute('aria-label', t(key)); button.title = t(key);
    });
    $('system-session-loading').setAttribute('aria-busy', String(restoringSession));
    document.body.dataset.authState = restoringSession ? 'loading' : mode === 'admin' && account ? 'admin' : mode === 'workspace' && account ? 'workspace' : 'auth';
    $('system-account').hidden = !account; $('system-account-name').textContent = account ? (account.vnu_subject || account.email || account.display_name) + ' · ' + t(account.role === 'admin' ? 'adminRole':'studentRole') : '';
    const compactAdminHeader = typeof matchMedia === 'function' && matchMedia('(max-width: 1080px)').matches;
    const adminMenu = account?.role === 'admin' && mode === 'admin' && compactAdminHeader;
    menuToggle.hidden = !adminMenu;
    menuToggle.setAttribute('aria-label', t('accountMenu'));
    headerControls.setAttribute('aria-label', t('accountMenu'));
    if (adminMenu) {
      headerControls.setAttribute('popover', 'auto');
    } else {
      if (headerControls.matches(':popover-open')) headerControls.hidePopover();
      headerControls.removeAttribute('popover');
      headerControls.removeAttribute('style');
      menuToggle.setAttribute('aria-expanded', 'false');
    }
    $('system-home').hidden = account?.role !== 'student' || account.must_change_password || mode === 'workspace';
    $('system-admin').hidden = mode !== 'admin' || !account || account.role !== 'admin';
    for (const key of ['student','login','totp','password']) {
      const formEl = $(`auth-${key}-form`);
      if (formEl) formEl.hidden = mode !== key;
    }
    $('auth-login-tab').hidden = Boolean(account); $('auth-student-tab').hidden = Boolean(account);
    $('auth-login-tab').setAttribute('aria-pressed', String(mode === 'login' || mode === 'totp')); $('auth-student-tab').setAttribute('aria-pressed', String(mode === 'student'));
    notice(noticeKey, noticeError);
    if (mode === 'admin') {
      const dashboardAnchor = location.hash.startsWith('#admin-dashboard-');
      const routeTab = location.hash.startsWith('#admin/') ? location.hash.slice(7) : '';
      switchAdminTab(dashboardAnchor ? 'overview' : adminTabs.includes(routeTab) ? routeTab : 'overview', false, dashboardAnchor ? 'preserve' : 'replace');
      if (adminCurrentTab === 'users') { renderAdmin(); renderAdmin2FA(); renderSessions('admin'); }
    } else if (mode === 'workspace' && account?.role === 'student') {
      renderSessions('student');
    } else if (!account) {
      renderTurnstileWidgets();
    }
  }
  function renderTurnstileWidgets() {
    const slots = {student: $('auth-vnu-turnstile'), login: $('auth-login-turnstile')};
    for (const [key, slot] of Object.entries(slots)) {
      if (!slot) continue;
      slot.hidden = !turnstileState.enabled || mode !== key;
      if (!turnstileState.enabled || mode !== key || !window.turnstile || turnstileState.widgets[key] !== undefined) continue;
      turnstileState.widgets[key] = window.turnstile.render(slot, {
        sitekey: turnstileState.siteKey,
        callback: token => { turnstileState.tokens[key] = token; },
        'expired-callback': () => { turnstileState.tokens[key] = ''; },
        'error-callback': () => { turnstileState.tokens[key] = ''; }
      });
    }
  }
  function resetTurnstile(key) {
    turnstileState.tokens[key] = '';
    if (window.turnstile && turnstileState.widgets[key] !== undefined) {
      try { window.turnstile.reset(turnstileState.widgets[key]); } catch { /* ignore */ }
    }
  }
  async function loadAuthConfig() {
    try {
      const response = await fetch('/auth/config', {method: 'GET', credentials: 'same-origin', cache: 'no-store'});
      if (!response.ok) return;
      const cfg = await response.json();
      if (!cfg?.turnstile_enabled || !cfg.turnstile_site_key) return;
      turnstileState.enabled = true;
      turnstileState.siteKey = cfg.turnstile_site_key;
      if (window.turnstile) {
        renderTurnstileWidgets();
      } else if (!turnstileState.scriptLoading) {
        turnstileState.scriptLoading = true;
        const script = document.createElement('script');
        script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
        script.async = true;
        script.defer = true;
        script.onload = () => renderTurnstileWidgets();
        document.head.appendChild(script);
      }
    } catch {
      // Optional endpoint; ignore when unavailable in offline UI tests.
    }
  }
  function switchMode(value) { if (value !== 'totp') totpChallenge = ''; mode = value; clearSecrets(); notice(); render(); }
  async function submit(form, action) {
    if (busy) return;
    const current = epoch; lock(true); notice('loading');
    try { await action(current); }
    catch (error) { if (current === epoch) { notice(error.message, true);  } }
    finally { clearSecrets(); lock(false); }
  }
  $('auth-login-tab').onclick = () => switchMode('login');
  $('auth-student-tab').onclick = () => switchMode('student');
  document.querySelectorAll('[data-reveal-target]').forEach(button => { button.onclick = () => {
    const input = $(button.dataset.revealTarget); if (!input || busy) return;
    input.type = input.type === 'password' ? 'text' : 'password';
    button.setAttribute('aria-label', t(input.type === 'text' ? 'hidePassword' : 'showPassword'));
    button.title = t(input.type === 'text' ? 'hidePassword' : 'showPassword');
  }; });
  $('auth-login-form').onsubmit = event => { event.preventDefault(); submit(event.target, async current => {
    const body = {username:$('auth-login-email').value,password:$('auth-login-password').value};
    if (turnstileState.enabled) {
      if (!turnstileState.tokens.login) throw new Error('turnstile_required');
      body.turnstile_token = turnstileState.tokens.login;
    }
    clearSecrets();
    try {
      const result = await request('/auth/login','POST',body);
      if (current !== epoch) return;
      if (result?.requires_2fa && result.challenge_token) {
        totpChallenge = result.challenge_token;
        mode = 'totp';
        notice();
        render();
        $('auth-totp-code')?.focus();
        return;
      }
      totpChallenge = '';
      notice();
      mode = 'admin';
      await refresh();
      if (account?.role==='admin' && !account.must_change_password) { switchAdminTab('overview'); }
    } finally { body.password=''; resetTurnstile('login'); }
  }); };
  if ($('auth-totp-form')) {
    $('auth-totp-form').onsubmit = event => { event.preventDefault(); submit(event.target, async current => {
      if (!totpChallenge) throw new Error('invalid_2fa_challenge');
      const body = {challenge_token: totpChallenge, code: $('auth-totp-code').value.trim()};
      $('auth-totp-code').value = '';
      try {
        await request('/auth/login/2fa', 'POST', body);
        if (current === epoch) {
          totpChallenge = '';
          notice();
          mode = 'admin';
          await refresh();
          if (account?.role === 'admin' && !account.must_change_password) { switchAdminTab('overview'); }
        }
      } catch (err) {
        if (err.message === 'invalid_2fa_challenge') { totpChallenge = ''; mode = 'login'; render(); }
        throw err;
      } finally { body.code = ''; }
    }); };
  }
  if ($('auth-totp-back')) {
    $('auth-totp-back').onclick = () => switchMode('login');
  }
  $('auth-student-form').onsubmit = event => { event.preventDefault(); submit(event.target, async current => {
    const body = {username:$('auth-vnu-username').value,password:$('auth-vnu-password').value};
    if (turnstileState.enabled) {
      if (!turnstileState.tokens.student) throw new Error('turnstile_required');
      body.turnstile_token = turnstileState.tokens.student;
    }
    clearSecrets();
    try { const result=await request('/auth/vnu','POST',body); if (current===epoch) { mode='workspace'; await refresh(); if (result.warning) window.workspaceNavigate?.('portal-dialog'); document.dispatchEvent(new CustomEvent('workspace:vnu-login',{detail:{warning:result.warning}})); } } finally { body.password=''; resetTurnstile('student'); }
  }); };
  $('auth-password-form').onsubmit = event => { event.preventDefault(); submit(event.target, async current => {
    if($('auth-new-password').value!==$('auth-new-confirm').value) throw new Error('mismatch'); const body={current_password:$('auth-current-password').value,new_password:$('auth-new-password').value}; clearSecrets();
    try { await request('/me/password','POST',body); if(current===epoch) { mode='workspace'; notice('changed'); await refresh(); } } finally { body.current_password=''; body.new_password=''; }
  }); };
  $('system-logout').onclick = async () => { if(busy) return; const pending = request('/auth/logout','POST'); expire(); lock(true); try { await pending; } catch(error) { notice(error.message,true); } finally { lock(false); } };
  $('system-home').onclick = () => { if (account?.role !== 'student') return; mode='workspace'; render(); };
  let lastActionTarget = null;
  let detailRequestId = 0, detailReturnFocus = null;
  const detailDialog = $('admin-user-detail-modal');
  function closeAccountDetail(restoreFocus = true) {
    detailRequestId++;
    if (detailDialog.open) detailDialog.close();
    $('admin-user-detail-profile').replaceChildren();
    $('admin-user-detail-events').replaceChildren();
    $('admin-user-detail-state').textContent = '';
    if (restoreFocus && detailReturnFocus?.isConnected) detailReturnFocus.focus();
    detailReturnFocus = null;
  }
  function detailDate(value) {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString(window.workspaceI18n.language === 'en' ? 'en-GB' : 'vi-VN');
  }
  function renderAccountDetail(data) {
    const profile = $('admin-user-detail-profile');
    const events = $('admin-user-detail-events');
    const user = data.account;
    const fields = [
      [t('accountIdentifier'), user.vnu_subject || user.email || '—'],
      [t('accountName'), user.profile_name || user.display_name || '—'],
      [t('accountProgram'), user.profile_program || '—'],
      [t('accountCohort'), user.profile_cohort || '—'],
      [t('accountEmail'), user.email || '—'],
      [t('role'), t(user.role === 'admin' ? 'adminRole' : 'studentRole')],
      [t('status'), t(user.is_active ? 'active' : 'disabled')],
      [t('accountCreated'), detailDate(user.created_at)],
      [t('accountLastLogin'), detailDate(user.last_login_at)],
      [t('accountLastLogout'), detailDate(user.last_logout_at)]
    ];
    profile.replaceChildren();
    for (const [label, value] of fields) {
      const item = document.createElement('div');
      const term = document.createElement('dt'); term.textContent = label;
      const description = document.createElement('dd'); description.textContent = value;
      item.append(term, description); profile.append(item);
    }
    events.replaceChildren();
    const labels = {login:'accountLogin', login_vnu:'accountLoginVnu', logout:'accountLogout', advisor:'accountAdvisor', recommendation:'accountRecommendation'};
    for (const event of data.events || []) {
      if (!labels[event.kind]) continue;
      const item = document.createElement('li');
      const title = document.createElement('strong'); title.textContent = t(labels[event.kind]);
      const time = document.createElement('time'); time.textContent = detailDate(event.created_at);
      item.append(title, time); events.append(item);
    }
    $('admin-user-detail-state').textContent = events.childElementCount ? '' : t('accountDetailEmpty');
  }
  async function openAccountDetail(user, trigger) {
    const currentEpoch = epoch, currentRequest = ++detailRequestId;
    detailReturnFocus = trigger;
    $('admin-user-detail-title').textContent = t('accountDetail');
    $('admin-user-history-title').textContent = t('accountHistory');
    $('admin-user-history-limit').textContent = t('accountHistoryLimit');
    $('admin-user-history-note').textContent = t('accountHistoryNote');
    $('admin-user-detail-close').setAttribute('aria-label', t('accountDetailClose'));
    $('admin-user-detail-profile').replaceChildren();
    $('admin-user-detail-events').replaceChildren();
    $('admin-user-detail-state').textContent = t('accountDetailLoading');
    detailDialog.showModal();
    try {
      const data = await request('/admin/users/' + encodeURIComponent(user.id));
      if (currentEpoch === epoch && currentRequest === detailRequestId && detailDialog.open) renderAccountDetail(data);
    } catch (error) {
      if (error.name !== 'AbortError' && currentEpoch === epoch && currentRequest === detailRequestId && detailDialog.open)
        $('admin-user-detail-state').textContent = t('accountDetailError');
    }
  }
  $('admin-user-detail-close').onclick = () => closeAccountDetail();
  detailDialog.addEventListener('close', () => closeAccountDetail());
  function showAdminUsersNotice(keyOrMessage = '', isError = false) {
    const text = keyOrMessage ? (copy.vi[keyOrMessage] || copy.en[keyOrMessage] ? t(keyOrMessage) : keyOrMessage) : '';
    const panelNotice = $('admin-users-notice');
    if (panelNotice) {
      panelNotice.textContent = text;
      panelNotice.classList.toggle('is-error', Boolean(text && isError));
      panelNotice.classList.toggle('is-success', Boolean(text && !isError));
      if (text && isError) panelNotice.scrollIntoView({behavior: 'smooth', block: 'nearest'});
    }
    if ($('admin-notice')) {
      $('admin-notice').textContent = text;
      $('admin-notice').classList.toggle('is-error', Boolean(text && isError));
    }
  }
  async function loadAdmin() { const current=epoch; try { const result=await request(`/admin/users?page=${adminPage}&q=${encodeURIComponent($('admin-query').value)}`); if(current!==epoch || account?.role!=='admin') return; adminRows=result.items; adminTotal=result.total; renderAdmin(); } catch(error) { if(current===epoch) showAdminUsersNotice(error.message, true); } }
  function renderAdmin() {
    const table=$('admin-users'); table.replaceChildren(); const head=table.createTHead().insertRow(); [t('email'),t('name'),t('role'),t('status'),t('actions')].forEach(label=>{const th=document.createElement('th');th.scope='col';th.textContent=label;head.append(th);}); const body=table.createTBody();
    let elementToFocus = null;
    adminRows.forEach(user=>{const row=body.insertRow(); row.dataset.userId=user.id;
      const tdSubject=row.insertCell(); const subjectText=user.vnu_subject || user.email || '';
      const accountLink=document.createElement('button'); accountLink.type='button'; accountLink.className='admin-account-link';
      accountLink.textContent=subjectText; accountLink.setAttribute('aria-label',t('accountDetailOpen')+' '+subjectText);
      accountLink.onclick=()=>openAccountDetail(user,accountLink); tdSubject.append(accountLink);
      row.insertCell().textContent=user.display_name || '—';
      const hasAdminCreds = user.has_admin_credentials !== undefined
        ? Boolean(user.has_admin_credentials)
        : (Boolean(user.email_verified_at) && !user.vnu_subject);
      const isVnuLocked = user.role === 'student' && !hasAdminCreds;
      const roleWrap = document.createElement('div');
      roleWrap.className = 'admin-role-cell';
      const select=document.createElement('select'); select.setAttribute('aria-label',t('role')+' '+subjectText); select.className='admin-role-select';
      for(const role of ['student','admin']) select.add(new Option(t(role==='admin'?'adminRole':'studentRole'),role));
      select.value=user.role;
      select.disabled=user.id===account?.account_id || isVnuLocked;
      roleWrap.append(select);
      if (isVnuLocked) {
        select.title = t('vnuRoleLockedHint');
        const hint = document.createElement('small');
        hint.className = 'admin-role-hint';
        hint.textContent = t('vnuRoleLockedHint');
        roleWrap.append(hint);
      }
      row.insertCell().append(roleWrap);
      const tdStatus=row.insertCell();
      if (!user.is_active) tdStatus.innerHTML=`<span class="admin-status-badge badge-danger">${t('disabled')}</span>`;
      else if (!user.email_verified_at && !user.vnu_subject) tdStatus.innerHTML=`<span class="admin-status-badge badge-warning">${t('pending')}</span>`;
      else tdStatus.innerHTML=`<span class="admin-status-badge badge-success"><span class="admin-pulse-dot" aria-hidden="true"></span> ${t('active')}</span>`;
      const tdAction=row.insertCell(); const button=document.createElement('button');
      button.type='button'; button.className='portal-button '+(user.is_active?'admin-action-disable':'primary-action'); button.textContent=t(user.is_active?'disable':'enable'); button.disabled=user.id===account?.account_id; button.setAttribute('aria-label',(user.is_active?t('disable'):t('enable'))+' '+subjectText); tdAction.append(button);

      if (lastActionTarget && lastActionTarget.id === user.id) {
        if (lastActionTarget.type === 'button') elementToFocus = button;
        else if (lastActionTarget.type === 'select') elementToFocus = select;
      }

      const update=async (changes, type)=>{
        const targetIdentifier=user.vnu_subject || user.email || user.display_name || user.id;
        let confirmMsg='';
        if (changes.is_active === false) confirmMsg=`${t('confirmDisableAccount')} "${targetIdentifier}"?\n${t('confirmDisableSessionWarning')}`;
        else if (changes.is_active === true) confirmMsg=`${t('confirmEnableAccount')} "${targetIdentifier}"?`;
        else if (changes.role) confirmMsg=`${t('confirmRoleChange')} "${targetIdentifier}" -> ${t(changes.role==='admin'?'adminRole':'studentRole')}?`;
        else confirmMsg=t('confirmChange');

        if(!confirm(confirmMsg)) {renderAdmin();return;}
        lastActionTarget={id:user.id, type};
        try {await request('/admin/users/'+encodeURIComponent(user.id),'PATCH',changes);showAdminUsersNotice('');await loadAdmin();}
        catch(error){showAdminUsersNotice(error.message, true);renderAdmin();}
      };
      select.onchange=()=>update({role:select.value}, 'select');
      button.onclick=()=>update({is_active:!user.is_active}, 'button');
    });
    $('admin-total').textContent=`${adminTotal} · ${adminPage}`; $('admin-prev').disabled=adminPage<=1;$('admin-next').disabled=adminPage*25>=adminTotal;
    if (elementToFocus) elementToFocus.focus();
  }
  const createAdminDialog = $('admin-create-admin-modal');
  let createAdminReturnFocus = null;
  function closeCreateAdminModal(restoreFocus = true) {
    if (createAdminDialog?.open) createAdminDialog.close();
    if ($('admin-create-admin-form')) {
      $('admin-create-admin-form').reset();
      $('admin-create-admin-form').hidden = false;
    }
    if ($('admin-create-admin-result')) $('admin-create-admin-result').hidden = true;
    if ($('admin-created-password')) $('admin-created-password').textContent = '';
    if ($('admin-created-email')) $('admin-created-email').textContent = '';
    if ($('admin-created-username')) $('admin-created-username').textContent = '';
    if ($('admin-create-admin-error')) {
      $('admin-create-admin-error').textContent = '';
      $('admin-create-admin-error').classList.remove('is-error', 'is-success');
    }
    if (restoreFocus && createAdminReturnFocus?.isConnected) createAdminReturnFocus.focus();
    createAdminReturnFocus = null;
  }
  if ($('admin-create-admin-btn') && createAdminDialog) {
    $('admin-create-admin-btn').onclick = () => {
      createAdminReturnFocus = $('admin-create-admin-btn');
      closeCreateAdminModal(false);
      $('admin-create-admin-close')?.setAttribute('aria-label', t('createAdminClose'));
      createAdminDialog.showModal();
      $('admin-create-email')?.focus();
    };
  }
  if ($('admin-create-admin-close')) $('admin-create-admin-close').onclick = () => closeCreateAdminModal();
  if ($('admin-create-admin-cancel')) $('admin-create-admin-cancel').onclick = () => closeCreateAdminModal();
  if ($('admin-created-done')) $('admin-created-done').onclick = () => closeCreateAdminModal();
  createAdminDialog?.addEventListener('close', () => closeCreateAdminModal(false));
  if ($('admin-create-admin-form')) {
    $('admin-create-admin-form').onsubmit = async event => {
      event.preventDefault();
      const errEl = $('admin-create-admin-error');
      const submitBtn = $('admin-create-admin-submit');
      const payload = {
        email: $('admin-create-email').value.trim(),
        display_name: $('admin-create-display-name').value.trim(),
      };
      const rawUsername = $('admin-create-username').value.trim();
      if (rawUsername) payload.username = rawUsername;
      if (errEl) { errEl.textContent = ''; errEl.classList.remove('is-error', 'is-success'); }
      if (submitBtn) submitBtn.disabled = true;
      try {
        const result = await request('/admin/users/admin', 'POST', payload);
        $('admin-create-admin-form').hidden = true;
        if ($('admin-created-email')) $('admin-created-email').textContent = result.account?.email || payload.email;
        if ($('admin-created-username')) $('admin-created-username').textContent = result.account?.username || '—';
        if ($('admin-created-password')) $('admin-created-password').textContent = result.temporary_password || '';
        if ($('admin-create-admin-result')) $('admin-create-admin-result').hidden = false;
        showAdminUsersNotice('createAdminSuccess', false);
        await loadAdmin();
      } catch (error) {
        if (errEl) {
          errEl.textContent = t(error.message);
          errEl.classList.add('is-error');
        }
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    };
  }
  if ($('admin-created-copy')) {
    $('admin-created-copy').onclick = async () => {
      const emailText = $('admin-created-email')?.textContent || '';
      const userText = $('admin-created-username')?.textContent || '';
      const pwdText = $('admin-created-password')?.textContent || '';
      if (!pwdText || !navigator.clipboard) return;
      const loginLine = userText && !userText.startsWith('local:') ? `${emailText} / ${userText}` : emailText;
      await navigator.clipboard.writeText(`Admin: ${loginLine}\nTemporary password: ${pwdText}`);
      const errEl = $('admin-create-admin-error');
      if (errEl) { errEl.textContent = t('createAdminCopied'); errEl.classList.remove('is-error'); errEl.classList.add('is-success'); }
    };
  }
  $('admin-search-form').onsubmit=event=>{event.preventDefault();adminPage=1;loadAdmin();};
  $('admin-prev').onclick=()=>{adminPage--;loadAdmin();};
  $('admin-next').onclick=()=>{adminPage++;loadAdmin();};

  function setAdmin2faNotice(text = '', isError = false) {
    const el = $('admin-2fa-notice');
    if (!el) return;
    el.textContent = text;
    el.classList.toggle('is-error', isError);
  }
  function showAdmin2faBackupCodes(codes) {
    const box = $('admin-2fa-backup-box');
    const list = $('admin-2fa-backup-list');
    if (!box || !list) return;
    list.replaceChildren();
    for (const code of codes || []) {
      const li = document.createElement('li');
      const el = document.createElement('code');
      el.textContent = code;
      li.append(el);
      list.append(li);
    }
    box.hidden = !(codes && codes.length);
  }
  function renderAdmin2FA() {
    const card = $('admin-2fa-card');
    if (!card || account?.role !== 'admin') return;
    if (!admin2faState) { card.hidden = true; return; }
    card.hidden = false;
    const badge = $('admin-2fa-status-badge');
    if (badge) {
      badge.className = 'admin-status-badge ' + (admin2faState.enabled ? 'badge-success' : 'badge-warning');
      badge.textContent = admin2faState.enabled
        ? `${t('admin2faEnabledBadge')} · ${admin2faState.backup_codes_remaining} ${t('admin2faRemaining')}`
        : t('admin2faDisabledBadge');
    }
    if ($('admin-2fa-setup-form')) $('admin-2fa-setup-form').hidden = admin2faState.enabled;
    if ($('admin-2fa-manage-form')) $('admin-2fa-manage-form').hidden = !admin2faState.enabled;
    if (admin2faState.enabled && $('admin-2fa-confirm-box')) $('admin-2fa-confirm-box').hidden = true;
  }
  async function loadAdmin2FA() {
    if (!$('admin-2fa-card') || account?.role !== 'admin') return;
    const current = epoch;
    try {
      const response = await fetch('/me/2fa/status', {method: 'GET', credentials: 'same-origin', cache: 'no-store'});
      if (!response.ok || current !== epoch || account?.role !== 'admin') return;
      admin2faState = await response.json();
      renderAdmin2FA();
    } catch {
      // Endpoint may not be mocked in unrelated frontend tests.
    }
  }
  if ($('admin-2fa-setup-form')) {
    $('admin-2fa-setup-form').onsubmit = async event => {
      event.preventDefault();
      const input = $('admin-2fa-setup-password');
      const pwd = input.value;
      input.value = '';
      setAdmin2faNotice(t('loading'));
      try {
        const data = await request('/me/2fa/setup', 'POST', {current_password: pwd});
        if ($('admin-2fa-qr')) $('admin-2fa-qr').src = data.qr_svg_data_url || '';
        if ($('admin-2fa-secret')) $('admin-2fa-secret').textContent = data.secret || '';
        if ($('admin-2fa-confirm-box')) $('admin-2fa-confirm-box').hidden = false;
        showAdmin2faBackupCodes([]);
        setAdmin2faNotice('');
        $('admin-2fa-confirm-code')?.focus();
      } catch (err) {
        setAdmin2faNotice(t(err.message), true);
      }
    };
  }
  if ($('admin-2fa-confirm-form')) {
    $('admin-2fa-confirm-form').onsubmit = async event => {
      event.preventDefault();
      const input = $('admin-2fa-confirm-code');
      const code = input.value.trim();
      input.value = '';
      setAdmin2faNotice(t('loading'));
      try {
        const data = await request('/me/2fa/confirm', 'POST', {code});
        admin2faState = {enabled: true, pending_setup: false, backup_codes_remaining: data.backup_codes_remaining};
        if ($('admin-2fa-confirm-box')) $('admin-2fa-confirm-box').hidden = true;
        showAdmin2faBackupCodes(data.backup_codes || []);
        setAdmin2faNotice(t('admin2faEnabledMsg'));
        renderAdmin2FA();
      } catch (err) {
        setAdmin2faNotice(t(err.message), true);
      }
    };
  }
  if ($('admin-2fa-regen-btn')) {
    $('admin-2fa-regen-btn').onclick = async () => {
      const pwdEl = $('admin-2fa-manage-password'), codeEl = $('admin-2fa-manage-code');
      if (!pwdEl.value || !codeEl.value.trim()) { $('admin-2fa-manage-form')?.reportValidity(); return; }
      if (!confirm(t('admin2faRegenConfirm'))) return;
      const payload = {current_password: pwdEl.value, code: codeEl.value.trim()};
      pwdEl.value = ''; codeEl.value = '';
      setAdmin2faNotice(t('loading'));
      try {
        const data = await request('/me/2fa/backup-codes/regenerate', 'POST', payload);
        admin2faState = {...admin2faState, backup_codes_remaining: data.backup_codes_remaining};
        showAdmin2faBackupCodes(data.backup_codes || []);
        setAdmin2faNotice(t('admin2faRegenMsg'));
        renderAdmin2FA();
      } catch (err) {
        setAdmin2faNotice(t(err.message), true);
      }
    };
  }
  if ($('admin-2fa-disable-btn')) {
    $('admin-2fa-disable-btn').onclick = async () => {
      const pwdEl = $('admin-2fa-manage-password'), codeEl = $('admin-2fa-manage-code');
      if (!pwdEl.value || !codeEl.value.trim()) { $('admin-2fa-manage-form')?.reportValidity(); return; }
      if (!confirm(t('admin2faDisableConfirm'))) return;
      const payload = {current_password: pwdEl.value, code: codeEl.value.trim()};
      pwdEl.value = ''; codeEl.value = '';
      setAdmin2faNotice(t('loading'));
      try {
        await request('/me/2fa/disable', 'POST', payload);
        admin2faState = {enabled: false, pending_setup: false, backup_codes_remaining: 0};
        showAdmin2faBackupCodes([]);
        setAdmin2faNotice(t('admin2faDisabledMsg'));
        renderAdmin2FA();
      } catch (err) {
        setAdmin2faNotice(t(err.message), true);
      }
    };
  }
  if ($('admin-2fa-copy-secret')) {
    $('admin-2fa-copy-secret').onclick = async () => {
      const secret = $('admin-2fa-secret')?.textContent || '';
      if (!secret || !navigator.clipboard) return;
      await navigator.clipboard.writeText(secret);
      setAdmin2faNotice(t('admin2faCopied'));
    };
  }
  if ($('admin-2fa-copy-codes')) {
    $('admin-2fa-copy-codes').onclick = async () => {
      const codes = Array.from(document.querySelectorAll('#admin-2fa-backup-list code')).map(n => n.textContent).join('\n');
      if (!codes || !navigator.clipboard) return;
      await navigator.clipboard.writeText(codes);
      setAdmin2faNotice(t('admin2faCopied'));
    };
  }

  function setSessionsNotice(prefix, text = '', isError = false) {
    const el = $(`${prefix}-sessions-notice`);
    if (!el) return;
    el.textContent = text;
    el.classList.toggle('is-error', isError);
  }
  function renderSessions(prefix) {
    const card = $(`${prefix}-sessions-card`);
    const list = $(`${prefix}-sessions-list`);
    const revokeOthersBtn = $(`${prefix}-sessions-revoke-others`);
    if (!card || !list) return;
    const expectedRole = prefix === 'admin' ? 'admin' : 'student';
    if (!account || account.role !== expectedRole || !activeSessions.length) {
      card.hidden = true;
      return;
    }
    card.hidden = false;
    const otherCount = activeSessions.filter(s => !s.is_current).length;
    if (revokeOthersBtn) revokeOthersBtn.disabled = otherCount === 0;
    list.replaceChildren();
    for (const item of activeSessions) {
      const li = document.createElement('li');
      li.className = 'session-item' + (item.is_current ? ' is-current' : '');
      const info = document.createElement('div');
      info.className = 'session-info';
      const titleRow = document.createElement('div');
      titleRow.className = 'session-title-row';
      const device = document.createElement('strong');
      device.textContent = item.device_label || 'Unknown device';
      titleRow.append(device);
      if (item.is_current) {
        const badge = document.createElement('span');
        badge.className = 'admin-status-badge badge-success';
        badge.textContent = t('sessionsCurrent');
        titleRow.append(badge);
      }
      const meta = document.createElement('p');
      meta.className = 'session-meta';
      const parts = [
        `${t('sessionsCreated')}: ${detailDate(item.created_at)}`,
        `${t('sessionsLastSeen')}: ${detailDate(item.last_seen_at)}`
      ];
      if (item.client_ip) parts.push(`${t('sessionsIp')}: ${item.client_ip}`);
      meta.textContent = parts.join(' · ');
      info.append(titleRow, meta);

      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'portal-button' + (item.is_current ? '' : ' admin-action-disable');
      btn.textContent = t('sessionsRevoke');
      btn.onclick = async () => {
        if (!confirm(t('sessionsConfirmRevoke'))) return;
        setSessionsNotice(prefix, t('loading'));
        try {
          const res = await request('/me/sessions/' + encodeURIComponent(item.session_id), 'DELETE');
          if (res?.is_current) { expire(); return; }
          setSessionsNotice(prefix, t('sessionsRevokedMsg'));
          await loadSessions(prefix);
        } catch (err) {
          setSessionsNotice(prefix, t(err.message), true);
        }
      };
      li.append(info, btn);
      list.append(li);
    }
  }
  async function loadSessions(prefix) {
    if (!account || !$(`${prefix}-sessions-card`)) return;
    const current = epoch;
    try {
      const response = await fetch('/me/sessions', {method: 'GET', credentials: 'same-origin', cache: 'no-store'});
      if (!response.ok || current !== epoch || !account) return;
      const data = await response.json();
      activeSessions = Array.isArray(data.sessions) ? data.sessions : [];
      renderSessions(prefix);
    } catch {
      // Optional endpoint; ignore when unavailable in legacy UI mocks.
    }
  }
  for (const prefix of ['admin', 'student']) {
    const refreshBtn = $(`${prefix}-sessions-refresh`);
    if (refreshBtn) refreshBtn.onclick = () => { setSessionsNotice(prefix, ''); loadSessions(prefix); };
    const revokeOthersBtn = $(`${prefix}-sessions-revoke-others`);
    if (revokeOthersBtn) {
      revokeOthersBtn.onclick = async () => {
        if (!confirm(t('sessionsConfirmRevokeOthers'))) return;
        setSessionsNotice(prefix, t('loading'));
        try {
          await request('/me/sessions/revoke-others', 'POST');
          setSessionsNotice(prefix, t('sessionsRevokedOthersMsg'));
          await loadSessions(prefix);
        } catch (err) {
          setSessionsNotice(prefix, t(err.message), true);
        }
      };
    }
  }
  document.addEventListener('workspace:account-change', event => {
    if (event.detail?.role === 'student') loadSessions('student');
  });

  adminTabs.forEach(name => {
    const btn = $(`admin-tab-${name}`);
    if (btn) btn.onclick = () => switchAdminTab(name);
  });
  const restoreAdminRoute = () => {
    if (account?.role !== 'admin' || mode !== 'admin') return;
    const dashboardAnchor = location.hash.startsWith('#admin-dashboard-');
    const routeTab = location.hash.startsWith('#admin/') ? location.hash.slice(7) : '';
    switchAdminTab(dashboardAnchor ? 'overview' : adminTabs.includes(routeTab) ? routeTab : 'overview', false, dashboardAnchor ? 'preserve' : 'replace');
  };
  window.addEventListener('popstate', restoreAdminRoute);
  window.addEventListener('hashchange', restoreAdminRoute);
  const adminNav = document.querySelector('.admin-nav-tabs');
  if (adminNav) {
    adminNav.addEventListener('keydown', event => {
      const currentIndex = adminTabs.indexOf(adminCurrentTab);
      if (currentIndex === -1) return;
      let nextIndex = -1;
      if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
        nextIndex = (currentIndex + 1) % adminTabs.length;
      } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
        nextIndex = (currentIndex - 1 + adminTabs.length) % adminTabs.length;
      } else if (event.key === 'Home') {
        nextIndex = 0;
      } else if (event.key === 'End') {
        nextIndex = adminTabs.length - 1;
      }
      if (nextIndex !== -1) {
        event.preventDefault();
        switchAdminTab(adminTabs[nextIndex], true);
      }
    });
  }

  document.addEventListener('workspace:language-change',render);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden && account && !busy) refresh().catch(error=>notice(error.message,true));});
  window.systemAuth={get account(){return account;},get csrf(){return csrfToken;},request,refresh,expire,switchAdminTab};
  render(); loadAuthConfig(); window.systemAuth.ready=refresh().catch(error=>{restoringSession=false;notice(error.message,true);render();});
})();
