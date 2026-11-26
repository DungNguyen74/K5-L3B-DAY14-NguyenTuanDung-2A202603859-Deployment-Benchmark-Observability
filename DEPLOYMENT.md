# Deployment Information

## Public URL
`[TODO: điền URL public sau khi deploy thư mục 06-lab-complete/ lên Railway hoặc Render, ví dụ https://your-agent.up.railway.app]`

## Platform
Railway / Render (dùng `06-lab-complete/railway.toml` hoặc `06-lab-complete/render.yaml` với `Dockerfile` multi-stage)

## Test Commands

Đặt biến môi trường trước khi chạy (không ghi key thật vào tài liệu):

```bash
export BASE="https://your-agent-public-url"
export AGENT_API_KEY="your-secret-key-set-on-platform"
```

### 4 Lệnh tự kiểm CP6 (chỉ in mã HTTP, không lộ API key)

```bash
# 1. Liveness check (Expected: 200)
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"

# 2. Readiness check — kiểm tra kết nối Redis trên cloud (Expected: 200)
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"

# 3. Authentication required — gọi /ask không có key (Expected: 401)
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" \
  -H 'Content-Type: application/json' \
  -d '{"question":"Hello"}'

# 4. Authenticated request — gọi /ask có X-API-Key (Expected: 200)
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" \
  -H 'Content-Type: application/json' \
  -H "X-API-Key: $AGENT_API_KEY" \
  -d '{"question":"Hello"}'
```

### Kiểm tra bằng script chấm

```bash
cd 06-lab-complete
python check_production_ready.py --public-url "$BASE"
```

## Environment Variables Set (đặt trên dashboard nền tảng, không commit giá trị thật)
- `PORT` (nền tảng tự cấp; mặc định `8000`)
- `ENVIRONMENT` (`production`)
- `AGENT_API_KEY` (secret đặt trên dashboard / `generateValue: true`)
- `REDIS_URL` (kết nối tới Redis service tạo trên cùng nền tảng)
- `RATE_LIMIT_PER_MINUTE` (`10`)
- `DAILY_BUDGET_USD` (`1.0`)
- `MONTHLY_BUDGET_USD` (`10.0`)

## Architecture

```text
Client (HTTPS)
   │  X-API-Key: <AGENT_API_KEY>
   ▼
Cloud Platform Load Balancer (Railway / Render)
   │  Liveness: GET /health  |  Readiness: GET /ready
   ▼
Production AI Agent Container (python:3.11-slim, non-root appuser)
   │  uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2
   │  Auth (401) → Rate Limiter (429) → Cost Guard (402) → Mock LLM + History
   ▼
Managed Redis (REDIS_URL)
   ├── ratelimit:<api_key>        (Sorted Set, 60s sliding window)
   ├── cost:daily:<YYYY-MM-DD>    (Daily spend counter + TTL)
   ├── cost:monthly:<YYYY-MM>     (Monthly spend counter + TTL)
   └── history:<user_id>          (Stateless conversation history + TTL)
```

## API Reference

| Method & Path | Auth | Mô tả | Mã HTTP |
|---|---|---|---|
| `GET /health` | Public | Liveness probe — luôn trả `200` khi process còn chạy (không phụ thuộc Redis) | `200` |
| `GET /ready` | Public | Readiness probe — kiểm tra `redis.ping()` | `200`, `503` |
| `POST /ask` | `X-API-Key` | Gửi câu hỏi `{"question": "...", "user_id": "..."}` (tùy chọn `user_id` để lưu lịch sử trong Redis) | `200`, `401`, `402`, `422`, `429` |
| `GET /history/{user_id}` | `X-API-Key` | Truy xuất lịch sử hội thoại stateless lưu trong Redis | `200`, `401` |

## Screenshots
- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)
