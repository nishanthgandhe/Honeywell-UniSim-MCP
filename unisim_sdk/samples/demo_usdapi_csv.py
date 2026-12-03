# Demo: usage of csv file data using usdapi

import sys, os, time
from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesign

# set case name/location
case_name = 'comploop.usc'
case_path = str(Path(f'{case_name}').resolve())

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi_csv.py')
print(60 * '-')

# create usd instance and open case
tic = time.perf_counter()

usdapp = None
use_remote = False
if use_remote:
    # define server location and credentials (invalid sample shown below)
    url = 'https://localhost' # <- replace with SimServer location
    credentials = ('email@domain.com', 'password', '1111-aa22-b3c4-de55-PER') # <- replace with valid credentials ('user-id', 'password', 'order-key')
    usdapp = UniSimDesign(case_path=case_path, visible=False, use_logger=True, use_remote=True, url=url, auth=credentials)
else:
    # else use local usd instance
    usdapp = UniSimDesign(case_path)

toc = time.perf_counter()
print(f'\nApp startup in: {toc - tic:0.4f} seconds')

# place engine "on hold"
usdapp.solve_hold()

# read in csv file (with header: Name,Type,Units,DataSet1,...)
csv_name = 'test-usd.csv'
csv_path = str(Path(f'{csv_name}').resolve())
tic = time.perf_counter()
usdapp.read_csv(csv_path)
toc = time.perf_counter()
print(f'\nCSV file read in: {toc - tic:0.4f} seconds')

# get case data from csv data marked 'OUTPUT' for a given 'DataSet#'
tic = time.perf_counter()
myoutputdata = usdapp.get_csv_output_data('DataSet1')
toc = time.perf_counter()
print(f'\nCase outputs gathered in: {toc - tic:0.4f} seconds')
print(myoutputdata)

# set case data from csv data marked 'INPUT' for a given 'DataSet#'
tic = time.perf_counter()
myinputdata = usdapp.set_csv_output_data('DataSet1')
toc = time.perf_counter()
print(f'\nCase inputs set in: {toc - tic:0.4f} seconds')
print(myinputdata)

# now continue and solve case ...

# close case
usdapp.simcase.close()

# quit app
usdapp.quit()
