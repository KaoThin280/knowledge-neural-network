# KNOWLEDGE NEURAL NETWORK

## ĐẶC TẢ DỰ ÁN VÀ HỆ THỐNG

| Thuộc tính | Giá trị |
|---|---|
| Tên dự án | **Knowledge Neural Network (KNN)** |
| Tên giao diện/prototype | **Knowledge Orbit** |
| Loại tài liệu | Đặc tả sản phẩm, nghiệp vụ, dữ liệu và kiến trúc hệ thống |
| Phiên bản | **1.1** |
| Ngày cập nhật | **25/11/2026** |
| Trạng thái | **Baseline — các đề xuất thiết kế trước đó đã được chấp nhận** |
| Phạm vi | Đặc tả hệ thống và khả năng mở rộng, **không phải kế hoạch triển khai** |

> **Nguyên tắc đọc:** Đây là tài liệu đặc tả độc lập và là nguồn tham chiếu thống nhất cho dự án. Các quy tắc ở đây được coi là quyết định thiết kế hiện hành. Những thông số định lượng cần đo khi chạy thực tế được ghi rõ là **mục tiêu**, không phải kết quả đã kiểm chứng. Tên **Knowledge Neural Network** được dùng làm tên dự án trong tài liệu; **Knowledge Orbit** là tên trải nghiệm giao diện đồ thị. Có thể đổi tên thương mại mà không làm thay đổi nghiệp vụ.

---

## 1. Tổng quan

### 1.1. Ý tưởng

Knowledge Neural Network là ứng dụng web cho phép người dùng xây dựng **kho tri thức cá nhân dưới dạng mạng lưới các khái niệm liên kết**. Thay vì chỉ lưu tài liệu dài hoặc ghi chú theo thư mục tuyến tính, người dùng viết lại hiểu biết theo ngôn ngữ của mình trong các **Node**; quan hệ giữa các Node được biểu diễn bởi **Edge vô hướng**. Hệ thống trình bày mạng tri thức qua **đồ thị 2D** và **không gian khối cầu 3D**, đồng thời hỗ trợ tìm kiếm, chỉnh sửa, chia sẻ cộng đồng, bình chọn và tương tác bằng AI.

### 1.2. Vấn đề cần giải quyết

- Kiến thức nằm rải rác giữa nhiều ghi chú, tài liệu và đường dẫn; khó tìm lại và nhận ra quan hệ.
- Cách ghi chú dạng danh sách/thư mục không luôn phù hợp với kiến thức có nhiều mối liên hệ.
- Người học muốn diễn giải khái niệm theo cách hiểu riêng, tránh phụ thuộc vào văn bản nguồn dài và khó đọc.
- Việc phát hiện kiến thức liên quan, phát triển ghi chú và trao đổi tri thức với người khác chưa liền mạch.

### 1.3. Mục tiêu

1. Cho phép người dùng tự quản lý nội dung và cấu trúc mạng tri thức.
2. Cung cấp giao diện trực quan giúp điều hướng các khái niệm và cụm kiến thức.
3. Giữ dữ liệu bền vững, có phân quyền và không phụ thuộc vào lưu trữ của một trình duyệt.
4. Tạo không gian để công khai, khám phá, đánh giá và tái sử dụng kho tri thức.
5. Tích hợp AI Agent có khả năng **đọc/nghiên cứu/đề xuất chỉnh sửa** thông qua các công cụ được cấp quyền.
6. Cho phép các ứng dụng/LLM bên ngoài kết nối qua **Model Context Protocol (MCP)** với cơ chế ủy quyền thích hợp.
7. Duy trì kiến trúc dễ bảo trì, phù hợp vận hành trên một VPS mà không cần microservices.

### 1.4. Ngoài phạm vi lõi ban đầu

Các khả năng **nhiều kho cho một tài khoản thông thường**, **fork/merge nâng cao**, **cộng tác nhiều người cùng sửa**, **lưu file đa phương tiện**, **vector search**, **offline sync** và **ứng dụng di động native** thuộc phần mở rộng (mục 17), không phải điều kiện để hiểu hoặc vận hành lõi hệ thống. Thiết kế dữ liệu không được khóa đường mở rộng các khả năng này.

---

## 2. Thuật ngữ và mô hình khái niệm

| Thuật ngữ | Định nghĩa |
|---|---|
| User | Người dùng có tài khoản, danh tính và quyền truy cập xác định |
| Guest | Người chưa đăng nhập; chỉ được truy cập phần công khai cho phép |
| Knowledge Repository / Knowledge Base (Repo) | Kho tri thức thuộc một chủ sở hữu, gồm metadata, Node, Category và Edge |
| Node | Đơn vị kiến thức có tên, tên thay thế, phân loại, nội dung chính/phụ và metadata |
| Category | Nhãn phân loại do người dùng tự đặt trong phạm vi kho, dùng để tổ chức/mã màu Node |
| Edge / Link | Quan hệ liên kết **vô hướng** giữa hai Node cùng kho |
| Home Node | Node làm tâm mặc định khi mở kho; có thể được người dùng thay đổi |
| Current Node | Node đang được chọn/lấy làm tâm trong phiên xem; không đồng nghĩa Home Node |
| Connected Component | Tập Node có thể đi tới nhau qua Edge; kho có thể có nhiều cụm tách rời |
| Graph View | Cách hiển thị dữ liệu Node/Edge trên canvas 2D hoặc 3D |
| AI Agent | Thành phần hội thoại có thể dùng tool để đọc ngữ cảnh và đề xuất thao tác trên kho |
| MCP | Giao thức để LLM/client bên ngoài khám phá và gọi tool của hệ thống theo quyền được cấp |
| Fork | Tạo bản sao độc lập của một kho, giữ nguồn gốc bản sao theo chính sách |

**Bất biến mô hình:** Repo là vùng sở hữu và phân quyền; Node/Edge chỉ thuộc **một** Repo; Edge không mang chiều hoặc ngữ nghĩa “cha/con” mặc định; vị trí trên giao diện là dữ liệu trình bày chứ không định nghĩa quan hệ tri thức.

---

## 3. Vai trò, danh tính và quyền truy cập

### 3.1. Vai trò

- **Guest:** xem danh sách và nội dung của kho public; không chỉnh sửa, bình chọn hoặc dùng AI chat.
- **Authenticated User:** quản lý kho của chính mình; xem kho public khác; bình chọn; chat hỏi đáp với kho public theo quyền chỉ đọc; cấu hình hồ sơ.
- **Administrator:** thực hiện nghiệp vụ quản trị được ủy quyền như xử lý báo cáo, khóa/mở tài khoản, giám sát hệ thống, xem log vận hành. Không mặc nhiên được đọc nội dung private của người dùng.
- **Tài khoản hệ thống** (`system_admin`): Admin được cấp vai trò này có thể sở hữu bao nhiêu kho mẫu tùy nhu cầu. Các kho này chỉ xuất hiện trong Community sau khi chủ động công khai. Giới hạn Node và quyền truy cập kho riêng của người khác vẫn áp dụng.
- **External MCP Client:** không phải vai trò sở hữu; hành động phụ thuộc vào danh tính người ủy quyền và scope đã cấp, không tự động có quyền chỉ vì có kết nối MCP.

### 3.2. Ma trận quyền

| Hành động | Guest | Chủ kho đăng nhập | Người đăng nhập khác, kho public | Admin |
|---|:---:|:---:|:---:|:---:|
| Xem danh sách kho public | ✓ | ✓ | ✓ | ✓ |
| Xem kho public | ✓ | ✓ | ✓ | ✓ |
| Xem kho private của người khác | ✕ | ✕ | ✕ | ✕* |
| Tạo/sửa/xóa kho cá nhân | ✕ | ✓ | ✕ | ✓ trên kho mình sở hữu |
| Tạo/sửa/xóa Node, Edge trong kho | ✕ | ✓ | ✕ | ✓ trên kho mình sở hữu |
| Đổi private/public | ✕ | ✓ | ✕ | ✓ trên kho mình sở hữu |
| Bình chọn kho người khác | ✕ | ✓ | ✓ | Theo danh tính thông thường |
| Chat AI với kho của mình | ✕ | ✓ | ✕ | ✓ trên kho mình sở hữu |
| Chat AI với kho public người khác | ✕ | ✓ | ✓ (chỉ đọc) | Theo danh tính thông thường |
| Quản lý tài khoản/nội dung vi phạm | ✕ | ✕ | ✕ | ✓ theo quyền cụ thể |

\* Các tình huống pháp lý/hỗ trợ đặc biệt nếu sau này phát sinh phải có cơ chế truy cập riêng được kiểm soát, audit và chính sách minh bạch; không nằm trong quyền Admin mặc định.

### 3.3. Nguyên tắc thực thi

