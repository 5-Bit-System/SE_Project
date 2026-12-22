# Sao lưu và khôi phục PostgreSQL production

Bản dump chứa dữ liệu sinh viên thật. Không đưa vào Git, CI artifacts hoặc kênh chat; xóa bản tải về sau khi dùng.

## Đang chạy gì

| Hạng mục | Giá trị |
| --- | --- |
| Nguồn | VM `se-project-vm-my` (`SE-PROJECT-MY-RG`, `malaysiawest`), service `db`, database `ai07` |
| Lịch | `se-postgres-backup.timer`, 02:00 giờ Việt Nam mỗi ngày, chạy bù nếu VM tắt lúc đó. Lỗi thì thử lại, tối đa 3 lần cách nhau 10 phút |
| Nơi lưu | `seprojectstorage2026/production` (riêng tư, `eastasia`): `daily/<UTC>/` và `manual/<UTC>/` |
| Thời hạn giữ | `daily/` tự xóa sau 14 ngày, cộng 7 ngày soft delete. `manual/` không tự xóa |
| Quyền của VM | Managed Identity, role `SE Backup Blob Writer`: đọc và ghi container, không xóa được |
| Cảnh báo | Rule `se-postgres-backup-missing` gửi email khi 26 giờ không có bản `daily/` hoàn chỉnh. Rule chạy trên Azure nên vẫn báo khi VM chết |

Mỗi lượt gồm `ai07.dump` (`pg_dump -Fc`) và `manifest.json` (thời điểm, commit app, revision migration, SHA-256). Script tải dump ngược về để đối chiếu SHA-256 rồi mới ghi bản kê. **Lượt không có `manifest.json` là lượt hỏng, không dùng để khôi phục.**

## Chạy tay trước migration rủi ro

```bash
BACKUP_CONTAINER_URL=https://seprojectstorage2026.blob.core.windows.net/production se-postgres-backup manual
```

Xem lượt gần nhất: `journalctl -u se-postgres-backup -n 20` và `systemctl list-timers se-postgres-backup.timer`.

## Khôi phục

Cần Azure CLI đã đăng nhập với quyền đọc storage account, và Docker. Thay `RUN` bằng lượt cần dùng.

```bash
RUN=daily/20261222T085836Z
az storage blob download-batch --account-name seprojectstorage2026 --auth-mode key \
  -s production --pattern "$RUN/*" -d restore
cd "restore/$RUN"
echo "$(jq -r .sha256 manifest.json)  ai07.dump" | sha256sum -c

docker run -d --name se_restore -e POSTGRES_USER=ai07 -e POSTGRES_DB=ai07 \
  -e POSTGRES_HOST_AUTH_METHOD=trust -p 127.0.0.1:5439:5432 pgvector/pgvector:pg16
docker exec se_restore pg_isready -h 127.0.0.1 -U ai07   # chờ tới khi sẵn sàng
docker exec -i se_restore pg_restore --exit-on-error -U ai07 -d ai07 < ai07.dump
```

Chạy app ở đúng `app_commit` trong bản kê, trỏ `DATABASE_URL` và `HUS_DATABASE_URL` vào cổng 5439, rồi kiểm tra `/health` và `/ready/details`. `trust` chỉ dùng cho máy diễn tập cách ly. Diễn tập xong: `docker rm -f -v se_restore` và xóa thư mục `restore`.

Khi có sự cố thật, khôi phục vào volume mới của `docker-compose.prod.yml` trên máy thay thế, kiểm tra xong mới đổi bản ghi DNS trên Cloudflare. Bật lại backup trên máy mới theo mục dưới.

**Backup không chứa `.env` và `.env.auth`.** Hai file này chỉ nằm ở `~/se-project-config` trên VM; giữ một bản trong nơi quản lý bí mật của nhóm.

## Cài lại trên VM khác

1. Cài `azcopy` từ kho gói của Microsoft và `jq`.
2. Bật system-assigned identity cho VM, gán role `SE Backup Blob Writer` ở phạm vi container `production`.
3. Từ thư mục repo:

```bash
sudo install -m 755 deploy/backup/backup_postgres.sh /usr/local/bin/se-postgres-backup
sudo install -m 644 deploy/backup/se-postgres-backup.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now se-postgres-backup.timer
```

CD không tự cài lại script này; sửa file trong `deploy/backup/` thì chạy lại bước 3. `lifecycle.json` và `alert.json` là cấu hình đang dùng trên Azure; thay `SUBSCRIPTION_ID` trong `alert.json` bằng ID thật trước khi áp dụng.

## Kết quả diễn tập 22/12/2026

- Một lượt backup mất khoảng 12 giây; dump 3,5 MB.
- Tải về, đối chiếu SHA-256 và khôi phục vào container trống: 36 giây, trong đó `pg_restore` 5 giây.
- Số bản ghi của 8 bảng (tài khoản, bảng điểm, kế hoạch học kỳ, checkpoint, ảnh góp ý, chương trình, vector) khớp production.
- App ở commit `160f9d9` đọc được bản khôi phục: `/health` 200, `/ready/details` báo sẵn sàng. LLM tắt và khóa đăng nhập là giá trị thử.
- Chưa thử: đăng nhập và mở bảng điểm bằng tài khoản thật, dựng lại trọn VM. Vì vậy chưa có số đo RTO đầy đủ.
