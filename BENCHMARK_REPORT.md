# Benchmark & Observability Report — Day 14

> Mọi con số trong báo cáo đều được đo trực tiếp từ lệnh chạy thực tế và khớp 100% với các file JSON trong `reports/`, file CSV trong `benchmark-results/` và 4 ảnh chụp trong `screenshots/`.

**Họ tên:** Nguyễn Tuấn Dũng (MSSV: 2A202603859)  
**Ngày chạy:** 2026-11-26  
**Môi trường:** Windows 11, Python 3.11.9 (local benchmark); Docker Desktop + WSL2 (Observability stack)

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | `< 500 ms` | Với mock LLM có độ trễ nền ~120–180 ms + retrieval ~20 ms, 95% người dùng nên nhận phản hồi dưới 0.5s để trải nghiệm tương tác mượt mà, đồng thời không quá nhạy với 3% tail latency ngẫu nhiên (`MOCK_SLOW_RATE=0.03`). |
| Error rate `/ask` | `< 2.0 %` | Mock LLM có tỉ lệ lỗi upstream ngẫu nhiên 1% (`MOCK_ERROR_RATE=0.01`); đặt SLO 2% tạo error budget hợp lý cho dao động mẫu nhỏ nhưng vẫn phát hiện ngay khi upstream suy giảm nghiêm trọng. |
| Accuracy trên golden dataset | `≥ 85 %` (mục tiêu sau tối ưu: `100%`, 0 regression) | Đảm bảo chất lượng trả lời vượt trội so với baseline v1 và dùng làm quality gate tự động trong CI (`.github/workflows/eval.yml`) để chặn merge các thay đổi làm giảm chất lượng. |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2, 300 requests / mức)

Nguồn dữ liệu: `reports/load_v2_c1.json`, `reports/load_v2_c10.json`, `reports/load_v2_c50.json`, `reports/load_v2_c100.json`.

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO (p95 ≤ 500ms, err ≤ 2%) |
|---|---|---|---|---|---|---|
| 1 | 4.33 | 202.1 | 232.8 | 1707.1 | 0.67% | PASS |
| 10 | 37.34 | 199.2 | 234.1 | 1707.7 | 1.00% | PASS |
| 50 | 107.33 | 204.5 | 370.7 | 1728.4 | 1.00% | PASS |
| 100 | 41.75 | 903.5 | 5184.0 | 5371.9 | 0.67% | FAIL |

**Nhận xét:** RPS **không** tăng tuyến tính theo concurrency:
- Từ `concurrency = 1 → 10`, RPS tăng gần tuyến tính (`4.33 → 37.34 req/s`, gấp ~8.6×) và p50/p95 hầu như không đổi (~200 ms / ~234 ms) vì agent xử lý I/O bất đồng bộ (`asyncio`) chưa bị bão hoà.
- Lên `concurrency = 50`, RPS đạt đỉnh `107.33 req/s` (chỉ tăng ~2.9× so với c=10 chứ không phải 5×) và p95 bắt đầu tăng lên `370.7 ms` do áp lực lên event loop đơn và socket cục bộ.
- Tại `concurrency = 100`, hệ thống vượt điểm bão hoà (saturation) của 1 process uvicorn trên Windows: request xếp hàng chờ dài khiến **RPS tụt mạnh xuống `41.75 req/s`**, p50 tăng lên `903.5 ms` và p95 vọt lên `5184.0 ms` (vi phạm nặng SLO `≤ 500 ms`).

### 2.2 Tail latency (`concurrency = 20`, 300 requests / mức)

Nguồn dữ liệu: `reports/load_v2_slow_0.json`, `reports/load_v2_slow_0.03.json`, `reports/load_v2_slow_0.1.json`.

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 191.5 | 219.1 | 233.2 |
| 0.03 (mặc định) | 228.4 | 232.8 | 1689.0 |
| 0.1 | 326.2 | 1692.2 | 1712.4 |