- **Backend là điểm quyết định quyền cuối cùng** cho REST API, giao diện AI nội bộ và MCP; giao diện ẩn nút không phải cơ chế bảo mật.
- Repository mặc định **private** khi mới tạo.
- Nếu repository đổi từ public sang private, URL công khai, tìm kiếm công cộng và tool chỉ-đọc dành cho người khác phải lập tức hết quyền truy cập (trừ dữ liệu đã được sao chép hợp pháp thành bản độc lập từ trước theo chính sách fork).
- Hệ thống kiểm tra quyền theo **identity + resource + action + scope** tại từng thao tác.
- Lệnh ghi từ AI/MCP cần quyền ghi thực sự và phải qua chính sách chấp thuận nêu tại mục 10.

---

## 4. Các quy tắc nghiệp vụ cốt lõi

| Mã | Quy tắc |
|---|---|
| BR-01 | Tài khoản thông thường sở hữu tối đa **01** repository theo quota backend. Tài khoản hệ thống (`system_admin`) được miễn quota số kho để vận hành các kho mẫu cộng đồng. |
| BR-02 | Mỗi repository chứa tối đa **50 Node** ở phạm vi lõi ban đầu; backend áp dụng quota này trong transaction trên mọi đường ghi, kể cả kho mẫu và import/MCP/AI. Schema lưu được số lượng Node lớn hơn khi thay đổi policy. |
| BR-03 | Repository được tạo ở trạng thái **private**, trừ khi chủ sở hữu chủ động công khai. |
| BR-04 | Node bắt buộc có `name` khác rỗng sau chuẩn hóa; `description` chính có mặt về cấu trúc nhưng **được phép là chuỗi rỗng** để hỗ trợ ghi chú đang phát triển. |
| BR-05 | `other_names`, `categories`, `brief` và `sub_descriptions` đều tùy chọn; một Node có thể thuộc **nhiều Category**. |
| BR-06 | Tên chính của Node là duy nhất trong phạm vi repository sau chuẩn hóa không phân biệt hoa/thường; alias có thể lặp về văn bản nhưng không được tạo định danh Node mới ngầm định. Khi alias trùng gây mơ hồ, hệ thống yêu cầu người dùng chọn Node đích. |
| BR-07 | Edge là vô hướng; mỗi cặp Node phân biệt chỉ có tối đa một Edge hoạt động; không self-loop; không Edge xuyên repository. |
| BR-08 | Liên kết thủ công được bảo vệ: tự động quét nội dung **không được tự ý xóa** Edge người dùng đã tạo/giữ thủ công. |
| BR-09 | Auto-link chỉ quét **Description chính** của Node và nhận diện tên chính/alias của Node khác theo chuẩn hóa Unicode và ranh giới từ; không tự động quét Brief hoặc phần phụ. |
| BR-10 | Auto-link mặc định chỉ **đề xuất/bổ sung** Edge mới, không tự động gỡ Edge cũ; người dùng có thể xem và xác nhận kết quả trước khi áp dụng. |
| BR-11 | Xóa Node với “chuyển liên kết” yêu cầu người dùng **chọn Node nhận liên kết** trong các Node khác cùng kho; không suy ra “Node cha” cố định từ đồ thị vô hướng. |
| BR-12 | Hủy liên kết theo Category nghĩa là xóa các Edge có **ít nhất một đầu** thuộc Category được chọn; hệ thống cho xem trước và xác nhận. |
| BR-13 | Khi xóa Node đang là Home Node, Home Node được đặt lại bằng lựa chọn của người dùng hoặc một Node còn tồn tại được xác định ổn định; nếu kho rỗng thì Home Node = null. |
| BR-14 | Mỗi User có tối đa một vote đang hiệu lực trên mỗi repository: +1 hoặc -1, có thể đổi/rút; không tự vote kho mình. |
| BR-15 | Tỷ lệ ủng hộ = `upvotes / (upvotes + downvotes) × 100%`; khi chưa có vote hiển thị “Chưa có đánh giá”. Luôn có thể hiển thị riêng số up/down. |
| BR-16 | Kho công khai của người khác là **read-only**; AI hoạt động trên kho đó cũng chỉ được dùng công cụ đọc. |
| BR-17 | AI không được tự commit thao tác ghi nếu chưa có xác nhận rõ ràng của chủ kho cho thay đổi cụ thể. |
| BR-18 | Các thay đổi nhiều bước cần tính nguyên tử; lỗi validation không được để lại Node/Edge nửa vời. |
| BR-19 | Cả 2D lẫn 3D sử dụng cùng tập dữ liệu gốc; thay đổi cách xem không thay đổi nghiệp vụ Node/Edge. |
| BR-20 | Không sử dụng `localStorage` làm nguồn dữ liệu chuẩn của tài khoản; server và PostgreSQL là nguồn lưu trữ chính. |

---

## 5. Yêu cầu chức năng: tài khoản, hồ sơ, quản lý truy cập

### 5.1. Đăng ký/đăng nhập

| ID | Yêu cầu |
|---|---|
| FR-AUTH-01 | Người dùng đăng ký bằng email và mật khẩu. |
| FR-AUTH-02 | Email là duy nhất theo dạng chuẩn hóa, không phân biệt chữ hoa/thường. |
| FR-AUTH-03 | Xác minh email bằng mã OTP có thời hạn. |
| FR-AUTH-04 | Đăng nhập bằng thông tin hợp lệ; nhận phiên xác thực an toàn; đăng xuất và thu hồi phiên. |
| FR-AUTH-05 | Quên mật khẩu: yêu cầu OTP email để đặt lại mật khẩu, không tiết lộ email có tồn tại hay không. |
| FR-AUTH-06 | Đổi mật khẩu có bước xác minh OTP email; những phiên không còn tin cậy có thể bị thu hồi. |
| FR-AUTH-07 | OTP được lưu dưới dạng hash, có thời hạn sử dụng, giới hạn lần nhập sai và giới hạn tần suất gửi lại. |
| FR-AUTH-08 | Guest mở ứng dụng được điều hướng tới trải nghiệm cộng đồng public; thao tác cần tài khoản phải yêu cầu đăng nhập. |

### 5.2. Hồ sơ và đánh giá ứng dụng

| ID | Yêu cầu |
|---|---|
| FR-PROFILE-01 | Hồ sơ lưu username, giới tính tùy chọn và phần giới thiệu bản thân tùy chọn. |
| FR-PROFILE-02 | Người dùng chỉnh sửa thông tin hồ sơ; giới tính không bắt buộc và mặc định không công khai. |
| FR-PROFILE-03 | Tên hiển thị/username có thể xuất hiện ở danh sách kho public; email không công khai. |
| FR-PROFILE-04 | Người dùng gửi đánh giá ứng dụng 1–5 sao kèm mô tả tùy chọn; có thể chỉnh sửa/rút đánh giá của mình. |
| FR-PROFILE-05 | Nội dung hồ sơ/đánh giá được kiểm tra và hiển thị an toàn, tránh chèn script. |

---

## 6. Yêu cầu chức năng: Repository và Node

### 6.1. Repository

| ID | Yêu cầu |
|---|---|
| FR-REPO-01 | Sau đăng nhập, người dùng được mở kho của mình; nếu chưa có kho, hiển thị tạo kho. |
| FR-REPO-02 | Tạo kho với tên bắt buộc và mô tả/ghi chú tùy chọn. |
| FR-REPO-03 | Chỉnh sửa tên, mô tả và trạng thái private/public của kho mình. |
| FR-REPO-04 | Backend áp dụng BR-01 theo vai trò đáng tin cậy của chủ kho. PostgreSQL lưu quan hệ một chủ sở hữu – nhiều kho. |
| FR-REPO-05 | Người dùng có thể chọn một Node làm **Home Node**; nút “Về trung tâm” đưa lại Home Node. |
| FR-REPO-06 | Xóa kho yêu cầu xác nhận rõ ràng; hành vi xóa và thời gian phục hồi tuân theo retention policy. |
| FR-REPO-07 | Repository vẫn tồn tại khi chưa có Node; khi rỗng, Home Node là null. |
| FR-REPO-08 | Chia sẻ kho public qua đường dẫn ổn định; quyền đọc được kiểm tra ở mọi request. |

### 6.2. Cấu trúc Node

Mỗi Node phải hỗ trợ:

| Thuộc tính | Kiểu logic | Bắt buộc | Ghi chú |
|---|---|---|---|
| `id` | UUID | Có | Bất biến, cấp bởi backend |
| `repository_id` | UUID | Có | Kho sở hữu Node |
| `name` | String | Có | Tên chính; unique trong kho sau chuẩn hóa |
| `other_names` | List<String> | Không | Tên thay thế/đồng nghĩa, có thể rỗng |
| `categories` | List<Category> | Không | Quan hệ nhiều-nhiều |
| `brief` | String | Không | Tóm tắt ngắn |
| `description` | Markdown string | Có về trường, nội dung có thể rỗng | Nội dung chính duy nhất |
| `sub_descriptions` | Ordered list<Section> | Không | Mỗi phần phụ gồm tiêu đề tùy chọn và nội dung Markdown |
| `created_at`, `updated_at` | Timestamp UTC | Có | Metadata hệ thống |
| `created_by`, `updated_by` | User ID | Có nếu có tác nhân | Theo dõi thay đổi |
| `version` | Integer | Có | Kiểm soát ghi đè khi chỉnh sửa |

