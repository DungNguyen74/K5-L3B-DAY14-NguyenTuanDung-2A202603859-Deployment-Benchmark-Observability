# Day 14 Lab — Mission Answers

---

## Part 1: Localhost vs Production (CP1)

### Exercise 1.1: Anti-patterns phát hiện trong `01-localhost-vs-production/develop/app.py`

1. **Hardcode secrets trong mã nguồn (dòng 17–18):** `OPENAI_API_KEY = "sk-hardcoded-fake-key-never-do-this"` và `DATABASE_URL = "postgresql://admin:password123@localhost:5432/mydb"`. Nếu push lên GitHub (nhất là repo public), secret bị lộ ngay lập tức và vẫn tồn tại trong lịch sử commit dù đã xoá file.
2. **In secret ra stdout qua `print()` (dòng 33–38):** `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")` làm rò rỉ API key vào log hệ thống; đồng thời dùng `print()` dạng text thuần thay vì structured logging (JSON), không có timestamp, level, không thể lọc hay phân tích bằng log aggregator (Loki, Datadog).
3. **Hardcode cấu hình môi trường (dòng 21–22):** `DEBUG = True`, `MAX_TOKENS = 500` viết cứng trong code, không đọc từ environment variables (vi phạm nguyên tắc Config của 12-Factor App), không thể đổi cấu hình giữa dev/staging/production mà không sửa code.
4. **Không có Health Check & Readiness endpoint (dòng 42–43):** Không có `GET /health` hay `GET /ready`. Khi container treo hoặc crash, nền tảng cloud / load balancer không phát hiện được để tự động restart hoặc ngắt traffic.
5. **Bind `host="localhost"` và cố định `port=8000` (dòng 51–52):** Bind vào `localhost` (127.0.0.1) khiến traffic từ bên ngoài Docker container không thể truy cập được (phải dùng `0.0.0.0`); hardcode port `8000` sẽ lỗi trên Railway/Render/Cloud Run vì nền tảng inject cổng qua biến `PORT`.
6. **Bật `reload=True` trong `uvicorn.run` (dòng 53):** Chế độ auto-reload chỉ dành cho phát triển cục bộ; trong production gây tốn CPU/RAM theo dõi file và dễ làm gián đoạn request.
7. **Không xử lý Graceful Shutdown và nhận input qua query param lỏng lẻo (dòng 31):** Không có `lifespan` hay xử lý `SIGTERM`, khi dừng server các request đang xử lý bị cắt ngang. Endpoint `/ask` nhận `question` qua query string thay vì JSON body có validation.

### Exercise 1.2: Kết quả chạy bản `develop` và bản `production`

- **Bản `develop`** (`POST http://localhost:8000/ask?question=Hello`):

```http
HTTP/1.1 200 OK
content-type: application/json

{"answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}
```

- **Bản `production`** (`GET /health`, `GET /ready`, `POST /ask`):

```http
# GET /health
HTTP/1.1 200 OK
content-type: application/json

{"status":"ok","uptime_seconds":1.4,"version":"1.0.0","environment":"staging","timestamp":"2026-11-26T11:16:37.811262+00:00"}

# GET /ready
HTTP/1.1 200 OK
content-type: application/json

{"ready":true}

# POST /ask (JSON body: {"question": "Hello"})
HTTP/1.1 200 OK
content-type: application/json

{"question":"Hello","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận.","model":"gpt-4o-mini"}
```

### Exercise 1.3: Bảng so sánh `develop` vs `production`

