# multi_codex

Dùng nhiều tài khoản ChatGPT trong cùng một dự án với extension Codex trên VS Code hoặc Antigravity.
Lưu đăng nhập riêng, chuyển nhanh, xem quota tất cả tài khoản và tự thử chuyển
sang tài khoản tiếp theo khi lượt làm việc dừng vì hết quota.

Đây là công cụ cộng đồng ở giai đoạn thử nghiệm, không phải sản phẩm chính thức
của OpenAI. Công cụ dùng CLI đi kèm `openai.chatgpt`, không sửa mã extension OpenAI.

## Yêu cầu

- **Linux x86_64** với môi trường desktop. Windows, WSL, macOS và ARM chưa được bộ cài hỗ trợ.
- **Python 3.11 trở lên**, chỉ dùng thư viện chuẩn; không cần pip, Node hoặc npm để cài.
- **VS Code hoặc Antigravity**, có CLI quản lý extension; có thể chỉ định đường dẫn bằng `--code`.
- Kết nối mạng và các tài khoản ChatGPT có quyền sử dụng Codex.
- Cần ít nhất hai tài khoản để bật tự chuyển.

Kiểm tra bằng `python3 --version` và `code --version`.

## Cài bằng một script

```bash
git clone https://github.com/giangpvg2/multi_codex.git
cd multi_codex
bash install.sh
```

### Bản Antigravity

Trong cùng thư mục clone, chạy script riêng:

```bash
bash install-antigravity.sh
```

Script tự tìm CLI `antigravity`, `antigravity-ide` và một số vị trí cài Linux thông
dụng. Nếu chưa tìm thấy, truyền đường dẫn CLI (file trong thư mục `bin` của editor):

```bash
bash install-antigravity.sh --code /duong/dan/antigravity/bin/antigravity
```

Bản này tạo lệnh `~/.local/bin/multi-codex-antigravity`, ứng dụng
**Codex Switcher — Antigravity**, vùng cài đặt và đăng nhập riêng. Có thể cài cả
hai bản trên cùng máy. Mỗi bản cần đăng nhập các tài khoản của mình một lần:

```bash
~/.local/bin/multi-codex-antigravity add acc1
~/.local/bin/multi-codex-antigravity add acc2
~/.local/bin/multi-codex-antigravity auto on
~/.local/bin/multi-codex-antigravity open /duong/dan/du-an
```

Các lệnh và menu bên dưới áp dụng cho cả hai editor. Với Antigravity, thay
`multi-codex` bằng `multi-codex-antigravity`.

Không cần `sudo`. Script kiểm tra môi trường, cài extension `openai.chatgpt` nếu
chưa có, sao chép ứng dụng, đóng gói/cài extension quản lý, tạo lệnh
`~/.local/bin/multi-codex` và mục **Codex Switcher** trong menu ứng dụng.
Không tự nhập phiên đăng nhập của bản Codex gốc.

Có thể di chuyển hoặc xóa thư mục clone sau khi cài. Ứng dụng chạy từ bản sao tại
`~/.local/share/multi-codex/app/`. Nếu VS Code đang mở, chạy
**Ctrl+Shift+P → Developer: Reload Window** một lần.

### Đăng nhập lần đầu

Đăng nhập từng tài khoản bằng luồng chính thức trong trình duyệt:

```bash
~/.local/bin/multi-codex add acc1
~/.local/bin/multi-codex add acc2
~/.local/bin/multi-codex auto on
~/.local/bin/multi-codex open /duong/dan/du-an
```

Thay `/duong/dan/du-an` bằng thư mục dự án của bạn. Nếu trình duyệt chọn sẵn tài
khoản cũ, chọn dùng tài khoản khác cho `acc2`. Mỗi tài khoản cần đăng nhập lần đầu;
không đưa mật khẩu hoặc token vào lệnh. Hai tên trỏ đến cùng một tài khoản sẽ bị từ chối.

Các lệnh trên dùng đường dẫn đầy đủ nên vẫn chạy khi `~/.local/bin` chưa có trong
`PATH`. Nếu đã có trong `PATH`, có thể dùng `multi-codex` thay cho đường dẫn đầy đủ.

## Dùng trong editor

**Ctrl+Shift+P → Codex Switcher: Open This Project in Isolated Window**

Lệnh mở dự án hiện tại trong cửa sổ Switcher, hoặc hiện hộp chọn nếu chưa mở thư
mục. Trong cửa sổ Switcher, dùng **File → Open Folder** để đổi dự án. Các tài khoản
đã lưu dùng cho mọi dự án, không gắn với đường dẫn cố định.

Bấm nút tài khoản ở thanh trạng thái để thêm/chọn tài khoản, bật/tắt Auto, xem
quota hoặc mở thư mục khác. Chỉ dùng một cửa sổ Switcher mỗi lần. Dự án nằm nguyên
tại chỗ; lịch sử chat nằm riêng, không tự nhập chat cũ của bản Codex gốc.

### Xem quota tất cả tài khoản

