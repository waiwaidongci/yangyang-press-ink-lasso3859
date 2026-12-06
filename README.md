# 胶印油墨调配字段选择

澄桥包装印厂两人油墨调配间的纯后端工作流。印前对色时记录黏度、环境湿度、油墨温度、机速和辅助量。老表每列都留，替代测点与真实调配量混在一起，单次拟合又容易被某个试墨子批改写。向调墨表发布跨子批反复入选的字段、边界列和留出密度误差。

## 本机启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18275/healthz
curl --fail http://127.0.0.1:18275/api/workflow
```

直接访问 API 使用端口 19275，通过网关使用 18275，PostgreSQL 映射至 17775。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `offset-ink-drawdown-s16.csv` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-press-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/ink-drawdown-trials` 定位 `offset-ink-drawdown-s16.csv`。自有批次通过 `POST /api/ink-drawdown-trials` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 Lasso 稳定性选择 指标 `holdout_density_mae`。门槛为 ≤ 0.2，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18275/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-press-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 色样借出台

调墨台的一盘色样里，每个配方各占一片，物理标签掉落后无法直接认片。借出台用已审运行的校正模型给出各配方密度估计，再把每片实测密度与该盘配方一一配对，使整盘绝对偏差之和最小（`scipy` 匈牙利算法）。只有最优配法在所有同样最优的分配里都固定为同一配方的片才可借出；其余记为 `ambiguous`，不许借。

借出台以 `POST /api/trays` 开盘点，`run_id` 必须指向已审通过的运行。配方只需给出测量字段，密度由已审模型 `scored_density` 估计并随盘保存。每片只需给出 `code` 与 `density`（该片实测密度）。`GET /api/trays/{id}` 返回当前状态、配对结果、`forced`/`ambiguous` 片与柜内清单。

| 动作 | 路径 | 说明 |
|---|---|---|
| 借出 | `POST /api/trays/{id}/lend` | 仅借 `forced` 且未被占用的片，需 `Idempotency-Key` 回执 |
| 还片 | `POST /api/trays/{id}/return` | 实物归柜；同一回执重试不重复入柜，已再次借出的片不计入柜 |
| 补签 | `POST /api/trays/{id}/label` | 晚到原签认定某片配方，固定该对并重配其余片，返回换发计划 |
| 换发 | `POST /api/trays/{id}/reissue` | 归柜片按新配方换发；互换的两片须都先归柜，未换配方的照借 |

借出、还片、补签、换发都以 `Idempotency-Key` 请求头作为回执：相同回执与相同请求重放返回原结果，不同请求复用同一回执返回 `409`。补签会对比每张已借片与当前配对，形成需要先归柜再互换的 `swaps` 组；未受影响的 `unchanged` 片保持原借出。`reissue` 在目标配方仍被其他未归柜片占用时拒绝，确保互换的两片都归柜后才换发。

## 业务发布接口

审批通过后，`GET /api/runs/{id}/release/ink-feature-roster` 发布胶印油墨调配字段选择的交接结果，主字段为 `selection_share`。
参数 `mode=all|routine|review` 用于筛选，`limit` 和 `offset` 用于分页。可通过 `fields=id,selection_share` 选择交付字段。
按 `selection_status` 返回分组数量和复核数，可把 `group_totals` 中的键传给 `group` 取得组内分页。
响应包含原始观测批次 SHA-256，便于下游追踪。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `viscosity_s` | 10–150 |
| `humidity_pct` | 0–100 |
| `ink_temp_c` | 5–65 |
| `press_speed` | 0–20000 |
| `return_flow_ml` | 0–2000 |
| `mix_minutes` | 0–90 |
| `density` | 0–5 |

调优字段为 `alpha`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发可在宿主机运行 Python 3.11。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
