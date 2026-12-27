# Mini Project Mạng Máy Tính — Topic 1 (T1): Stop-and-Wait ARQ trên UDP

Dự án cài đặt thực nghiệm giao thức truyền tin cậy **ARQ Stop-and-Wait** (cửa sổ gửi $W = 1$, số thứ tự luân phiên 1 bit `0/1`, mã kiểm soát lỗi **CRC-32**, bộ định thời truyền lại **RTO**) trên nền **UDP socket** (`127.0.0.1:9000`) bằng Python, kèm bộ công cụ chạy 3 kịch bản kiểm thử và xuất 2 biểu đồ PNG đối chiếu mô hình lý thuyết $E[T]$.

---

## 1. Cấu trúc thư mục

```text
mmt-topic1-stop-and-wait/
├── protocol.py          # Đóng/giải gói header cố định 8 byte (!BBIH), CRC-32 và giả lập trễ truyền
├── receiver.py          # UDP Server: lọc gói lỗi CRC-32, loại gói trùng và gửi ACK
├── sender.py            # UDP Client: bộ định thời RTO, truyền lại và thống kê Goodput/U
├── run_experiments.py   # Chạy tự động 3 thí nghiệm và xuất 2 biểu đồ PNG
├── requirements.txt     # Thư viện vẽ biểu đồ (matplotlib)
├── README.md            # Hướng dẫn cài đặt và chạy chương trình
└── .vscode/             # Cấu hình chạy & debug trực tiếp trong VS Code
    ├── launch.json
    ├── settings.json
    └── tasks.json
```

---

## 2. Cấu trúc khung gói tin (8 byte Header — `!BBIH`)

| Trường | Kích thước | Kiểu / Giá trị | Chức năng |
| :--- | :---: | :--- | :--- |
| `seq` | 1 byte | `0` hoặc `1` | Số thứ tự luân phiên 1 bit phân biệt gói mới và gói truyền lại |
| `pkt_type` | 1 byte | `0`: DATA, `1`: ACK, `2`: FIN | Phân loại gói dữ liệu, gói xác nhận và gói kết thúc phiên |
| `crc32` | 4 byte | `zlib.crc32(...)` | Phát hiện lỗi bit trên cả phần header và dữ liệu tải |
| `payload_len` | 2 byte | `0 – 1000` byte | Độ dài thực của dữ liệu tải (mặc định $L = 1000\text{ B} = 8000\text{ bit}$) |

---

## 3. Yêu cầu môi trường & Cài đặt

- **Python**: phiên bản **3.10 trở lên** (khuyến nghị Python 3.11 / 3.12 / 3.13).
- **Thư viện chuẩn**: `socket`, `struct`, `time`, `random`, `zlib`, `threading` (có sẵn trong Python).
- **Thư viện ngoài**: `matplotlib` (dùng để vẽ 2 biểu đồ PNG trong `run_experiments.py`).

Cài đặt `matplotlib`:

```bash
pip install -r requirements.txt
```

Kiểm tra phiên bản Python:

```bash
python --version
```

---

## 4. Hướng dẫn chạy chương trình

### Cách 1: Chạy tự động cả 3 thí nghiệm & xuất 2 biểu đồ PNG

Mở Terminal trong VS Code (`Ctrl + ~`) và chạy:

```bash
python run_experiments.py
```

Hoặc chạy từng kịch bản riêng lẻ:

```bash
# Test 1: Kiểm chứng 4 kịch bản (bình thường, mất DATA, mất ACK, lỗi bit CRC-32)
python run_experiments.py --test 1

# Test 2: Quét xác suất mất gói Pe in {0, 5, 10, 20, 30}% (N = 80 gói) -> fig1_pe_comparison.png
python run_experiments.py --test 2

# Test 3: Đánh đổi RTO in {15, 30, 50, 100, 200} ms (N = 60 gói, RTT = 20 ± 3 ms) -> fig2_rto_tradeoff.png
python run_experiments.py --test 3
```

Đầu ra sau khi chạy:
- `test1_log.txt`: Nhật ký thời gian thực 4 kịch bản kiểm chứng (`MSG_0` – `MSG_3`).
- `fig1_pe_comparison.png`: Biểu đồ so sánh **Goodput** và **$\bar{N}$** giữa thực nghiệm UDP và lý thuyết $E[T]$.
- `fig2_rto_tradeoff.png`: Biểu đồ đánh đổi **Goodput** và **phân loại gói truyền lại** theo `RTO`.

### Cách 2: Chạy thủ công với 2 cửa sổ Terminal song song (phục vụ demo / vấn đáp)

**Terminal 1 — Khởi chạy Receiver trước:**

```bash
python receiver.py --port 9000 --tp 0.010 --p-loss-ack 0.0
```

**Terminal 2 — Khởi chạy Sender sau:**

```bash
python sender.py --port 9000 --packets 20 --p-loss 0.1 --rto 0.050
```

> **Mẹo trình diễn Wireshark:** Chọn giao diện bắt gói `Adapter for loopback traffic capture` (`Npcap Loopback Adapter`) và áp dụng bộ lọc hiển thị:
>
> ```text
> udp.port == 9000
> ```

### Cách 3: Chạy trực tiếp bằng VS Code Run & Debug / Tasks

- Nhấn **`F5`** (tab **Run and Debug**) để chọn cấu hình:
  - `Run All Experiments (Test 1 + 2 + 3)`
  - `Test 1: Correctness (4 Scenarios)`
  - `Receiver (UDP Server :9000)` / `Sender (UDP Client :9000)`
  - `Demo: Receiver + Sender (2 Terminals)`
- Hoặc nhấn **`Ctrl + Shift + P`** → `Tasks: Run Task` để chạy nhanh từng bài kiểm thử.

---

## 5. Tham số mô phỏng & Công thức lý thuyết đối chiếu

- Kích thước gói dữ liệu: $L = 1000\text{ byte} = 8000\text{ bit}$.
- Dung lượng kênh mô phỏng: $C = 1\text{ Mbps} \Rightarrow t_s = L / C = 8\text{ ms}$.
- Trễ lan truyền một chiều: $t_p = 10\text{ ms} \Rightarrow \text{RTT} = 2t_p = 20\text{ ms}$, tỉ số $a = t_p / t_s = 1{,}25$.
- Công thức thời gian truyền trung bình, thông lượng hữu ích và hiệu suất kênh:

$$E[T] = \frac{P_e}{1 - P_e}\cdot(t_s + t_{\text{timeout}}) + (t_s + \text{RTT}), \qquad S = \frac{L}{E[T]}, \qquad U = \frac{t_s}{E[T]}$$