Bấm nút tài khoản → **Xem quota tất cả tài khoản**, hoặc:

**Ctrl+Shift+P → Codex Switcher: View All Account Quotas**

Mỗi tài khoản có hai dòng, ví dụ:

```text
ng**na@gm**.com                         acc1 · đang dùng
5h  38%  ↻ 20:21    |    Weekly  90%  ↻ 02/01 20:21
```

- Email được che phần tên và tên miền trước khi đưa lên giao diện và lưu cache.
- Phần trăm là quota **còn lại**: `100 - usedPercent`.
- Giờ reset dùng **giờ Việt Nam (UTC+7)**; Weekly có ngày/tháng.
- Bấm **↻** để đọc lại tất cả; xem tài khoản khác không đổi tài khoản hoặc dừng tác vụ đang làm.
- Tài khoản đọc lỗi hiện **—**, không lấy số của tài khoản khác hoặc coi là 100%.
- Trong lúc tải có thể hiện dữ liệu lần đọc trước, kèm thời điểm cập nhật.

### Lệnh terminal

```bash
multi-codex list
multi-codex add acc3
multi-codex switch acc2
multi-codex auto on
multi-codex auto off
multi-codex quota        # Cần cửa sổ Switcher đang chạy
multi-codex quota-all
multi-codex status
multi-codex open
multi-codex open "/path/with spaces/project"
```

Để đăng nhập lại tài khoản đã lưu, chuyển sang tài khoản khác rồi chạy
`multi-codex add <tên-cũ>`. Nếu thêm tài khoản đầu tiên từ giao diện khi backend
đang chưa đăng nhập, Reload Window sau khi đăng nhập xong.

## Tự chuyển và giới hạn

Chỉ tự chuyển khi nhận lỗi có cấu trúc `usageLimitExceeded`, sau khi lượt kết thúc
và không còn tác vụ, RPC hoặc yêu cầu phê duyệt khác đang chờ. Công cụ lưu phiên,
tắt backend cũ, mở backend bằng tài khoản tiếp theo, đọc lại quota rồi mở cùng ID
hội thoại bằng `thread/resume`. Một lượt mới được gửi để tiếp tục từ tiến độ đã lưu.

- Giữ model, mức suy luận, sandbox và chính sách phê duyệt. Không tự chấp thuận
  lệnh. Bấm Stop sẽ hủy việc tự tiếp tục.
- Tiếp tục là **lượt mới đọc lịch sử**, không khôi phục nguyên trạng model đang
  chạy. Kiểm tra kết quả với tác vụ có tác dụng phụ để tránh làm lại bước đã xong.
- Chỉ hỗ trợ hội thoại local được lưu bền vững với provider `openai`, không phục hồi chat tạm hoặc cloud.
- Không tự chuyển vì mất mạng, HTTP 429 chung, lỗi đăng nhập, hết cửa sổ ngữ cảnh,
  giới hạn ngân sách phiên hoặc lỗi chính sách.
- Nếu còn tác vụ/phê duyệt khác, công cụ dừng và báo trạng thái; khi rảnh có thể đổi thủ công.
- Mỗi tài khoản chỉ thử một lần trong một chuỗi. Tài khoản vừa hết quota được bỏ
  qua cục bộ trong một giờ; đó không phải thời điểm reset chính thức của dịch vụ.
- Không tự đổi model nếu tài khoản mới thiếu quyền sử dụng model đã chọn.
- App-server và `chatgpt.cliExecutable` là giao diện thử nghiệm; cập nhật Codex có thể cần sửa tích hợp.

Đã kiểm tra đăng nhập/chuyển tài khoản/đọc quota thật với CLI `0.162.0-alpha.17.2`
đi kèm `openai.chatgpt` phiên bản `26.1007.21434`. Luồng hết quota/tiếp tục được kiểm
bằng fixture offline, chưa kiểm bằng cách cố dùng hết quota thật.
Phiên bản khác chưa được bảo đảm tương thích.

Bản Antigravity đã kiểm tra cài đặt, kích hoạt extension quản lý và khởi động
backend trên Antigravity IDE `1.107.0`, với CLI Codex `0.177.4`. Chưa kiểm tra
đổi tài khoản thật hoặc hết quota thật trên Antigravity.

## Tùy chọn bộ cài

```bash
bash install.sh --help
bash install.sh --code /duong/dan/code
bash install.sh --no-desktop
MULTI_CODEX_PYTHON=python3.12 bash install.sh
```

| Tùy chọn | Mặc định |
|---|---|
| `--prefix` | `~/.local/share/multi-codex/app` |
| `--bin-dir` | `~/.local/bin` |
| `--state-dir` | `~/.local/share/codex-account-switcher` |
| `--extensions-dir` | Theo `dataFolderName` của editor; VS Code thường là `~/.vscode/extensions` |
| `--code` | CLI editor được chọn, hoặc biến `MULTI_CODEX_CODE` |
| `--editor` | `vscode`; script Antigravity tự đặt `antigravity` |
| `--no-desktop` | Không tạo mục menu ứng dụng |

