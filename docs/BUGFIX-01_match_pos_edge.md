# BUGFIX-01 修复说明：「撮合成功漏写仓位边」

- 案签：撮合漏仓埋雷案
- 修复枪：basispad-bugfix-01
- 类目：其它垂类行业 · web3 区块链 量化交易
- 产品：永续纸面基差台（basispad）

本修叙事独自成篇，不复用邻修措辞，亦不借入其它修案符号。

## 一、缺陷现象与埋雷点

现象：撮合返回 filled、成交表（fills）有行，positions 却未更新，保证金仍按旧仓计算。

埋雷点：`backend/matcher_svc.py` 撮合成功分支以 `if False and pos:` / `elif False:`
跳过 positions upsert —— 成交正式落库，仓位边静默。缺陷侧假灯在
`backend/dashboard_svc.py`：`pos_synced = fills`，成交有行即刷建仓齐套假绿，
不核 positions。

## 二、正确性口径（择一封死）

**择甲路径：缺仓位边则整笔回滚，成交正式零增。**

- 成交与仓位双写同事务（`BEGIN IMMEDIATE` 临界区内一次 commit 同生同灭）；
- 仓位边写入后立即同票核对（qty 复核），缺边即 `ROLLBACK`，fills/tickets/
  positions/margin_states 跨表同滚，正式成交零增；
- 回滚必留 `match_rollback` 审计痕（回滚后另起事务落痕，不被回滚带走）。

**乙路径（影子成交草案、升正前正式仓位零改）不采用。** 禁止折中双清：
本修不存在「正式成交 + 影子仓位」之类的中间态，成交与仓位只有同票正式
或同票回滚两种结局。

## 三、争用位「撮合写仓互斥」（争用与取舍分写）

### 争用实现

- 临界区：`conn.isolation_level = None` + `BEGIN IMMEDIATE`，SQLite 写锁在
  事务起点即取，双会话并发撮合被真正序列化（旧实现资源锁行随事务提交才
  可见，并发下等同无锁，可双成）；
- 资源锁：`ticket:{id}`  advisory 锁保留，跨用户持锁时抢锁方得 409；
- 兜底：fills.code / positions(sleeve_id,instrument_id) 唯一约束冲突或库锁
  超时，一律整笔回滚并留 `match_rollback` 痕，返回 409。

### 败方留痕（不得伪造成功）

- 抢锁败北：只写 `match_contention` 审计痕（actor、ticket、resource），
  正式成交零增，返回 409；
- 写冲突回滚：只写 `match_rollback` 审计痕，正式成交零增，返回 409；
- 序列化后读到「委托不可撮合」属正常业务拒单，不计争用、不留争用痕。

### 取舍

- 选 `BEGIN IMMEDIATE` 而非应用层重试：纸面台单库单写者，序列化代价可
  忽略，换来「恰一成一败」的硬保证；
- advisory 锁仍按用户名持有（不细化到会话），同窗同户并发由唯一约束兜底
  回滚，不追求锁粒度细化；
- 争用痕只记败方事实，不回写任何「假装成功」的成交/仓位行。

## 四、复现夹具与三红先红证据

复现夹具起笔「撮合成功但仓位未变」，三份红测均由测试器〈漏仓修锚〉先红，
修链见红未齐则拒收。先红证据（修复前 `pytest tests/bug_match_*`）：

```
FAILED tests/bug_match_pos_red.py::test_match_writes_position_edge_same_ticket
FAILED tests/bug_match_pos_red.py::test_missing_position_edge_rolls_back_whole_fill
FAILED tests/bug_match_margin_fake.py::test_recon_flags_missing_position_edge
FAILED tests/bug_match_margin_fake.py::test_margin_page_not_fake_green
FAILED tests/bug_match_margin_fake.py::test_dashboard_summary_real_recon
FAILED tests/bug_match_race.py::test_lock_loser_leaves_only_contention_trace
FAILED tests/bug_match_race.py::test_duel_threads_exactly_one_official
7 failed
```

- 修链甲红独占 `tests/bug_match_pos_red.py`：①成交正式在而仓位正式未改；
  ②仓位边写不进（positions INSERT 故障夹具）则整笔回滚、正式成交零增。
