
import os
import tushare as ts

from common.basic_info import TS_PRO, STOCKING_CODE_CSV_PATH

ts_pro = TS_PRO
stocking_code_csv_path = STOCKING_CODE_CSV_PATH

data = ts_pro.stock_basic(exchange='', list_status='L', fields='ts_code,symbol,name,area,industry,list_date')


if not os.path.exists(os.path.dirname(stocking_code_csv_path)):
    os.makedirs(os.path.dirname(stocking_code_csv_path))

data.to_csv(stocking_code_csv_path)

