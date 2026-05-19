import datetime
import os
import sys
import pandas as pd
import time
import tushare as ts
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
    get_latest_trade_date,
    upsert_daily,
)

REQUEST_INTERVAL_SECONDS = 1200 / 1000
TRADE_DATE_LOOKBACK_DAYS = 30


def load_codes(stocking_code_csv_path):
    codes_df = pd.read_csv(stocking_code_csv_path)
    if 'ts_code' not in codes_df.columns:
        raise ValueError(f'{stocking_code_csv_path} missing ts_code column')
    return codes_df['ts_code'].dropna().drop_duplicates().tolist()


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


def save_errors(errors, crawler_error_csv_path):
    if not errors:
        return
    os.makedirs(os.path.dirname(crawler_error_csv_path), exist_ok=True)
    pd.DataFrame(errors).to_csv(crawler_error_csv_path, index=False)
    print(f'saved {len(errors)} crawler errors to {crawler_error_csv_path}')


def main():
    ts_pro = get_ts_pro()
    target_trade_date, open_dates = get_target_trade_date(ts_pro)
    crawler_error_csv_path = get_crawler_error_csv_path(target_trade_date)
    codes = load_codes(STOCKING_CODE_CSV_PATH)
    conn = connect_daily_db(STOCKING_DAILY_DB_PATH)

    errors = []
    updated_count = 0
    skipped_count = 0

    for code in tqdm(codes):
        latest_trade_date = get_latest_trade_date(conn, code)
        start_date = get_next_start_date(latest_trade_date, open_dates)
        fetch_start_date = PRE_TIME if should_rebuild_for_adj() else start_date

        if start_date is None or start_date > target_trade_date:
            skipped_count += 1
            continue

        try:
            print(f'update {code} from {fetch_start_date} to {target_trade_date} now ...')
            time.sleep(REQUEST_INTERVAL_SECONDS)
            stock_zh_a_hist_df = fetch_daily_bar(ts_pro, code, fetch_start_date, target_trade_date)
            if stock_zh_a_hist_df is None or stock_zh_a_hist_df.empty:
                raise ValueError(f'empty response when fetching {code}')
            rebuild_codes = [code] if should_rebuild_for_adj() else None
            upsert_daily(conn, stock_zh_a_hist_df, rebuild_codes=rebuild_codes)
            updated_count += 1
            print(f'updated {code}.')
        except Exception as err:
            print(f'error happened when updating {code}: {err}')
            errors.append({
                'ts_code': code,
                'start_date': fetch_start_date,
                'end_date': target_trade_date,
                'error': str(err),
            })
            continue

    save_errors(errors, crawler_error_csv_path)
    print(
        f'done. date={target_trade_date}, updated={updated_count}, '
        f'skipped={skipped_count}, errors={len(errors)}'
    )


if __name__ == '__main__':
    main()