**Nhận xét:**
- **p99 và p95** là các chỉ số nhạy nhất với request chậm:
  - Khi tăng `MOCK_SLOW_RATE` từ `0 → 0.03` (3% request bị cộng thêm ~1500 ms), **average chỉ tăng nhẹ `+36.9 ms`** (`191.5 → 228.4 ms`) trông có vẻ bình thường, nhưng **p99 nhảy vọt `+1455.8 ms`** (`233.2 → 1689.0 ms`).
  - Khi tăng lên `0.1` (10% > 5% request chậm), **average mới chỉ là `326.2 ms`** (vẫn dưới 500 ms), nhưng **cả p95 (`1692.2 ms`) lẫn p99 (`1712.4 ms`) đều nhảy lên ~1.7 giây** và làm vi phạm SLO.
- **Vì sao SLO không nên đặt theo average?** Giá trị trung bình bị 90–97% request nhanh "kéo xuống" và **che giấu hoàn toàn tail latency** — trải nghiệm tệ hại của nhóm người dùng bị chờ lâu. Đặt SLO theo **p95 / p99** phản ánh trung thực trải nghiệm ở phần đuôi phân phối và bắt được suy giảm hiệu năng sớm.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

Nguồn dữ liệu: `reports/eval_v1.json`, `reports/eval_v2.json`, `reports/eval_v2_fixed.json`.

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3% (1/23) | 91.3% (21/23) | 100.0% (23/23) |
| Avg tokens / câu | 57.3 | 109.3 | 113.8 |
| Tổng cost (USD) | $0.000407 | $0.000764 | $0.000792 |
| Cost / câu đúng (USD) | $0.00040695 | $0.00003639 | $0.00003443 |
| Quality gate | FAIL | PASS (≥ 80%, 0 regression) | PASS (≥ 100%, 0 regression) |

**Những câu v2 trả lời sai ban đầu và cách sửa (`utils/mock_llm.py` — `KNOWLEDGE_BASE`):**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| `security-02` | `token`, `hết hạn`, `chữ ký` | Thêm entry vào `KNOWLEDGE_BASE` với trigger `["jwt"]` giải thích rõ sự khác biệt giữa API key (chuỗi bí mật cố định, không tự hết hạn) và JWT (token có chữ ký số, chứa thông tin user và thời điểm hết hạn). |
| `scaling-03` | `cpu`, `memory`, `custom metrics` | Thêm entry vào `KNOWLEDGE_BASE` với trigger `["hpa", "kubernetes", "autoscal"]` mô tả Kubernetes HPA tự động scale pod dựa trên CPU, memory hoặc custom metrics (RPS, độ dài hàng đợi). |

*(Đã đồng bộ 2 entry này sang cả `production/utils/mock_llm.py` và chạy lại eval với `--min-accuracy 1.0 --baseline reports/eval_v2.json` → đạt 23/23, 0 regression, exit code 0.)*

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**
- **Chất lượng:** v2 (có bước retrieval RAG) tăng accuracy từ **4.3% → 91.3%** (và **100.0%** sau khi bổ sung KB) so với v1 không có retrieval.
- **Chi phí:** Do ghép thêm ngữ cảnh tài liệu vào prompt, v2 tốn gần **gấp đôi số token mỗi câu** (`109.3–113.8` vs `57.3` tokens) và tổng chi phí tăng gần 2 lần (`$0.000764–$0.000792` vs `$0.000407`). Tuy nhiên, nếu tính theo chỉ số hiệu quả thực tế là **cost / câu đúng**, v2 rẻ hơn v1 hơn **11 lần** (`$0.00003443` vs `$0.00040695`), vì phần lớn chi phí của v1 bị lãng phí cho câu trả lời sai.
- **Latency:** v2 chậm hơn một chút (~20–30 ms cho bước tìm tài liệu + prompt dài hơn, p50 `198.8–200.0 ms` vs `170.5 ms` của v1) — sự đánh đổi rất nhỏ so với mức tăng chất lượng vượt trội.