**Quy tắc chuẩn hóa tên:** trim khoảng trắng ngoài, chuẩn hóa Unicode, so khớp case-insensitive; giữ nguyên cách viết gốc để hiển thị. Tên không được chỉ gồm ký tự khoảng trắng. Không tự gộp hai Node vì alias giống nhau.

### 6.3. Chức năng Node

| ID | Yêu cầu |
|---|---|
| FR-NODE-01 | Tạo Node riêng lẻ, kể cả Node không có liên kết. |
| FR-NODE-02 | Chỉnh sửa tên, aliases, nhiều Category, Brief, Description chính và các phần phụ. |
| FR-NODE-03 | Các phần phụ có thứ tự, có thể thêm, sửa, xóa, sắp xếp lại. |
| FR-NODE-04 | Tìm kiếm Node bằng tên chính và tất cả aliases; kết quả có thể chọn để tập trung vào Node. |
| FR-NODE-05 | Xem trước Node khi rê chuột/chọn; mở chế độ chi tiết hoặc chỉnh sửa trong panel/sheet. |
| FR-NODE-06 | Xóa Node và tất cả Edge kề, sau xác nhận. |
| FR-NODE-07 | Xóa Node đồng thời nối các Node hàng xóm cũ tới một Node đích do người dùng chọn, sau preview/diff. |
| FR-NODE-08 | Xóa nhiều Node theo Category đã chọn, có preview số Node/Edge chịu ảnh hưởng. |
| FR-NODE-09 | Không tạo Node vượt giới hạn 50; thao tác import/AI/MCP phải chịu cùng ràng buộc. |
| FR-NODE-10 | Nội dung Markdown có xem trước; HTML được render phải sanitize và cấm script nguy hiểm. |
| FR-NODE-11 | Hỗ trợ cú pháp thao tác nhanh `#new(tên)` trong lúc chỉnh sửa Description: đưa ra preview tạo Node tên tương ứng, nối với Node hiện tại sau xác nhận. |
| FR-NODE-12 | Tương tác nhanh như menu ngữ cảnh/phím tắt, không ngăn thao tác bằng bàn phím hoặc trên mobile. |
| FR-NODE-13 | Phát hiện thay đổi đồng thời bằng `version` và yêu cầu xử lý conflict thay vì ghi đè im lặng. |

### 6.4. Xóa Node có chuyển liên kết

Giả sử Node `B` có hàng xóm `A`, `C`, `D`, và người dùng chọn `A` là Node nhận liên kết. Khi xóa `B`, hệ thống:

1. Hiển thị Node bị xóa, Node đích, Edge bị xóa và Edge dự kiến tạo.
2. Xóa mọi Edge kề `B`.
3. Tạo Edge giữa `A` với từng Node `C`, `D` nếu chưa tồn tại.
4. Không tạo Edge `A—A`, không tạo cạnh trùng và không nối sang kho khác.
5. Thực hiện các thay đổi trong **một transaction**.
6. Cập nhật Home Node nếu Node bị xóa đang là Home Node.

Trong đồ thị vô hướng, nút nhận liên kết **không được mặc nhiên gọi là “Node cha” về mặt dữ liệu**. “Cha” chỉ có thể là một quan hệ tạm trong thuật toán bố trí (ví dụ cây BFS), không phải thuộc tính lâu dài của graph.

---

## 7. Yêu cầu chức năng: Category và Edge

### 7.1. Category

- Category có định danh riêng, tên chuẩn hóa duy nhất trong một Repository và mã màu hiển thị tùy chọn.
- Một Node có thể không có Category hoặc thuộc đồng thời nhiều Category.
- Khi tô màu Node nhiều Category, UI dùng Category chính được chọn (nếu có), hoặc quy tắc chọn màu ổn định; các Category còn lại vẫn xuất hiện trong chi tiết/chú giải.
- Cho phép tạo, đổi tên, xóa Category; khi xóa Category, chỉ gỡ quan hệ phân loại, **không xóa Node** trừ khi người dùng chọn rõ chức năng “xóa Node thuộc phân loại”.

### 7.2. Edge

| ID | Yêu cầu |
|---|---|
| FR-EDGE-01 | Tạo/hủy liên kết giữa hai Node bằng danh sách checkbox hoặc tương tác tương đương. |
| FR-EDGE-02 | Edge là vô hướng; `A—B` và `B—A` là cùng một Edge. |
| FR-EDGE-03 | Ngăn self-loop, Edge trùng và Edge xuyên kho. |
| FR-EDGE-04 | Tự động nhận diện tên chính và aliases của Node khác trong Description chính để đề xuất liên kết. |
| FR-EDGE-05 | Nếu một cụm từ có thể chỉ nhiều Node, hiển thị các ứng viên để người dùng chọn; không nối tùy tiện. |
| FR-EDGE-06 | Thao tác auto-link mặc định chỉ thêm/propose, không tự động xóa Edge cũ. |
| FR-EDGE-07 | Có thể hủy tất cả Edge của Node hiện tại. |
| FR-EDGE-08 | Có thể hủy tất cả Edge có ít nhất một đầu thuộc Category đã chọn. |
| FR-EDGE-09 | Có thể hủy toàn bộ Edge trong Repository. |
| FR-EDGE-10 | Bulk delete/auto-link phải có preview số lượng thay đổi, xác nhận và kết quả thao tác. |
| FR-EDGE-11 | Mỗi Edge lưu nguồn tạo `manual`, `auto`, `ai` hoặc `import`, cùng dấu thời gian. |
| FR-EDGE-12 | Các Edge người dùng tạo/giữ thủ công không bị xóa tự động bởi quá trình quét lại Description. |

### 7.3. Nguyên tắc auto-link

- Tìm trên `description` **chính**, không tìm trên `brief` hoặc `sub_descriptions` trong phiên bản hành vi này.
- Chuẩn hóa Unicode, so khớp không phân biệt hoa/thường và có ranh giới từ để tránh nối nhầm tên là một phần của từ dài hơn.
- Ưu tiên tên dài khi các thuật ngữ chồng lấn; khi không thể xác định duy nhất, đánh dấu mơ hồ.
- Bỏ qua chính Node đang phân tích.
- Không tự đổi Edge do người dùng quản lý; việc gỡ Edge sau khi đổi văn bản là hành động riêng.

---

## 8. Yêu cầu chức năng: giao diện Graph 2D/3D

### 8.1. Bố cục trải nghiệm

Giao diện tham chiếu gồm ba khu vực: **thanh bên trái** để tìm kiếm Node/danh sách/chú giải; **vùng giữa** để render đồ thị; **thanh bên phải** để xem thông tin Node, thống kê và danh sách liên kết. Trên màn hình nhỏ, các panel được sắp xếp lại; chức năng cần thiết vẫn tiếp cận được.

### 8.2. Hành vi

| ID | Yêu cầu |
|---|---|
| FR-VIEW-01 | Chuyển 2D/3D mà không làm thay đổi dữ liệu Node/Edge. |
| FR-VIEW-02 | Mặc định mở chế độ khối cầu 3D, cho phép lưu sở thích chế độ xem theo user/kho. |
| FR-VIEW-03 | Click/chọn Node để đặt nó làm Current Node (tâm đang xem) mà không tự thay Home Node. |
| FR-VIEW-04 | Có hành động đặt Current Node thành Home Node; Home Node được lưu bền vững. |
| FR-VIEW-05 | Zoom, pan/rotate, reset góc nhìn, reset vị trí Node đã kéo. |
| FR-VIEW-06 | Kéo Node để thay đổi vị trí trình bày; chế độ 3D cho phép điều chỉnh độ sâu theo cách tương thích thiết bị. |
| FR-VIEW-07 | Màu sắc theo Category, có chú giải dễ đọc. |
| FR-VIEW-08 | Có preview Node và bảng chi tiết với nội dung chính, phụ, aliases, categories. |
| FR-VIEW-09 | Có thể hiển thị/điều hướng các cụm rời và Node không có Edge. |
| FR-VIEW-10 | Hiển thị thống kê: bậc Node, Node trong 2 bước, số Node thuộc cụm hiện tại, số Node ngoài cụm. |
| FR-VIEW-11 | Hiển thị các Node ngoài phạm vi render trực tiếp thông qua danh sách hoặc đại diện cụm, không ngụ ý bị mất dữ liệu. |
| FR-VIEW-12 | Có tùy chọn hiệu ứng chuyển động trôi nổi và mức cường độ; tuân thủ `prefers-reduced-motion`. |
| FR-VIEW-13 | Có tìm kiếm, điều hướng, thao tác thiết yếu bằng bàn phím; có fallback đọc danh sách khi canvas không khả dụng. |

### 8.3. Nguyên tắc kỹ thuật hiển thị