| Feature | Develop (`develop/app.py`) | Production (`production/app.py` & `config.py`) | Tại sao quan trọng? |
|---|---|---|---|
| **Config & Secrets** | Hardcode `OPENAI_API_KEY`, `DATABASE_URL`, `DEBUG=True` trực tiếp trong code (dòng 17–22) | Đọc từ biến môi trường qua `Settings` (`os.getenv`) trong `config.py` (dòng 15–50), có hàm `validate()` fail-fast | Tuân thủ 12-Factor App: cùng một artifact/image chạy được trên dev/staging/prod mà không sửa code và không bao giờ lộ secret vào Git. |
| **Network & Port** | `host="localhost"`, `port=8000`, `reload=True` (dòng 49–54) | `host="0.0.0.0"`, đọc `PORT` từ env, chỉ bật `reload` khi `DEBUG=true` (dòng 194–199) | Container cần bind `0.0.0.0` để nhận traffic bên ngoài và lắng nghe đúng biến `PORT` do Railway/Render/Cloud Run cấp. |
| **Health & Readiness** | Không có | Có `GET /health` (liveness, dòng 135–149) và `GET /ready` (readiness trả 503 khi chưa sẵn sàng, dòng 152–161) | Platform dùng `/health` để tự restart container bị treo; load balancer dùng `/ready` để tránh đẩy traffic vào instance đang khởi động hoặc đang tắt. |
| **Logging** | `print("[DEBUG] ...")` và in luôn cả `OPENAI_API_KEY` (dòng 33–38) | Structured JSON logging qua `logging` + `json.dumps` (dòng 28–32, 111–122), không ghi secret | Log JSON giúp các hệ thống như Datadog/Loki/ELK tự động parse, truy vấn theo field (`event`, `client_ip`, `ms`) và đảm bảo an toàn bảo mật. |
| **Shutdown** | Thoát đột ngột khi nhận tín hiệu dừng | `lifespan` context manager (dòng 40–67) chuyển `is_ready = False` trước khi tắt + đăng ký `SIGTERM` (dòng 180–189) | Cho phép hoàn tất các request đang xử lý (in-flight) và đóng kết nối DB/Redis an toàn, tránh lỗi 502/mất dữ liệu khi deploy bản mới. |
| **Security (CORS & Validation)** | Không cấu hình CORS, nhận `question` qua query param | `CORSMiddleware` giới hạn origin/method (dòng 77–82), validate body JSON và trả `422` nếu thiếu `question` (dòng 104–108) | Giảm bề mặt tấn công cross-origin và trả lỗi rõ ràng cho client khi input không hợp lệ. |

**Ví dụ cụ thể 1 anti-pattern đã được sửa:**
Trong `develop/app.py` dòng 17, `OPENAI_API_KEY = "sk-hardcoded-fake-key-never-do-this"` bị hardcode và còn bị in ra ở dòng 34 (`print(f"[DEBUG] Using key: {OPENAI_API_KEY}")`). Bản `production/config.py` dòng 27 đã sửa thành `openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))` và `production/app.py` dòng 111–115 chỉ log metadata (`event`, `question_length`, `client_ip`) dưới dạng JSON, tuyệt đối không log secret.

---

## Part 2: Docker Containerization (CP2)

### Exercise 2.1: Trả lời 4 câu hỏi về `02-docker/develop/Dockerfile`

1. **Base image là gì?**
   `python:3.11` (dòng 8) — bản phân phối Python đầy đủ trên Debian (~1 GB), bao gồm nhiều công cụ biên dịch và thư viện hệ thống không cần thiết khi chạy runtime.
2. **Working directory là gì?**
   `/app` (dòng 11: `WORKDIR /app`) — thư mục làm việc mặc định bên trong container cho mọi lệnh `COPY`, `RUN`, `CMD` sau đó.
3. **Tại sao `COPY requirements.txt` đứng trước `COPY . .` (hoặc `COPY app.py`)?**
   Để tận dụng cơ chế **Docker layer caching**. Docker cache từng layer theo thứ tự; nếu chỉ sửa code (`app.py`) mà không đổi `requirements.txt`, Docker tái sử dụng hoàn toàn layer `RUN pip install -r requirements.txt` đã cache, rút ngắn thời gian build từ hàng phút xuống vài giây. Nếu copy code trước, mỗi lần sửa 1 dòng code đều làm mất cache và phải `pip install` lại từ đầu.
