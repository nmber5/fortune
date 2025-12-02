import datetime
import os

import tushare as ts

TS_TOKEN = '5d758c0aa38ec159686018177b7bd2597eb32af02c2f894ff45846ac'
ts.set_token(TS_TOKEN)
TS_PRO = ts.pro_api()

CURR_TIME = datetime.date.today().strftime('%y%m%d')
CURR_TIME = '20' + CURR_TIME
PRE_TIME = str(int(CURR_TIME[0:4]) - 2) + CURR_TIME[4:len(CURR_TIME)]

ROOT_DIR = '.cache/'
STOCKING_CODE_CSV_PATH = os.path.join(ROOT_DIR, 'all_stockings.csv')
STOCKING_TRADE_CSVS_BY_CODE_DIR = os.path.join(ROOT_DIR, 'by_code', 'stockings', CURR_TIME)
