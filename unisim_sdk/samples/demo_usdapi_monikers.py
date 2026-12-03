# Demo: usage of usdapi, usdops library

import sys, os, time
from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesign
from unisimconnect.usdops import UsdProcessStream

# set case name/location
case_name = 'comploop.usc'
case_path = str(Path(f'{case_name}').resolve())

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi_monikers.py')
print(60 * '-')

# create usd instance and open case
tic = time.perf_counter()
usdapp = UniSimDesign(case_path)
toc = time.perf_counter()
print(f'\nApp startup in: {toc - tic:0.4f} seconds')

actual = usdapp.get_value_by_moniker('FlowSht.1/UnitOpObject.400(VLV-100):PressureDrop.500')
print(f'Value = {actual}')

actual, actual_uom, actual_status = usdapp.get_data_by_moniker('FlowSht.1/UnitOpObject.400(VLV-100):PressureDrop.500')
print(f'Value = {actual} uom = {actual_uom} status = {actual_status}')

# Get a whole pile of related variables from the valve guy
vars = ['MaterialStream.500:Pressure.501.0', 
        'MaterialStream.501:Pressure.501.0', 
        'MaterialStream.500:Temperature.501.0',
        'MaterialStream.501:Temperature.501.0',
        'MaterialStream.500:MolarFlow.501.0',
        'MaterialStream.500:MassFlow.501.0',
        'MaterialStream.500:LiqVolFlow.501.0'
        ]
monikers = [ 'FlowSht.1/UnitOpObject.400(VLV-100)/' + var for var in vars]

vals = usdapp.get_values_by_monikers(monikers)

for i, v, in enumerate(vals):
    print(f'{vars[i]} = {vals[i]}')

data = usdapp.get_data_by_monikers(monikers)

for i, v, in enumerate(data):
    val, uom, status = v
    print(f'{vars[i]}: Val = {val}  UOM = {uom}  Status = {status}')

# close case
usdapp.simcase.close()

# quit app
usdapp.quit()