4. **`CMD` vs `ENTRYPOINT` khác nhau thế nào?**
   - `CMD` định nghĩa lệnh mặc định (hoặc tham số mặc định cho `ENTRYPOINT`) và **dễ bị ghi đè** khi người dùng truyền lệnh ở cuối `docker run <image> <override-cmd>`.
   - `ENTRYPOINT` định nghĩa tiến trình chính cố định của container (rất khó ghi đè, phải dùng cờ `--entrypoint`); mọi tham số truyền sau tên image ở `docker run` sẽ được nối thêm làm đối số cho `ENTRYPOINT`.

### Exercise 2.2 & 2.3: Build, chạy container và so sánh kích thước image (Single-stage vs Multi-stage)

- **Phân tích Multi-stage build (`02-docker/production/Dockerfile`):**
  - **Stage 1 (`builder`, `FROM python:3.11-slim AS builder`):** cài build tools (`gcc`, `libpq-dev`) và chạy `pip install --no-cache-dir --user -r requirements.txt` vào `/root/.local`.
  - **Stage 2 (`runtime`, `FROM python:3.11-slim AS runtime`):** tạo non-root user `appuser`, chỉ copy thư mục `/root/.local` đã cài đặt từ `builder` sang `/home/appuser/.local` cùng source code; thêm `HEALTHCHECK` và chạy bằng `USER appuser`.
  - **Tại sao image nhỏ hơn?** Vì stage `runtime` dùng base `python:3.11-slim` (nhẹ hơn nhiều so với `python:3.11` full) và hoàn toàn bỏ lại toàn bộ compiler (`gcc`), header (`libpq-dev`), cache apt/pip ở stage `builder`, giúp giảm dung lượng mạnh (thường giảm 70–80%) và giảm bề mặt tấn công bảo mật.

- **Số đo thực tế bằng `docker images` trên máy:**
  ```text
  REPOSITORY   TAG        SIZE
  my-agent     develop    1.67GB   (1,667,775,743 bytes ≈ 1667.8 MB)
  my-agent     advanced   240MB    (239,815,284 bytes ≈ 239.8 MB)
  ```
  - `my-agent:develop`: **1667.8 MB** (`1.67 GB`)
  - `my-agent:advanced`: **239.8 MB** (`240 MB`)
  - **Chênh lệch:** giảm **`85.6%`** (`(1667.8 - 239.8) / 1667.8 = 85.62%`).
  - **Kết quả gọi container (`POST http://127.0.0.1:8000/ask?question=What%20is%20Docker`):**
    ```http
    HTTP/1.1 200 OK
    server: uvicorn
    content-type: application/json

    {"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}
    ```

### Exercise 2.4: Docker Compose stack (`02-docker/production/docker-compose.yml`)

- **Kiến trúc và luồng giao tiếp giữa các service (mạng bridge `internal`):**

```text
                    ┌──────────────────────────────┐
Client ──:80/:443──▶│  nginx (nginx:alpine)        │  Reverse proxy, rate limit (10r/s),
                    │  expose port 80, 443         │  security headers
                    └──────────────┬───────────────┘
                                   │ http://agent:8000 (internal network)
                                   ▼
                    ┌──────────────────────────────┐
                    │  agent (python:3.11-slim)    │  FastAPI + uvicorn (2 workers)
                    │  chỉ mở nội bộ port 8000     │  depends_on: redis, qdrant (healthy)
                    └──────┬───────────────┬───────┘
                           │               │
      redis://redis:6379/0 │               │ http://qdrant:6333
                           ▼               ▼
              ┌──────────────────┐   ┌────────────────────┐
              │ redis:7-alpine   │   │ qdrant:v1.9.0      │
              │ vol: redis_data  │   │ vol: qdrant_data   │
              └──────────────────┘   └────────────────────┘
```