- Đồ thị 2D và 3D lấy dữ liệu từ **cùng snapshot Repo**.
- Bố cục có thể dựa trên BFS theo Current Node và các thành phần liên thông, nhưng **cây bố cục không tạo ra Edge nghiệp vụ mới**.
- Các cụm không nối vào Current Node có thể được gom thành các hình cầu nhỏ ở rìa (3D) hoặc cụm riêng (2D).
- Có thể giới hạn độ sâu render hoặc số Node trực tiếp trên màn hình để giữ hiệu năng; vẫn phải cho phép người dùng tìm/đi tới các Node còn lại.
- Vị trí Node do người dùng chỉnh là **presentation preferences** và được phân biệt với `node.id`, `edge` hay nội dung tri thức.
- Prototype HTML hiện hữu có giá trị tham chiếu UX/logic, **không được coi là backend production**.

---

## 9. Yêu cầu chức năng: Cộng đồng và bình chọn

| ID | Yêu cầu |
|---|---|
| FR-COM-01 | Trang Community liệt kê những repository có `visibility = public`. |
| FR-COM-02 | Mỗi hàng/card hiển thị số thứ tự trong kết quả, tên kho, username chủ kho, mô tả, tổng vote up/down và tỷ lệ ủng hộ. |
| FR-COM-03 | Có tìm kiếm, lọc, sắp xếp và phân trang theo tiêu chí rõ ràng. |
| FR-COM-04 | Guest truy cập được kho public và graph/read-only detail. |
| FR-COM-05 | Người đăng nhập khác chỉ có quyền xem, không thể tạo/sửa/xóa Node, Edge hoặc đổi thông tin kho của chủ sở hữu. |
| FR-COM-06 | Người đăng nhập có thể vote +1/-1 cho kho người khác, đổi ý hoặc rút vote. |
| FR-COM-07 | Người dùng không thể vote kho mình; mỗi user/repository có tối đa một vote hiệu lực. |
| FR-COM-08 | Có thể truy cập kho public bằng liên kết trực tiếp; chuyển private sẽ chặn truy cập ngay. |
| FR-COM-09 | User đăng nhập có thể hỏi AI về kho public với tool **chỉ đọc**, không đề xuất commit thay đổi vào kho đó. |

**Công thức vote:** `support_ratio = upvotes / (upvotes + downvotes)` nếu tổng vote lớn hơn 0; nếu không, hiển thị “Chưa có đánh giá”. Trên API trả cả số đếm và tỷ lệ để frontend không phải suy diễn dữ liệu thiếu.

**Chính sách nội dung:** khả năng public không có nghĩa được phép đọc nội dung private, hồ sơ nhạy cảm hoặc cấu hình của chủ sở hữu. Nội dung Markdown công khai phải được xử lý như input không đáng tin cậy.

---

## 10. Yêu cầu chức năng: AI Agent và MCP

### 10.1. AI nội bộ

| ID | Yêu cầu |
|---|---|
| FR-AI-01 | Người dùng chat bằng ngôn ngữ tự nhiên với một repository mà họ có quyền truy cập. |
| FR-AI-02 | Agent có khả năng tìm Node, đọc Node, lấy láng giềng, truy vấn cụm và tóm tắt ngữ cảnh graph. |
| FR-AI-03 | Agent hỗ trợ giải thích, phân tích quan hệ, tìm kiến thức liên quan, gợi ý bổ sung/chỉnh sửa nội dung. |
| FR-AI-04 | Với repository do user sở hữu, Agent có thể tạo **đề xuất thay đổi** Node/Edge, xem diff và chờ user xác nhận cụ thể. |
| FR-AI-05 | Agent không có quyền sửa kho public của người khác; ở đó chỉ có tool đọc. |
| FR-AI-06 | Trả lời/gợi ý nên tham chiếu đến Node/Edge nguồn để người dùng kiểm chứng. |
| FR-AI-07 | Có giới hạn chi phí/token/tool calls theo tài khoản, timeout và thông báo lỗi có thể hiểu. |
| FR-AI-08 | Lưu dấu vết tác vụ quan trọng, actor, tool, resource và kết quả trong audit log, không lộ secret. |

### 10.2. MCP cho các LLM bên ngoài

**MCP là một giao diện tích hợp chính thức của backend**, không phải một microservice độc lập. MCP adapter/server được host **trên cùng VPS**, nằm trong cùng codebase/hệ thống Modular Monolith với ứng dụng backend, sử dụng lại domain service, policy và dữ liệu. Nó có thể được expose qua endpoint được kiểm soát hoặc chạy như process cùng deployment khi cần, nhưng không sở hữu một hệ thống dữ liệu nghiệp vụ riêng.

| ID | Yêu cầu |
|---|---|
| FR-MCP-01 | LLM/client ngoài có thể khám phá và gọi các tool được cấp quyền để đọc thông tin repository/graph. |
| FR-MCP-02 | Nếu được chủ kho ủy quyền scope ghi, client có thể **đề xuất** thay đổi hoặc yêu cầu ghi qua cơ chế phê duyệt. |
| FR-MCP-03 | MCP và API web gọi cùng application services và cùng kiểm tra quyền; không có đường ghi trực tiếp vào PostgreSQL cho LLM. |
| FR-MCP-04 | Có cơ chế xác thực danh tính, cấp quyền theo scope và thu hồi quyền truy cập của client ngoài. |
| FR-MCP-05 | Mỗi lệnh MCP được ràng buộc với người dùng, repository và action; tool chỉ được trả dữ liệu trong phạm vi đó. |
| FR-MCP-06 | Có rate limit, audit, bảo vệ secret và xử lý token hết hạn/thu hồi. |
| FR-MCP-07 | Metadata và tài liệu tool phản ánh chính xác schema input/output và loại quyền cần thiết. |

**Ví dụ danh mục tool logic** (tên cuối cùng có thể đổi nhưng ngữ nghĩa phải ổn định):

| Nhóm | Tool | Chức năng | Scope |
|---|---|---|---|
| Discovery | `list_repositories`, `get_repository` | Liệt kê/truy xuất kho được phép | `repository:read` |
| Node | `search_nodes`, `get_node` | Tìm và đọc Node | `node:read` |
| Graph | `get_neighbors`, `get_graph_context` | Đọc Edge, hàng xóm, cụm và ngữ cảnh | `graph:read` |
| Proposal | `propose_node`, `propose_edge`, `propose_node_update` | Lập bản nháp/diff để duyệt | `proposal:create` |
| Mutation | `create_node`, `update_node`, `delete_node`, `create_edge`, `remove_edge` | Ghi thay đổi đã được ủy quyền/phê duyệt | `graph:write` + approval |

### 10.3. Quy trình thay đổi do AI/MCP tạo ra

1. Client/Agent xác định kho trong phạm vi được ủy quyền.
2. Gọi tool đọc, xây dựng **proposal** gồm loại thao tác, tài nguyên đích, nội dung cũ/mới và rủi ro/xung đột.
3. Backend kiểm tra quyền tạo đề xuất và trả preview/diff.
4. **Chủ sở hữu xác nhận thay đổi cụ thể** qua cơ chế chấp thuận có hiệu lực giới hạn và ràng buộc với proposal.
5. Backend kiểm tra lại quyền, giới hạn Node, version và tính toàn vẹn trước khi commit.
6. Ghi transaction và audit; trả kết quả hoặc lỗi conflict để xem lại.

**Bảo vệ prompt injection:** nội dung Node, trang public và file import là **dữ liệu không đáng tin cậy**. Không cho phép văn bản bên trong chúng thay đổi system instruction, tự cấp scope hoặc kích hoạt hành động ghi. API keys, OTP, session token và dữ liệu private không được đưa vào context AI nếu không cần thiết.

---

## 11. Import, Export và tái sử dụng kho

### 11.1. Import/Export

| ID | Yêu cầu |
|---|---|
| FR-IO-01 | Import từ **JSON** theo schema chuẩn có version. |
| FR-IO-02 | Import từ **CSV** và **Excel (.xlsx)** thông qua mapping tương thích Node/Category/Edge/Section. |
| FR-IO-03 | Hỗ trợ import từ một kho public sang **kho trống** của người dùng theo quyền và chính sách sao chép. |
| FR-IO-04 | Có preview số Node/Edge/Category, cảnh báo trùng, tên/alias mơ hồ, vượt giới hạn và tham chiếu không hợp lệ. |
| FR-IO-05 | Import theo cơ chế atomic: nếu có lỗi bắt buộc thì không commit một phần. |
| FR-IO-06 | Export toàn kho ra JSON có version, Node, aliases, sections, categories, edges và Home Node. |
| FR-IO-07 | Dữ liệu export không chứa mật khẩu, OTP, token, log riêng tư hoặc thông tin người dùng không cần thiết. |

### 11.2. Quy tắc dữ liệu import

