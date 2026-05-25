import datetime
import os
import sys
import pandas as pd
import time
import traceback
import tushare as ts
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Optional
from tqdm import tqdm

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from common.basic_info import (
    CURR_TIME,
    DAILY_ADJ,
    PRE_TIME,
    STOCKING_CODE_CSV_PATH,
    STOCKING_DAILY_DB_PATH,
    get_crawler_error_csv_path,
    get_ts_pro,
)
from common.daily_store import (
    connect_daily_db,
    find_daily_integrity_issues,
    get_daily_row_count,
    get_daily_sync_status,
    get_latest_trade_date,
    list_known_trade_dates,
    mark_daily_sync_checked,
    upsert_daily,
)

REQUEST_INTERVAL_SECONDS = float(os.getenv('FORTUNE_DAILY_REQUEST_INTERVAL_SECONDS', '0.35'))
FETCH_WORKERS = int(os.getenv('FORTUNE_DAILY_FETCH_WORKERS', '2'))
TRADE_DATE_LOOKBACK_DAYS = 30
ERROR_TRACEBACK_LINES = 8
ERROR_RECORD_COLUMNS = [
    'ts_code', 'action', 'start_date', 'end_date', 'latest_trade_date',
    'expected_start_date', 'daily_adj', 'request_interval_seconds',
    'rebuild', 'integrity_issues', 'error', 'error_type', 'error_repr',
    'error_args', 'error_cause', 'error_context', 'traceback_tail',
]
STRICT_MISSING_DATE_CHECK = (
    os.getenv('FORTUNE_STRICT_DAILY_GAP_CHECK', '0').strip().lower()
    in ('1', 'true', 'yes', 'y')
)
_THREAD_LOCAL = threading.local()
_REQUEST_LOCK = threading.Lock()
_NEXT_REQUEST_AT = 0.0


@dataclass
class FetchTask:
    code: str
    action: str
    fetch_start_date: str
    target_trade_date: str
    latest_trade_date: str
    expected_start_date: str
    integrity_issues: list
    rebuild_codes: Optional[list]
    needs_repair: bool


@dataclass
class FetchResult:
    task: FetchTask
    daily_df: Optional[pd.DataFrame] = None
    error: Optional[Exception] = None


def normalize_trade_date(value):
    if pd.isna(value):
        return ''
    date_text = str(value).strip()
    if date_text.endswith('.0'):
        date_text = date_text[:-2]
    date_text = date_text[:8]
    return date_text if len(date_text) == 8 and date_text.isdigit() else ''


def load_stocks(stocking_code_csv_path):
    codes_df = pd.read_csv(
        stocking_code_csv_path,
        dtype={'ts_code': str, 'list_date': str},
    )
    if 'ts_code' not in codes_df.columns:
        raise ValueError(f'{stocking_code_csv_path} missing ts_code column')
    if 'list_date' not in codes_df.columns:
        codes_df['list_date'] = ''

    stocks = []
    for _, row in codes_df.dropna(subset=['ts_code']).drop_duplicates('ts_code').iterrows():
        stocks.append({
            'ts_code': row['ts_code'],
            'list_date': normalize_trade_date(row.get('list_date', '')),
        })
    return stocks


def get_expected_start_date(list_date):
    return list_date if list_date and list_date > PRE_TIME else PRE_TIME


def is_checked_through(status, target_trade_date):
    return bool(status and status['checked_trade_date'] >= target_trade_date)


def get_daily_adj():
    return DAILY_ADJ.strip().lower() if DAILY_ADJ else ''


def should_rebuild_for_adj():
    return get_daily_adj() not in ('', 'none', 'no')


def get_trade_calendar(ts_pro, start_date, end_date):
    cal_df = ts_pro.trade_cal(
        exchange='SSE',
        start_date=start_date,
        end_date=end_date,
        fields='cal_date,is_open',
    )
    if cal_df is None or cal_df.empty:
        raise ValueError(f'empty trade calendar from {start_date} to {end_date}')
    cal_df['cal_date'] = cal_df['cal_date'].astype(str)
    return cal_df.sort_values('cal_date')


def get_recent_trade_date_by_daily(ts_pro):
    target_date = datetime.datetime.strptime(CURR_TIME, '%Y%m%d').date()
    for offset in range(TRADE_DATE_LOOKBACK_DAYS + 1):
        probe_date = (target_date - datetime.timedelta(days=offset)).strftime('%Y%m%d')
        daily_df = ts_pro.daily(trade_date=probe_date)
        if daily_df is not None and not daily_df.empty:
            if probe_date != CURR_TIME:
                print(f'{CURR_TIME} has no daily data, align to {probe_date}')
            return probe_date, None
        time.sleep(REQUEST_INTERVAL_SECONDS)
    raise ValueError(f'no daily data found in latest {TRADE_DATE_LOOKBACK_DAYS} days before {CURR_TIME}')