**Quality gate trong CI/CD (Exercise 7.3):**
- Khi thử chạy `python eval/run_eval.py --url http://127.0.0.1:8001 --baseline reports/eval_v2.json` (so v1 với baseline v2), script phát hiện `20` câu bị regression, in `Quality gate ... ❌ FAIL` và trả về **exit code `1`**.
- Đã cấu hình GitHub Actions workflow tại `.github/workflows/eval.yml` chạy tự động trên mỗi `pull_request`: khởi động agent v2 và chạy `python eval/run_eval.py --url http://localhost:8000 --min-accuracy 0.85`. Nếu accuracy < 85% hoặc có regression, `run_eval.py` thoát với exit code `1`, làm job CI fail và chặn merge PR trước khi code xấu lên production.

**Trả lời câu hỏi Exercise 7.1 (Metrics & Cardinality):**
- Ví dụ thực tế từ `GET http://127.0.0.1:8002/metrics`:
  - **Counter:** `http_requests_total{method="POST",route="/ask",status="200"} 1.0` (chỉ tăng dần).
  - **Gauge:** `agent_in_flight_requests 0.0` (tăng/giảm theo số request đang xử lý).
  - **Histogram:** `agent_question_length_chars_bucket{le="50.0"} 1.0` / `http_request_duration_seconds_count{method="POST",route="/ask"} 1.0` (chia bucket để tính percentile).
- Nếu dùng URL thật (`request.url.path`) thay vì template `route.path`, mỗi URL lạ do bot quét (`/wp-admin`, `/.env`, `/a1b2c3`...) sẽ sinh ra một chuỗi thời gian (time series) mới trong Prometheus → **bùng nổ cardinality**, làm đầy RAM và làm chậm truy vấn của Prometheus.

---

## 4. Observability stack (production — CP8)

Unit test alert rules (`promtool test rules /p/alert_rules_test.yml`): **`SUCCESS`**.

### 4.1 Screenshot

- [x] [screenshots/grafana-dashboard.png](screenshots/grafana-dashboard.png) — Dashboard Grafana **Day 14 — AI Agent Overview** khi đang có tải Locust (thấy rõ 4 Golden Signals: `Traffic: 9.1 req/s`, `Error rate: 1.61%`, `Latency p95: 292.83 ms`, `Instances up: 2`, `LLM cost (1h): $0.7399` và đồ thị Latency & Traffic)
- [x] [screenshots/jaeger-slow-trace.png](screenshots/jaeger-slow-trace.png) — Trace chậm trong Jaeger (`trace_id: 6753b98a9ccb80759977fb1629b607a8`, tổng `1.7s` / `1714.7 ms`, span `chat mock-llm-small` chiếm `1695.5 ms` ≈ `98.9%`)
- [x] [screenshots/jaeger-error-trace.png](screenshots/jaeger-error-trace.png) — Trace lỗi trong Jaeger (`trace_id: 2c216c3b745c54a49fcc6a3eedb68361`, HTTP `503`, `Duration: 92.2ms`, có event `exception`: `utils.mock_llm.LLMError: Upstream LLM error: 503 Service Unavailable (mock)`)
- [x] [screenshots/prometheus-alert-firing.png](screenshots/prometheus-alert-firing.png) — Trang Alerts của Prometheus thấy **2 alert cùng đang FIRING** (`AgentInstanceDown` và `LLMCostBurnRateHigh`)

**Trả lời câu hỏi Exercise 7.4 (đo trực tiếp từ Prometheus/Grafana khi chạy tải):**
1. **p95 và avg đang là bao nhiêu? Khoảng cách giữa chúng nói lên điều gì?**
   - Số đo từ Prometheus (`[5m]`): **p95 = `294.2 ms`** (trên Grafana panel hiển thị `292.83 ms`), **avg = `234.7 ms`** (khi tail latency xuất hiện ở p99 lên tới ~`1700 ms`). Khoảng cách giữa avg và p95/p99 cho thấy phân phối độ trễ bị lệch phải do ~3% request chậm (`MOCK_SLOW_RATE=0.03`); chỉ nhìn avg sẽ bỏ sót trải nghiệm chậm ở phần đuôi.