- **Các service được start:** `agent`, `redis`, `qdrant`, `nginx`. Tất cả giao tiếp qua tên service DNS trong mạng bridge `internal` (`agent` không expose port ra host, mọi request đi qua `nginx`). `agent` chỉ khởi động sau khi `redis` và `qdrant` đạt trạng thái `service_healthy`.
- **Kết quả test qua Nginx (`docker compose -p k5-day14-docker up -d --build`):**
  ```http
  # GET http://localhost/health
  HTTP/1.1 200 OK
  Server: nginx
  Content-Type: application/json
  X-Frame-Options: DENY
  X-Content-Type-Options: nosniff
  X-XSS-Protection: 1; mode=block

  {"status":"ok","uptime_seconds":8.9,"version":"2.0.0","timestamp":"2026-11-26T11:40:42.117226"}

  # POST http://localhost/ask  {"question": "Explain microservices"}
  HTTP/1.1 200 OK
  Server: nginx
  Content-Type: application/json

  {"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
  ```

---

## Part 3: Cloud Deployment (CP6)

### Exercise 3.1 / 3.2: Deploy Agent Part 6 (`06-lab-complete/`) lên Cloud

- **Nền tảng chính:** Render (Web Service `k5-day14-production-agent` + Render Key Value Redis `k5-day14-agent-redis`, region Singapore)
- **Public URL:** https://k5-day14-production-agent-ff73.onrender.com
- **Screenshots:** xem `screenshots/dashboard.png`, `screenshots/running.png`, `screenshots/test.png` và chi tiết trong [DEPLOYMENT.md](DEPLOYMENT.md).

### So sánh `railway.toml` và `render.yaml`

| Tiêu chí | `railway.toml` | `render.yaml` (Render Blueprint) | Lý do khác nhau |
|---|---|---|---|
| **Định dạng & phạm vi** | TOML, mô tả cấu hình cho **1 service** duy nhất (`[build]`, `[deploy]`). | YAML, là **Infrastructure as Code (IaC)** khai báo được **nhiều resource cùng lúc** (`services:` gồm cả web service và Redis/Key-Value store). | Railway quản lý các add-on (như Redis) trên canvas/CLI của project, còn Render Blueprint thiết kế để đồng bộ toàn bộ hạ tầng từ Git. |
| **Build & Runtime** | `[build] builder = "DOCKERFILE"` (hoặc `NIXPACKS`), Railway tự đọc `Dockerfile`. | `runtime: docker` (hoặc `python` với `buildCommand`/`startCommand`), chỉ định rõ `region` và `plan` (`free`, `starter`...). | Render yêu cầu khai báo tường minh gói tài nguyên và region ngay trong spec. |
| **Health check & Restart** | `healthcheckPath = "/health"`, `healthcheckTimeout = 30`, `restartPolicyType = "ON_FAILURE"`, `restartPolicyMaxRetries = 3`. | `healthCheckPath: /health`, `autoDeploy: true`. | Railway cho tinh chỉnh chính sách retry khi crash ngay trong file cấu hình. |
| **Quản lý Secret / Env Vars** | Không khai báo trong `railway.toml`; đặt qua `railway variables set` hoặc Railway Dashboard. | Khai báo trong mục `envVars:` với `generateValue: true` (Render tự sinh secret) hoặc `sync: false` (nhập tay trên dashboard), và nối `REDIS_URL` trực tiếp bằng `fromService`. | Render cho phép nối biến môi trường giữa web service và Redis hoàn toàn tự động trong Blueprint mà không lộ secret vào Git. |

### Exercise 3.3: Mô tả CI/CD Pipeline GCP Cloud Run (`03-cloud-deployment/production-cloud-run/`)

