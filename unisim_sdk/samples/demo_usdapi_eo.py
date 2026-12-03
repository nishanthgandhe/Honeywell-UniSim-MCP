# Demo: basic usage of usdapi and usdopseo library

import sys, os, time
from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesignEo
from unisimconnect.usdopseo import UsdEoCatalyticFixedBedReactor, UsdEoOperation

# set case name/location
case_name = 'catbedeo.usc'
case_path = str(Path(f'{case_name}').resolve())

# set EO subflowsheet name for which solver is applied
eo_sfname = 'EO-100'

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi_eo.py')
print(60 * '-')

# create usd instance and open case
tic = time.perf_counter()

usdapp = None
use_remote = False
if use_remote:
    # define server location and credentials (invalid sample shown below)
    url = 'https://localhost' # <- replace with SimServer location
    credentials = ('email@domain.com', 'password', '1111-aa22-b3c4-de55-PER') # <- replace with valid credentials ('user-id', 'password', 'order-key')
    usdapp = UniSimDesignEo(case_path=case_path, load_basismanager=False, visible=False, use_logger=True, use_remote=True, url=url, auth=credentials)
else:
    # else use local usd instance
    usdapp = UniSimDesignEo(case_path, load_basismanager=False)

toc = time.perf_counter()
print(f'\nApp startup in: {toc - tic:0.4f} seconds')

# place engine "on hold"
usdapp.solve_hold()

# create specific catbed unitop, then check if specifiable and get values
eo_opname = 'CatBed-100'
op = UsdEoCatalyticFixedBedReactor(usdapp.simcase, eo_opname, eo_sfname)
var1_spec_status = op.can_set('Diameter') # true
var2_spec_status = op.can_set('ResidenceTime') # false
var1_value = op.Diameter
var2_value = op.PressureDrop
var3_value = op.Inlet.Pressure
var4_vector_obj = op.Inlet.MoleFractions # FIXME: gives names not values?
var4_list = [index for index in var4_vector_obj]
var1_value2 = op.get_value('Diameter')

# check if given tag is a specified variable without creating a specific unitop
# FIXME: what if more than one eo subflowsheet exists, each with 'CatBed-100'
eo_tag1 = eo_opname + '.' + 'Diameter'
eo_tag2 = eo_opname + '.' + 'ResidenceTime'
var1_spec_status2 = usdapp.is_specified(eo_tag1) # true
var2_spec_status2 = usdapp.is_specified(eo_tag2) # false
var1_state_type = usdapp._var_state(eo_tag1) # 'Specified'
var2_state_type = usdapp._var_state(eo_tag2) # 'Calculated'
var1_moniker = usdapp.get_moniker(eo_tag1)
var1_value3 = usdapp.get_value(eo_tag1)

# better approach than so-called tag method which uses subflowsheet name as argument
var1_spec_status3 = usdapp._validate_specified(eo_sfname, eo_opname, 'Diameter') # true
var2_spec_status3 = usdapp._validate_specified(eo_sfname, eo_opname, 'ResidenceTime') # false
var1_value6 = usdapp.get_eo_value(eo_sfname, eo_opname, 'Diameter') # <- best way to get eo variables
var1_value7 = usdapp.get_value_by_moniker(f'FlowSht.1/UnitOpObject.400({eo_sfname}):ExtraData.500.(Elements[{eo_opname}].Diameter)') # ugly way to get eo variables

# check current eo engine, if sequential then switch to simultaneous
eo_engine = usdapp.get_eo_engine(eo_sfname)
if eo_engine == 'Sequential':
    usdapp.set_eo_engine(eo_sfname, 'Simultaneous')
    usdapp.set_eo_mode(eo_sfname, 'Manual') # force manual mode

# initiate solve
tic = time.perf_counter()
usdapp.solve()
toc = time.perf_counter()

# get engine status
eo_engine_status = usdapp.get_eo_engine_status(eo_sfname)
if eo_engine_status > 0: print(f'{eo_sfname} solved successfully in: {toc - tic:0.4f} seconds')
else:                    print(f'{eo_sfname} failed to solve in: {toc - tic:0.4f} seconds')

# set select var in op
var1_value4 = var1_value + 0.01
op.Diameter = var1_value4
print(f'{eo_opname} diameter changed from: {var1_value:0.4f} to {var1_value4:0.4f}')

# do another solve
tic = time.perf_counter()
usdapp.solve()
toc = time.perf_counter()

# get engine status
eo_engine_status = usdapp.get_eo_engine_status(eo_sfname)
if eo_engine_status > 0: print(f'{eo_sfname} solved successfully in: {toc - tic:0.4f} seconds')
else:                    print(f'{eo_sfname} to solve in: {toc - tic:0.4f} seconds')

# place engine "on hold" again
usdapp.solve_hold()

# create generic op (example of how to do things generally)
op2 = UsdEoOperation(usdapp.simcase, eo_opname, eo_sfname)

# get values from op
var1_value5 = op2.get_value('Diameter')
var2_value2 = op2.get_value('PressureDrop')
var3_value2 = op2.get_value('Inlet:Fluid.Pressure')
var4_vector2_obj = op2.get_value('Inlet:Fluid.MoleFractions.[]') # FIXME: gives names not values
var4_list2 = [index for index in var4_vector2_obj]

# reset select var in op
op2.Diameter = var1_value
print(f'{eo_opname} diameter changed from: {var1_value5:0.4f} to {var1_value:0.4f}')

# do another solve
tic = time.perf_counter()
usdapp.solve()
toc = time.perf_counter()

# get engine status
eo_engine_status = usdapp.get_eo_engine_status(eo_sfname)
if eo_engine_status > 0: print(f'{eo_sfname} solved successfully in: {toc - tic:0.4f} seconds')
else:                    print(f'{eo_sfname} failed to solve in: {toc - tic:0.4f} seconds')

# close case
usdapp.simcase.close()

# quit app
usdapp.quit()