def get_target_trade_date(ts_pro):
    try:
        cal_df = get_trade_calendar(ts_pro, PRE_TIME, CURR_TIME)
    except Exception as err:
        print(f'trade_cal unavailable, fallback to daily probe: {err}')
        return get_recent_trade_date_by_daily(ts_pro)

    open_dates = cal_df.loc[cal_df['is_open'] == 1, 'cal_date'].tolist()
    if not open_dates:
        raise ValueError(f'no open trading day found from {PRE_TIME} to {CURR_TIME}')
    target_trade_date = open_dates[-1]
    if target_trade_date != CURR_TIME:
        print(f'{CURR_TIME} is not an open trading day, align to {target_trade_date}')
    return target_trade_date, open_dates


def get_next_start_date(latest_trade_date, open_dates):
    if not latest_trade_date:
        return PRE_TIME
    if open_dates is None:
        latest_date = datetime.datetime.strptime(latest_trade_date, '%Y%m%d').date()
        return (latest_date + datetime.timedelta(days=1)).strftime('%Y%m%d')
    for trade_date in open_dates:
        if trade_date > latest_trade_date:
            return trade_date
    return None


def fetch_daily_bar(ts_pro, code, start_date, end_date):
    adj = get_daily_adj()
    if adj in ('', 'none', 'no'):
        return ts_pro.daily(ts_code=code, start_date=start_date, end_date=end_date)

    return ts.pro_bar(
        ts_code=code,
        api=ts_pro,
        start_date=start_date,
        end_date=end_date,
        freq='D',
        asset='E',
        adj=adj,
    )


def get_thread_ts_pro():
    if not hasattr(_THREAD_LOCAL, 'ts_pro'):
        _THREAD_LOCAL.ts_pro = get_ts_pro()
    return _THREAD_LOCAL.ts_pro


def wait_for_request_slot():
    global _NEXT_REQUEST_AT

    with _REQUEST_LOCK:
        now = time.monotonic()
        wait_seconds = max(0.0, _NEXT_REQUEST_AT - now)
        _NEXT_REQUEST_AT = max(now, _NEXT_REQUEST_AT) + REQUEST_INTERVAL_SECONDS

    if wait_seconds:
        time.sleep(wait_seconds)


def fetch_task(task):
    try:
        wait_for_request_slot()
        daily_df = fetch_daily_bar(
            get_thread_ts_pro(),
            task.code,
            task.fetch_start_date,
            task.target_trade_date,
        )
        return FetchResult(task=task, daily_df=daily_df)
    except Exception as err:
        return FetchResult(task=task, error=err)


def format_exception_tail(err):
    lines = traceback.format_exception(type(err), err, err.__traceback__)
    tail = ''.join(lines).strip().splitlines()[-ERROR_TRACEBACK_LINES:]
    return ' | '.join(line.strip() for line in tail)


def build_error_record(
    err,
    code,
    action,
    fetch_start_date,
    target_trade_date,
    latest_trade_date,
    expected_start_date,
    integrity_issues,
    rebuild_codes,
):
    return {
        'ts_code': code,
        'action': action,
        'start_date': fetch_start_date,
        'end_date': target_trade_date,
        'latest_trade_date': latest_trade_date,
        'expected_start_date': expected_start_date,
        'daily_adj': get_daily_adj() or 'none',
        'request_interval_seconds': REQUEST_INTERVAL_SECONDS,
        'rebuild': bool(rebuild_codes),
        'integrity_issues': '; '.join(integrity_issues),
        'error': str(err),
        'error_type': type(err).__name__,
        'error_repr': repr(err),
        'error_args': repr(getattr(err, 'args', ())),
        'error_cause': repr(err.__cause__) if err.__cause__ else '',
        'error_context': repr(err.__context__) if err.__context__ else '',
        'traceback_tail': format_exception_tail(err),
    }


def save_errors(errors, crawler_error_csv_path):
    error_df = pd.DataFrame(errors, columns=ERROR_RECORD_COLUMNS)
    if not errors:
        if os.path.exists(crawler_error_csv_path):
            error_df.to_csv(crawler_error_csv_path, index=False)
            print(f'cleared crawler errors at {crawler_error_csv_path}')
        return
    os.makedirs(os.path.dirname(crawler_error_csv_path), exist_ok=True)
    error_df.to_csv(crawler_error_csv_path, index=False)
    print(f'saved {len(errors)} crawler errors to {crawler_error_csv_path}')