- 修链乙红独占 `tests/bug_match_margin_fake.py`：直写无仓边成交 FIL-90001
  （簿3/标的1，+0.3），盯保证金页/总览不得报已建仓假绿，须报缺仓位边。
- 修链争用红独占 `tests/bug_match_race.py`：①持锁方在位，抢锁方 409、
  零增、只留 `match_contention` 痕；②双会话线程级抢同一委托，恰一成一败，
  成交与仓位同票齐套。

## 五、修链清单（三红见红之后方改）

- 撮合服务 `backend/matcher_svc.py`：恢复仓位边 upsert，成交与仓位双写同
  事务；`BEGIN IMMEDIATE` 互斥；缺边整笔回滚；争用/回滚留痕；回报带
  `position` 仓位边（同票可对）。
- 保证金服务 `backend/margin_svc.py`：`/api/margin/states` 逐簿带
  `pos_edge_status`/`pos_edge_divergence`，保证金页不再假绿。
- 审计服务 `backend/audit_svc.py`：`/api/audit` 增 `action`/`entity` 过滤，
  争用痕与回滚痕可查。
- 委托服务 `backend/tickets_svc.py`：委托详情带本（簿，标的）仓位边对账。
- 策略簿服务 `backend/sleeves_svc.py`：列表/详情带仓位边状态与对账明细。
- 缺陷侧假灯另挂服务 `backend/recon_svc.py`（新挂）：仓位对账服务，
  fills↔positions 实账核对，产出 synced / missing_position_edge /
  orphan_position；看板与页面只准引用本服务结论，禁止以成交行数冒充仓位边
  （`dashboard_svc.py` 的假绿行随之改为引用 recon 实账，非单点删行救红）。
- 成交回报页 `frontend/js/views/fills_view.js`：成交行带仓位边标签，新增
  「仓位对账（成交↔仓位边）」面板，列成交号与仓位差额。
- 策略纸面簿页 `frontend/js/views/sleeves_view.js`：列表带仓位边状态，
  可展开仓位明细与保证金。
- 锁压脚本挂 `scripts/duel_match_pos_pack.py`（见第七节）。

## 六、交班：成交号与仓位差额对照

回滚口径：缺仓位边则整笔回滚，成交正式零增；回滚后成交与仓位须同票可对。
夜班验收现场（修复后，实机撮合 TKT-0003 买 200 SOL-USDT-PERP @147.5）：

| 成交号 | 委托 | 簿/标的 | 成交量 | 仓位差额 | 仓位（前→后） | 对账结论 |
| --- | --- | --- | --- | --- | --- | --- |
| FIL-00003 | TKT-0003 | 簿2/标的3 | +200 @147.5 | +200 | 50→250，均价 145→147.0 | 同票齐套 |

- 保证金按新仓计：簿2 used_margin = 250 × 148.25 / 4 = 9265.625（不再是旧仓）。
- 簿2/标的3 另有种子建仓边 +50（无成交的遗留仓），对账列为
  `orphan_position`，与「缺仓位边」分列，不计漏仓。
- 回滚路径证据（甲红②）：positions 写入故障时撮合返回 409/500，fills 零增，
  委托仍 open，审计留 `match_rollback`。

## 七、收工验证

- `python -m pytest`：16 passed（含三份红测转绿、原 9 测不回归）。
- 锁压 `python scripts/duel_match_pos_pack.py`：20 轮双会话抢锁，
  `duel_fails=0 missing_position_edge=0`，RESULT: PASS。
- 账号登录保持：admin / trader / viewer 三账号登录均 200。
- 逐页打开五页（实机 200）：委托撮合页（/api/tickets）、总览页
  （/api/dashboard/summary，pos_edge_* 实账）、成交回报页（/api/matcher/fills
  + /api/recon/positions）、策略纸面簿页（/api/sleeves + 详情仓位）、
  保证金强平页（/api/margin/states + /api/margin/liquidations）。

## 八、修复完成定义核对

- 成交与仓位同票：撮合回报带仓位边，对账服务逐对可核。✔
- 缺仓位则成交回滚：甲路径同事务双写 + 缺边整笔回滚，成交正式零增。✔
- 争用败方不得写正式：败方只留 `match_contention`/`match_rollback` 痕。✔
