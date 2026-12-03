# Demo: basic usage of usdapi and usdops library

import sys, os, time
from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesign
from unisimconnect.usdops import UsdController

# set case name/location
case_name = 'comploop.usc'
case_path = str(Path(f'{case_name}').resolve())

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi.py')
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
    usdapp = UniSimDesign(case_path, use_logger=True)

toc = time.perf_counter()
print(f'\nApplication startup in: {toc - tic:0.4f} seconds')

# place engine "on hold"
usdapp.solve_hold()

# create usdop controller instance
op = UsdController(usdapp.simcase, 'LIC-100')

# get several vars from op
val1 = op.OP
val2 = op.SP
val3 = op.PV
val4 = op.AlarmPVLevelPriority

# set select var in op
orig = val2
op.SP = 30
val2 = op.SP

# initiate solve
tic = time.perf_counter()
usdapp.solve()
toc = time.perf_counter()
print(f'Case solved in: {toc - tic:0.4f} seconds')

# get raw status message (undocumented getter into C# side)
statusmsg = usdapp.app.GetStatusMessages().Result

print(f'\nOP: {val1} SP: was {orig} now {val2} PV: {val3}\n')
print(f'Status:\n')
for s in statusmsg:
    print(s)

# close case
usdapp.simcase.close()

# quit app
usdapp.quit()
