import datetime
import os
import pandas as pd
import random
import time
from tqdm import tqdm
import tushare as ts

from basic_info import ts_token, stocking_code_csv_path

my_token = ts_token
ts.set_token(my_token)
pro = ts.pro_api()

codes_csv_path = stocking_code_csv_path
codes = pd.read_csv(codes_csv_path)['ts_code']

CURR_TIME = datetime.date.today().strftime('%y%m%d')
CURR_TIME = '20' + CURR_TIME
PRE_TIME = str(int(CURR_TIME[0:4]) - 2) + CURR_TIME[4:len(CURR_TIME)]

dst_dir = '.cache/by_code/stockings/%s' % CURR_TIME
if not os.path.exists(dst_dir):
    os.makedirs(dst_dir)
    
for code in tqdm(codes):
    daily_trade_file_path = dst_dir + '/%s.csv' % code
    try:
        if not os.path.exists(daily_trade_file_path):
            print(f'update {code} now ...')
            time.sleep(1200/1000)
            stock_zh_a_hist_df = pro.daily(ts_code=code,  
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