2. **Panel "Requests/s theo instance": Nginx có chia đều traffic cho 2 instance không?**
   - **Có.** Số đo thực tế từ `sum by (instance) (rate(http_requests_total{job="agent", route="/ask"}[5m]))`: `172.18.0.7:8000` đạt **`5.00 req/s`** và `172.18.0.8:8000` đạt **`5.18 req/s`** (~49.1% / 50.9%), chứng minh Nginx chia tải đều theo round-robin cho 2 instance.
3. **Vì sao input tokens/s lớn hơn output tokens/s?**
   - Số đo thực tế từ `llm_tokens_total`: **`input = 793.8 tokens/s`** gần gấp đôi **`output = 415.4 tokens/s`**, vì ở agent v2 mỗi prompt đầu vào phải chứa `SYSTEM_PROMPT` + đoạn tài liệu RAG truy xuất từ `KNOWLEDGE_BASE` + câu hỏi người dùng, dài hơn nhiều so với câu trả lời ngắn gọn ở output.
4. **`curl -i http://localhost:8080/metrics` trả về gì? Vì sao?**
   - Trả về **`HTTP/1.1 404 Not Found`** (`Server: nginx/1.28.3`). Trong `nginx/nginx.conf` có rule `location = /metrics { return 404; }` để chặn truy cập từ bên ngoài; `/metrics` chỉ được Prometheus scrape trực tiếp trong mạng nội bộ `obs_net` nhằm tránh lộ thông tin hệ thống (route, lưu lượng, chi phí, tỉ lệ lỗi).

### 4.2 Thí nghiệm "phá hệ thống"