Pipeline định nghĩa trong `cloudbuild.yaml` (kết hợp `service.yaml` làm IaC cho Cloud Run) tự động kích hoạt khi push lên nhánh `main` và đi qua 4 bước tuần tự (`waitFor`):
1. **Test (`test`):** Dùng container `python:3.11-slim` cài dependencies và chạy `pytest tests/`; nếu có test fail thì dừng toàn bộ pipeline, không build/deploy.
2. **Build (`build`):** Dùng `gcr.io/cloud-builders/docker` build Docker image gắn 2 tag (`$COMMIT_SHA` để truy vết chính xác phiên bản và `latest`), tận dụng `--cache-from` để tăng tốc build.
3. **Push (`push`):** Đẩy toàn bộ tag của image vừa build lên Container Registry (`gcr.io/$PROJECT_ID/ai-agent`).
4. **Deploy (`deploy`):** Gọi `gcloud run deploy` triển khai image `$COMMIT_SHA` lên Cloud Run tại region `asia-southeast1` với cấu hình production (`min-instances=1` tránh cold start, `max-instances=10`, 512Mi RAM / 1 vCPU, timeout 60s), inject biến môi trường và kéo secret an toàn từ **Secret Manager** (`--set-secrets`). File `service.yaml` bổ sung định nghĩa khai báo (Knative) bao gồm `containerConcurrency: 80`, `livenessProbe` (`/health`) và `startupProbe` (`/ready`).

---

## Part 4: API Security (CP3)

### Exercise 4.1: API Key Authentication (`04-api-gateway/develop/app.py`)

- **API key được check ở đâu?** Trong dependency `verify_api_key` (dòng 39–54) đọc header `X-API-Key` qua `APIKeyHeader(name="X-API-Key", auto_error=False)` và gắn vào endpoint `/ask` bằng `Depends(verify_api_key)` (dòng 70). Endpoint `/health` và `/` được giữ public.
- **Điều gì xảy ra nếu thiếu hoặc sai key?** Thiếu key → `HTTP 401 Unauthorized`; sai key → `HTTP 403 Forbidden` (ở Part 6 chuẩn hóa cả thiếu và sai key về `401`).
- **Làm sao rotate key an toàn?** Lưu danh sách key hợp lệ (vd `AGENT_API_KEYS=old_key,new_key` trong env/Secret Manager), phát hành `new_key` cho client chuyển đổi trong thời gian chuyển tiếp (grace period), sau đó gỡ `old_key` khỏi biến môi trường và reload/restart service mà không downtime.

**Output thực tế Exercise 4.1 (`AGENT_API_KEY=secret-key-123`):**

```http
# Không có header X-API-Key → 401
HTTP/1.1 401 Unauthorized
content-type: application/json

{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

# Có header X-API-Key: secret-key-123 → 200
HTTP/1.1 200 OK
content-type: application/json

{"question":"Hello","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
```

### Exercise 4.2 & 4.3: JWT Authentication & Rate Limiting (`04-api-gateway/production/`)

- **JWT flow (`auth.py`):** Client gửi `username`/`password` tới `POST /auth/token` → server xác thực và ký JWT bằng `HS256` chứa payload `sub`, `role`, `iat`, `exp` (hết hạn sau 60 phút) → client gửi `Authorization: Bearer <token>` ở các request `/ask` → `verify_token` giải mã và kiểm tra chữ ký + hạn dùng stateless (không cần tra DB).
- **Rate Limiter (`rate_limiter.py`):**
  - **Thuật toán:** **Sliding Window** (dùng `deque` lưu timestamp của từng user, loại bỏ timestamp quá `now - 60s` rồi so sánh `len(window) >= max_requests`).
  - **Limit:** `10 requests/minute` cho role `user` (`student`), `100 requests/minute` cho role `admin` (`teacher`).
  - **Bypass / nâng giới hạn cho admin:** Trong `app.py` dòng 141 chọn limiter theo `role` lấy từ JWT (`limiter = rate_limiter_admin if role == "admin" else rate_limiter_user`), hoặc có thể bỏ qua bước gọi `limiter.check()` nếu `role == "admin"`.

**Output thực tế Exercise 4.2 & 4.3 (tài khoản `student` / `demo123`, token đã che):**