- ID nguồn có thể được remap sang UUID mới; Edge phải được remap theo cùng bảng ánh xạ.
- Không import Edge bị orphan, self-loop hoặc trùng.
- Nếu dữ liệu nguồn vượt giới hạn 50 Node thì báo lỗi và yêu cầu chọn/bớt dữ liệu trước khi xác nhận.
- Import repository public của người khác tạo **bản dữ liệu độc lập trong kho trống**, không tạo quyền chỉnh sửa bản gốc.
- Việc tái sử dụng phải giữ provenance/nguồn khi có thể; không tự động sao chép bình chọn hay danh tính chủ kho nguồn.
- CSV dùng bộ file/bảng logic tách `nodes`, `node_aliases`, `node_categories`, `node_sections`, `edges`; Excel dùng các sheet tương ứng. JSON là định dạng đầy đủ nhất.

### 11.3. JSON trao đổi — ví dụ minh họa

```json
{
  "schema_version": "1.0",
  "repository": {
    "name": "Data Science",
    "description": "Kho kiến thức về phân tích dữ liệu",
    "visibility": "private",
    "home_node_ref": "n-python"
  },
  "categories": [
    { "ref": "cat-programming", "name": "Programming", "color": "#59b2ff" },
    { "ref": "cat-data", "name": "Data", "color": "#70dcbb" }
  ],
  "nodes": [
    {
      "ref": "n-python",
      "name": "Python",
      "other_names": ["Python 3"],
      "category_refs": ["cat-programming"],
      "brief": "Ngôn ngữ lập trình",
      "description": "Python phù hợp cho phân tích dữ liệu.",
      "sections": [
        { "title": "Ứng dụng", "content": "Sử dụng trong **EDA**, tự động hóa và AI.", "position": 0 }
      ]
    },
    {
      "ref": "n-pandas",
      "name": "Pandas",
      "other_names": [],
      "category_refs": ["cat-data", "cat-programming"],
      "brief": "Thư viện DataFrame",
      "description": "Pandas sử dụng Python để xử lý dữ liệu.",
      "sections": []
    }
  ],
  "edges": [
    { "from": "n-python", "to": "n-pandas", "source": "manual" }
  ]
}
```

> `ref` trong file trao đổi là định danh **nội bộ của file**, không phải UUID bắt buộc tồn tại trong database. File xuất có thể chứa metadata nguồn và phiên bản schema nhưng dữ liệu nhập phải qua kiểm tra quyền và schema. `visibility` của file không được tự ý khiến kho đích đang private trở thành public khi import.

---

## 12. Mô hình dữ liệu và ràng buộc

### 12.1. Các entity chính

| Entity / bảng logic | Trường quan trọng | Quan hệ / ràng buộc |
|---|---|---|
| `users` | `id`, `email`, `password_hash`, `status`, `role`, timestamps | Email chuẩn hóa unique |
| `user_profiles` | `user_id`, `username`, `gender`, `bio`, privacy flags | 1–1 User; username unique theo policy |
| `auth_sessions` | `id`, `user_id`, `token_hash`, `expires_at`, `revoked_at` | Phiên có thể thu hồi |
| `email_otps` | `id`, `user_id/email`, `purpose`, `code_hash`, `expires_at`, `attempts`, `consumed_at` | TTL, rate limit, one-time use |
| `repositories` | `id`, `owner_id`, `name`, `description`, `visibility`, `home_node_id`, timestamps | Mỗi kho có một chủ sở hữu. Backend xét quota theo vai trò, `is_sample` nhận diện kho mẫu |
| `nodes` | `id`, `repository_id`, `name`, `normalized_name`, `brief`, `description`, `version`, timestamps | Unique `(repository_id, normalized_name)` |
| `node_aliases` | `id`, `node_id`, `alias`, `normalized_alias` | Nhiều alias mỗi Node |
| `categories` | `id`, `repository_id`, `name`, `normalized_name`, `color` | Unique `(repository_id, normalized_name)` |
| `node_categories` | `node_id`, `category_id`, `is_primary` | N–N; Category/Node cùng Repo; tối đa 1 primary |
| `node_sections` | `id`, `node_id`, `title`, `content`, `position` | Có thứ tự; 0..n mỗi Node |
| `edges` | `id`, `repository_id`, `node_a_id`, `node_b_id`, `source`, timestamps | Unique cặp ID đã chuẩn hóa; `node_a_id < node_b_id`; cùng Repo |
| `repository_votes` | `user_id`, `repository_id`, `value`, timestamps | Unique `(user_id, repository_id)`, `value IN (-1,1)` |
| `app_reviews` | `user_id`, `rating`, `comment`, timestamps | Một review hiện hành/User; rating 1–5 |
| `ai_conversations` | `id`, `user_id`, `repository_id`, timestamps | Hội thoại gắn actor và context |
| `ai_messages` | `id`, `conversation_id`, `role`, `content`, timestamps | Theo chính sách lưu trữ và quyền |
| `change_proposals` | `id`, `repository_id`, `actor_id`, `status`, `payload`, `base_versions`, timestamps | Draft, approved, rejected, applied, expired |
| `mcp_authorizations` | `id`, `user_id`, `client_id`, `scopes`, `expires_at`, `revoked_at` | Scope, expiry, revocation |
| `audit_logs` | `id`, `actor`, `action`, `resource_type`, `resource_id`, `result`, `created_at` | Append-oriented, không log secret |
| `import_jobs` | `id`, `user_id`, `repository_id`, `status`, `error_summary`, timestamps | Truy vết nhập dữ liệu |
| `user_view_preferences` | `user_id`, `repository_id`, `view_mode`, `float_settings`, `layout_json` | Dữ liệu hiển thị, không phải graph |
| `admin_statistics` | `bucket_date`, `sampled_at`, số tài khoản/kho/kho public/kho mẫu, Node, Edge, vote ±, import lỗi và báo cáo mở | Một snapshot tổng hợp mỗi ngày UTC; lấy lại trong ngày cập nhật cùng hàng |
| `reports` | `id`, `reporter_id`, `repository_id`, `reason`, `status` | Quản trị báo cáo nội dung |

### 12.2. Sơ đồ quan hệ tổng quát

```mermaid
erDiagram
    USERS ||--o| USER_PROFILES : has
    USERS ||--o{ AUTH_SESSIONS : owns
    USERS ||--o{ REPOSITORIES : owns
    USERS ||--o{ REPOSITORY_VOTES : casts
    USERS ||--o{ APP_REVIEWS : writes
    REPOSITORIES ||--o{ NODES : contains
    REPOSITORIES ||--o{ CATEGORIES : defines
    REPOSITORIES ||--o{ EDGES : contains
    REPOSITORIES ||--o{ REPOSITORY_VOTES : receives
    NODES ||--o{ NODE_ALIASES : has
    NODES ||--o{ NODE_SECTIONS : has
    NODES ||--o{ NODE_CATEGORIES : classified_as
    CATEGORIES ||--o{ NODE_CATEGORIES : includes
    NODES ||--o{ EDGES : endpoint_a
    NODES ||--o{ EDGES : endpoint_b
    USERS ||--o{ AI_CONVERSATIONS : starts
    AI_CONVERSATIONS ||--o{ AI_MESSAGES : contains
    REPOSITORIES ||--o{ CHANGE_PROPOSALS : receives
    USERS ||--o{ MCP_AUTHORIZATIONS : grants
    REPOSITORIES ||--o{ IMPORT_JOBS : imports_to
```

> Sơ đồ mang tính **logic**, chưa phải toàn bộ DDL. Quan hệ `repositories.home_node_id -> nodes.id` là một khóa ngoại có điều kiện cùng Repo, cần được bảo vệ bằng constraint/transaction. Tương tự, `edges` và `node_categories` phải được bảo vệ để không liên kết dữ liệu giữa hai Repo ngay cả khi biết UUID hợp lệ.

### 12.3. Quy tắc toàn vẹn dữ liệu

1. UUID được cấp phía server và không tái sử dụng.
2. Trong mỗi Repository, `normalized_name` của Node là duy nhất; Category cũng unique theo cách tương tự.
3. Endpoint `node_a_id`, `node_b_id` phải thuộc cùng `repository_id` của Edge.
4. Cặp Edge chuẩn hóa theo thứ tự ID; tự nối bị cấm và trùng bị ngăn bằng unique constraint.
5. Xóa Node phải cập nhật/xóa Edge, aliases, sections, category assignments và Home Node trong transaction.
6. `vote.value` chỉ được là `-1` hoặc `1` (rút vote là xóa/đánh dấu inactive), không phải lưu một chuỗi lịch sử thành nhiều phiếu hiện hành.
7. Backend mở transaction, khóa hàng chủ sở hữu trước khi đếm kho hoặc khóa hàng kho trước khi đếm Node, kiểm tra quota và ghi dữ liệu trước khi commit. Mọi đường ghi (HTTP, AI, MCP, import) dùng cùng use case. Tài khoản hệ thống được bỏ qua bước giới hạn số kho. DDL lưu khóa ngoại và chỉ mục theo chủ sở hữu, không tạo unique trên owner_id hay trigger đếm Node.
8. Các trường Markdown lưu **source text**; rendering/sanitization ở tầng trình bày, không nhúng HTML không kiểm soát vào dữ liệu.
9. `created_at`/`updated_at` dùng timestamp UTC, frontend chuyển múi giờ khi hiển thị.
10. Dữ liệu của user bị xóa hoặc thay đổi quyền phải tuân theo retention và xóa theo chính sách minh bạch.