Áp dụng cấu hình fault injection trên stack `k5-day14-observability` kèm tải Locust 30 users (`ramp-up 5/s`) và theo dõi `/api/v1/alerts` theo thời gian thực:

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` (`for: 1m`, critical) | **76.9s** (pending từ `16.1s` → firing ở `76.9s`) | Golden Signals → Error rate; Req/s theo status (`503`) |
| C | `LLM_MODEL=mock-llm-large` | `LLMCostBurnRateHigh` (`for: 2m`, warning) | **~165s** (pending từ `43.6s` → firing với tốc độ đốt tiền `$10.55/giờ > $2/giờ`) | LLM → Cost USD/giờ, LLM p95 |
| D | `docker pause k5-day14-observability-agent-2` | `AgentInstanceDown` (`for: 30s`, critical) | **43.6s** (pending từ `16.1s` → firing ở `43.6s`, `up{instance="172.18.0.8:8000"} == 0`) | Golden Signals → Instances up giảm từ `2 → 1` |
| E | `AGENT_VERSION=v1` | **Không có alert nào firing** | N/A | LLM → Retrieval hit ratio giảm về 0, tokens/s giảm, bảng version đổi sang `v1` |

*(Trong ảnh [screenshots/prometheus-alert-firing.png](screenshots/prometheus-alert-firing.png) ghi nhận đồng thời 2 alert `AgentInstanceDown` và `LLMCostBurnRateHigh` cùng ở trạng thái **FIRING**.)*

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**
Alert hạ tầng (Prometheus) chỉ giám sát tính sẵn sàng, độ trễ, lỗi HTTP và chi phí — chúng hoàn toàn "mù" trước lỗi suy giảm chất lượng câu trả lời (v1 vẫn trả HTTP 200 rất nhanh và rẻ hơn). Để phát hiện sự cố chất lượng trong production cần kết hợp:
1. **CI/CD Quality Gate:** chạy `eval/run_eval.py` trên golden dataset trước mọi lần deploy để chặn regression trước khi lên production.
2. **Online Evaluation & Sampling:** lấy mẫu một phần traffic thật để chấm tự động bằng LLM-as-judge hoặc đối chiếu retrieval hit ratio (đặt alert khi `retrieval_hit_ratio` tụt bất thường).
3. **User Feedback Signals:** thu thập tín hiệu người dùng (thumbs up/down, tỉ lệ hỏi lại/retry) và theo dõi theo từng phiên bản `agent_version`.

**Phân tích bổ sung Thí nghiệm D (`docker pause` 1 instance agent):**
- **Vì sao dùng `docker pause` mà không dùng `docker stop`?** Prometheus phát hiện các target agent bằng `dns_sd_configs`. Khi `docker stop`, container biến mất khỏi Docker DNS nên Prometheus coi target đó không còn tồn tại (không tính là `up == 0`). Khi `docker pause`, container vẫn còn trong DNS nhưng bị đóng băng không trả lời `/metrics` → Prometheus ghi nhận `up{job="agent"} == 0` và sau 30s kích hoạt alert `AgentInstanceDown`.
- **Vì sao lỗi 504 ở Nginx không hiện trên panel Error rate của agent?** Khi request bị kẹt vào instance đang pause và vượt quá `proxy_read_timeout 10s`, chính **Nginx** tự ngắt và trả `504 Gateway Timeout` về client; tiến trình agent bị pause không xử lý xong và không ghi nhận request đó vào counter `http_requests_total`. Bài học: metric nội bộ của service chỉ phản ánh những gì chính service đó xử lý được, nên production bắt buộc cần thêm giám sát tại tầng Load Balancer (Nginx/Envoy) hoặc synthetic probe từ bên ngoài.

### 4.3 Debug bằng trace (Exercise 7.5)

Trace chậm nhất tìm được từ Jaeger (`observable-agent`, đối chiếu trực tiếp với JSON log):

- `trace_id`: `6753b98a9ccb80759977fb1629b607a8`
- Tổng thời gian: **`1714.7 ms`** (`1.7s` trên giao diện Jaeger; root span `POST /ask`: `1715.5 ms`)
- Span chiếm nhiều thời gian nhất: **`chat mock-llm-small`** (**`1695.5 ms`**, chiếm **`98.9%`** tổng thời gian request; trong khi `agent.retrieve_context` chỉ mất **`16.5 ms`** ≈ `1.0%` → chứng tỏ điểm nghẽn đến từ tail latency của LLM upstream chứ không phải code FastAPI hay retrieval)
- Dòng log JSON tương ứng (grep từ `docker compose -p k5-day14-observability logs agent` theo `trace_id`):

```json
{"ts": "2026-11-26T12:24:14.543365+00:00", "level": "INFO", "service": "observable-agent", "instance": "c8b8ef1652a1", "event": "llm_call", "trace_id": "6753b98a9ccb80759977fb1629b607a8", "span_id": "3206de73a2e599cb", "request_id": "e2f5717121bf", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 83, "output_tokens": 44, "cost_usd": 3.9e-05, "llm_ms": 1695.5}
{"ts": "2026-11-26T12:24:14.544103+00:00", "level": "INFO", "service": "observable-agent", "instance": "c8b8ef1652a1", "event": "http_request", "trace_id": "6753b98a9ccb80759977fb1629b607a8", "span_id": "3206de73a2e599cb", "request_id": "e2f5717121bf", "method": "POST", "route": "/ask", "status": 200, "ms": 1714.7}
```

- Trace lỗi bổ sung (`screenshots/jaeger-error-trace.png`): `trace_id = 2c216c3b745c54a49fcc6a3eedb68361` (`92.2 ms`, HTTP `503`):

```json
{"ts": "2026-11-26T12:20:16.809188+00:00", "level": "INFO", "service": "observable-agent", "instance": "c8b8ef1652a1", "event": "llm_error", "trace_id": "2c216c3b745c54a49fcc6a3eedb68361", "span_id": "0ef6cd60f939cd34", "request_id": "d5a3f5054c32", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

Nguồn dữ liệu: `benchmark-results/scale_1_stats.csv` và `benchmark-results/scale_3_stats.csv` (dòng `Aggregated` và chi tiết `POST /ask`):

| Số instance | Endpoint | Total Reqs | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|---|---|
| 1 (`scale_1`) | `Aggregated` | 7,819 | 65.72 | 190 | 310 | 1700 | 67 (0.86%) |
| 1 (`scale_1`) | `POST /ask` | 7,141 | 60.02 | 200 | 320 | 1700 | 67 (0.94%) |
| 3 (`scale_3`) | `Aggregated` | 7,771 | 65.17 | 200 | 380 | 1700 | 73 (0.94%) |
| 3 (`scale_3`) | `POST /ask` | 7,027 | 58.93 | 200 | 430 | 1700 | 73 (1.04%) |

**Giải thích kết quả:**
- Scale số container agent lên 3 **không làm giảm p50 (`200 ms`), p95 (`320 → 430 ms`) hay p99 (`1700 ms`)**, và tổng RPS giữ nguyên quanh **~65 req/s** (~59–60 req/s cho `/ask`).
- **Nút thắt nằm ở đâu?**
  1. **I/O-bound từ LLM upstream:** Theo trace Jaeger ở mục 4.3, **`chat mock-llm-small` chiếm ~98.9% thời gian xử lý** (nền ~150–180 ms và 3% tail latency ~1700 ms), hoàn toàn là thời gian chờ bất đồng bộ (`asyncio.sleep`), không tiêu tốn CPU của FastAPI. Do đó thêm container agent không thể làm LLM trả lời nhanh hơn.
  2. **Tải sinh ra bởi 100 user có `wait_time` cố định** trong `locustfile.py` (mỗi user chờ giữa các request), nên lưu lượng đầu vào tối đa ở 100 users chỉ quanh ~65 req/s — mức mà 1–2 instance FastAPI async đã xử lý dư sức mà chưa bão hoà CPU; thậm chí trên cùng một máy laptop chạy 3 container có giới hạn tài nguyên (`0.5 CPU` mỗi container) còn gây thêm một chút context-switching nhẹ làm p95 dao động từ `320 ms` lên `430 ms`.
  3. **Tỉ lệ Failures (~0.94%–1.04%)** khớp đúng với `MOCK_ERROR_RATE=0.01` (lỗi `503` từ mock LLM upstream) chứ không phải lỗi sập container. Muốn cải thiện p95/p99 thực sự cần tối ưu phía LLM (streaming, semantic caching, retry/fallback model) thay vì chỉ scale ngang app server.

---

## 6. Kết luận

- **3 điều học được về benchmark & observability:**
  1. **Không đánh giá hiệu năng bằng latency trung bình:** p95/p99 mới phơi bày đúng tail latency mà người dùng cuối phải chịu (khi `MOCK_SLOW_RATE=0.1`, avg mới 326.2 ms nhưng p95 đã nhảy lên 1692.2 ms).
  2. **Chỉ số `cost / câu đúng` và eval quality gate là bắt buộc cho AI Agent:** hạ tầng xanh (200 OK, latency thấp) không đồng nghĩa agent đang trả lời đúng; cần golden dataset + so sánh baseline trong CI để chặn regression.
  3. **Ba trụ cột Metrics – Traces – Logs bổ trợ cho nhau:** Metrics (Prometheus/Grafana) cho biết *khi nào có sự cố*, Traces (OpenTelemetry/Jaeger) chỉ ra *chậm/lỗi ở span nào* (`retrieve_context` vs `chat llm`), và JSON Logs gắn `trace_id` cung cấp chi tiết để debug tận gốc.
- **Nếu đưa agent này lên production thật, sẽ thêm metric / alert nào nữa?**
  - **Metrics:** `retrieval_hit_ratio` (cảnh báo khi KB/vector DB không tìm thấy tài liệu), `rate_limit_rejected_total` (429), `budget_rejected_total` (402), Redis latency/connection pool saturation, và tỉ lệ lỗi 5xx/504 đo từ tầng **Nginx/Load Balancer** (như bài học ở Thí nghiệm D).
  - **Alerts:** Alert khi `retrieval_hit_ratio < 0.7` kéo dài 5 phút (bắt sớm lỗi RAG/version), alert khi ngân sách ngày vượt 80% (cảnh báo trước khi bị chặn 402), và Synthetic Blackbox Probe từ bên ngoài để phát hiện 502/504 mà metric nội bộ agent không thấy.
