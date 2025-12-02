import os
import pandas as pd
import time
from tqdm import tqdm

from common.basic_info import TS_PRO, STOCKING_CODE_CSV_PATH, STOCKING_TRADE_CSVS_BY_CODE_DIR, CURR_TIME, PRE_TIME

ts_pro = TS_PRO
stocking_code_csv_path = STOCKING_CODE_CSV_PATH
stocking_trade_csvs_by_code_dir = STOCKING_TRADE_CSVS_BY_CODE_DIR
curr_time = CURR_TIME
pre_time = PRE_TIME

codes = pd.read_csv(stocking_code_csv_path)['ts_code']

if not os.path.exists(stocking_trade_csvs_by_code_dir):
    os.makedirs(stocking_trade_csvs_by_code_dir)
    
for code in tqdm(codes):
    daily_trade_file_path = stocking_trade_csvs_by_code_dir + '/%s.csv' % code
    try:
        if not os.path.exists(daily_trade_file_path):
            print(f'update {code} now ...')
            time.sleep(1200/1000)
            stock_zh_a_hist_df = ts_pro.daily(ts_code=code,  
                                           adj='qfq', 
                                           start_date=PRE_TIME,
                                           end_date=CURR_TIME)
            stock_zh_a_hist_df.to_csv(daily_trade_file_path)
            
            stock_zh_a_hist_df = None
            print(f'updated {code}.')
        else:
            stock_zh_a_hist_df = pd.read_csv(daily_trade_file_path)
    except:
        print(f'error happened when updating {code}')
        continue
