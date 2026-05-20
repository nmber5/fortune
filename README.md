# Tushare

#### 介绍
使用tushare的数据源来做一些股票数据抓取和分析(akshare挂了). 现在看账号权限是个问题...

#### 使用说明
##### 按股票来获取数据
1. [获取股票代码](crawler/get_all_codes.py)
2. [更新股票交易信息(daily)](crawler/update_stockings_by_code.py)
3. [分析交易数据](analysis/analysis_by_k_line.py)

##### 配置
默认会读取当前日期作为目标日期，也可以用环境变量覆盖爬取范围和缓存目录：

```bash
export TUSHARE_TOKEN=你的token
export FORTUNE_TRADE_DATE=20251201
export FORTUNE_CACHE_DIR=.cache
export FORTUNE_LOOKBACK_YEARS=2
export FORTUNE_DAILY_ADJ=qfq
export FORTUNE_STRICT_DAILY_GAP_CHECK=0
```

日线数据会长期保存到 SQLite 数据库 `.cache/stock_daily.sqlite` 的 `stock_daily` 表，主键是 `(ts_code, trade_date)`。脚本支持断点续跑：会读取每只股票在数据库中的最新 `trade_date` 和检查状态，判断是否需要更新；失败记录会写入 `.cache/crawler_errors/daily_{实际交易日}.csv`，包含接口参数、异常类型、异常内容和 traceback 尾部。同一天重跑无错误时，会用空表头覆盖旧错误文件，避免历史失败记录误导检查。

本项目本地使用 conda 的 `tushare` 环境运行：

```bash
conda run -n tushare python crawler/get_all_codes.py
conda run -n tushare python crawler/update_stockings_by_code.py
```

`FORTUNE_DAILY_ADJ` 默认为 `qfq`，通过 Tushare 的 `pro_bar` 做前复权；如需不复权可设置为 `none`。

爬虫会先尝试通过 `trade_cal` 判断 `FORTUNE_TRADE_DATE` 是否为交易日；如果当前 token 没有 `trade_cal` 权限，会改用 `daily(trade_date=...)` 从目标日期向前探测最近一个有日线数据的日期。如果目标日期还没有日线数据，会自动对齐到最近一个可用交易日。

`FORTUNE_DAILY_ADJ` 为 `qfq` 或 `hfq` 时，脚本会对需要更新的股票重拉 `FORTUNE_LOOKBACK_YEARS` 窗口内的完整数据并覆盖该股票在数据库中的数据，避免增量追加造成复权口径不一致。`FORTUNE_DAILY_ADJ=none` 时才会只补缺失交易日。

每次更新前会检查已入库数据的基本完整性：日期格式、空值、价格区间、成交量/成交额、明显缺失的起始历史，以及上次检查后的行数变化。如果发现异常，会自动重拉该股票窗口内数据并覆盖修复。`stock_daily_sync_status` 会记录每只股票已经检查到哪个交易日，停牌等没有新日线的股票不会在同一天反复重拉。

默认不会严格要求每只股票覆盖所有市场交易日，因为停牌会天然缺少日线。需要排查数据库是否被手工删过中间日期时，可以临时设置 `FORTUNE_STRICT_DAILY_GAP_CHECK=1`，脚本会按已知交易日检查内部缺口并触发修复。

Tushare 官方对未复权日线推荐按 `trade_date` 拉取全市场数据，例如 `pro.daily(trade_date='20200325')`，这种方式比逐个 `ts_code` 循环更省请求次数。当前项目默认需要 `qfq` 前复权，因此仍使用 `pro_bar` 按股票增量补齐；如果后续接受未复权数据，可以单独增加一个按交易日批量拉取并写入 SQLite 的模式。
