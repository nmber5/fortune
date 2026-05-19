import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from common.basic_info import STOCKING_CODE_CSV_PATH, get_ts_pro


def main():
    ts_pro = get_ts_pro()
    stocking_code_csv_path = STOCKING_CODE_CSV_PATH

    data = ts_pro.stock_basic(exchange='', list_status='L', fields='ts_code,symbol,name,area,industry,list_date')

    os.makedirs(os.path.dirname(stocking_code_csv_path), exist_ok=True)
    data.to_csv(stocking_code_csv_path, index=False)
    print(f'saved {len(data)} stock codes to {stocking_code_csv_path}')


if __name__ == '__main__':
    main()