```http
# 1. Gọi /ask không có token → 401
HTTP/1.1 401 Unauthorized
content-type: application/json
x-content-type-options: nosniff
x-frame-options: DENY

{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

# 2. Lấy JWT từ POST /auth/token → 200
HTTP/1.1 200 OK
content-type: application/json
x-content-type-options: nosniff
x-frame-options: DENY

{"access_token":"<JWT_TOKEN_REDACTED>","token_type":"bearer","expires_in_minutes":60,"hint":"Include in header: Authorization: Bearer eyJhbGciOiJIUzI1NiIs..."}

# 3. Vòng lặp gọi POST /ask với Bearer token (Call #1 .. #10 → 200 OK)
[Call #1]
HTTP/1.1 200 OK
content-type: application/json
x-content-type-options: nosniff
x-frame-options: DENY

{"question":"Test 1","answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic.","usage":{"requests_remaining":9,"budget_remaining_usd":2.1e-05}}
...
[Call #10]
HTTP/1.1 200 OK
content-type: application/json
x-content-type-options: nosniff
x-frame-options: DENY

{"question":"Test 10","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận.","usage":{"requests_remaining":0,"budget_remaining_usd":0.000184}}

# 4. Call #11 vượt ngưỡng 10 req/phút → 429 Too Many Requests
[Call #11]
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
retry-after: 55
content-type: application/json
x-content-type-options: nosniff
x-frame-options: DENY

{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":55}}
```

### Exercise 4.4: Cost Guard & So sánh với Rate Limiting

- **Cách thiết kế Cost Guard với Redis:**
  - Dùng key theo chu kỳ ngày/tháng trong Redis (`cost:daily:<YYYY-MM-DD>` và `cost:monthly:<YYYY-MM>`, hoặc theo từng user `budget:{user_id}:{YYYY-MM}`).
  - **Trước khi gọi LLM (`check_budget`):** đọc tổng chi phí hiện tại từ Redis (`GET`), nếu `spent >= budget` thì chặn ngay bằng `HTTP 402 Payment Required` để không phát sinh thêm chi phí gọi LLM.
  - **Sau khi gọi LLM (`record_cost`):** tính chi phí dựa trên số token thực tế (`input_tokens / 1000 * PRICE_INPUT + output_tokens / 1000 * PRICE_OUTPUT`), cộng dồn atomic bằng `INCRBYFLOAT` và đặt `EXPIRE` (2 ngày cho daily / 32 ngày cho monthly) để tự động reset kỳ mới.

```python
# Logic triển khai thực tế trong 06-lab-complete/app/cost_guard.py
def check_budget() -> None:
    daily_spent = float(r.get(_daily_key()) or 0.0)
    monthly_spent = float(r.get(_monthly_key()) or 0.0)
    if daily_spent >= settings.daily_budget_usd:
        raise HTTPException(status_code=402, detail="Daily LLM budget exceeded.")
    if monthly_spent >= settings.monthly_budget_usd:
        raise HTTPException(status_code=402, detail="Monthly LLM budget exceeded.")

def record_cost(input_tokens: int, output_tokens: int) -> float:
    cost = (input_tokens / 1000.0) * PRICE_INPUT_PER_1K + (output_tokens / 1000.0) * PRICE_OUTPUT_PER_1K
    pipe = r.pipeline()
    pipe.incrbyfloat(_daily_key(), cost)
    pipe.expire(_daily_key(), 2 * 86400)
    pipe.incrbyfloat(_monthly_key(), cost)
    pipe.expire(_monthly_key(), 32 * 86400)
    pipe.execute()
    return cost
```

- **Tại sao cần CẢ Rate Limit và Cost Guard?**
  - **Rate Limit bảo vệ tốc độ và hạ tầng** (chống spam/DDoS, tránh cạn kiệt kết nối hoặc vượt RPM của LLM provider).
  - **Cost Guard bảo vệ ngân sách (tiền)**. Một kẻ tấn công hoặc lỗi vòng lặp có thể gửi chậm đúng ngưỡng rate limit (vd 10 req/phút liên tục 24/7 với prompt rất dài và output lớn) — không vi phạm rate limit nhưng vẫn đốt hàng trăm USD tiền LLM. Do đó production bắt buộc cần cả hai lớp bảo vệ.