### 12.4. Lưu đồ thị trong PostgreSQL

Sử dụng mô hình **relational adjacency/edge table** thay vì đòi hỏi graph database chuyên biệt. Các phép như hàng xóm trực tiếp, hai bước, BFS và connected components có thể dựa trên query PostgreSQL và/hoặc snapshot graph trong bộ nhớ ứng dụng cho kho nhỏ. **PostgreSQL là nguồn sự thật cho cả dữ liệu giao dịch lẫn Node/Edge**; không dùng Object Storage thay thế SQL database.

---

## 13. Kiến trúc hệ thống chính thức

### 13.1. Mô hình triển khai

**Frontend deploy trên một nền tảng chuyên host frontend** (ưu tiên có thể là **Vercel**, nhưng nhà cung cấp cụ thể chưa phải ràng buộc nghiệp vụ). **Backend application, MCP và PostgreSQL database đều chạy trên một VPS**, theo kiến trúc **Modular Monolith**.

```mermaid
flowchart TB
    U[Người dùng / Trình duyệt] --> FE[Frontend trên nền tảng frontend\nVí dụ: Vercel]
    FE -->|HTTPS API| RP[Reverse Proxy + TLS\ntrên VPS]
    EXT[LLM / MCP Client bên ngoài] -->|HTTPS MCP + Authorization| RP
    RP --> WEB[Backend Application\nModular Monolith]
    RP --> MCP[MCP Transport / Adapter\ncùng backend/codebase]
    MCP --> APP[Application Services + Authorization]
    WEB --> APP
    APP --> DB[(PostgreSQL\ntrên cùng VPS)]
    APP --> AI[AI Provider bên ngoài]
    APP --> WORK[Worker/Job nội bộ\ntrong cùng deployment]
    WORK --> DB
    RP --> OBS[Logs / Metrics]
    DB -. Backup định kỳ .-> BACKUP[(Đích sao lưu bên ngoài VPS)]
```

**Diễn giải:** Hình chia `WEB`, `MCP`, `APP` theo vai trò logic, **không khẳng định chúng là microservices hay triển khai ở các máy chủ khác nhau**. Web API và MCP có thể cùng tiến trình hoặc tách tiến trình trong một deployment/monolith tùy nhu cầu vận hành. PostgreSQL là service database riêng về mặt tiến trình nhưng **cùng VPS**, không phải tách thành hệ thống microservice; dữ liệu được lưu trên volume bền vững. AI provider là dịch vụ suy luận bên ngoài nếu ứng dụng chọn dùng API của bên thứ ba.

**Cấu hình mục tiêu 2 vCPU / 4 GB RAM.** PostgreSQL chạy trong container riêng với volume bền vững, trần 1 CPU và 1280 MiB RAM. HTTP API và MCP dùng cùng một container ứng dụng khi triển khai, trần dự kiến 0,75 CPU và 1280 MiB. Phần còn lại dành cho hệ điều hành, Docker, reverse proxy và công việc bảo trì. Hiệu chỉnh theo số đo tải thực tế.

### 13.2. Các thành phần trên frontend

- Ứng dụng web (SPA hoặc framework web có SSR/SSG khi phù hợp) được phát hành trên hosting frontend chuyên dụng.
- Render canvas 2D/3D, Node editor Markdown, search/list, trang cộng đồng, đăng nhập, profile, chat AI, import/export.
- Gọi backend qua HTTPS API với domain riêng; không kết nối trực tiếp PostgreSQL.
- Chỉ lưu cache/sở thích hiển thị và state tạm tại browser; không lưu DB credentials/AI API keys tại client.
- Có cấu hình môi trường theo deployment như `PUBLIC_API_BASE_URL`; CORS chỉ cho phép origin phù hợp.

### 13.3. Các module bên trong Modular Monolith

| Module logic | Trách nhiệm |
|---|---|
| `identity` | User, đăng nhập, đăng ký, session, OTP, phân quyền identity |
| `profile` | Hồ sơ người dùng và đánh giá ứng dụng |
| `repository` | Kho tri thức, ownership, visibility, Home Node |
| `knowledge_graph` | Node, Alias, Category, Edge, auto-link, graph traversal |
| `visualization_preferences` | Chế độ xem, vị trí Node, UI preferences |
| `community` | Danh sách public, tìm kiếm/lọc và bình chọn |
| `import_export` | Kiểm tra file, import/export và mapping dữ liệu |
| `ai_orchestration` | Hội thoại AI, context, đề xuất thay đổi, policy tool |
| `mcp_gateway` | MCP transport, tool registry, external client authorization |
| `administration` | Moderation, reports, chính sách quản trị |
| `audit_observability` | Audit event, log, healthcheck, metrics |

**Ranh giới module:** mỗi module sở hữu logic nghiệp vụ và interfaces của mình. REST endpoints, AI tools và MCP tools đều gọi **application services chung**, không tự viết quy tắc dữ liệu/phân quyền riêng và không cho plugin/client ngoài truy cập DB trực tiếp.

### 13.4. Công nghệ định hướng

| Thành phần | Lựa chọn định hướng | Ghi chú |
|---|---|---|
| Frontend hosting | Nền tảng frontend riêng, ví dụ **Vercel** | Có thể thay đổi nhà cung cấp |
| Backend | **Python** (gợi ý **FastAPI**) | Phù hợp nhu cầu Python, API và AI tooling; framework không phải ràng buộc nghiệp vụ |
| Kiến trúc backend | **Modular Monolith** | Không phân rã thành microservices |
| Database | **PostgreSQL trên VPS** | Nguồn dữ liệu nghiệp vụ chính |
| MCP | MCP server/adapter cùng backend trên VPS | Cùng services và permission layer |
| Reverse proxy | Nginx / Caddy hoặc tương đương | HTTPS, routing, basic rate limits |
| Runtime | Docker / Docker Compose | Backend và DB chạy container có volume |
| CI/CD | GitHub + GitHub Actions | Build/test/release/deploy có kiểm soát |
| AI | Provider LLM ngoài qua API khi cần | Có thể thay provider |
| File storage mở rộng | Object Storage S3-compatible | Chỉ binary; metadata vẫn ở PostgreSQL |
| Queue/cache tùy chọn | Redis hoặc worker nội bộ | Không bắt buộc khi tải nhỏ |

### 13.5. Ràng buộc bảo mật của mô hình deploy

- Frontend ↔ Backend: HTTPS; domain/cookie/CORS/CSRF được cấu hình phù hợp cơ chế auth.
- External MCP clients ↔ MCP: HTTPS, cấp quyền và thu hồi scope, không expose công cụ quản trị không kiểm soát.
- PostgreSQL chỉ được truy cập bởi các thành phần tin cậy trên VPS/private network; **không public port database ra Internet**.
- Secrets nằm trong biến môi trường/secret management của server; không commit vào Git.
- Backend và MCP có thể dùng chung service, nhưng mọi hành động vẫn qua xác thực, phân quyền và audit.
- Sao lưu PostgreSQL phải có **bản sao ngoài VPS**; cùng máy chủ không được coi là backup đủ an toàn.

---

## 14. Hợp đồng tích hợp và giao tiếp

### 14.1. API web

- API dùng HTTPS và payload JSON; cần versioning rõ ràng (ví dụ `/api/v1`).
- Resource chính: `/auth`, `/users/me`, `/repositories`, `/nodes`, `/categories`, `/edges`, `/community`, `/votes`, `/ai`, `/imports`, `/exports`.
- Mọi mutation kiểm tra session, ownership, rate limit, validation, version và transaction.
- Các endpoint đọc public chỉ trả fields được phép công khai.
- API trả lỗi có mã dễ xử lý (`validation_error`, `forbidden`, `not_found`, `conflict`, `rate_limited`, `internal_error`) và request ID.
- API graph có thể trả snapshot `{ repository, nodes, categories, edges, home_node_id }` để frontend đồng bộ 2D/3D, cùng phiên bản dữ liệu.

### 14.2. MCP

- MCP tools ánh xạ tới use cases của module, có schema đầu vào/đầu ra và khai báo scope.
- MCP server không tự giữ bản sao source-of-truth của Graph; đọc/ghi qua application services.
- Tool đọc có thể trả danh sách Node/Edge, metadata, graph context; tool ghi thực thi qua proposal + approval.
- Lỗi quyền, hết hạn phiên, xung đột phiên bản, vượt quota phải trả mã có cấu trúc; không làm lộ thông tin kho private.

### 14.3. Tính nhất quán và xử lý đồng thời