def main():
    ts_pro = get_ts_pro()
    target_trade_date, open_dates = get_target_trade_date(ts_pro)
    crawler_error_csv_path = get_crawler_error_csv_path(target_trade_date)
    stocks = load_stocks(STOCKING_CODE_CSV_PATH)
    conn = connect_daily_db(STOCKING_DAILY_DB_PATH)
    expected_trade_dates = open_dates
    if expected_trade_dates is None:
        expected_trade_dates = list_known_trade_dates(conn, PRE_TIME, target_trade_date)

    errors = []
    updated_count = 0
    repaired_count = 0
    skipped_count = 0
    fetch_tasks = []

    for stock in tqdm(stocks, desc='plan daily fetches'):
        code = stock['ts_code']
        expected_start_date = get_expected_start_date(stock.get('list_date', ''))
        if expected_start_date > target_trade_date:
            skipped_count += 1
            continue

        latest_trade_date = get_latest_trade_date(conn, code)
        sync_status = get_daily_sync_status(conn, code)
        integrity_issues = find_daily_integrity_issues(
            conn,
            code,
            expected_start_date,
            target_trade_date,
            expected_trade_dates=expected_trade_dates,
            check_missing_dates=STRICT_MISSING_DATE_CHECK,
        )
        if sync_status:
            row_count = get_daily_row_count(conn, code)
            if row_count != sync_status['row_count']:
                integrity_issues.append(
                    f'row count changed since last check '
                    f'({sync_status["row_count"]} -> {row_count})'
                )

        needs_repair = bool(integrity_issues)
        if needs_repair:
            start_date = expected_start_date
            fetch_start_date = expected_start_date
            rebuild_codes = [code]
        elif latest_trade_date and is_checked_through(sync_status, target_trade_date):
            skipped_count += 1
            continue
        else:
            start_date = get_next_start_date(latest_trade_date, open_dates)
            if latest_trade_date is None:
                start_date = expected_start_date
            fetch_start_date = (
                expected_start_date
                if should_rebuild_for_adj() or latest_trade_date is None
                else start_date
            )
            rebuild_codes = [code] if should_rebuild_for_adj() else None

        if start_date is None or start_date > target_trade_date:
            mark_daily_sync_checked(conn, code, target_trade_date)
            skipped_count += 1
            continue

        action = 'repair' if needs_repair else 'update'
        if needs_repair:
            print(f'repair {code}: {"; ".join(integrity_issues)}')
        fetch_tasks.append(FetchTask(
            code=code,
            action=action,
            fetch_start_date=fetch_start_date,
            target_trade_date=target_trade_date,
            latest_trade_date=latest_trade_date,
            expected_start_date=expected_start_date,
            integrity_issues=integrity_issues,
            rebuild_codes=rebuild_codes,
            needs_repair=needs_repair,
        ))

    worker_count = max(1, FETCH_WORKERS)
    if fetch_tasks:
        print(
            f'fetching {len(fetch_tasks)} stocks with {worker_count} workers, '
            f'request_interval={REQUEST_INTERVAL_SECONDS}s ...'
        )

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = [executor.submit(fetch_task, task) for task in fetch_tasks]
        for future in tqdm(as_completed(futures), total=len(futures), desc='fetch daily bars'):
            result = future.result()
            task = result.task
            try:
                if result.error:
                    raise result.error

                if result.daily_df is None or result.daily_df.empty:
                    if task.latest_trade_date and not task.needs_repair:
                        mark_daily_sync_checked(conn, task.code, target_trade_date)
                        skipped_count += 1
                        print(f'no new daily rows for {task.code}; marked checked.')
                        continue
                    raise ValueError(f'empty response when fetching {task.code}')

                upsert_daily(conn, result.daily_df, rebuild_codes=task.rebuild_codes)
                mark_daily_sync_checked(conn, task.code, target_trade_date)
                if task.needs_repair:
                    repaired_count += 1
                    print(f'repaired {task.code}.')
                else:
                    updated_count += 1
                    print(f'updated {task.code}.')
            except Exception as err:
                print(f'error happened when updating {task.code}: {err}')
                errors.append(build_error_record(
                    err,
                    task.code,
                    task.action,
                    task.fetch_start_date,
                    task.target_trade_date,
                    task.latest_trade_date,
                    task.expected_start_date,
                    task.integrity_issues,
                    task.rebuild_codes,
                ))
                continue

    save_errors(errors, crawler_error_csv_path)
    print(
        f'done. date={target_trade_date}, updated={updated_count}, '
        f'repaired={repaired_count}, skipped={skipped_count}, errors={len(errors)}'
    )


if __name__ == '__main__':
    main()