---

## Part 5: Scaling & Reliability (CP4)

### Exercise 5.1 & 5.2: Health Checks & Graceful Shutdown (`05-scaling-reliability/develop/app.py`)

- **Sự khác biệt giữa Liveness (`/health`) và Readiness (`/ready`):**
  - **`GET /health` (Liveness probe):** trả lời *"process có còn sống không?"*. Luôn trả `200` khi event loop/process còn phản hồi (kể cả khi Redis/DB tạm mất kết nối). Nếu fail, orchestrator (Docker/Kubernetes/Railway) sẽ **restart container**.
  - **`GET /ready` (Readiness probe):** trả lời *"instance có sẵn sàng phục vụ traffic ngay lúc này không?"*. Kiểm tra các phụ thuộc thiết yếu (như `redis.ping()`, trạng thái khởi tạo model, cờ `_is_ready`). Khi chưa sẵn sàng hoặc mất Redis, trả `503 Service Unavailable` để load balancer **tạm ngừng route traffic** sang instance này mà **không restart** oan (tránh crash-loop khi Redis gặp sự cố).
- **Graceful Shutdown (`SIGTERM`):** Khi orchestrator muốn dừng container (deploy mới hoặc scale down), nó gửi `SIGTERM` trước khi gửi `SIGKILL` (mặc định chờ 10s). Ứng dụng bắt `SIGTERM` (thông qua `uvicorn` + `lifespan` của FastAPI): (1) chuyển readiness sang `False` / ngừng nhận kết nối mới, (2) chờ các request in-flight hoàn thành, (3) đóng kết nối Redis/DB, (4) thoát sạch với `exit code 0`. Nếu tự viết signal handler đè lên `uvicorn` mà không gọi lại handler cũ thì process sẽ không tắt và bị `SIGKILL` (exit code 137).

**Output thực tế kiểm tra `05-scaling-reliability/develop/app.py`:**

```http
# GET /health
HTTP/1.1 200 OK
content-type: application/json

{"status":"ok","uptime_seconds":1.6,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T11:16:50.585269+00:00","checks":{"memory":{"status":"ok","used_percent":81.6}}}

# GET /ready
HTTP/1.1 200 OK
content-type: application/json

{"ready":true,"in_flight_requests":1}
```

### Exercise 5.3, 5.4 & 5.5: Stateless Design, Load Balancing (Nginx) & `test_stateless.py`

- **Tại sao state trong RAM hỏng khi chạy nhiều instance?**
  Khi scale lên 3 instance sau Nginx load balancer (round-robin), request 1 của user vào `agent-1` và lưu conversation history vào RAM của `agent-1`. Request 2 đi vào `agent-2` — tiến trình này có vùng nhớ hoàn toàn độc lập nên không thấy lịch sử trò chuyện, làm mất ngữ cảnh (và với rate limit trong RAM, user sẽ vượt gấp 3 lần giới hạn thực tế).