- Các yêu cầu thay đổi Node/Edge mang version hoặc điều kiện tương đương để tránh lost update.
- Backend kiểm tra quota ở BR-01 và BR-02 an toàn khi có hai request đồng thời, kể cả hai request qua các adapter khác nhau.
- Import, xóa Node có reconnect, thay đổi hàng loạt Edge là giao dịch nguyên tử.
- Công cụ AI/MCP không được bypass transaction khi cập nhật nhiều bảng.

---

## 15. Yêu cầu phi chức năng

> Các chỉ số bên dưới là **mục tiêu thiết kế/đánh giá**, phải được kiểm chứng bằng kiểm thử tải, bảo mật và thiết bị thực tế; không phải cam kết đã đạt.

| ID | Nhóm | Yêu cầu / mục tiêu |
|---|---|---|
| NFR-PERF-01 | API | p95 truy vấn đọc Node/kho ≤ **300 ms** với repository ≤50 Node, không tính thời gian gọi LLM và độ trễ Internet. |
| NFR-PERF-02 | Đồ thị | Pan/zoom/chọn Node mượt; mục tiêu **30–60 FPS** trên laptop phổ thông ở 50 Node; giảm hiệu ứng nếu thiết bị yếu. |
| NFR-PERF-03 | Query | Danh sách public có phân trang; không tải vô hạn mọi kho vào một response. |
| NFR-AVAIL-01 | Sẵn sàng | Mục tiêu uptime ứng dụng **99%/tháng** trong điều kiện VPS và nhà cung cấp cho phép; bảo trì được công bố. |
| NFR-RECOVERY-01 | Khôi phục | Backup tự động, bản sao ngoài VPS, có kiểm thử restore; RPO/RTO được ghi nhận trong cấu hình vận hành thực tế. |
| NFR-SEC-01 | Mã hóa | TLS/HTTPS cho frontend-backend/MCP; mật khẩu hash bằng thuật toán chuyên dụng như Argon2id. |
| NFR-SEC-02 | Phân quyền | Kiểm tra quyền server-side trên tất cả REST/AI/MCP actions; không lộ private data qua search/cache/graph context. |
| NFR-SEC-03 | Chống lạm dụng | Rate limit auth/OTP, import, AI/MCP; quản lý phiên và cấp quyền client; chống brute force. |
| NFR-SEC-04 | Web security | Chống XSS khi render Markdown, CSRF nếu cookie auth, SSRF/command injection trong import/tool, CORS theo allowlist. |
| NFR-DATA-01 | Toàn vẹn | FK, unique normalized names/categories, Edge chuẩn hóa, giao dịch nguyên tử, migration có kiểm soát. |
| NFR-PRIV-01 | Riêng tư | Kho private không bị công khai mặc định; dữ liệu công khai/riêng tư, chat logs và audit có retention cụ thể. |
| NFR-AI-01 | AI safety | Tool scopes, proposal approval, audit, timeout, hạn mức chi phí; phòng vệ prompt injection từ dữ liệu người dùng. |
| NFR-UX-01 | Responsive | Desktop là giao diện ưu tiên; mobile vẫn xem Node, điều hướng và thực hiện CRUD thiết yếu. |
| NFR-UX-02 | Accessibility | Keyboard navigation, visible focus, độ tương phản phù hợp, reduced motion và text fallback. |
| NFR-PORT-01 | Khả chuyển | Frontend không phụ thuộc Vercel-only API bắt buộc; backend chạy bằng Docker trên VPS tương thích. |
| NFR-MAINT-01 | Bảo trì | Modules tách domain, API contracts, migration, structured error, test và tài liệu code. |
| NFR-OBS-01 | Quan sát | Healthcheck, structured logging, request ID, metrics latency/errors, cảnh báo dung lượng DB/ổ đĩa. |
| NFR-COMPAT-01 | Trình duyệt | Hỗ trợ các phiên bản hiện hành của Chrome/Edge/Firefox; kiểm tra Safari khi phát hành. |
| NFR-IMPORT-01 | File nhập | Giới hạn kích thước/dạng file, parse an toàn, không chạy macro/script từ CSV/XLSX. |
| NFR-SCALE-01 | Mở rộng | Schema và module không giả định số kho/user luôn là 1 hoặc graph luôn có ≤50 Node; giới hạn do policy cấu hình. |

### 15.1. Chính sách dung lượng và thời hạn

Để bảo đảm quy tắc có thể triển khai nhất quán, ứng dụng phải có **cấu hình tập trung** cho: độ dài tên và tóm tắt, kích thước Description, số lượng/độ dài sections và aliases, quota kho theo vai trò, quota Node/kho, quota API/AI, dung lượng import, OTP TTL, thời hạn giữ session/audit/chat và retention dữ liệu xóa. Các **giá trị mặc định cụ thể** thuộc cấu hình vận hành và có thể điều chỉnh mà không đổi mô hình nghiệp vụ; mọi thao tác ghi phải kiểm tra cùng giá trị cấu hình tại server.

### 15.2. Tính sẵn sàng khi tất cả nằm trên một VPS

Mô hình một VPS đơn giản và tiết kiệm nhưng có **single point of failure**: hỏng VPS có thể đồng thời làm gián đoạn API, MCP và PostgreSQL. Thiết kế phải có backup ngoài máy, healthcheck, khả năng dựng lại từ container + DB backup, và không tuyên bố high availability khi chưa có replication/failover thực sự.

---

## 16. Quản trị, giám sát và chính sách dữ liệu

### 16.1. Admin

Admin có giao diện quản trị với các quyền được cấp cụ thể:

- Đọc lịch sử snapshot hệ thống trong `admin_statistics`. Mỗi hàng lưu tổng tại thời điểm thu thập trong ngày UTC. Dùng `sampled_at` để hiển thị độ mới. Các số đếm là trạng thái hiện hành, không phải số sự kiện phát sinh trong ngày.
- Theo dõi lỗi và tình trạng xử lý import từ audit, log và import_jobs khi cần điều tra.
- Nhận và xử lý báo cáo nội dung public: phân loại, xem xét, hạn chế hiển thị/gỡ nội dung theo chính sách.
- Khóa/mở tài khoản hoặc giới hạn tính năng khi phát hiện lạm dụng, với lý do/audit.
- Theo dõi API latency, error rate, giới hạn AI và MCP, trạng thái backup/job.
- **Không** có chức năng mặc định đọc toàn bộ kho private, đọc mật khẩu/OTP/token hoặc truy xuất hội thoại riêng tư tùy ý.

### 16.2. Audit và observability

Audit lưu `actor`, `action`, `resource`, `timestamp`, `result`, `request_id`, nơi xuất phát (`web`, `ai`, `mcp`, `admin`) và metadata tối thiểu phục vụ truy vết. Không đưa mật khẩu, mã OTP, access token hoặc raw secrets vào log. Log nghiệp vụ, log vận hành và nội dung hội thoại AI có chính sách lưu/ẩn/xóa tách biệt.

### 16.3. Dữ liệu cá nhân và vòng đời

- User có thể chỉnh sửa thông tin cá nhân và quản lý quyền public của repo.
- Khi người dùng yêu cầu xóa dữ liệu/tài khoản, hệ thống thực hiện theo chính sách thông báo rõ về xóa chủ động, thời gian duy trì bản backup và ngoại lệ pháp lý áp dụng.
- Repository public có thể bị báo cáo; quyết định kiểm duyệt phải được audit và không tự cấp quyền sửa nội dung riêng tư.
- Các bản sao kho được tạo hợp lệ trước khi kho gốc đổi private được xử lý theo chính sách provenance/attribution đã công bố.

---

## 17. Khả năng mở rộng được dự kiến trong thiết kế

Các khả năng sau là **định hướng mở rộng**, không làm thay đổi các giới hạn nghiệp vụ hiện hành nếu chưa kích hoạt chính sách tương ứng.

### 17.1. Nhiều Repository trên mỗi User

- Điều chỉnh quota backend của tài khoản thông thường khi cho phép nhiều kho. Schema đã hỗ trợ quan hệ một chủ sở hữu – nhiều kho và ngoại lệ tài khoản hệ thống.
- Hỗ trợ danh sách kho của người dùng, trang tổng quan và lựa chọn kho mặc định.

### 17.2. Fork, clone và merge

- Fork một kho public thành kho độc lập, có lưu `source_repository_id`, thời điểm fork và metadata nguồn.
- Merge vào kho hiện có sau preview xung đột Node/alias/Category, mapping ID, dedup và phương án xử lý Edge.
- Cho phép kết hợp các graph nhưng không làm biến đổi kho nguồn.
- Cân nhắc attribution và giấy phép tái sử dụng nội dung public.

### 17.3. Collaboration

- Mời người dùng khác vào kho với quyền read/comment/edit theo mô hình ACL/role từng kho.
- Đồng bộ nhiều người, optimistic concurrency, lịch sử thay đổi và cơ chế giải quyết xung đột.

