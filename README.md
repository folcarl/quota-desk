# Quota Desk

**50 simultaneous clients. Five interview places. Five bookings.** A small FastAPI + PostgreSQL 16 demo of contention, retry and cancellation. See the [HTTP tests](tests/test_quota.py), [transaction code](service/ledger.py) and [OpenAPI contract](docs/openapi.json).

![50 人预约，5 个成功，名额用完](docs/booked.jpg)

## 试跑

在项目根目录使用 Docker Compose v2。第一行运行全部测试，第二行启动预约工作台和 API。

```sh
docker compose --profile test run --rm --build checks
docker compose up --build -d api
```

打开 [面试工作台](http://127.0.0.1:8091/)，提交 50 人预约。点页面选中的成功记录取消预约，余额应从 0 变为 1。点「确认补位」，余额回到 0。右上切换模拟账号，水印中的姓名和工号应跟着变化，日期按北京时间显示。界面批量发请求，严格的 50 客户端同步起跑由 Python 测试执行。

[切换账号和补位后截图](docs/refill.jpg)中，C01 取消，C03 补位，6 条创建事件减去 1 条取消事件，恰好有 5 个有效预约。实际成功编号取决于请求顺序。

也可用 [Swagger UI](http://127.0.0.1:8091/docs)。先调用 `POST /api/v1/demo/fixtures`。返回一个测试站点、80 位候选人和仅对该站点有效的十分钟令牌。将令牌填入 Authorize，选取一位候选人，在 `POST /api/v1/bookings` 中提交站点 ID、候选人 ID 和新生成的请求 UUID。用同一请求重试，再看 `GET /api/v1/demo/ledger`。成功预约一次，名额只扣一次。用返回的预约 ID 调用取消接口，余额恢复。试跑结束后执行 `docker compose down`。

## 为什么只占五个位置

预约和取消都先锁住同一站点行。相同请求重试时先返回原记录，再检查名额，因而即使已经满额也能取回自己的预约。站点余额由条件更新扣减，预约写入和事件落库在同一事务内完成。取消只允许一次从 booked 改为 cancelled。两个不同站点不共用一把应用锁。

| 检查 | 预期与本地实测 |
|---|---|
| 100 行合成输入，末 20 行重复 | 80 个唯一令牌，两组各 40 人 |
| 50 名不同候选人争 5 个名额 | 5 个不同预约，45 次 HTTP 409 FULL，0 余量，5 条创建事件 |
| 12 个客户端重放同一请求 | 1 次新建，11 次重放。换人复用同一键返回 409 |
| 满额后同一预约取消 8 次，再由 10 人争 1 个名额 | 1 个释放事件，1 个补位，旧请求重试不会复活预约 |
| 越站请求、缺少令牌、无关字段 | 拒绝写入，错误体只含 code 与 message |
| 让 outbox 拒绝写入 | 名额扣减和预约均回滚 |
| OpenAPI 对照 | 运行时与仓库快照相同 |

界面用 React 18 和 Ant Design 5，使用 Node 24 在 `web` 运行 `npm ci --ignore-scripts` 和 `npm run build` 后由 FastAPI 提供静态文件。Compose 构建时已包含这些步骤。

本地用 CPython 3.12.13、PostgreSQL 16.16 和真实回环 HTTP 运行 7 项测试。测试通过客户端屏障同时放行请求，数据库连接池上限为 16。该检查验证并发下的结果，不测吞吐上限。

## 使用边界

每个实例仅用一个 API 进程。合成令牌、一个站点一个时段、临时数据库和本地令牌签发便于复跑。预约 API 记录 outbox，后续派送与第三方身份服务由集成方接入。只在本机运行，不填入真实个人资料。

若已有独立的本地 PostgreSQL 16 测试库，也可用 Python 3.12 安装 `requirements.txt`，在环境中设好 PGHOST、PGUSER、PGPORT、PGDATABASE、PGPASSWORD 及 `QUOTA_DEMO=1`，再执行 `python -m unittest discover -s tests -v`。PGHOST 使用 127.0.0.1。测试需要创建临时 schema 的权限，关闭时清除本轮 schema。