- **Giải pháp Stateless (`05-scaling-reliability/production/app.py`):** Tách toàn bộ state (session, history, rate limit counter, cost) ra **Redis** dùng chung (`session:{session_id}` với TTL). Mọi instance trở nên giống hệt nhau, dễ scale ngang và chịu lỗi khi một instance bị tắt.
- **Kết quả chạy stack 3 instance và `python test_stateless.py` (`docker compose -p k5-day14-scaling up -d --build --scale agent=3`):**
  ```text
  ============================================================
  Stateless Scaling Demo
  ============================================================

  Session ID: 1792e521-a47e-4fe3-8e9c-564a67d25190

  Request 1: [instance-8e110b]
    Q: What is Docker?
    A: Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!...

  Request 2: [instance-b4804c]
    Q: Why do we need containers?
    A: Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ O...

  Request 3: [instance-1fc5b6]
    Q: What is Kubernetes?
    A: Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ O...

  Request 4: [instance-8e110b]
    Q: How does load balancing work?
    A: Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận....

  Request 5: [instance-b4804c]
    Q: What is Redis used for?
    A: Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé....

  ------------------------------------------------------------
  Total requests: 5
  Instances used: {'instance-8e110b', 'instance-b4804c', 'instance-1fc5b6'}
  ✅ All requests served despite different instances!

  --- Conversation History ---
  Total messages: 10
  ✅ Session history preserved across all instances via Redis!
  ```
  **Giải thích kết quả:** 5 request cùng `session_id` được Nginx điều phối lần lượt qua cả 3 instance (`instance-8e110b`, `instance-b4804c`, `instance-1fc5b6`), nhưng khi đọc lại `/chat/{session_id}/history` vẫn còn nguyên đủ 10 message (5 câu hỏi + 5 câu trả lời) vì toàn bộ lịch sử được lưu tập trung trong Redis (`session:<id>`), chứng minh thiết kế stateless hoạt động chính xác khi scale ngang.

---

## Part 6: Final Project — Kết quả `check_production_ready.py` (CP5)

Chạy đầy đủ `python check_production_ready.py` trong môi trường POSIX Linux + Docker (`Docker 29.9.3`, image cuối `238 MB < 500 MB`, `docker stop` exit code `0` trong `1.0s`, `SIGTERM` in-flight request trả `200` và thoát `exit code 0`):

```text
================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

---

## AI Log (Khai báo sử dụng AI theo `RULES.md`)

1. **Part 6 (`06-lab-complete/`):**
   - **Hỏi gì:** Nhờ AI (Antigravity / Gemini) rà soát các tiêu chí trong `check_production_ready.py` và hỗ trợ triển khai các file khung TODO (`app/config.py`, `app/redis_client.py`, `app/auth.py`, `app/rate_limiter.py`, `app/cost_guard.py`, `app/main.py`, `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.env.example`, `railway.toml`, `render.yaml`).
   - **Nhận gì:** Mã nguồn hoàn chỉnh tuân thủ 12-Factor, sliding window rate limit bằng Redis sorted set, cost guard dùng `INCRBYFLOAT` + TTL, JSON log formatter, multi-stage Dockerfile chạy non-root user với `exec uvicorn` làm PID 1.
   - **Tự kiểm tra & sửa:** Đã chạy đầy đủ `python check_production_ready.py` trong môi trường POSIX + Docker đạt **`PASS 12/12` (43/43 checks)** (image `238 MB < 500 MB`, `SIGTERM` exit code `0`, `docker stop` `1.0s`).

2. **Part 1–5 (`MISSION_ANSWERS.md`) và Part 7 (`BENCHMARK_REPORT.md`):**
   - **Hỏi gì:** Nhờ AI hỗ trợ chạy thực nghiệm local và Docker (CP1, CP2, CP3, CP4, CP7, CP8), bổ sung metric `agent_question_length_chars` (Exercise 7.1), cập nhật `KNOWLEDGE_BASE` cho 2 câu sai (`security-02`, `scaling-03`), viết workflow CI `.github/workflows/eval.yml`, và tổng hợp báo cáo.
   - **Nhận gì:** Các báo cáo JSON thực tế trong `reports/`, CSV Locust trong `benchmark-results/`, 4 ảnh chụp Grafana/Jaeger/Prometheus trong `screenshots/` và phân tích đối chiếu khớp từng số liệu.
   - **Tự kiểm tra & sửa:** Đã đối chiếu trực tiếp toàn bộ con số trong `BENCHMARK_REPORT.md` với các file `reports/*.json` và `benchmark-results/*.csv`, dọn sạch toàn bộ stack Docker sau khi chạy, đảm bảo không commit `.env` hay secret.