### 17.4. Version history / Undo / Restore

- Lưu lịch sử thay đổi Node/Edge theo revision và author.
- Xem diff, hoàn tác thao tác hàng loạt và khôi phục phiên bản với kiểm tra phụ thuộc.

### 17.5. File đính kèm và multimedia

- Cho phép Node đính kèm ảnh, PDF, file hoặc media được hỗ trợ theo quota.
- **Binary lưu ở Object Storage** (ưu tiên S3-compatible), **metadata và quyền truy cập lưu trong PostgreSQL**.
- File private phải qua URL có thời hạn/chính sách backend, không public bucket mặc định.
- Không dùng Object Storage thay cho PostgreSQL database.

### 17.6. Tìm kiếm nâng cao và AI

- Full-text search trên Node/Description/Category.
- Semantic search bằng embedding/vector index (có thể tận dụng pgvector trước khi bổ sung hệ thống chuyên biệt).
- Gợi ý Edge, phát hiện Node trùng, phát hiện lỗ hổng kiến thức, tổng hợp chủ đề và hỏi đáp có tham chiếu Node.
- AI tool ecosystem qua MCP có scope linh hoạt hơn và các workflow được duyệt.

### 17.7. Đồ thị lớn

- Nới giới hạn 50 Node, phân trang/lazy loading, graph virtualization và thuật toán layout thích nghi.
- Chỉ đánh giá Neo4j hoặc graph DB chuyên biệt khi truy vấn nhiều hop/quy mô lớn chứng minh PostgreSQL không còn đáp ứng mục tiêu.

### 17.8. Offline/PWA/Mobile

- Cache có version, đồng bộ thay đổi khi có mạng, quy tắc merge conflict; ứng dụng PWA hoặc native mobile nếu có nhu cầu.

---

## 18. Kịch bản nghiệp vụ và tiêu chí chấp nhận

### 18.1. Kịch bản tiêu biểu

**UC-01 — Tạo kho cá nhân:** User thông thường đăng ký và xác minh, đăng nhập, tạo repo đầu tiên với trạng thái private. Backend từ chối repo thứ hai theo quota hiện hành. Với tài khoản hệ thống, chủ sở hữu có thể tạo nhiều kho mẫu rồi chọn kho nào sẽ công khai.

**UC-02 — Tạo và chỉnh sửa Node:** User tạo Node `Python`, gán nhiều Category, viết Markdown chính/phụ, thêm alias; sau đó tìm được Node bằng tên chính hoặc alias.

**UC-03 — Tạo Edge thủ công/tự động:** User chọn checkbox để nối `Python—Pandas`; auto-link quét Description để đề xuất nối tới Node khác, không tạo cạnh trùng.

**UC-04 — Xóa Node có reconnect:** User chọn xóa `B`, chỉ định `A` làm đích; hệ thống preview các cạnh từ hàng xóm cũ sang `A`, commit một transaction hoặc không thay đổi gì khi lỗi.

**UC-05 — Điều hướng 2D/3D:** User chuyển chế độ, đổi Current Node, xem cụm rời, đặt Home Node; nội dung và Edge không thay đổi khi đổi view.

**UC-06 — Công khai và vote:** User A công khai repo; Guest xem; User B đăng nhập xem, vote và chat AI ở quyền đọc; B bị chặn mọi endpoint ghi của A. A chuyển private thì quyền xem công khai chấm dứt.

**UC-07 — AI đề xuất sửa:** AI đọc kho A, gửi đề xuất sửa mô tả Node; A xem diff và chấp thuận; backend kiểm tra version/scope rồi ghi audit. Nếu A từ chối, dữ liệu không đổi.

**UC-08 — MCP client ngoài:** User ủy quyền client scope đọc một repo, client gọi tool đọc thành công; tool ghi bị chặn khi thiếu scope/approval. Thu hồi quyền khiến lần gọi sau thất bại.

**UC-09 — Import:** User import file JSON/CSV/XLSX với 20 Node và 12 Edge; preview xác định mapping. Nếu một Edge orphan hoặc vượt quota và chưa được xử lý, không có phần dữ liệu nào được commit.

### 18.2. Acceptance criteria có thể kiểm thử

| ID | Tiêu chí |
|---|---|
| AC-01 | Backend ngăn user thông thường tạo kho thứ hai khi quota bằng 1, kể cả khi nhận hai yêu cầu đồng thời. Tài khoản hệ thống tạo được nhiều kho mẫu và chỉ các kho public xuất hiện ở Community. |
| AC-02 | Với 50 Node, tạo Node thứ 51 qua API/UI/import/AI/MCP đều bị từ chối mà không corrupt dữ liệu. |
| AC-03 | Node thuộc nhiều Category, có nhiều alias và sections được tạo/sửa/đọc/export/import nhất quán. |
| AC-04 | `A—B` và `B—A` không tạo 2 Edge; self-loop/cross-repo đều bị chặn. |
| AC-05 | Auto-link chỉ thêm liên kết đúng theo Description chính; không tự xóa Edge thủ công. |
| AC-06 | Xóa Node reconnect đúng với Node nhận đã chọn, không tạo cạnh trùng hoặc tự nối. |
| AC-07 | Hai chế độ graph hiển thị cùng dữ liệu, Home Node được lưu và không đổi khi chỉ chọn Current Node. |
| AC-08 | Repo private không xuất hiện ở Community, không thể đọc bằng direct URL/API/tool ngoài. |
| AC-09 | User khác không thể ghi vào repo public của chủ sở hữu; guest không vote/chat. |
| AC-10 | Một user chỉ có một vote hiện hành cho một repo; có thể đổi/rút và không tự vote. |
| AC-11 | AI/MCP không ghi thay đổi nếu thiếu permission hoặc chưa có phê duyệt hợp lệ. |
| AC-12 | Import invalid không commit một phần; export JSON tuân thủ schema version. |
| AC-13 | PostgreSQL được bảo vệ khỏi truy cập Internet trực tiếp; frontend không chứa DB password/secrets. |
| AC-14 | Có backup ngoài VPS và kiểm thử được thao tác khôi phục dữ liệu. |

---

## 19. Các giới hạn và nguyên tắc thiết kế cần giữ ổn định

1. **Một sản phẩm, một nguồn dữ liệu:** Browser UI, AI và MCP đều làm việc với cùng repository và cùng luật nghiệp vụ.
2. **Frontend deploy riêng; backend + MCP + PostgreSQL chung VPS:** đây là quyết định kiến trúc hiện hành.
3. **Modular Monolith, không phải microservices:** ranh giới module là ranh giới code và nghiệp vụ, không đòi hỏi ranh giới máy chủ.
4. **PostgreSQL là hệ thống lưu dữ liệu nghiệp vụ:** graph được mô hình bằng Node/Edge relation; không phụ thuộc Neo4j ban đầu.
5. **MCP không vượt quyền:** client LLM ngoài phải được xác thực/ủy quyền, không được đọc private hay ghi ngoài scope.
6. **Quyền sở hữu quyết định quyền ghi:** public = có thể xem, không phải có thể chỉnh sửa.
7. **AI giúp người dùng ra quyết định:** mutation được đề xuất, hiển thị diff và chờ chấp thuận.
8. **Giới hạn hiện hành không làm cứng thiết kế lâu dài:** Backend áp dụng 1 kho/tài khoản thông thường và 50 Node/kho. Tài khoản hệ thống được miễn quota số kho; schema hỗ trợ mở rộng cả hai giới hạn.
9. **Đồ thị có thể rời rạc:** Node đơn lẻ và nhiều cụm độc lập là dữ liệu hợp lệ.
10. **Dữ liệu và bố cục không được trộn lẫn:** 2D/3D, tâm xem, màu và vị trí là presentation, không phải liên kết tri thức.

---

## 20. Kết luận đặc tả

**Knowledge Neural Network** là nền tảng quản lý tri thức cá nhân và chia sẻ cộng đồng, trong đó mỗi kho được tổ chức bằng **Node giàu nội dung** và **Edge vô hướng**; cho phép quản lý theo cách diễn giải riêng, quan sát 2D/3D, công khai/bình chọn và trao đổi với AI Agent. Nền tảng còn cung cấp **MCP** để các LLM bên ngoài kết nối có kiểm soát.

Kiến trúc được xác định là **frontend triển khai tại nền tảng frontend chuyên dụng (có thể là Vercel)** và **ứng dụng backend, MCP, PostgreSQL cùng chạy trên VPS theo Modular Monolith**. Hệ thống dùng một lớp nghiệp vụ và phân quyền chung cho mọi giao diện truy cập, bảo đảm dữ liệu bền vững, an toàn và sẵn sàng mở rộng sang nhiều kho, fork/merge, file attachments, collaboration, semantic search và đồ thị lớn.

> Tài liệu này đặc tả **hệ thống cần là gì và phải hoạt động ra sao**. Nó không quy định sprint, thứ tự công việc, deadline, ngân sách hay các bước triển khai cụ thể.