`MULTI_CODEX_PYTHON` chọn Python để cài và chạy launcher. `--state-dir` chọn vùng
dữ liệu riêng; launcher ghi nhớ vùng đó qua `CODEX_SWITCHER_HOME`. Thư mục ứng dụng phải tách
khỏi vùng đăng nhập. Với `--bin-dir` tùy chọn, dùng đường dẫn bộ cài in ra.

Mặc định của bản Antigravity có hậu tố `-antigravity`:
`~/.local/share/multi-codex-antigravity/app/` và
`~/.local/share/codex-account-switcher-antigravity/`. Thư mục extension được đọc
từ cấu hình editor: thường là `~/.antigravity/extensions` hoặc
`~/.antigravity-ide/extensions`. Nếu kho extension của editor không có
`openai.chatgpt`, cài VSIX chính thức qua menu **Install from VSIX** rồi chạy lại script.

## Cập nhật

Tại thư mục clone:

```bash
git pull --ff-only
bash install.sh
```

Với Antigravity, chạy lại `bash install-antigravity.sh`.

Truyền lại cùng tùy chọn đường dẫn nếu đã tùy biến khi cài lần đầu.
Tài khoản, lịch sử và Auto hiện có được giữ nguyên. Chạy **Developer: Reload Window**
một lần khi tác vụ hiện tại đã kết thúc.

## Dữ liệu đăng nhập

Mặc định dữ liệu nằm ngoài mã nguồn tại `~/.local/share/codex-account-switcher/`:

| Đường dẫn | Nội dung |
|---|---|
| `accounts/<tên>/auth.json` | Phiên đăng nhập từng tài khoản |
| `runtime/` | Codex home, tài khoản đang dùng, cấu hình và lịch sử |
| `vscode/` | Settings và dữ liệu của cửa sổ riêng |
| `install.json` | Đường dẫn launcher, VS Code và thư mục extension |
| `quota-all.json` | Lần đọc quota gần nhất, email đã che |
| `control.sock` | Socket điều khiển cục bộ, không mở cổng TCP |

Vùng dữ liệu có quyền `0700`, file đăng nhập có quyền `0600`. Không đưa vùng này
vào Git hoặc chia sẻ. Bộ cài chỉ sao chép mã nguồn, không đóng gói tài khoản,
token hay lịch sử của người tạo repo. `.gitignore` cũng loại file trạng thái/đăng nhập.

CLI Codex chính thức thực hiện đăng nhập và gọi dịch vụ; không có HTTP proxy trung
gian. Cấu hình, skills, rules và plugin có sẵn có thể được kế thừa từ `~/.codex`.
Mỗi tài khoản vẫn chịu giới hạn và quyền truy cập riêng của dịch vụ.

Bản Antigravity lưu cùng cấu trúc dưới `codex-account-switcher-antigravity/`,
với thư mục dữ liệu editor tên `antigravity/` thay cho `vscode/`.

Lệnh tùy chọn `multi-codex import-current acc1` sao chép phiên dạng file từ
`~/.codex/auth.json`. Nên dùng `add` cho lần cài mới: dùng cùng một bản sao refresh
token ở hai nơi đồng thời có thể khiến một bên cần đăng nhập lại.

## Gỡ cài đặt

Đóng cửa sổ Switcher rồi dùng lại cửa sổ VS Code gốc. Gỡ extension quản lý:

```bash
code --uninstall-extension local-tools.codex-account-switcher-local
```

Với Antigravity, dùng CLI Antigravity đã chọn thay cho `code` và xóa các đường
dẫn ứng dụng/launcher có hậu tố `-antigravity` tương ứng.

Sau đó có thể xóa `~/.local/bin/multi-codex`, `~/.local/share/multi-codex/` và
`~/.local/share/applications/codex-account-switcher.desktop`. Nếu đã dùng thư mục
extension tùy chọn, truyền cùng `--extensions-dir` cho lệnh gỡ.

Vùng `~/.local/share/codex-account-switcher/` được giữ để bảo toàn tài khoản và lịch
sử. Chỉ xóa nó nếu muốn xóa toàn bộ dữ liệu Switcher. Không cần xóa `~/.codex`.

## Phát triển và kiểm thử

Để chạy test cần Python 3.11+ và Node.js 18+, không cần package Python/npm:

```bash
python3 -m unittest discover -s tests -v
node tests/test_quota_picker.js
node --check vscode-extension/extension.js
node --check vscode-extension/quota-picker.js
bash -n install.sh
bash -n install-antigravity.sh
```

Test dùng tài khoản/CLI giả, không tạo tác vụ model. Test bộ cài dùng thư mục tạm
và CLI VS Code giả để kiểm tra cài mới, cài lại và đường dẫn có khoảng trắng.

Đóng gói VSIX thủ công: `python3 scripts/package_extension.py`.
Nếu chạy từ source, đặt **Codex Switcher: Launcher Path** trong settings của VS Code
thành đường dẫn tuyệt đối tới `switcher`. Cài qua `install.sh` sẽ tự cấu hình launcher.
