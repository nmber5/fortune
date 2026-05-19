import datetime
import os

DEFAULT_TS_TOKEN = '5d758c0aa38ec159686018177b7bd2597eb32af02c2f894ff45846ac'
TS_TOKEN = os.getenv('TUSHARE_TOKEN', DEFAULT_TS_TOKEN)

CURR_TIME = os.getenv('FORTUNE_TRADE_DATE', datetime.date.today().strftime('%Y%m%d'))
LOOKBACK_YEARS = int(os.getenv('FORTUNE_LOOKBACK_YEARS', '2'))
PRE_TIME = str(int(CURR_TIME[0:4]) - LOOKBACK_YEARS) + CURR_TIME[4:len(CURR_TIME)]
DAILY_ADJ = os.getenv('FORTUNE_DAILY_ADJ', 'qfq')

ROOT_DIR = os.getenv('FORTUNE_CACHE_DIR', '.cache')
STOCKING_CODE_CSV_PATH = os.path.join(ROOT_DIR, 'all_stockings.csv')
STOCKING_TRADE_CSVS_BY_CODE_DIR = os.path.join(ROOT_DIR, 'by_code', 'stockings')


def get_crawler_error_csv_path(trade_date):
    return os.path.join(ROOT_DIR, 'crawler_errors', f'daily_{trade_date}.csv')


def get_ts_pro():
    import tushare as ts

    if not TS_TOKEN:
        raise RuntimeError('TUSHARE_TOKEN is not configured.')
    return ts.pro_api(TS_TOKEN)
